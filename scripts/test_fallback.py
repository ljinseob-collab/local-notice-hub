#!/usr/bin/env python3
"""scripts/collect.py 수집 실패 폴백(직전 데이터 유지) 단위 테스트 — 네트워크 호출 없음.

실행: python3 scripts/test_fallback.py

검증 시나리오
  1. 소스 1개가 타임아웃(ConnectTimeout)나면 직전 항목이 그대로 유지된다(merge/fallback).
  2. 정상 수집된 소스는 최신 항목으로 반영된다(직전 항목과 섞이지 않는다).
  3. 정상 수집됐는데 180일 초과로 항목이 줄거나 0건이 된 경우는 실패로 보지 않고 정상 결과를 반영한다.
  4. 게시판 목록 요청 실패·비정상 응답(파싱 0건)은 실패로 표시되고, 정상 목록은 최신을 반영한다.
  5. 서울 열린데이터광장 Open API 서비스 실패(타임아웃·오류 코드)와 정상 0건(INFO-200)을 구분한다.
  6. 보조금24 API 실패(응답 없음타임아웃·인증키 없음)는 실패로 표시된다.
  7. 게시판 2페이지 이후만 실패하면 1페이지(최신 글)는 그대로 싣고 게시판 전체 실패로 보지 않는다.
  8. 도서관 23곳은 도서관 단위로 폴백되고, 동 주민센터 API는 동 이름·강좌 기간을 쓰며 행정 공고 잡음을 거른다.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect  # noqa: E402

KST = timezone(timedelta(hours=9))


def _date(days_ago: int) -> str:
    return (datetime.now(KST) - timedelta(days=days_ago)).strftime("%Y-%m-%d")


def _notice(iid: str, source: str, *, date: str, sub: str = "공지사항") -> dict:
    return {
        "id": iid,
        "title": f"제목 {iid}",
        "source": source,
        "subSource": sub,
        "category": "공지",
        "publishedAt": date,
        "url": f"https://example.test/{iid}",
        "summary": "",
    }


def _write_district(data_dir: Path, slug: str, notices: list[dict]) -> Path:
    p = data_dir / "districts" / f"{slug}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"scope": slug, "total": len(notices), "notices": notices}, ensure_ascii=False), encoding="utf-8")
    return p


class FallbackMergeTest(unittest.TestCase):
    """apply_fallback()·filter_window()의 병합·폴백 규칙."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.cutoff_s = _date(180)
        self.recent = _date(2)
        self.recent2 = _date(3)
        self.old = _date(200)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _load(self, notices_common: list[dict] | None = None) -> dict[str, dict]:
        if notices_common is not None:
            (self.data_dir / "common.json").write_text(
                json.dumps({"scope": "common", "notices": notices_common}, ensure_ascii=False), encoding="utf-8")
        return collect.load_baseline(self.data_dir)

    def test_timeout_source_keeps_previous_items(self) -> None:
        """소스 1개(동대문구청 게시판) 타임아웃 → 직전 20건을 그대로 유지, 보건소 최신분은 그대로 반영."""
        prev_gu = [_notice(f"sl-dongdaemun-gu-{i}", "동대문구청", date=self.recent2) for i in range(1, 21)]
        prev_hc = [_notice(f"sl-dongdaemun-hc-{i}", "동대문구 보건소", date=self.recent2) for i in range(1, 21)]
        _write_district(self.data_dir, "dongdaemun", prev_gu + prev_hc)
        baseline = self._load()

        # 이번 실행: 구청 게시판은 ConnectTimeout(0건), 보건소는 새 글 20건 정상 수집.
        new_hc = [_notice(f"sl-dongdaemun-hc-{100 + i}", "동대문구 보건소", date=self.recent) for i in range(20)]
        all_items = list(new_hc)
        failed = {"board:dongdaemun:gu": ("동대문구청", "수집 실패")}

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            counts = collect.apply_fallback(all_items, baseline, collect.BASELINE_BUCKET, failed, self.cutoff_s)
        log = buf.getvalue()

        self.assertEqual(counts["board:dongdaemun:gu"], 20)
        self.assertIn("[fallback] 동대문구청: 직전 20건 유지", log)
        restored = [it for it in all_items if it.get("id", "").startswith("sl-dongdaemun-gu-")]
        self.assertEqual(len(restored), 20)
        self.assertTrue(all(it.get("_district") == "dongdaemun" for it in restored))
        # 보건소 항목은 이번 실행의 새 20건만(직전 보건소 항목은 되살리지 않는다).
        hc = [it for it in all_items if it.get("id", "").startswith("sl-dongdaemun-hc-")]
        self.assertEqual({it["id"] for it in hc}, {it["id"] for it in new_hc})

        kept, dropped = collect.filter_window(all_items, self.cutoff_s)
        self.assertEqual(dropped, 0)
        self.assertEqual(len(kept), 40)  # 구청 직전 20 + 보건소 새 20

    def test_normal_collection_replaces_previous(self) -> None:
        """실패 표시가 없으면 직전 항목을 되살리지 않고 최신 수집 결과만 반영된다."""
        prev = [_notice(f"sl-dongdaemun-gu-{i}", "동대문구청", date=self.recent2) for i in range(1, 21)]
        _write_district(self.data_dir, "dongdaemun", prev)
        baseline = self._load()

        new = [_notice(f"sl-dongdaemun-gu-{400 + i}", "동대문구청", date=self.recent) for i in range(3)]
        all_items = list(new)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            counts = collect.apply_fallback(all_items, baseline, collect.BASELINE_BUCKET, {}, self.cutoff_s)
        self.assertEqual(counts, {})
        self.assertEqual(len(all_items), 3)
        self.assertEqual({it["id"] for it in all_items}, {it["id"] for it in new})
        self.assertNotIn("[fallback]", buf.getvalue())

    def test_success_with_zero_items_is_not_restored(self) -> None:
        """정상 수집인데 180일 초과로 0건이 된 경우(실패 플래그 없음)는 직전 데이터를 되살리지 않는다."""
        prev = [_notice(f"sl-dongdaemun-gu-{i}", "동대문구청", date=self.recent2) for i in range(1, 21)]
        _write_district(self.data_dir, "dongdaemun", prev)
        baseline = self._load()

        all_items: list[dict] = []  # 정상 수집 결과 0건
        collect.apply_fallback(all_items, baseline, collect.BASELINE_BUCKET, {}, self.cutoff_s)
        self.assertEqual(all_items, [])

    def test_window_expiry_applied_normally(self) -> None:
        """180일 초과 항목은 정상 수집 결과에서도, 폴백에서도 제외된다."""
        prev = [
            _notice("sl-dongdaemun-gu-1", "동대문구청", date=self.recent2),  # 창 안
            _notice("sl-dongdaemun-gu-2", "동대문구청", date=self.old),      # 창 밖
        ]
        _write_district(self.data_dir, "dongdaemun", prev)
        baseline = self._load()

        current = [
            _notice("sl-dongdaemun-gu-10", "동대문구청", date=self.recent),  # 창 안
            _notice("sl-dongdaemun-gu-11", "동대문구청", date=self.old),     # 창 밖
        ]
        all_items = list(current)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            counts = collect.apply_fallback(
                all_items, baseline, collect.BASELINE_BUCKET,
                {"board:dongdaemun:gu": ("동대문구청", "수집 실패")}, self.cutoff_s)
        # 창 밖 직전 항목은 되살리지 않는다.
        self.assertEqual(counts["board:dongdaemun:gu"], 1)
        self.assertIn("[fallback] 동대문구청: 직전 1건 유지", buf.getvalue())

        kept, dropped = collect.filter_window(all_items, self.cutoff_s)
        self.assertEqual({it["id"] for it in kept}, {"sl-dongdaemun-gu-1", "sl-dongdaemun-gu-10"})
        self.assertEqual(dropped, 1)  # 이번 실행의 180일 초과 1건

    def test_fallback_restores_common_bucket_items(self) -> None:
        """보조금24처럼 common.json에 있던 항목은 common 버킷으로 되살아난다."""
        prev_common = [
            {"id": "gov24-S1", "title": "보조금24 혜택", "source": "보조금24", "subSource": "서울시 · 복지",
             "category": "혜택·지원", "publishedAt": self.recent2, "hideDate": True,
             "url": "https://example.test/gov24-1", "summary": ""},
        ]
        _write_district(self.data_dir, "gangnam", [_notice("gnn-1", "강남구청", date=self.recent2)])
        baseline = self._load(notices_common=prev_common)

        all_items: list[dict] = []
        with contextlib.redirect_stdout(io.StringIO()):
            collect.apply_fallback(all_items, baseline, collect.BASELINE_BUCKET,
                                   {"gov24": ("보조금24", "응답 없음")}, self.cutoff_s)
        self.assertEqual(len(all_items), 1)
        self.assertEqual(all_items[0]["_bucket"], "common")
        self.assertNotIn("_district", all_items[0])

    def test_fallback_unit_of_recognizes_sources(self) -> None:
        cases = {
            "sl-dongdaemun-gu-101": "board:dongdaemun:gu",
            "sl-dongdaemun-hc-7": "board:dongdaemun:hc",
            "seoulapi-epboardviewnt-1": "seoulapi:EpBoardViewNT",
            "seoulapi-ydpnewsnoticelist-2": "seoulapi:YdpNewsNoticeList",
            "gov24-S1": "gov24",
            "gnn-1": "gangnam:notice",
            "gne-1": "gangnam:event",
            "hc-1": "gangnam:health",
            "gp1-1": "center:gp1",
            "fam-n-1": "family:notice",
            "fam-p-1": "family:program",
            "gaepo-lib-1": "library:gaepo",
            "lib-gnlib-1762339": "library:gnlib",
            "lib-gdllc-1720413": "library:gdllc",
            "gncare-1": "childcare",
            "care-gangnam-1": "childcare",
            "umppa-1": "umppa:notices",
            "umppa-biz-abc": "umppa:programs",
            "seoul-1": "seoul",
        }
        for iid, expected in cases.items():
            with self.subTest(iid=iid):
                self.assertEqual(collect.fallback_unit_of({"id": iid, "source": "x"}), expected)


