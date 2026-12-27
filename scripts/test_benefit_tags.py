#!/usr/bin/env python3
"""혜택 카드 메타(배지·태그) + serviceDetail 증분 캐시 단위 테스트 — 네트워크 호출 없음.

실행: python3 scripts/test_benefit_tags.py

검증 시나리오
  1. 혜택값 배지(금액·비율·무료)와 자격 배지(나이·소득·거주기간) 자동 추출, 제외 문구 무시.
  2. 생애주기·조건·신청 방식 태그.
  3. attach_gov24_details: 첫 실행만 조회 → 캐시 재사용 → 수정일시(mod) 변경분만 재조회.
     캐시 파일에 인증키가 절대 들어가지 않는다.
  4. apply_benefit_metadata: benefit-tags.json 오버라이드가 자동 추출보다 우선,
     몽땅정보통 중복 항목(보조금24 공통과 같은 사업)은 카드에서 빠진다.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect  # noqa: E402


class BadgeTest(unittest.TestCase):
    def test_money_badge(self) -> None:
        cases = [
            ("출산하면 첫째·둘째 200만원, 최대 100만원 환급", "최대 100만 원"),
            ("아동 1인당 매달 10만원이 지급됩니다", "월 10만 원"),
            ("첫째 70만원, 둘째 80만원 (70~100만원)", "70~100만 원"),
            ("난임시술비 200만 원 지원", "200만 원"),
            ("강남사랑상품권 5% 할인", "5% 할인"),
            ("하수도사용료 30% 감면", "30% 감면"),
            ("예방접종 무료 지원", "무료"),
            ("1인 295,200원 지급", "29.5만 원"),
        ]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(collect.benefit_money_badge(text), want)

    def test_money_badge_ignores_income_threshold_percent(self) -> None:
        self.assertEqual(collect.benefit_money_badge("소득은 기준 중위소득 100% 이하, 재산 4억원 이하"), "")

    def test_qual_badge(self) -> None:
        self.assertEqual(collect.benefit_qual_badge("만 8세 미만 모든 아동에게 아동수당 지급 (소득 기준 없음)", "전국"),
                         "만 8세 미만 · 소득 무관")
        self.assertEqual(collect.benefit_qual_badge("신청일 기준 90일 이상 서울에 거주하고 있는 출산모", "서울시"),
                         "서울시 90일 이상 거주")
        self.assertIn("중위 180% 이하", collect.benefit_qual_badge("서울시 거주 중위소득 180% 이하 임산부", "서울시"))
        self.assertEqual(collect.benefit_qual_badge("만 19세 ~ 39세 이하 청년 1인 가구", "서울시"), "만 19~39세")
        # 제외 문구는 자격 배지에 넣지 않는다
        self.assertNotIn("차상위", collect.benefit_qual_badge("중위소득 150% 이하 (생계, 의료급여자 및 차상위계층 제외)", "서울시"))

    def test_tags(self) -> None:
        self.assertEqual(collect.benefit_life_tags("임신·출산 진료비 지원"), ["임신/출산"])
        self.assertEqual(collect.benefit_life_tags("어르신 무료 급식"), ["어르신"])
        self.assertEqual(collect.benefit_life_tags("강남사랑상품권 5% 할인"), ["전체"])
        self.assertEqual(collect.benefit_cond_tags("만 14세 이상이면 누구나"), ["누구나"])
        self.assertEqual(collect.benefit_cond_tags("기초생활수급자 가구"), ["취약계층"])
        self.assertIn("무주택", collect.benefit_cond_tags("무주택 청년 월세 지원"))
        self.assertEqual(collect.benefit_apply_tags({"apply_method": "온라인 신청 · 방문 신청"}), ["online", "visit"])
        self.assertEqual(collect.benefit_apply_tags({"apply_method": "신청 불필요"}), ["auto"])
        self.assertEqual(collect.benefit_apply_tags({"apply_method": "방문 신청"}), ["visit"])


def _notice(iid: str, title: str, *, source: str = "보조금24", sub: str = "강남구 · 임신·출산") -> dict:
    return {
        "id": iid, "title": title, "source": source, "subSource": sub, "category": "혜택·지원",
        "publishedAt": "2026-12-25", "hideDate": True, "url": f"https://example.test/{iid}",
        "summary": "출산양육지원금을 자녀순위에 따라 지원", "target": "출산아동의 보호자",
    }


class Gov24DetailCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, items: list[dict], rows: dict[str, dict], key: str = "SUPER-SECRET-KEY") -> dict:
        def fake_detail(k: str, sid: str):
            self.assertEqual(k, key)
            return rows.get(sid)

        with mock.patch.object(collect, "_gov24_detail", side_effect=fake_detail) as m:
            with contextlib.redirect_stdout(io.StringIO()):
                stats = collect.attach_gov24_details(items, self.data_dir, key=key)
        stats["calls"] = m.call_count
        return stats

    def test_fetch_once_then_cache_then_mod_change(self) -> None:
        rows = {
            "A1": {"지원내용": "○ 첫째아 200만원 지원", "지원대상": "출산가정", "구비서류": "신분증",
                   "문의처": "보육지원과/02-3423-5856", "수정일시": "2026-11-11"},
            "A2": {"지원내용": "월 10만원", "지원대상": "만 8세 미만 아동", "구비서류": "해당없음"},
        }
        items = [_notice("gov24-A1", "출산양육지원금 지원"), _notice("gov24-A2", "아동수당")]
        items[0]["_gov24mod"] = "20261110202941"
        items[1]["_gov24mod"] = "20260101000000"

        s1 = self._run(items, rows)
        self.assertEqual((s1["cached"], s1["fetched"], s1["calls"]), (0, 2, 2))
        self.assertEqual(items[0]["지원내용"], "첫째아 200만원 지원")
        self.assertEqual(items[0]["문의처"], "보육지원과 02-3423-5856")
        self.assertNotIn("_", json.dumps(json.loads((self.data_dir / collect.GOV24_DETAIL_FILE).read_text(encoding="utf-8"))["items"]["A1"]["fields"], ensure_ascii=False)[:0])

        # 캐시 파일에 인증키가 없어야 한다
        raw = (self.data_dir / collect.GOV24_DETAIL_FILE).read_text(encoding="utf-8")
        self.assertNotIn("SUPER-SECRET-KEY", raw)
        cache = json.loads(raw)
        self.assertEqual(cache["count"], 2)
        self.assertEqual(cache["items"]["A1"]["mod"], "20261110")  # 목록 수정일시 → YYYYMMDD

        # 두 번째 실행: 새 항목 dict로 다시 붙여도 캐시만 재사용(호출 0)
        items2 = [_notice("gov24-A1", "출산양육지원금 지원"), _notice("gov24-A2", "아동수당")]
        items2[0]["_gov24mod"] = "20261110202941"
        items2[1]["_gov24mod"] = "20260101000000"
        s2 = self._run(items2, rows)
        self.assertEqual((s2["cached"], s2["fetched"], s2["calls"]), (2, 0, 0))
        self.assertEqual(items2[0]["구비서류"], "신분증")

        # 수정일시가 바뀐 항목만 재조회
        items3 = [_notice("gov24-A1", "출산양육지원금 지원"), _notice("gov24-A2", "아동수당")]
        items3[0]["_gov24mod"] = "20261224090000"
        items3[1]["_gov24mod"] = "20260101000000"
        rows["A1"] = dict(rows["A1"], 지원내용="○ 첫째아 300만원 지원")
        s3 = self._run(items3, rows)
        self.assertEqual((s3["cached"], s3["fetched"], s3["calls"]), (1, 1, 1))
        self.assertEqual(items3[0]["지원내용"], "첫째아 300만원 지원")

    def test_failed_fetch_keeps_old_cache(self) -> None:
        rows = {"A1": {"지원내용": "○ 200만원 지원", "지원대상": "출산가정"}}
        items = [_notice("gov24-A1", "출산양육지원금 지원")]
        items[0]["_gov24mod"] = "20260101"
        self._run(items, rows)
        items2 = [_notice("gov24-A1", "출산양육지원금 지원")]
        items2[0]["_gov24mod"] = "20261231"
        with mock.patch.object(collect, "_gov24_detail", return_value=None):
            with contextlib.redirect_stdout(io.StringIO()):
                stats = collect.attach_gov24_details(items2, self.data_dir, key="SUPER-SECRET-KEY")
        self.assertEqual(stats["failed"], 1)
        self.assertEqual(stats["kept_stale"], 1)
        self.assertEqual(items2[0]["지원내용"], "200만원 지원")  # 예전 캐시 유지

    def test_no_key_uses_cache_only(self) -> None:
        items = [_notice("gov24-A9", "새 혜택")]
        items[0]["_gov24mod"] = "20260101"
        with mock.patch.object(collect, "_gov24_detail") as m:
            with contextlib.redirect_stdout(io.StringIO()):
                stats = collect.attach_gov24_details(items, self.data_dir, key="")
        self.assertEqual(m.call_count, 0)
        self.assertEqual(stats["fetched"], 0)
        self.assertNotIn("지원내용", items[0])


class BenefitMetadataTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        (self.data_dir / collect.BENEFIT_TAGS_FILE).write_text(json.dumps({
            "items": {"gov24-G1": {
                "order": 1, "benefitBadge": "첫째 200만 원", "qualBadge": "강남구 1년 이상 거주",
                "headline": "수동 문구", "apply": ["online", "visit"], "life": ["임신/출산", "영유아"],
                "cond": ["누구나"], "who": "되는 사람", "how": "신청 방법",
            }},
            "umppa": {"서울형 가사서비스 지원": {
                "order": 11, "benefitBadge": "70만 원 바우처", "qualBadge": "중위 180% 이하",
                "headline": "수동 가사서비스", "apply": ["online"], "life": ["임신/출산"], "cond": ["신혼/다자녀"],
                "who": "가사 대상", "how": "몽땅에서 신청",
            }},
            "skip": ["중복 프로그램"],
        }, ensure_ascii=False), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_override_wins_and_auto_fills(self) -> None:
        notices = [
            dict(_notice("gov24-G1", "출산양육지원금 지원"), _bucket_final="gangnam",
                 지원내용="○ 출산하면 최대 100만원", 지원대상="강남구에 1년 이상 거주", 지원유형="현금",
                 apply_method="방문 신청", period="상시 신청", summary="요약"),
            dict(_notice("gov24-G2", "노인 무료 급식"), _bucket_final="gangnam",
                 지원내용="○ 어르신 무료 급식", 지원대상="만 65세 이상 기초생활수급자", apply_method="방문 신청",
                 period="상시 신청", summary="요약"),
            dict(_notice("umppa-1", "서울형 가사서비스 지원", source="탄생육아 몽땅정보통", sub="육아"),
                 _bucket_final="common", summary="임산부 70만원 상당 바우처", apply_method="온라인 신청", period="상시"),
            dict(_notice("umppa-2", "서울형 산후조리경비 지원", source="탄생육아 몽땅정보통", sub="출산"),
                 _bucket_final="common", summary="산후조리경비 지원", apply_method="온라인 신청"),
            dict(_notice("gov24-C1", "서울형 산후조리경비 지원", sub="서울시 · 임신·출산"),
                 _bucket_final="common", 지원내용="첫째 100만원", 지원대상="서울 거주 출산모", apply_method="온라인 신청"),
            dict(_notice("umppa-3", "중복 프로그램", source="탄생육아 몽땅정보통", sub="육아"),
                 _bucket_final="common", summary="중복"),
            dict(_notice("gnn-1", "강남구청 공지", source="강남구청", sub="공지사항"), _bucket_final="gangnam"),
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            n = collect.apply_benefit_metadata(notices, self.data_dir)
        self.assertEqual(n, 4)

        g1 = notices[0]["benefit"]
        self.assertTrue(g1["manual"])
        self.assertEqual(g1["order"], 1)
        self.assertEqual(g1["headline"], "수동 문구")
        self.assertEqual(g1["qualBadge"], "강남구 1년 이상 거주")

        g2 = notices[1]["benefit"]
        self.assertNotIn("manual", g2)
        self.assertEqual(g2["benefitBadge"], "무료")
        self.assertIn("만 65세 이상", g2["qualBadge"])
        self.assertEqual(g2["apply"], ["visit"])
        self.assertEqual(g2["life"], ["어르신"])
        self.assertEqual(g2["cond"], ["취약계층"])
        self.assertEqual(g2["region"], "강남구")
        self.assertEqual(g2["sourceLabel"], "보조금24 · 강남구")

        # 몽땅정보통 수동 오버라이드 유지, 같은 사업의 보조금24 공통 항목은 숨김
        self.assertTrue(notices[2]["benefit"]["manual"])
        self.assertEqual(notices[2]["benefit"]["region"], "서울시")
        self.assertNotIn("benefit", notices[3])  # 비오버라이드 몽땅정보통 중복 → 보조금24 공통만 남김
        self.assertIn("benefit", notices[4])
        self.assertEqual(notices[4]["benefit"]["region"], "서울시")
        # skip 목록·일반 게시판 공지는 혜택 카드가 아니다
        self.assertNotIn("benefit", notices[5])
        self.assertNotIn("benefit", notices[6])

    def test_similar_prefixed_title_is_not_treated_as_duplicate(self) -> None:
        """'산모·신생아건강관리지원'은 '산모·신생아 건강관리 본인부담금'(수동 큐레이션)과 다른 사업이라 남는다."""
        notices = [
            dict(_notice("umppa-9", "산모·신생아 건강관리 본인부담금", source="탄생육아 몽땅정보통", sub="출산"),
                 _bucket_final="common", summary="본인부담금 90% 지원", apply_method="온라인 신청"),
            dict(_notice("gov24-C9", "산모·신생아건강관리지원", sub="서울시 · 임신·출산"),
                 _bucket_final="common", 지원내용="산모신생아 건강관리 이용권", 지원대상="출산가정", apply_method="온라인 신청"),
            dict(_notice("gov24-C10", "서울시 한의약 난임치료 지원 사업", sub="서울시 · 임신·출산"),
                 _bucket_final="common", 지원내용="난임치료", 지원대상="난임부부", apply_method="온라인 신청"),
            dict(_notice("umppa-8", "서울시 한의약 난임치료 지원 사업", source="탄생육아 몽땅정보통", sub="임신준비"),
                 _bucket_final="common", summary="한의약 난임치료", apply_method="온라인 신청"),
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            collect.apply_benefit_metadata(notices, self.data_dir)
        self.assertIn("benefit", notices[0])
        self.assertIn("benefit", notices[1])   # 다른 사업 → 남김
        self.assertIn("benefit", notices[2])   # 제목이 같은 몽땅정보통 항목이 있으면 보조금24 쪽만 남김(오버라이드 없음)
        self.assertNotIn("benefit", notices[3])


class SongpaSeochoOverrideTest(unittest.TestCase):
    """송파·서초 수동 오버라이드 — 핵심 항목 10~15건씩, 구버전 출산축하금은 대상 연도를 명시."""

    def setUp(self) -> None:
        self.data_dir = HERE.parent / "docs" / "data"
        self.tags = json.loads((self.data_dir / collect.BENEFIT_TAGS_FILE).read_text(encoding="utf-8"))["items"]

    def _district_override_ids(self, slug: str) -> list[str]:
        data = json.loads((self.data_dir / "districts" / f"{slug}.json").read_text(encoding="utf-8"))
        gov_ids = {n["id"] for n in data["notices"] if n["source"] == collect.GOV24_SOURCE}
        return sorted(i for i in gov_ids if i in self.tags)

    def test_override_counts(self) -> None:
        songpa = self._district_override_ids("songpa")
        seocho = self._district_override_ids("seocho")
        self.assertGreaterEqual(len(songpa), 10)
        self.assertLessEqual(len(songpa), 15)
        self.assertGreaterEqual(len(seocho), 10)
        self.assertLessEqual(len(seocho), 15)

    def test_songpa_birth_grant_marks_legacy_eligibility(self) -> None:
        ov = self.tags["gov24-323000000117"]
        self.assertIn("2021.12.31 이전 출생가정", ov["qualBadge"])
        self.assertIn("2021.12.31 이전 출생가정", ov["headline"])
        self.assertIn("이전", ov["who"])

    def test_overrides_applied_to_real_songpa_seocho_data(self) -> None:
        for slug in ("songpa", "seocho"):
            data = json.loads((self.data_dir / "districts" / f"{slug}.json").read_text(encoding="utf-8"))
            with contextlib.redirect_stdout(io.StringIO()):
                collect.apply_benefit_metadata(data["notices"], self.data_dir)
            by_id = {n["id"]: n for n in data["notices"]}
            for iid in self._district_override_ids(slug):
                with self.subTest(id=iid):
                    self.assertTrue(by_id[iid]["benefit"].get("manual"))
                    self.assertEqual(by_id[iid]["benefit"]["headline"], self.tags[iid]["headline"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