class _FakeResp:
    def __init__(self, html: str, url: str = "https://example.test/board/list.do") -> None:
        self.content = html.encode("utf-8")
        self.url = url


def _row_html(title: str, date: str, ntt_id: int = 101) -> str:
    return (
        "<html><body><table><tbody><tr>"
        "<td>공지</td>"
        f'<td><a href="/board/view.do?nttId={ntt_id}">{title}</a></td>'
        f"<td>{date}</td>"
        "</tr></tbody></table></body></html>"
    )


class BoardFallbackTest(unittest.TestCase):
    """게시판 목록 수집의 실패 판별(_collect_one_board)."""

    def setUp(self) -> None:
        self.board = {"source": "동대문구청", "subSource": "공지사항", "listUrl": "https://example.test/board/list.do"}
        self.cutoff = _date(180)
        self.recent = _date(2)

    def test_timeout_returns_failed_flag(self) -> None:
        with mock.patch.object(collect, "_board_get", return_value=None):
            items, failed = collect._collect_one_board(self.board, "dongdaemun", "office", self.cutoff, 20, 2)
        self.assertEqual(items, [])
        self.assertTrue(failed)

    def test_normal_list_returns_latest_items(self) -> None:
        resp = _FakeResp(_row_html("동대문구 정책 안내", self.recent))
        with mock.patch.object(collect, "_board_get", return_value=resp):
            items, failed = collect._collect_one_board(self.board, "dongdaemun", "office", self.cutoff, 20, 2)
        self.assertFalse(failed)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "sl-dongdaemun-gu-101")
        self.assertEqual(items[0]["publishedAt"], self.recent)
        self.assertEqual(items[0]["category"] if items[0].get("category") else "", items[0].get("category", ""))

    def test_abnormal_empty_page_is_failure(self) -> None:
        """목록 요청은 200이지만 글을 하나도 못 읽은 경우(차단·개편 등 비정상 응답)."""
        resp = _FakeResp("<html><body><table><tbody></tbody></table></body></html>")
        with mock.patch.object(collect, "_board_get", return_value=resp):
            items, failed = collect._collect_one_board(self.board, "dongdaemun", "office", self.cutoff, 20, 2)
        self.assertEqual(items, [])
        self.assertTrue(failed)

    def test_only_old_posts_is_normal_zero(self) -> None:
        """목록은 읽혔고 글이 모두 180일을 넘어 0건이 된 경우는 실패가 아니다."""
        resp = _FakeResp(_row_html("오래된 공지", _date(200)))
        with mock.patch.object(collect, "_board_get", return_value=resp):
            items, failed = collect._collect_one_board(self.board, "dongdaemun", "office", self.cutoff, 20, 2)
        self.assertEqual(items, [])
        self.assertFalse(failed)

    def test_second_page_failure_keeps_first_page(self) -> None:
        """2페이지 요청만 타임아웃이면 1페이지에서 받은 10건을 버리지 않는다(강북구 보건소 사례)."""
        page1 = "<html><body><table><tbody>" + "".join(
            "<tr>"
            f'<td><a href="/health/bbs/B0000208/view.do?nttId={900 + i}">보건소 새 소식 {i}</a></td>'
            f"<td>{self.recent}</td>"
            "</tr>" for i in range(10)
        ) + "</tbody></table></body></html>"

        def fake_get(url, board, page_no=1):
            return _FakeResp(page1) if page_no == 1 else None

        with mock.patch.object(collect, "_board_get", side_effect=fake_get):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                items, failed = collect._collect_one_board(self.board, "gangbuk", "health", self.cutoff, 20, 2)
        self.assertFalse(failed)
        self.assertEqual(len(items), 10)
        self.assertIn("2페이지 실패", buf.getvalue())


class SeoulOpenApiFallbackTest(unittest.TestCase):
    """서울 열린데이터광장 Open API — 서비스별 실패 표시."""

    def setUp(self) -> None:
        collect.reset_failed()
        self.recent = _date(2)
        self.rows = {
            "EpBoardViewNT": [{
                "NTT_NO": 1, "NTT_SJ": "은평구 새 공지", "FRST_REGISTER_PNTTM": self.recent.replace("-", ""),
                "NTT_CN": "본문", "DEPT_NM": "홍보과", "RDCNT": 10,
            }],
            "YdpNewsNoticeList": [{
                "IDX_ID": 7, "SUBJECT": "영등포구 새 소식", "REG_SD": self.recent.replace("-", ""),
                "LINK": "https://example.test/ydp/7", "CONTENTS": "본문", "DEPT_NM": "홍보과",
            }],
        }

    def tearDown(self) -> None:
        collect.reset_failed()

    def _payload(self, service: str) -> dict:
        return {service: {"list_total_count": len(self.rows[service]), "RESULT": {"CODE": "INFO-000"},
                          "row": self.rows[service]}}

    def test_one_service_timeout_marks_failed_and_other_ok(self) -> None:
        def fake_get(key, service, start, end):
            if service == "YdpNewsNoticeList":
                return None  # 타임아웃 등 요청 실패
            return self._payload(service)

        env = {"SEOUL_DATA_KEY": "dummy"}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(collect, "_seoul_api_get", side_effect=fake_get):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                items = collect.collect_seoul_openapi(only=["YdpNewsNoticeList", "EpBoardViewNT"])

        self.assertIn("seoulapi:YdpNewsNoticeList", collect.FAILED_UNITS)
        self.assertNotIn("seoulapi:EpBoardViewNT", collect.FAILED_UNITS)
        self.assertEqual(collect.FAILED_UNITS["seoulapi:YdpNewsNoticeList"][0], "영등포구청(YdpNewsNoticeList)")
        self.assertEqual([it["id"] for it in items], ["seoulapi-epboardviewnt-1"])
        self.assertEqual(items[0]["_district"], "eunpyeong")
        self.assertIn("[실패 → 직전 데이터 유지]", buf.getvalue())

    def test_error_code_marks_failed(self) -> None:
        def fake_get(key, service, start, end):
            return {"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키 오류"}}

        with mock.patch.dict(os.environ, {"SEOUL_DATA_KEY": "dummy"}, clear=False), \
                mock.patch.object(collect, "_seoul_api_get", side_effect=fake_get):
            with contextlib.redirect_stdout(io.StringIO()):
                items = collect.collect_seoul_openapi(only=["EpBoardViewNT"])
        self.assertEqual(items, [])
        self.assertIn("seoulapi:EpBoardViewNT", collect.FAILED_UNITS)

    def test_info200_no_data_is_normal_zero(self) -> None:
        """INFO-200(데이터 없음)은 실패가 아니라 정상 0건이다."""
        def fake_get(key, service, start, end):
            return {service: {"list_total_count": 0, "RESULT": {"CODE": "INFO-200"}, "row": []}}

        with mock.patch.dict(os.environ, {"SEOUL_DATA_KEY": "dummy"}, clear=False), \
                mock.patch.object(collect, "_seoul_api_get", side_effect=fake_get):
            with contextlib.redirect_stdout(io.StringIO()):
                items = collect.collect_seoul_openapi(only=["EpBoardViewNT"])
        self.assertEqual(items, [])
        self.assertNotIn("seoulapi:EpBoardViewNT", collect.FAILED_UNITS)

    def test_missing_key_marks_failed(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "SEOUL_DATA_KEY"}
        with mock.patch.dict(os.environ, env, clear=True):
            with contextlib.redirect_stdout(io.StringIO()):
                collect.collect_seoul_openapi()
        self.assertIn("seoulapi:EpBoardViewNT", collect.FAILED_UNITS)
        self.assertIn("seoulapi:YdpNewsNoticeList", collect.FAILED_UNITS)


class Gov24FallbackTest(unittest.TestCase):
    """보조금24 Open API — 실패 표시."""

    def setUp(self) -> None:
        collect.reset_failed()
        self.row = {
            "서비스ID": "S1", "서비스명": "서울시 아기 돌봄 지원", "소관기관명": "서울특별시",
            "부서명": "복지과", "서비스분야": "보육", "상세조회URL": "https://example.test/s1",
            "서비스목적요약": "요약", "지원대상": "아기", "신청기한": "상시신청",
            "신청방법": "온라인신청", "접수기관": "서울시", "조회수": 5,
        }

    def tearDown(self) -> None:
        collect.reset_failed()

    def test_timeout_marks_gov24_failed(self) -> None:
        with mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": "dummy"}, clear=False), \
                mock.patch.object(collect, "_gov24_page", return_value=None):
            with contextlib.redirect_stdout(io.StringIO()):
                items = collect.collect_datagokr_benefits()
        self.assertEqual(items, [])
        self.assertIn("gov24", collect.FAILED_UNITS)
        self.assertEqual(collect.FAILED_UNITS["gov24"][0], "보조금24")

    def test_missing_key_marks_gov24_failed(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "DATA_GO_KR_KEY"}
        with mock.patch.dict(os.environ, env, clear=True):
            with contextlib.redirect_stdout(io.StringIO()):
                items = collect.collect_datagokr_benefits()
        self.assertEqual(items, [])
        self.assertIn("gov24", collect.FAILED_UNITS)

    def test_normal_response_not_failed(self) -> None:
        payload = {"data": [self.row], "totalCount": 1}
        with mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": "dummy"}, clear=False), \
                mock.patch.object(collect, "_gov24_page", return_value=payload):
            with contextlib.redirect_stdout(io.StringIO()):
                items = collect.collect_datagokr_benefits()
        self.assertEqual([it["id"] for it in items], ["gov24-S1"])
        self.assertEqual(items[0]["_bucket"], "common")
        self.assertNotIn("gov24", collect.FAILED_UNITS)


class MainFallbackIntegrationTest(unittest.TestCase):
    """main() 전체 흐름: 동대문구청 게시판 타임아웃 → 직전 20건 유지, 보건소는 새 글 반영."""

    def test_main_falls_back_for_timed_out_board_only(self) -> None:
        recent = _date(2)
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir(parents=True)
            prev_gu = [_notice(f"sl-dongdaemun-gu-{i}", "동대문구청", date=recent) for i in range(1, 21)]
            prev_hc = [_notice(f"sl-dongdaemun-hc-{i}", "동대문구 보건소", date=recent) for i in range(1, 21)]
            _write_district(data_dir, "dongdaemun", prev_gu + prev_hc)

            def fake_board_get(url, board, page_no=1):
                if (board.get("source") or "") == "동대문구청":
                    return None  # ConnectTimeout
                return _FakeResp(_row_html("새 소식 안내", recent, ntt_id=9001))

            def empty(*args, **kwargs):
                return []

            buf = io.StringIO()
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(collect, "collect_library", empty))
                stack.enter_context(mock.patch.object(collect, "collect_gangnam_board", empty))
                stack.enter_context(mock.patch.object(collect, "collect_health_center", empty))
                stack.enter_context(mock.patch.object(collect, "collect_center", empty))
                stack.enter_context(mock.patch.object(collect, "collect_seoul", empty))
                stack.enter_context(mock.patch.object(collect, "collect_seoul_openapi", empty))
                stack.enter_context(mock.patch.object(collect, "collect_eunpyeong_datagokr", empty))
                stack.enter_context(mock.patch.object(collect, "collect_family_center", empty))
                stack.enter_context(mock.patch.object(collect, "collect_gaepo_library", empty))
                stack.enter_context(mock.patch.object(collect, "collect_childcare_centers", empty))
                stack.enter_context(mock.patch.object(collect, "collect_umppa_notices", empty))
                stack.enter_context(mock.patch.object(collect, "collect_umppa_programs", empty))
                stack.enter_context(mock.patch.object(collect, "collect_datagokr_benefits", empty))
                stack.enter_context(mock.patch.object(collect, "_board_get", side_effect=fake_board_get))
                stack.enter_context(mock.patch.object(collect.time, "sleep", lambda *_: None))
                stack.enter_context(mock.patch.object(sys, "argv", ["collect.py", "--skip-detail", "--data-dir", str(data_dir)]))
                with contextlib.redirect_stdout(buf):
                    rc = collect.main()
            log = buf.getvalue()

            self.assertEqual(rc, 0)
            self.assertIn("[fallback] 동대문구청: 직전 20건 유지", log)
            out = json.loads((data_dir / "districts" / "dongdaemun.json").read_text(encoding="utf-8"))
            gu = [n for n in out["notices"] if n["source"] == "동대문구청"]
            hc = [n for n in out["notices"] if n["source"] == "동대문구 보건소"]
            self.assertEqual({n["id"] for n in gu}, {n["id"] for n in prev_gu})
            # 보건소는 정상 수집됐으므로 이번 실행의 새 글 1건만 반영(직전 20건은 되살리지 않는다).
            self.assertEqual([n["id"] for n in hc], ["sl-dongdaemun-hc-9001"])
            self.assertEqual(out["counts"].get("동대문구청"), 20)
            self.assertEqual(out["counts"].get("동대문구 보건소"), 1)

            index = json.loads((data_dir / "districts-index.json").read_text(encoding="utf-8"))
            dd = next(d for d in index["districts"] if d["slug"] == "dongdaemun")
            self.assertEqual(dd["counts"]["own"], 21)


class LibraryCollectTest(unittest.TestCase):
    """도서관·평생학습관 공지사항(개포도서관과 같은 CMS) 목록 파싱."""

    def setUp(self) -> None:
        self.lib = {"host": "gnlib", "name": "강남도서관", "district": "gangnam",
                    "menu_idx": 25, "manage_idx": 27, "maxItems": 10}

    def _list_html(self, rows: list[tuple[str, str, str]]) -> str:
        body = "".join(
            f'<tr><td><a keyvalue="{idx}">{title}</a></td><td>{date}</td><td>5</td></tr>'
            for idx, title, date in rows
        )
        return f'<html><body><table><tbody id="board_tbody">{body}</tbody></table></body></html>'

    def test_cell_date_wins_over_title_date(self) -> None:
        """제목에 적힌 날짜(2026.12.31.)를 작성일로 쓰지 않고 작성일 칼의 날짜를 쓴다."""
        rows = [("1", "2026.12.31. 운영시간 조정 안내", _date(1)), ("2", "오래된 글", _date(400))]
        resp = _FakeResp(self._list_html(rows))
        with mock.patch.object(collect, "fetch", return_value=resp):
            items = collect.collect_library(self.lib, skip_detail=True)
        self.assertEqual([it["id"] for it in items], ["lib-gnlib-1"])
        self.assertEqual(items[0]["publishedAt"], _date(1))
        self.assertEqual(items[0]["source"], "강남도서관")
        self.assertEqual(
            items[0]["url"],
            "https://gnlib.sen.go.kr/gnlib/board/view.do?board_idx=1&manage_idx=27&menu_idx=25",
        )

    def test_empty_list_raises_so_only_that_library_falls_back(self) -> None:
        resp = _FakeResp('<html><body><table><tbody id="board_tbody"></tbody></table></body></html>')
        with mock.patch.object(collect, "fetch", return_value=resp):
            with self.assertRaises(RuntimeError):
                collect.collect_library(self.lib, skip_detail=True)

    def test_config_has_23_places_across_15_districts(self) -> None:
        libs = collect.load_seoul_libraries()
        self.assertEqual(len(libs), 23)
        self.assertEqual(len({lib["district"] for lib in libs}), 15)
        self.assertEqual({lib["host"] for lib in libs if lib["district"] == "gangnam"}, {"gnlib", "gplib"})
        self.assertEqual(collect._library_unit({"host": "gplib", "unit": "library:gaepo"}), "library:gaepo")
        self.assertEqual(collect._library_unit({"host": "nwllc"}), "library:nwllc")


class DongApiCollectTest(unittest.TestCase):
    """동 주민센터 API — 동 이름·강좌 기간·행정 공고 잡음 처리."""

    def setUp(self) -> None:
        collect.reset_failed()
        self.recent = _date(2)
        cfg = json.loads((HERE / "seoul_openapi.json").read_text(encoding="utf-8"))
        self.services = {s["service"]: s for s in cfg["services"]}

    def tearDown(self) -> None:
        collect.reset_failed()

    def test_dong_name_from_dept_skips_person_name(self) -> None:
        self.assertEqual(collect._dong_name("권경미, 목1동"), "목1동")
        self.assertEqual(collect._dong_name("목3동주민센터, 목3동"), "목3동")
        self.assertEqual(collect._dong_name("신월1동"), "신월1동")
        self.assertEqual(collect._dong_name("금호1가동"), "금호1가동")
        self.assertEqual(collect._dong_name("류승문"), "")

    def test_dong_noise_patterns_filter_only_admin_notices(self) -> None:
        pats = self.services["GwanakDongNewsList"]["excludePatterns"]
        noise = [
            "주민등록 무단전출자 최고 공고",
            "2026년 주민등록 사실조사에 따른 사망의심자 최고 공고",
            "통장 모집공고(12통)",
            "2027년 통장 공개모집 공고",
            "2026년 민방위 사이버교육 통지서 반송에 따른 공시송달 공고",
            "거주불명등록 행정상 관리주소 이전 직권조치 및 결과 공고",
            "행당제1동 주민자치회 사무국 사무원 최종합격자 선정 공고",
            "2027년 응봉동 주민자치회 사무원 채용 서류전형 합격자 및 면접심사 일정 공고",
            "신규 주민등록증 발급 통지 공고(2009년 12월생)",
        ]
        keep = [
            "2027학년도 취학아동명부 열람 공고",
            "2026년 김장쓰레기 배출방법 안내",
            "「2027년 희망온돌 따뜻한 겨울나기」안내",
            "2026년 제17회 성동구 청소년축제 개최",
            "에코 마일리지 신규가입자 안내",
            "2027년 1분기 응봉동 자치회관 프로그램 접수 일정 안내",
            "사근동 2027년 성동 푸르미 재활용정거장 자원관리사 모집",
            "겨울철 추위를 피해가세요(필수/플랫폼 노동자 쉼터 운영)",
        ]
        for t in noise:
            with self.subTest(noise=t):
                self.assertTrue(collect._api_excluded(t, pats))
        for t in keep:
            with self.subTest(keep=t):
                self.assertFalse(collect._api_excluded(t, pats))

    def test_yangcheon_dong_rows_use_dong_and_dong_board_url(self) -> None:
        rows = [
            {"BBS_SEQ": 317230, "BBS_TITLE": "청년 AI 성장권 지원사업 안내", "BBS_REG_DT": self.recent,
             "BBS_DEPT_NM": "권경미, 목1동", "BBS_CONTS": "본문"},
            {"BBS_SEQ": 316738, "BBS_TITLE": "목1동 통장 공개모집 공고", "BBS_REG_DT": self.recent,
             "BBS_DEPT_NM": "이유진, 목1동", "BBS_CONTS": "본문"},
        ]
        payload = {"YcDongNews": {"list_total_count": 2, "RESULT": {"CODE": "INFO-000"}, "row": rows}}
        with mock.patch.dict(os.environ, {"SEOUL_DATA_KEY": "dummy"}, clear=False), \
                mock.patch.object(collect, "_seoul_api_get", return_value=payload):
            with contextlib.redirect_stdout(io.StringIO()):
                items = collect.collect_seoul_openapi(only=["YcDongNews"])
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["subSource"], "목1동")
        self.assertEqual(it["office"], "양천구 주민센터")
        self.assertNotIn("권경미", json.dumps(it, ensure_ascii=False))
        self.assertEqual(it["url"], "https://www.yangcheon.go.kr/site/mok01/ex/bbs/List.do?cbIdx=423")
        self.assertEqual(it["_district"], "yangcheon")

    def test_health_lecture_uses_lecture_period_and_reservation_url(self) -> None:
        rows = [{
            "LECTURE_SEQ": "L00019840", "LECTURE_NM": "1월 슬기로운 출산 준비 교실",
            "LC_RECEIVE_SDATE": "2026-12-22/0900", "LC_RECEIVE_EDATE": "2027-01-07/1700",
            "LECTURE_DT": "2027-01-14", "LECTURE_END_DT": "2027-01-28",
            "LECTURE_CONTENTS": "임신부를 위한 출산 준비 교실",
        }]
        payload = {"YcPbhlthHealth": {"list_total_count": 1, "RESULT": {"CODE": "INFO-000"}, "row": rows}}
        with mock.patch.dict(os.environ, {"SEOUL_DATA_KEY": "dummy"}, clear=False), \
                mock.patch.object(collect, "_seoul_api_get", return_value=payload):
            with contextlib.redirect_stdout(io.StringIO()):
                items = collect.collect_seoul_openapi(only=["YcPbhlthHealth"])
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["publishedAt"], "2026-12-22")
        self.assertEqual(it["period"], "2027-01-14 ~ 2027-01-28")
        self.assertEqual(it["subSource"], "행사·강좌")
        self.assertTrue(it["url"].startswith("https://www.yangcheon.go.kr/reservation/"))


class SharedDongNoticeTest(unittest.TestCase):
    """여러 동 게시판에 같은 공지가 올라온 경우 한 건만 남긴다."""

    def test_same_title_and_date_kept_once(self) -> None:
        rows = [
            _notice("seoulapi-seongdongnewslist16-1", "성동구 주민센터", date="2026-11-02", sub="행당제1동"),
            _notice("seoulapi-seongdongnewslist16-2", "성동구 주민센터", date="2026-11-02", sub="행당제2동"),
            _notice("seoulapi-ycdongnews-3", "양천구 주민센터", date="2026-11-02", sub="목1동"),
            _notice("sl-dongdaemun-gu-4", "동대문구청", date="2026-11-02"),
        ]
        for it in rows:
            it["_district"] = it["id"].split("-")[1]
        rows[0]["title"] = rows[1]["title"] = "2027학년도 취학아동명부 열람 공고"
        rows[2]["title"] = "2027학년도 취학아동명부 열람 공고"
        rows[3]["title"] = "2027학년도 취학아동명부 열람 공고"
        kept, dropped = collect.dedupe_shared_dong_notices(rows)
        self.assertEqual(dropped, 1)
        self.assertEqual([it["id"] for it in kept], [
            "seoulapi-seongdongnewslist16-1",
            "seoulapi-ycdongnews-3",
            "sl-dongdaemun-gu-4",
        ])

    def test_different_district_not_deduped(self) -> None:
        a = _notice("seoulapi-seongdongnewslist01-1", "성동구 주민센터", date="2026-11-02", sub="금호1가동")
        b = _notice("seoulapi-ycdongnews-1", "양천구 주민센터", date="2026-11-02", sub="목1동")
        a["_district"], b["_district"] = "seongdong", "yangcheon"
        kept, dropped = collect.dedupe_shared_dong_notices([a, b])
        self.assertEqual(dropped, 0)
        self.assertEqual(len(kept), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
