#!/usr/bin/env python3
"""
우리 동네 지원금·혜택·행사 — 공식 사이트 수집 스크립트

수집 출처 (1~8은 공개된 공식 게시판/새소식 페이지 — 로그인·키 불필요, 9는 공공데이터포털 인증키 필요)
  1. 강남구청 공지사항 / 행사  — gangnam.go.kr 공식 RSS + 게시판 목록
  2. 강남구 보건소 공지사항     — health.gangnam.go.kr 게시판 목록
  3. 개포1~4동 주민센터 새소식  — gangnam.go.kr 주민센터 게시판 목록
  4. 서울시 분야별새소식        — seoul.go.kr/realmnews/ex/exlist.do
  5. 강남구 가족센터            — gangnam.go.kr/office/gngfamily 공지사항·프로그램 안내
  6. 개포도서관                 — gplib.sen.go.kr 공지사항
  7. 강남구육아종합지원센터      — 탄생육아 몽땅정보통의 '육아종합지원센터 문화행사' 통합 게시판(강남구 글)
                                  (센터 자체 사이트 gncare.go.kr은 해외 IP 요청을 연결 리셋으로 차단해 이 게시판에서 수집)
  8. 탄생육아 몽땅정보통        — umppa.seoul.go.kr 공지사항 + 지원사업(임신·출산·육아 혜택)
  9. 보조금24 Open API          — api.odcloud.kr/api/gov24/v3/serviceList (행정안전부, DATA_GO_KR_KEY)
                                  전국 1만여 건 중 강남구·서울특별시·중앙부처의 실생활 혜택만 선별
 10. 서울 열린데이터광장 Open API — openapi.seoul.go.kr:8088 (SEOUL_DATA_KEY)
                                  scripts/seoul_openapi.json에 전수 조사·등록한 자치구 구청·보건소·육아종합지원센터
                                  서비스 중 collect=true(샘플 응답으로 최신 글 확인)인 것만 호출해 자치구 JSON·기관 핀에 병합
                                  (해외 IP에서 차단되는 은평·영등포 구청·보건소, 용산·양천 육아종합지원센터 공지 보완)

카드에는 원문/게시판 메타데이터에서 확인되는 항목만 선택 필드로 싣는다.
  office(담당 기관·부서), apply_place(신청처), apply_url, apply_method, target(대상), period(기간)

실행:
  python3 scripts/collect.py                # 수집 → docs/data/notices.json
  python3 scripts/collect.py --skip-detail  # 상세 본문 요약 생략(빠른 확인용)

보조금24 API는 환경변수 DATA_GO_KR_KEY(공공데이터포털 인증키)가 있을 때만 호출하고,
서울 열린데이터광장 Open API는 SEOUL_DATA_KEY가 있을 때만 호출한다.
키는 요청 파라미터·URL에만 쓰고 코드·출력·로그에는 남기지 않는다. 키가 없으면 해당 단계는 건너뛴다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape as html_unescape
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse
from xml.sax.saxutils import escape

import requests
from bs4 import BeautifulSoup

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "data" / "notices.json"
DATA_DIR = DEFAULT_OUT.parent
SEOUL_CFG_PATH = Path(__file__).resolve().parent / "seoul_agencies.json"
SEOUL_CFG = json.loads(SEOUL_CFG_PATH.read_text(encoding="utf-8"))
SEOUL_BOARDS_PATH = Path(__file__).resolve().parent / "seoul_boards.json"
SEOUL_LIBRARIES_PATH = Path(__file__).resolve().parent / "seoul_libraries.json"
SEOUL_DISTRICTS: list[dict] = SEOUL_CFG["districts"]
DISTRICT_BY_NAME = {d["name"]: d for d in SEOUL_DISTRICTS}
DISTRICT_BY_SLUG = {d["slug"]: d for d in SEOUL_DISTRICTS}
# 이전 실행에서 만든 공지(상세 본문 요약·신청 정보)를 id 기준으로 보관한다.
# 게시판에 그대로 남아 있는 글은 상세를 다시 받지 않고 기존 값을 이어 쓴다(빠르고 안전).
BASELINE: dict[str, dict] = {}
# 이전 실행에서 각 항목이 들어 있던 버킷(common 또는 자치구 slug) — 폴백 때 같은 파일로 되돌린다.
BASELINE_BUCKET: dict[str, str] = {}
# 이번 실행에서 수집에 실패한 단위(게시판·API 서비스·기관) → (로그용 기관명, 사유).
# 실패한 단위는 main의 apply_fallback()이 직전 커밋 데이터의 항목으로 채운다.
FAILED_UNITS: dict[str, tuple[str, str]] = {}

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
GANGNAM_BASE = "https://www.gangnam.go.kr"
HEALTH_BASE = "https://health.gangnam.go.kr"
SEOUL_BASE = "https://www.seoul.go.kr"
FAMILY_BOARD_BASE = f"{GANGNAM_BASE}/office/gngfamily/board"
LIBRARY_BASE = "https://gplib.sen.go.kr/gplib"
UMPPA_ORIGIN = "https://umppa.seoul.go.kr"
UMPPA_BASE = f"{UMPPA_ORIGIN}/hmpg"

SOURCES = [
    "강남구청",
    "강남구 보건소",
    "개포동 주민센터",
    "서울시",
    "강남구육아종합지원센터",
    "강남구 가족센터",
    "개포도서관",
    "탄생육아 몽땅정보통",
    "보조금24",
]
CATEGORIES = ["공지", "행사·이벤트", "혜택·지원", "육아·보건"]

REQUEST_DELAY = 0.15  # 서버 부담을 줄이기 위한 요청 간격(초)
WINDOW_DAYS = 180     # 이 기간보다 오래된 게시물은 싣지 않는다
SITE_URL = "https://notice.mohading.com"

SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": UA,
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6",
    }
)


# --------------------------------------------------------------------------
# 공통 유틸
# --------------------------------------------------------------------------
def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def strip_new_mark(title: str | None) -> str:
    """목록 제목 끝에 붙는 '새글'·'NEW' 표시를 뗀다.

    사이트가 며칠 만에 붙였다 떼기 때문에 그대로 두면 같은 글의 제목이 바뀌어
    상세 본문을 매번 다시 받게 된다(기존 항목 이어쓰기 기준이 제목이다).
    """
    return re.sub(r"\s*(?:NEW|new|새글)\s*$", "", title or "").strip()


def find_date(text: str | None) -> str:
    m = re.search(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})", text or "")
    if not m:
        return ""
    y, mo, d = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def make_summary(text: str | None, limit: int = 150) -> str:
    t = clean(text)
    if not t:
        return ""
    # 본문 앞에 붙는 흔한 안내 문구 제거
    t = re.sub(r"^(본문\s*바로가기|이 누리집은 대한민국 공식 전자정부 누리집입니다\.?)\s*", "", t).strip()
    # 원문 HTML에서 마침표 뒤 공백 없이 이어 붙은 경우(예: “게시합니다.의료용”) 읽기 좋게 띄운다.
    t = re.sub(r"([.!?])(?=[가-힣])", r"\1 ", t)
    if len(t) <= limit:
        return t
    cut = t[:limit]
    sp = cut.rfind(" ")
    if sp > limit * 0.55:
        cut = cut[:sp]
    return cut.rstrip(" ,.;·…") + "…"


def fetch(url: str, params: dict | None = None, tries: int = 3) -> requests.Response:
    last_err: Exception | None = None
    for attempt in range(tries):
        try:
            r = SESSION.get(url, params=params, timeout=30)
            r.raise_for_status()
            time.sleep(REQUEST_DELAY)
            return r
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < tries - 1:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"요청 실패: {url} ({last_err})")


def fetch_post(url: str, data: dict, tries: int = 3) -> requests.Response:
    """탄생육아 몽땅정보통 게시판의 AJAX 목록 조회(POST)."""
    last_err: Exception | None = None
    for attempt in range(tries):
        try:
            r = SESSION.post(url, data=data, timeout=30, headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"{UMPPA_ORIGIN}/",
            })
            r.raise_for_status()
            time.sleep(REQUEST_DELAY)
            return r
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < tries - 1:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"요청 실패(POST): {url} ({last_err})")


def window_cutoff() -> str:
    return (datetime.now(KST) - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%d")


def load_baseline(data_dir: Path) -> dict[str, dict]:
    """기존 docs/data(단일 파일·공통·자치구별)에서 공지 항목을 id로 모아 둔다."""
    items: dict[str, dict] = {}
    BASELINE_BUCKET.clear()
    sources: list[tuple[Path, str]] = [
        (data_dir / "notices.json", "gangnam"),  # 옛 단일 파일(강남 전용 시절)은 강남 버킷
        (data_dir / "common.json", "common"),
    ]
    ddir = data_dir / "districts"
    if ddir.is_dir():
        sources += [(p, p.stem) for p in sorted(ddir.glob("*.json"))]
    for p, bucket in sources:
        if not p.exists():
            continue
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for n in obj.get("notices", []) or []:
            if isinstance(n, dict) and n.get("id"):
                items[n["id"]] = n
                BASELINE_BUCKET[n["id"]] = bucket
    return items


def base_for(item_id: str, title: str | None = None, date: str | None = None) -> dict | None:
    """같은 id·제목(·날짜)의 기존 항목이 있으면 반환한다."""
    base = BASELINE.get(item_id)
    if not base:
        return None
    if title is not None and base.get("title") != title:
        return None
    if date is not None and not (base.get("publishedAt") == date or base.get("hideDate")):
        return None
    return base


# --------------------------------------------------------------------------
# 수집 실패 시 직전 데이터 유지(폴백)
# --------------------------------------------------------------------------
def mark_failed(unit: str, label: str, reason: str = "") -> None:
    """수집에 실패한 단위(게시판·API 서비스·기관)를 기록한다."""
    if unit in FAILED_UNITS:
        if not FAILED_UNITS[unit][1] and reason:
            FAILED_UNITS[unit] = (label, reason)
    else:
        FAILED_UNITS[unit] = (label, reason)


def reset_failed() -> None:
    """실패 기록을 비운다(단위 테스트·재실행용)."""
    FAILED_UNITS.clear()


def _seoul_service_names() -> list[str]:
    try:
        cfg = json.loads(SEOUL_OPENAPI_CFG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    names = [str(s.get("service") or "") for s in cfg.get("services", []) if s.get("service")]
    return sorted(set(names), key=len, reverse=True)


def fallback_unit_of(item: dict) -> str:
    """기존 항목이 어느 수집 단위(게시판·API 서비스·기관)에서 온 것인지 id·source로 판별한다.

    이전 실행 데이터에는 내부 표시가 없으므로 id 접두사로 되짚는다.
    """
    iid = str(item.get("id") or "")
    src = str(item.get("source") or "")
    m = re.match(r"^sl-([a-z]+)-(gu|hc)-", iid)
    if m:
        return f"board:{m.group(1)}:{m.group(2)}"
    if iid.startswith("seoulapi-"):
        rest = iid[len("seoulapi-"):].lower()
        for name in _seoul_service_names():
            if rest.startswith(name.lower() + "-"):
                return f"seoulapi:{name}"
        return f"seoulapi:{src}"
    if iid.startswith("gov24-"):
        return "gov24"
    if iid.startswith("gnn-"):
        return "gangnam:notice"
    if iid.startswith("gne-"):
        return "gangnam:event"
    if iid.startswith("hc-"):
        return "gangnam:health"
    m = re.match(r"^(gp\d+)-", iid)
    if m:
        return f"center:{m.group(1)}"
    if iid.startswith("fam-n-"):
        return "family:notice"
    if iid.startswith("fam-p-"):
        return "family:program"
    if iid.startswith("gaepo-lib-"):
        return "library:gaepo"
    m = re.match(r"^lib-([a-z0-9]+)-", iid)
    if m:
        return f"library:{m.group(1)}"
    if iid.startswith("gncare-") or iid.startswith("care-"):
        return "childcare"
    if iid.startswith("umppa-biz-"):
        return "umppa:programs"
    if iid.startswith("umppa-"):
        return "umppa:notices"
    if iid.startswith("seoul-"):
        return "seoul"
    return f"source:{src}"


def apply_fallback(all_items: list[dict], baseline: dict[str, dict], baseline_bucket: dict[str, str],
                   failed_units: dict[str, tuple[str, str]], cutoff_s: str = "") -> dict[str, int]:
    """수집에 실패한 단위는 직전 데이터의 항목을 그대로 되살려 all_items에 합친다.

    - 이번 실행에서 이미 들어온 id는 건드리지 않는다(부분 수집분은 유지).
    - 180일 창(cutoff_s)을 지난 이전 항목은 되살리지 않는다.
    - 실패 표시가 없는 단위는 정상 결과(180일 초과 제외 포함)를 그대로 반영한다.
    """
    if not failed_units:
        return {}
    current_ids = {it.get("id") for it in all_items}
    counts: dict[str, int] = {unit: 0 for unit in failed_units}
    restored: set[str] = set()
    for pid, base in baseline.items():
        if pid in current_ids or pid in restored:
            continue
        unit = fallback_unit_of(base)
        if unit not in failed_units:
            continue
        if cutoff_s and str(base.get("publishedAt") or "") < cutoff_s:
            continue
        item = dict(base)
        bucket = baseline_bucket.get(pid, "gangnam")
        if bucket == "common":
            item["_bucket"] = "common"
        else:
            item["_district"] = bucket
        all_items.append(item)
        restored.add(pid)
        counts[unit] = counts.get(unit, 0) + 1
    for unit, (label, reason) in failed_units.items():
        n = counts.get(unit, 0)
        tail = f" ({reason})" if reason else ""
        print(f"    [fallback] {label}: 직전 {n}건 유지{tail}")
    return counts


def filter_window(items: list[dict], cutoff_s: str) -> tuple[list[dict], int]:
    """publishedAt이 cutoff_s보다 오래된 항목을 제외하고 (남은 항목, 제외 건수)를 돌려준다."""
    kept = [it for it in items if str(it.get("publishedAt") or "") >= cutoff_s]
    return kept, len(items) - len(kept)


def dedupe_shared_dong_notices(items: list[dict]) -> tuple[list[dict], int]:
    """같은 공지를 여러 동 주민센터 게시판에 함께 올린 경우(제목·날짜·자치구 동일) 한 건만 남긴다."""
    seen: set[tuple[str, str, str]] = set()
    out: list[dict] = []
    dropped = 0
    for it in items:
        if "주민센터" in str(it.get("source") or ""):
            key = (
                str(it.get("_district") or it.get("_bucket") or ""),
                re.sub(r"[\s\W_]+", "", str(it.get("title") or "")),
                str(it.get("publishedAt") or ""),
            )
            if key in seen:
                dropped += 1
                continue
            seen.add(key)
        out.append(it)
    return out, dropped


def source_rank(s: str) -> int:
    if s.endswith("구청"):
        return 0
    if "보건소" in s:
        return 1
    if "주민센터" in s:
        return 2
    if "육아종합지원센터" in s:
        return 3
    if "가족센터" in s:
        return 4
    if "도서관" in s or "평생학습관" in s or "분관" in s:
        return 5
    if s == "서울시":
        return 6
    if s == "탄생육아 몽땅정보통":
        return 7
    if s == "보조금24":
        return 8
    return 9


def sort_notices(items: list[dict]) -> list[dict]:
    return sorted(
        items,
        key=lambda x: (0 if x.get("hideDate") else 1, x["publishedAt"], x.get("rank", 0), x["id"]),
        reverse=True,
    )


def summarize_bucket(items: list[dict]) -> dict:
    source_names = sorted({n["source"] for n in items}, key=lambda s: (source_rank(s), s))
    counts = {s: sum(1 for n in items if n["source"] == s) for s in source_names}
    latest: dict[str, str] = {}
    for s in source_names:
        dates = [n["publishedAt"] for n in items if n["source"] == s]
        latest[s] = max(dates) if dates else ""
    return {
        "sources": source_names,
        "counts": counts,
        "latest": latest,
        "categoryCounts": {c: sum(1 for n in items if n["category"] == c) for c in CATEGORIES},
    }


def squash(text: str | None, limit: int = 120) -> str:
    t = clean(text)
    # '매월1 일' → '매월1일' 처럼 숫자와 단위 사이에 끊긴 공백을 다듬는다.
    t = re.sub(r"(\d)\s+(일|명)\b", r"\1\2", t)
    if len(t) <= limit:
        return t
    cut = t[:limit]
    sp = cut.rfind(" ")
    if sp > limit * 0.55:
        cut = cut[:sp]
    return cut.rstrip(" ,.;·…") + "…"


URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")
BULLET_CHARS = "○❍◯□■◇◆•·ㅇ-*▶▷>"
ALL_FIELD_LABELS = [
    "신청기간", "접수기간", "모집기간", "신청·접수기간", "신청기한", "접수기한", "모집기한",
    "행사기간", "운영기간", "지원기간", "조사기간", "참여기간", "접수일시", "접수 일시",
    "지원대상", "지원 대상", "모집대상", "모집 대상", "참여대상", "참여 대상",
    "신청자격", "신청 자격", "지원자격", "지원 자격", "이용대상", "이용 대상",
    "응답대상", "응답 대상", "대상", "신청방법", "신청 방법", "접수방법", "접수 방법",
    "참여방법", "참여 방법", "신청·접수방법", "신청처", "접수처", "신청장소", "접수장소",
    "신청기관", "접수기관", "신청·접수처", "접수처 및 방법", "접수처 및 장소",
]


def _looks_like_field_start(line: str) -> bool:
    cand = line.lstrip(BULLET_CHARS + " ").strip()
    for lab in ALL_FIELD_LABELS:
        if cand.startswith(lab):
            rest = cand[len(lab):]
            if not rest or rest[0] in ":： )]":
                return True
    return False


def _unbalanced(s: str) -> bool:
    return s.count("(") > s.count(")") or s.count("[") > s.count("]")


def extract_labeled_field(text: str, labels: list[str], limit: int = 110) -> str:
    """원문 본문에 '라벨 : 값' 형태로 명시된 항목만 뽑는다(없으면 빈 문자열)."""
    if not text:
        return ""
    lines = [clean(line) for line in text.splitlines()]
    for i, line in enumerate(lines):
        cand = line.lstrip(BULLET_CHARS + " ").strip()
        for lab in labels:
            if not cand.startswith(lab):
                continue
            rest = cand[len(lab):]
            if rest[:1] and rest[:1] not in ":： )]" and not rest[:1].isspace():
                continue  # 라벨 뒤에 구분자·공백 없이 다른 글자가 이어지면 다른 단어
            rest = rest.lstrip(" :：)]-").strip()
            idx = i
            if not rest:
                if idx + 1 >= len(lines):
                    continue
                nxt = lines[idx + 1].lstrip(BULLET_CHARS + " ").strip()
                if not nxt or _looks_like_field_start(nxt):
                    continue
                # '기존 투입일' 같은 표 머리글은 값으로 보지 않는다
                if not (re.search(r"[0-9]", nxt) or len(nxt) >= 8 or any(ch in nxt for ch in "~,·")):
                    continue
                rest = nxt
                idx += 1
            rest = rest.split("※")[0]
            rest = re.split(r"\s+[○❍◯□■◇◆▶▷]\s*", rest)[0]
            rest = re.sub(r"\s+", " ", rest).strip(" -·:：")
            if rest.startswith(("및 ", "및", "또는 ", "/")):
                continue  # '지원자격 및 담당업무' 같은 제목은 값이 아니다
            # 줄 끝에서 태그가 끊긴 값은 다음 줄을 이어 붙인다(예: "(화" → "~11.11.(수)", "(링크:" → URL)
            step = 0
            while idx + 1 < len(lines) and step < 2 and rest and (
                _unbalanced(rest) or rest[-1] in "~-:,·"
            ):
                nxt = lines[idx + 1].strip()
                if not nxt or nxt[0] in BULLET_CHARS or _looks_like_field_start(nxt):
                    break
                rest = re.sub(r"\s+", " ", rest + " " + clean(nxt)).strip()
                idx += 1
                step += 1
            if not re.search(r"[0-9A-Za-z가-힣]", rest):
                continue
            if re.fullmatch(r"(?:19|20)\d{2}년?", rest):
                continue  # 문장 속 '2027년부터는…' 같은 조각은 기간으로 보지 않는다
            return squash(rest, limit)
    return ""


def _split_url(text: str) -> tuple[str, str]:
    urls = URL_RE.findall(text or "")
    if not urls:
        return clean(text), ""
    cleaned = URL_RE.sub("", text or "")
    cleaned = re.sub(r"\(\s*(?:링크|바로가기|URL)?\s*[:：]?\s*\)", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -·,;")
    return cleaned, urls[0].rstrip(".,;")


def metadata_from_body(body: str) -> dict:
    """상세 본문에 명시된 대상·기간·신청 방법/처만 정규식으로 뽑는다. 추측하지 않는다."""
    meta: dict[str, str] = {}
    period = extract_labeled_field(body, [
        "신청기간", "접수기간", "모집기간", "신청·접수기간", "신청기한", "접수기한", "모집기한",
        "행사기간", "운영기간", "지원기간", "조사기간", "참여기간", "접수일시", "접수 일시",
    ])
    target = extract_labeled_field(body, [
        "지원대상", "지원 대상", "모집대상", "모집 대상", "참여대상", "참여 대상",
        "신청자격", "신청 자격", "지원자격", "지원 자격", "이용대상", "이용 대상",
        "응답대상", "응답 대상", "대상",
    ])
    method = extract_labeled_field(body, [
        "신청방법", "신청 방법", "접수방법", "접수 방법", "참여방법", "참여 방법", "신청·접수방법",
    ])
    place = extract_labeled_field(body, [
        "신청처", "접수처", "신청장소", "접수장소", "신청기관", "접수기관",
        "신청·접수처", "접수처 및 방법", "접수처 및 장소",
    ])
    if period:
        meta["period"] = period
    if target:
        meta["target"] = target
    method_text, m_url = _split_url(method)
    place_text, p_url = _split_url(place)
    if method_text:
        meta["apply_method"] = method_text
    if place_text:
        meta["apply_place"] = place_text
    url = p_url or m_url
    if not url and body:
        m = re.search(
            r"(?:신청\s*바로가기|신청\s*링크|접수\s*링크|참여\s*링크|신청\s*URL|바로가기)\s*[:：]?\s*(https?://[^\s<>\"'\)\]]+)",
            body,
        )
        if m:
            url = m.group(1).rstrip(".,;")
    if url:
        meta["apply_url"] = url
        if not place_text and method_text and "온라인" in method_text:
            meta["apply_place"] = "온라인"
    return meta


def add_meta(item: dict, meta: dict) -> None:
    for k, v in (meta or {}).items():
        if v and not item.get(k):
            item[k] = v


def soup_of(r: requests.Response) -> BeautifulSoup:
    # requests 가 추정한 인코딩이 틀린 경우가 있어 실제 바이트에서 다시 읽는다.
    return BeautifulSoup(r.content, "lxml", from_encoding=None)


# --------------------------------------------------------------------------
# 분류(카테고리) 자동 태깅
# --------------------------------------------------------------------------
STRONG_HEALTH = [
    "예방접종", "접종", "백신", "독감", "인플루엔자", "감염", "질병", "방역", "위생",
    "식중독", "노로바이러스", "RSV", "호흡기", "결핵", "마약", "마약류", "비만",
    "금연", "흡연", "치매", "정신건강", "진료", "검진", "건강검진", "보건",
    "임신", "임산부", "출산", "산모", "신생아", "영유아", "어린이집", "보육",
    "육아", "아기", "유아", "소아", "영아", "난임", "모자보건",
]
WEAK_HEALTH = ["건강", "의료", "병원", "환자", "아동", "어린이", "복약", "약품"]

STRONG_BENEFIT = [
    "지원금", "보조금", "급여", "수당", "장학", "환급", "감면", "경감", "바우처",
    "할인", "혜택", "적립", "포인트", "특별공급", "임대주택", "무료", "면제",
    "지원사업", "지원", "기부", "후원", "장려금", "돌봄", "교육비", "급식",
]
WEAK_BENEFIT = ["모집", "신청", "접수", "선정", "공모", "상담"]

STRONG_EVENT = [
    "행사", "축제", "페스타", "페스티벌", "공연", "전시", "콘서트", "음악회",
    "박람회", "체험", "캠프", "강연", "특강", "아카데미", "교실", "프로그램",
    "캠페인", "토크", "마켓", "장터", "경연", "대회", "나들이", "이벤트",
    "음악극", "창단공연", "초대전", "기획전", "전시회", "팝업", "투표", "투어",
    "소셜링", "플리마켓", "세일",
]
WEAK_EVENT = ["운영", "참여", "열림", "진행"]

NOTICE_WORDS = ["공고", "고시", "알림", "안내", "채용", "점검", "단속", "개편", "정비", "공시송달"]


def classify(title: str, source: str, sub_source: str, summary: str = "", seoul_cat: str = "") -> str:
    """제목(+요약) 키워드 점수로 4개 분류 중 하나를 고른다."""
    title = title or ""
    summ = (summary or "")[:200]
    scores = {c: 0.0 for c in CATEGORIES}

    def add(words: list[str], cat: str, title_w: float = 2.0, summ_w: float = 0.4) -> None:
        for w in words:
            if w in title:
                scores[cat] += title_w
            elif w in summ:
                scores[cat] += summ_w

    add(STRONG_HEALTH, "육아·보건")
    add(WEAK_HEALTH, "육아·보건", title_w=0.5, summ_w=0.0)
    add(STRONG_BENEFIT, "혜택·지원")
    add(WEAK_BENEFIT, "혜택·지원", title_w=0.8, summ_w=0.0)
    add(STRONG_EVENT, "행사·이벤트")
    add(WEAK_EVENT, "행사·이벤트", title_w=0.5, summ_w=0.0)

    if "보건소" in source:
        scores["육아·보건"] += 1.5
    if sub_source in ("행사", "행사안내"):
        scores["행사·이벤트"] += 1.5
    if seoul_cat == "복지":
        scores["혜택·지원"] += 1.5
    elif seoul_cat == "문화":
        scores["행사·이벤트"] += 0.8
    elif seoul_cat == "주택":
        scores["혜택·지원"] += 0.8

    # 새로 추가한 기관의 성격에 맞는 약한 가산점
    if source == "강남구육아종합지원센터" or source.endswith("육아종합지원센터"):
        scores["육아·보건"] += 1.2
    elif source == "강남구 가족센터":
        scores["육아·보건"] += 0.6
    elif source.endswith("도서관") or "평생학습관" in source or "분관" in source:
        scores["행사·이벤트"] += 0.3
    elif source == "탄생육아 몽땅정보통":
        scores["혜택·지원"] += 1.5

    for w in NOTICE_WORDS:
        if w in title:
            scores["공지"] += 1.2

    best = max(scores.values())
    # 확실한 키워드(0.75점 이상)가 없으면 출처 기준 기본값으로 돌린다.
    if best < 0.75:
        if "보건소" in source:
            return "육아·보건"
        if source in ("강남구육아종합지원센터", "강남구 가족센터") or source.endswith("육아종합지원센터"):
            return "육아·보건"
        if source == "탄생육아 몽땅정보통":
            return "혜택·지원"
        if sub_source in ("행사", "행사안내"):
            return "행사·이벤트"
        if seoul_cat == "복지":
            return "혜택·지원"
        return "공지"

    # 동점이면 육아·보건 > 행사·이벤트 > 혜택·지원 > 공지 순으로 고른다.
    order = ["육아·보건", "행사·이벤트", "혜택·지원", "공지"]
    for c in order:
        if scores[c] == best:
            return c
    return "공지"


# --------------------------------------------------------------------------
# 1. 강남구청 (공지사항 B_000001 / 행사 B_000045) — 공식 RSS + 게시판
# --------------------------------------------------------------------------
def _gangnam_detail(url: str) -> tuple[str, str, str]:
    """강남구청/가족센터 CMS 상세 페이지 → (요약, 본문, 담당부서)."""
    try:
        r = fetch(url)
        soup = soup_of(r)
        if "정상적인 접근이 아닙니다" in soup.get_text(" ", strip=True):
            return "", "", ""
        body_el = soup.select_one("div.post-content")
        if body_el is None:
            body_el = soup.select_one(".board_detail, .board-view, .bd_view, #contents")
        body = body_el.get_text("\n", strip=True) if body_el else ""
        info_el = soup.select_one(".bbs-view")
        info_txt = clean(info_el.get_text(" ", strip=True)) if info_el else ""
        m = re.search(r"담당부서\s*:?\s*(\S+)", info_txt)
        dept = clean(m.group(1)) if m else ""
        return make_summary(body), body, dept
    except Exception as e:  # noqa: BLE001
        print(f"    [warn] 본문 요약 실패: {url} ({e})")
        return "", "", ""


def collect_gangnam_board(board: str, mid: str, sub_source: str, pages: int = 1,
                          skip_detail: bool = False) -> list[dict]:
    """강남구청 게시판 + 공식 RSS를 합쳐 최신순 목록을 만든다."""
    rows: dict[str, dict] = {}

    # (a) 공식 RSS
    rss_url = f"{GANGNAM_BASE}/portal/rss/rssList.do"
    try:
        r = fetch(rss_url, params={"bbsId": board, "menuNo": "200095", "recordCountPerPage": "30"})
        root = ET.fromstring(r.content)
        for it in root.findall("./channel/item"):
            def g(tag: str) -> str:
                el = it.find(tag)
                return clean(el.text) if el is not None and el.text else ""
            link = g("link")
            raw_id = g("id") or hashlib.sha1(link.encode()).hexdigest()[:10]
            key = raw_id
            rows.setdefault(key, {
                "raw_id": raw_id,
                "title": g("title"),
                "url": link,
                "publishedAt": find_date(g("pubDate")),
                "dept": g("department"),
                "_from": "rss",
            })
    except Exception as e:  # noqa: BLE001
        print(f"    [warn] 강남구청 RSS 실패({board}): {e}")

    # (b) 게시판 목록 (페이지당 30건)
    for pg in range(1, pages + 1):
        r = fetch(f"{GANGNAM_BASE}/board/{board}/list.do",
                  params={"mid": mid, "lists": "30", "pgno": str(pg)})
        soup = soup_of(r)
        for tr in soup.select("table tbody tr"):
            a = tr.find("a", href=True)
            if not a or "view.do" not in a["href"]:
                continue
            tds = tr.find_all("td")
            if not tds:
                continue
            href = urljoin(GANGNAM_BASE, a["href"])
            m = re.search(r"/(\d+)/view\.do", href)
            raw_id = m.group(1) if m else hashlib.sha1(href.encode()).hexdigest()[:10]
            date = ""
            for td in reversed(tds):
                date = find_date(td.get_text(" ", strip=True))
                if date:
                    break
            dept = clean(tds[2].get_text(" ", strip=True)) if len(tds) >= 5 else ""
            title = clean(a.get_text(" ", strip=True))
            if raw_id in rows:
                rows[raw_id].update({"title": title or rows[raw_id]["title"],
                                     "url": href, "publishedAt": date or rows[raw_id]["publishedAt"],
                                     "dept": dept or rows[raw_id]["dept"]})
            else:
                rows[raw_id] = {
                    "raw_id": raw_id, "title": title, "url": href,
                    "publishedAt": date, "dept": dept, "_from": "board",
                }

    out: list[dict] = []
    cutoff = window_cutoff()
    for raw_id, it in rows.items():
        if not it["title"] or not it["url"] or not it["publishedAt"]:
            continue
        url = it["url"]
        # RSS 링크에는 mid가 없어 상세 페이지가 '정상적인 접근이 아닙니다'로 막힌다 → mid 보강
        if "mid=" not in url:
            url += ("&" if "?" in url else "?") + f"mid={mid}"
        prefix = "gnn" if board == "B_000001" else "gne"
        item_id = f"{prefix}-{raw_id}"
        base = base_for(item_id, it["title"], it["publishedAt"])
        summary, body, detail_dept = "", "", ""
        if not skip_detail and not base and it["publishedAt"] >= cutoff:
            summary, body, detail_dept = _gangnam_detail(url)
        dept = it.get("dept") or detail_dept
        item = {
            "id": item_id,
            "title": it["title"],
            "source": "강남구청",
            "subSource": sub_source,
            "category": classify(it["title"], "강남구청", sub_source, summary),
            "publishedAt": it["publishedAt"],
            "url": url,
            "summary": summary,
            "office": f"강남구청 {dept}" if dept else "강남구청",
        }
        if not skip_detail and not base:
            add_meta(item, metadata_from_body(body))
        if base:
            item["_reused"] = True
        out.append(item)
    if not out:
        raise RuntimeError("강남구청 게시판 목록 파싱 0건(비정상 응답 의심)")
    return out


# --------------------------------------------------------------------------
# 2. 강남구 보건소 공지사항
# --------------------------------------------------------------------------
def collect_health_center(pages: int = 2, skip_detail: bool = False) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for pg in range(1, pages + 1):
        r = fetch(f"{HEALTH_BASE}/web/community/notice.do", params={"pgno": str(pg)})
        soup = soup_of(r)
        for tr in soup.select("table tbody tr"):
            a = tr.find("a", href=lambda h: h and "/web/community/notice/" in h and "view.do" in h)
            if not a:
                continue
            href = urljoin(HEALTH_BASE, a["href"])
            m = re.search(r"/notice/(\d+)/view\.do", href)
            raw_id = m.group(1) if m else hashlib.sha1(href.encode()).hexdigest()[:10]
            if raw_id in seen:
                continue
            seen.add(raw_id)
            title = clean(a.get("title", "").replace(" 상세보기", "")) or clean(a.get_text(" ", strip=True))
            tds = tr.find_all("td")
            date = ""
            for td in tds:
                date = find_date(td.get_text(" ", strip=True))
                if date:
                    break
            if not title or not date:
                continue
            out.append({
                "id": f"hc-{raw_id}",
                "title": title,
                "source": "강남구 보건소",
                "subSource": "보건소 공지",
                "category": "육아·보건",
                "publishedAt": date,
                "url": href,
                "summary": "",
                "_raw_id": raw_id,
            })

    cutoff = window_cutoff()
    for it in out:
        it.pop("_raw_id", None)
        it["office"] = "강남구 보건소"
        base = base_for(it["id"], it["title"], it["publishedAt"])
        body = ""
        if not skip_detail and not base and it["publishedAt"] >= cutoff:
            try:
                r = fetch(it["url"])
                soup = soup_of(r)
                box = soup.select_one("div.com-post-content-01")
                if box:
                    body = box.get_text("\n", strip=True)
                    it["summary"] = make_summary(body)
            except Exception as e:  # noqa: BLE001
                print(f"    [warn] 보건소 본문 요약 실패: {it['url']} ({e})")
            if body:
                add_meta(it, metadata_from_body(body))
        if base:
            it["_reused"] = True
        it["category"] = classify(it["title"], it["source"], it["subSource"], it["summary"])
        if it["category"] == "":
            it["category"] = "육아·보건"
    if not out:
        raise RuntimeError("강남구 보건소 목록 파싱 0건(비정상 응답 의심)")
    return out


# --------------------------------------------------------------------------
# 3. 개포1~4동 주민센터 새소식
# --------------------------------------------------------------------------
CENTERS = [
    ("개포1동", "3220057", "MC011301"),
    ("개포2동", "3220058", "MC021301"),
    ("개포3동", "3220272", "MC211301"),
    ("개포4동", "3220060", "MC031301"),
]


def collect_center(dong: str, office: str, mid: str, pages: int = 2) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    prefix = "gp" + re.sub(r"\D", "", dong)
    for pg in range(1, pages + 1):
        r = fetch(f"{GANGNAM_BASE}/center/board/B_000282/list.do",
                  params={"mid": mid, "office": office, "pgno": str(pg)})
        soup = soup_of(r)
        for tr in soup.select("table tbody tr"):
            a = tr.find("a", href=True)
            if not a or "view.do" not in a["href"]:
                continue
            href = urljoin(GANGNAM_BASE, a["href"])
            m = re.search(r"/(\d+)/view\.do", href)
            raw_id = m.group(1) if m else hashlib.sha1(href.encode()).hexdigest()[:10]
            if raw_id in seen:
                continue
            seen.add(raw_id)
            tds = tr.find_all("td")
            date = ""
            for td in reversed(tds):
                date = find_date(td.get_text(" ", strip=True))
                if date:
                    break
            title = clean(a.get_text(" ", strip=True))
            if not title or not date:
                continue
            out.append({
                "id": f"{prefix}-{raw_id}",
                "title": title,
                "source": "개포동 주민센터",
                "subSource": dong,
                "category": classify(title, "개포동 주민센터", dong),
                "publishedAt": date,
                "url": href,
                "summary": "",
                "office": f"{dong} 주민센터",
            })
    if not out:
        raise RuntimeError(f"{dong} 주민센터 목록 파싱 0건(비정상 응답 의심)")
    return out


# --------------------------------------------------------------------------
# 3-2. 서울 24개 자치구 구청·보건소 공식 게시판 (scripts/seoul_boards.json)
#   강남구는 기존 정밀 수집(1~3)을 그대로 쓰고, 나머지 24개 구를 각 구청·보건소의
#   공식 공지/새소식 게시판에서 최신 15~20건(첫 1~2페이지, 최근 180일)만 모은다.
#   status가 ok인 게시판만 순차적으로(요청 간 짧은 간격) 수집하고, blocked는 건너뛴다.
# --------------------------------------------------------------------------
BOARD_TIMEOUT = 15     # 게시판 개별 요청 타임아웃(초)
BOARD_DELAY = 0.2      # 게시판 요청 간격(초)
BOARD_VIEW_RE = re.compile(
    r"(?:view\.do|View\.do|selectBbsNttView|selectBoardArticle|BD_selectBbs\.do|/view/|"
    r"bbsFView|goView|viewMove|b_\d+/\d+|notice/\d+/\d+|/notic/\d+|/healthnews/\d+|"
    r"mode=view|bmode=D|gs\d+/\d+|ht\d+/\d+|board/notice/\d+)",
    re.I,
)
BOARD_DATE_RE = re.compile(r"(20\d{2})\s*(?:[-./]|년)\s*(\d{1,2})\s*(?:[-./]|월)\s*(\d{1,2})")


def _board_date(text: str) -> str:
    """행 안에서 마지막 날짜(보통 작성일 칸)를 YYYY-MM-DD로 돌려준다."""
    ms = list(BOARD_DATE_RE.finditer(text or ""))
    if not ms:
        return ""
    y, mo, d = ms[-1].groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def _board_raw_id(url: str) -> str:
    """상세 URL에서 게시물 번호를 뽑는다(재실행해도 같은 id가 나오도록)."""
    q = parse_qs(urlparse(url).query)
    for k in ("nttId", "nttNo", "bcIdx", "pcode", "sdmBoardSeq", "cid", "q_bbscttSn", "notAncmtMgtNo"):
        v = (q.get(k) or [""])[0]
        if v.isdigit():
            return v
    path = urlparse(url).path
    m = re.search(r"/(\d{2,})/?$", path)
    if m:
        return m.group(1)
    m = re.search(r"/(\d{2,})(?:/|$)", path)
    if m:
        return m.group(1)
    return hashlib.sha1(url.encode()).hexdigest()[:10]


def _board_soup(r: requests.Response) -> BeautifulSoup:
    raw = r.content
    head = raw[:4000].decode("ascii", "ignore").lower()
    m = re.search(r"charset=[\"']?([\w-]+)", head)
    enc = m.group(1) if m else None
    if enc and ("euc" in enc or "5601" in enc):
        enc = "euc-kr"
    return BeautifulSoup(raw, "lxml", from_encoding=enc)


def _board_fetch(url: str, params: dict | None, *, data: dict | None = None,
                 verify: bool = True, gate: str | None = None) -> requests.Response:
    """게시판 목록 요청. 강북구만 사이트가 내려주는 서명 쿠키를 그대로 붙여 한 번 더 요청한다."""
    kwargs: dict = {"timeout": BOARD_TIMEOUT, "verify": verify}
    if gate == "gangbuk":
        # 강북구는 서버가 연결을 빠르게 닫아(keep-alive 불가) 매 요청을 새 연결로 보낸다.
        if data is not None:
            r = requests.post(url, data=data, **kwargs)
        else:
            r = requests.get(url, params=params, **kwargs)
        if "sabSignature" in r.text[:800]:
            m = re.search(r"sabSignature=([0-9A-F]+)", r.text)
            if m:
                host = urlparse(url).netloc
                kwargs["headers"] = {
                    "User-Agent": UA,
                    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6",
                    "Cookie": f"sabFingerPrint=1920,1080,{host}; sabSignature={m.group(1)}",
                }
                if data is not None:
                    r = requests.post(url, data=data, **kwargs)
                else:
                    r = requests.get(url, params=params, **kwargs)
        return r
    if data is not None:
        r = SESSION.post(url, data=data, **kwargs)
    else:
        r = SESSION.get(url, params=params, **kwargs)
    return r


def _board_get(url: str, board: dict, page_no: int = 1) -> requests.Response | None:
    use_post = page_no > 1 and board.get("pageMethod") == "post"
    params = None
    data = None
    if page_no > 1:
        if use_post:
            data = dict(board.get("page2Data") or {})
        else:
            params = {board.get("pageParam") or "pageIndex": str(page_no)}
    gate = board.get("gate")
    errors: list[str] = []
    for verify in ([True, False] if board.get("tlsFallback") else [True]):
        ssl_failed = False
        for _ in range(2):
            try:
                r = _board_fetch(url, params, data=data, verify=verify, gate=gate)
                time.sleep(BOARD_DELAY)
                if r.status_code == 200:
                    return r
                errors.append(f"HTTP {r.status_code}")
                break
            except requests.exceptions.SSLError:
                errors.append("SSL 인증서 체인 오류")
                ssl_failed = True
                break
            except Exception as e:  # noqa: BLE001
                errors.append(type(e).__name__)
        if not ssl_failed:
            break
    if errors:
        print(f"    [warn] {board.get('source')} 목록 {page_no}페이지 실패: {errors[-1]}")
    return None


def _parse_board_items(soup: BeautifulSoup, base_url: str, board: dict,
                       district_slug: str, kind: str) -> list[dict]:
    """목록 HTML에서 게시물(제목·작성일·상세 URL)을 뽑는다.

    eGovFrame(selectBbsNttList), portal/bbs, ex/bbs, bbs.asp, content.do,
    onclick(goView·doBbsFView·viewMove) 등 여러 CMS 모양을 컨테이너 기준으로 공통 처리한다.
    """
    detail = board.get("detail") or {}
    idpat = detail.get("idPattern")
    tpl = detail.get("template")
    out: list[dict] = []
    seen: set[str] = set()
    prefix = "gu" if kind == "office" else "hc"
    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        onclick = (a.get("onclick") or "").strip()
        combined = f"{href} {onclick}"
        url = ""
        raw_id = ""
        if idpat and tpl:
            m = re.search(idpat, combined)
            if m:
                raw_id = m.group(1)
                url = tpl.format(id=raw_id)
        if not url and href and not href.startswith(("javascript", "#", "mailto")):
            if BOARD_VIEW_RE.search(href):
                url = urljoin(base_url, href)
                raw_id = _board_raw_id(url)
        if not url or url in seen:
            continue
        # 링크에서 가장 가까운, 날짜를 포함한 작은 행 컨테이너를 찾는다.
        # (제목 안의 날짜는 작성일로 보지 않도록 링크 글자를 뺀 나머지에서 날짜를 찾는다)
        anchor_text = a.get_text(" ", strip=True)
        cont = None
        p = a
        for _ in range(6):
            p = p.parent
            if p is None or p.name in ("body", "html", "table"):
                break
            txt = p.get_text(" ", strip=True)
            if len(txt) > 700:
                break
            rest = txt.replace(anchor_text, "", 1) if anchor_text else txt
            if BOARD_DATE_RE.search(rest):
                cont = p
                break
        if cont is None:
            continue
        title = clean(a.get_text(" ", strip=True))
        if not title or re.fullmatch(r"\d+번글", title):
            title_attr = clean(a.get("title") or "")
            if title_attr and not re.fullmatch(r"\d+번글", title_attr):
                title = title_attr
        if not title or re.fullmatch(r"\d+번글", title):
            # 양천구: 제목이 <script>document.write(wdigm_title('...'))</script>로 들어 있다.
            m = re.search(r"wdigm_title\('([^']+)'\)", str(cont))
            if m:
                title = clean(html_unescape(m.group(1)))
        title = re.sub(r"\s*(?:NEW|새글)\s*$", "", title or "").strip()
        date_text = cont.get_text(" ", strip=True)
        if anchor_text:
            date_text = date_text.replace(anchor_text, "", 1)
        date = _board_date(date_text)
        if not title or len(title) < 2 or not date:
            continue
        seen.add(url)
        out.append({
            "id": f"sl-{district_slug}-{prefix}-{raw_id}",
            "title": title,
            "source": board["source"],
            "subSource": board.get("subSource") or "공지사항",
            "publishedAt": date,
            "url": url,
            "summary": "",
            "office": board["source"],
            "_district": district_slug,
        })
    return out


def _collect_board_rss(board: dict, district_slug: str) -> list[dict] | None:
    """RSS 목록을 읽는다. 요청·파싱 실패는 None(수집 실패)으로 알린다."""
    r = _board_get(board["listUrl"], board, 1)
    if r is None:
        return None
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        print(f"    [warn] {board.get('source')} RSS 파싱 실패")
        return None
    out: list[dict] = []
    for it in root.findall("./channel/item"):
        title = clean(html_unescape(it.findtext("title") or ""))
        link = clean(it.findtext("link") or "")
        date = _board_date(it.findtext("pubDate") or "")
        if not title or not link:
            continue
        out.append({
            "id": f"sl-{district_slug}-gu-{_board_raw_id(link)}",
            "title": title,
            "source": board["source"],
            "subSource": board.get("subSource") or "공지사항",
            "publishedAt": date,
            "url": link,
            "summary": "",
            "office": board["source"],
            "_district": district_slug,
        })
    return out


def _board_unit_key(district_slug: str, kind: str) -> str:
    return f"board:{district_slug}:{'gu' if kind == 'office' else 'hc'}"


def _collect_one_board(board: dict, district_slug: str, kind: str,
                       cutoff: str, max_items: int, pages: int) -> tuple[list[dict], bool]:
    """게시판 하나를 수집해 (항목, 실패 여부)를 돌려준다.

    실패(요청 오류·타임아웃·비정상 응답)는 failed=True로 알려 main에서 직전 데이터로 폴백하게 한다.
    목록은 정상적으로 읽혔는데 최근 WINDOW_DAYS일 글이 없어 0건이 되는 경우는 실패가 아니다.
    """
    items: list[dict] = []
    failed = False
    if board.get("kind") == "rss":
        got = _collect_board_rss(board, district_slug)
        if got is None:
            return [], True
        items = got
    else:
        parsed_rows = 0
        for pg in range(1, pages + 1):
            r = _board_get(board["listUrl"], board, pg)
            if r is None:
                if pg > 1 and parsed_rows > 0:
                    # 2페이지 이상만 실패한 경우 — 이미 받은 앞 페이지(가장 최신 글)를 버리지 않는다.
                    # 1페이지부터 실패했을 때만 게시판 전체 실패로 보고 직전 데이터로 폴백한다.
                    print(f"    [warn] {board.get('source')} {pg}페이지 실패 — 앞 페이지 {parsed_rows}행만 반영")
                    break
                failed = True
                break
            soup = _board_soup(r)
            rows = _parse_board_items(soup, r.url, board, district_slug, kind)
            parsed_rows += len(rows)
            items.extend(rows)
            fresh_n = len({i["id"] for i in items if i["publishedAt"] >= cutoff})
            if fresh_n >= max_items:
                break
        if parsed_rows == 0 and not failed:
            # 목록 요청은 200이지만 글을 하나도 못 읽은 경우(차단·개편 등 비정상 응답)
            print(f"    [warn] {board.get('source')} 목록에서 글을 찾지 못했습니다(비정상 응답 의심)")
            failed = True
    uniq: dict[str, dict] = {}
    for it in items:
        uniq.setdefault(it["id"], it)
    fresh = [it for it in uniq.values() if it["publishedAt"] >= cutoff]
    fresh.sort(key=lambda x: (x["publishedAt"], x["id"]), reverse=True)
    fresh = fresh[:max_items]
    for it in fresh:
        it["category"] = classify(it["title"], it["source"], it["subSource"], it.get("summary", ""))
    return fresh, failed


def collect_seoul_district_boards() -> list[dict]:
    """scripts/seoul_boards.json에 등록된 24개 자치구 구청·보건소 게시판을 수집한다."""
    cfg = json.loads(SEOUL_BOARDS_PATH.read_text(encoding="utf-8"))
    cutoff = window_cutoff()
    max_items = int(cfg.get("maxItemsPerBoard") or 20)
    pages = int(cfg.get("pagesPerBoard") or 2)
    out: list[dict] = []
    ok_n = blocked_n = 0
    for d in cfg.get("districts", []):
        slug = d["slug"]
        for kind in ("office", "health"):
            board = d.get(kind) or {}
            st = board.get("status")
            if st != "ok":
                if st == "blocked":
                    blocked_n += 1
                continue
            ok_n += 1
            label = "보건소" if kind == "health" else "구청"
            unit = _board_unit_key(slug, kind)
            name = board.get("source") or f"{d['name']} {label}"
            try:
                got, failed = _collect_one_board(board, slug, kind, cutoff, max_items, pages)
                out.extend(got)
                tail = " [실패 → 직전 데이터 유지]" if failed else ""
                print(f"    · {d['name']} {label}: {len(got)}건{tail}")
                if failed:
                    mark_failed(unit, name, "수집 실패")
            except Exception as e:  # noqa: BLE001
                mark_failed(unit, name, type(e).__name__)
                print(f"    [error] {d['name']} {label}({board.get('source')}): {type(e).__name__}")
            time.sleep(BOARD_DELAY)
    print(f"    서울 자치구 게시판: 수집 {ok_n}곳 · 차단 {blocked_n}곳 → {len(out)}건")
    return out


# --------------------------------------------------------------------------
# 4. 서울시 분야별새소식 (realmnews)
# --------------------------------------------------------------------------
def collect_seoul(max_pages: int = 4, skip_detail: bool = False) -> list[dict]:
    url = f"{SEOUL_BASE}/realmnews/ex/exlist.do"
    r = fetch(url)
    out: list[dict] = []
    seen: set[str] = set()

    for page in range(1, max_pages + 1):
        soup = soup_of(r)
        for item in soup.select("div.news-lst div.item"):
            a = item.find("a", href=True)
            subj_el = item.select_one("em.subject")
            date_el = item.select_one("em.date")
            if not a or not subj_el or not date_el:
                continue
            href = urljoin(SEOUL_BASE, a["href"])
            # 예전 게시글 링크가 http://news.seoul.go.kr 로 적혀 있어 https로 맞춘다
            if href.startswith("http://news.seoul.go.kr"):
                href = "https://" + href[len("http://"):]
            raw_subject = clean(subj_el.get_text(" ", strip=True))
            m = re.match(r"^\[(\d+)\]\s*(.*)$", raw_subject)
            # id는 목록 머리말의 일련번호([33226])가 아니라 상세 URL의 archive 번호로 고정(state)
            arch = re.search(r"/archives/(\d+)", href)
            raw_id = arch.group(1) if arch else (m.group(1) if m else hashlib.sha1(href.encode()).hexdigest()[:10])
            title = clean(m.group(2)) if m else raw_subject
            if raw_id in seen or not title:
                continue
            seen.add(raw_id)

            date = find_date(date_el.get_text(" ", strip=True))
            cat_el = item.select_one("i")
            seoul_cat = clean(cat_el.get_text(" ", strip=True)).strip("[]") if cat_el else ""
            txt_el = item.select_one("em.txt")
            summary = make_summary(txt_el.get_text(" ", strip=True) if txt_el else "")
            summary = re.sub(r"^AI 요약\s*", "", summary).strip()

            out.append({
                "id": f"seoul-{raw_id}",
                "title": title,
                "source": "서울시",
                "subSource": seoul_cat or "분야별새소식",
                "category": classify(title, "서울시", seoul_cat or "분야별새소식", summary, seoul_cat),
                "publishedAt": date,
                "url": href,
                "summary": summary,
                "office": "서울시",
            })

        if page >= max_pages:
            break
        # 다음 페이지: 페이지의 hidden 폼 값(siteId·검색조건·ptSignature 등)을 그대로 넘기고
        # fetchStart만 다음 쪽 번호로 바꾼다. (2026-12-23 확인: 폼에서 ptSignature가 빠져
        # 페이지가 1장에서 멈추던 문제를 fetchStart가 폼에 있으면 진행하도록 수정)
        params: dict[str, str] = {}
        for form in soup.find_all("form"):
            for inp in form.find_all("input"):
                if inp.get("type") in ("checkbox", "radio"):
                    continue
                name = inp.get("name")
                if name and name not in params:
                    params[name] = inp.get("value", "")
        if "fetchStart" not in params:
            break
        params["fetchStart"] = str(page + 1)
        try:
            r = fetch(url, params=params)
        except Exception as e:  # noqa: BLE001
            print(f"    [warn] 서울시 {page + 1}페이지 실패: {e}")
            mark_failed("seoul", "서울시", "일부 페이지 조회 실패")
            break

    # 상세 페이지에서 담당부서(dd.dept)와 본문에 명시된 신청 정보를 확인한다(최근 180일 글만).
    cutoff = window_cutoff()
    for it in out:
        base = base_for(it["id"], it["title"], it["publishedAt"])
        if base:
            it["_reused"] = True
        if skip_detail or base or it["publishedAt"] < cutoff:
            continue
        try:
            rd = fetch(it["url"])
            sd = soup_of(rd)
            dd = sd.select_one("dl.top-row dd.dept") or sd.select_one("dd.dept")
            dept = clean(dd.get_text(" ", strip=True)) if dd else ""
            if dept:
                it["office"] = f"서울시 {dept}"
            body_el = sd.select_one("div.post-content")
            body = body_el.get_text("\n", strip=True) if body_el else ""
            if body:
                add_meta(it, metadata_from_body(body))
                if not it.get("summary"):
                    it["summary"] = make_summary(body)
        except Exception as e:  # noqa: BLE001
            print(f"    [warn] 서울시 상세 실패: {it['url']} ({e})")
    if not out:
        raise RuntimeError("서울시 분야별새소식 목록 파싱 0건(비정상 응답 의심)")
    return out


# --------------------------------------------------------------------------
# 5. 강남구 가족센터 (공지사항·프로그램 안내 — gangnam.go.kr 공식 게시판)
# --------------------------------------------------------------------------
FAMILY_BOARDS = [
    ("gngfamily_notice", "공지사항", "fam-n", 3),
    ("gngfamily_program", "프로그램 안내", "fam-p", 3),
]


def collect_family_center(skip_detail: bool = False) -> list[dict]:
    cutoff = window_cutoff()
    out: list[dict] = []
    seen: set[str] = set()
    raw_rows = 0
    for board, sub_source, prefix, max_pages in FAMILY_BOARDS:
        list_url = f"{FAMILY_BOARD_BASE}/{board}/list.do"
        board_seen: set[str] = set()
        for pg in range(1, max_pages + 1):
            r = fetch(list_url, params={"mid": board, "pgno": str(pg)})
            soup = soup_of(r)
            page_rows: list[dict] = []
            for tr in soup.select("table tbody tr"):
                a = tr.find("a", href=lambda h: h and "/view.do" in h)
                if not a:
                    continue
                href = urljoin(GANGNAM_BASE, a["href"])
                m = re.search(r"/(\d+)/view\.do", href)
                if not m:
                    continue
                raw_id = m.group(1)
                if raw_id in board_seen:
                    continue
                board_seen.add(raw_id)
                title = clean(a.get_text(" ", strip=True))
                date = find_date(tr.get_text(" ", strip=True))
                if not title or not date:
                    continue
                writer_el = tr.select_one(".name span") or tr.select_one(".name")
                writer = clean(writer_el.get_text(" ", strip=True)) if writer_el else ""
                page_rows.append({
                    "id": f"{prefix}-{raw_id}", "raw_id": raw_id, "title": title,
                    "date": date, "writer": writer, "url": href,
                })
            fresh = [it for it in page_rows if it["id"] not in seen]
            raw_rows += len(fresh)
            if not fresh:
                break
            # 고정 공지(오래된 날짜)가 매 페이지 반복되므로 새 글만 보고 기준일보다 오래되면 멈춘다.
            if max(it["date"] for it in fresh) < cutoff:
                break
            for it in fresh:
                if it["date"] < cutoff:
                    continue
                seen.add(it["id"])
                writer = it["writer"]
                base = base_for(it["id"], it["title"], it["date"])
                body, summary = "", ""
                if not skip_detail and not base:
                    try:
                        rd = fetch(it["url"])
                        sd = soup_of(rd)
                        if not writer:
                            info_el = sd.select_one(".bbs-view")
                            if info_el:
                                hm = re.search(r"작성자\s*:?\s*(\S+)", clean(info_el.get_text(" ", strip=True)))
                                if hm:
                                    writer = clean(hm.group(1))
                        b = sd.select_one("div.post-content")
                        if b:
                            body = b.get_text("\n", strip=True)
                            if body.startswith(it["title"]):
                                body = body[len(it["title"]):].strip()
                            summary = make_summary(body)
                    except Exception as e:  # noqa: BLE001
                        print(f"    [warn] 가족센터 상세 실패: {it['url']} ({e})")
                item = {
                    "id": it["id"],
                    "title": it["title"],
                    "source": "강남구 가족센터",
                    "subSource": sub_source,
                    "category": classify(it["title"], "강남구 가족센터", sub_source, summary),
                    "publishedAt": it["date"],
                    "url": it["url"],
                    "summary": summary,
                    "office": f"강남구 가족센터 {writer}" if writer else "강남구 가족센터",
                }
                if not skip_detail and not base and body:
                    add_meta(item, metadata_from_body(body))
                if base:
                    item["_reused"] = True
                out.append(item)
    if raw_rows == 0:
        raise RuntimeError("강남구 가족센터 목록 파싱 0건(비정상 응답 의심)")
    return out


# --------------------------------------------------------------------------
# 6. 서울특별시교육청 개포도서관 공지사항 (gplib.sen.go.kr)
# --------------------------------------------------------------------------
def _library_office_unit(writer: str) -> str:
    w = clean(writer)
    if not w:
        return ""
    for tok in w.split():
        if re.search(r"(과|팀|실|담당관|센터)$", tok) and tok not in ("도서관",):
            return tok
    return ""


def collect_gaepo_library(skip_detail: bool = False) -> list[dict]:
    cutoff = window_cutoff()
    r = fetch(f"{LIBRARY_BASE}/board/index.do", params={"manage_idx": "145", "menu_idx": "25"})
    soup = soup_of(r)
    out: list[dict] = []
    seen: set[str] = set()
    candidates = 0
    for tr in soup.select("#board_tbody tr"):
        a = tr.find("a", attrs={"keyvalue": True})
        if not a:
            continue
        idx = clean(a.get("keyvalue"))
        if not idx or idx in seen:
            continue
        seen.add(idx)
        title = strip_new_mark(clean(a.get_text(" ", strip=True)))
        date = find_date(tr.get_text(" ", strip=True))
        if not title or not date:
            continue
        candidates += 1
        if date < cutoff:
            continue
        url = f"{LIBRARY_BASE}/board/view.do?board_idx={idx}&manage_idx=145&menu_idx=25"
        item_id = f"gaepo-lib-{idx}"
        base = base_for(item_id, title, date)
        body, summary, writer = "", "", ""
        if not skip_detail and not base:
            try:
                rd = fetch(url)
                sd = soup_of(rd)
                hdr = sd.select_one(".bbs-view-header .panel-left")
                if hdr:
                    hm = re.search(r"작성자\s*(\S+)", clean(hdr.get_text(" ", strip=True)))
                    if hm:
                        writer = clean(hm.group(1))
                b = sd.select_one(".bbs-view-body")
                if b:
                    body = b.get_text("\n", strip=True)
                    summary = make_summary(body)
            except Exception as e:  # noqa: BLE001
                print(f"    [warn] 개포도서관 상세 실패: {url} ({e})")
        unit = _library_office_unit(writer)
        item = {
            "id": item_id,
            "title": title,
            "source": "개포도서관",
            "subSource": "공지사항",
            "category": classify(title, "개포도서관", "공지사항", summary),
            "publishedAt": date,
            "url": url,
            "summary": summary,
            "office": f"개포도서관 {unit}" if unit else "개포도서관",
        }
        if not skip_detail and not base and body:
            add_meta(item, metadata_from_body(body))
        if base:
            item["_reused"] = True
        out.append(item)
    if candidates == 0:
        raise RuntimeError("개포도서관 목록 파싱 0건(비정상 응답 의심)")
    return out


# --------------------------------------------------------------------------
# 6-b. 서울시교육청 도서관·평생학습관 23곳 (개포도서관과 같은 CMS)
#   host마다 공지사항 게시판 번호(manage_idx·menu_idx)만 다르므로 목록·상세 구조는 같다.
#   scripts/seoul_libraries.json 참고. 게시판 한 곳이 실패하면 그 곳만 실패로 표시해
#   직전 데이터(같은 id 접두사)를 유지하고 나머지 도서관은 계속 수집한다.
# --------------------------------------------------------------------------
def load_seoul_libraries() -> list[dict]:
    cfg = json.loads(SEOUL_LIBRARIES_PATH.read_text(encoding="utf-8"))
    max_items = int(cfg.get("maxItemsPerLibrary") or 10)
    libs: list[dict] = []
    for lib in cfg.get("libraries", []):
        if not lib.get("host") or not lib.get("manage_idx") or not lib.get("name"):
            continue
        row = dict(lib)
        row.setdefault("menu_idx", 25)
        row.setdefault("district", "")
        row["maxItems"] = max_items
        libs.append(row)
    return libs


def _library_unit(lib: dict) -> str:
    """폴백 단위 — 도서관 한 곳 단위로 직전 데이터를 되살린다."""
    return lib.get("unit") or f"library:{lib['host']}"


def _library_row_date(tr, anchor) -> str:
    """목록 행에서 작성일 칸의 날짜를 찾는다(제목 안의 날짜를 작성일로 보지 않는다)."""
    for td in tr.find_all("td"):
        if td.find("a", attrs={"keyvalue": True}):
            continue
        d = find_date(td.get_text(" ", strip=True))
        if d:
            return d
    rest = tr.get_text(" ", strip=True).replace(anchor.get_text(" ", strip=True), "", 1)
    return find_date(rest)


def collect_library(lib: dict, skip_detail: bool = False) -> list[dict]:
    """도서관·평생학습관 공지사항 한 곳의 최신 글을 읽는다(개포도서관과 같은 CMS)."""
    host = lib["host"]
    base_url = f"https://{host}.sen.go.kr/{host}"
    manage = str(lib["manage_idx"])
    menu = str(lib.get("menu_idx") or 25)
    cutoff = window_cutoff()
    max_items = int(lib.get("maxItems") or 10)
    r = fetch(f"{base_url}/board/index.do", params={"manage_idx": manage, "menu_idx": menu})
    soup = soup_of(r)
    rows: list[dict] = []
    seen: set[str] = set()
    for tr in soup.select("#board_tbody tr"):
        a = tr.find("a", attrs={"keyvalue": True})
        if not a:
            continue
        idx = clean(a.get("keyvalue"))
        if not idx or idx in seen:
            continue
        seen.add(idx)
        title = strip_new_mark(clean(a.get_text(" ", strip=True)))
        date = _library_row_date(tr, a)
        if not title or not date:
            continue
        rows.append({"idx": idx, "title": title, "date": date})
    if not rows:
        raise RuntimeError(f"{lib['name']} 목록 파싱 0건(비정상 응답 의심)")
    fresh = [row for row in rows if row["date"] >= cutoff]
    fresh.sort(key=lambda x: (x["date"], x["idx"]), reverse=True)
    fresh = fresh[:max_items]
    prefix = lib.get("idPrefix") or f"lib-{host}-"
    out: list[dict] = []
    for row in fresh:
        idx, title, date = row["idx"], row["title"], row["date"]
        url = f"{base_url}/board/view.do?board_idx={idx}&manage_idx={manage}&menu_idx={menu}"
        item_id = f"{prefix}{idx}"
        base = base_for(item_id, title, date)
        body, summary, writer = "", "", ""
        if not skip_detail and not base:
            try:
                sd = soup_of(fetch(url))
                hdr = sd.select_one(".bbs-view-header .panel-left")
                if hdr:
                    hm = re.search(r"작성자\s*(\S+)", clean(hdr.get_text(" ", strip=True)))
                    if hm:
                        writer = clean(hm.group(1))
                b = sd.select_one(".bbs-view-body")
                if b:
                    body = b.get_text("\n", strip=True)
                    summary = make_summary(body)
            except Exception as e:  # noqa: BLE001
                print(f"    [warn] {lib['name']} 상세 실패: {url} ({type(e).__name__})")
        unit = _library_office_unit(writer)
        item = {
            "id": item_id,
            "title": title,
            "source": lib["name"],
            "subSource": "공지사항",
            "category": classify(title, lib["name"], "공지사항", summary),
            "publishedAt": date,
            "url": url,
            "summary": summary,
            "office": f"{lib['name']} {unit}" if unit else lib["name"],
        }
        if not skip_detail and not base and body:
            add_meta(item, metadata_from_body(body))
        if base:
            item["_reused"] = True
        out.append(item)
    return out


# --------------------------------------------------------------------------
# 7·8. 탄생육아 몽땅정보통(옛 몽땅정보 만능키) — 공지사항·지원사업·강남구육아종합지원센터
# --------------------------------------------------------------------------
def _umppa_post_list(path: str, bbs_no: str, page: int, page_size: int = 30) -> list[dict]:
    url = f"{UMPPA_BASE}/{path}/bordContListPgng.do"
    r = fetch_post(url, {
        "miv_pageNo": str(page),
        "miv_pageSize": str(page_size),
        "bbs_no": bbs_no,
        "mode": "W",
        "sidx": "NTC_DT_YN DESC, REF_NO DESC, REF_STEP_NO",
        "sord": "ASC",
    })
    soup = soup_of(r)
    recs: list[dict] = []
    for tr in soup.select("table tbody tr"):
        tds = tr.find_all("td")
        if len(tds) < 3:
            continue
        a = tr.find("a", href=lambda h: h and "contDetail" in h)
        if a is None:
            continue
        m = re.search(r"contDetail\('([^']+)'\)", a.get("href", ""))
        if not m:
            continue
        cells = [clean(td.get_text(" ", strip=True)) for td in tds]
        date = ""
        for c in cells:
            date = find_date(c)
            if date:
                break
        recs.append({
            "pst": m.group(1),
            "title": clean(a.get_text(" ", strip=True)),
            "date": date,
            "cells": cells,
        })
    return recs


def _umppa_detail_body(soup: BeautifulSoup) -> str:
    txt = soup.get_text("\n", strip=True)
    m = re.search(r"조회수\s*:\s*[\d,]+\s*\n?(.*?)\n?이전\s*글", txt, re.S)
    body = m.group(1) if m else ""
    lines: list[str] = []
    for ln in body.splitlines():
        s = clean(ln)
        if not s or s in ("바로보기", "바로듣기"):
            continue
        if re.match(r"^(★|·)?\s*\S+\.(pdf|hwp|hwpx|doc|docx|xls|xlsx|ppt|pptx|jpg|jpeg|png|zip)$", s, re.I):
            continue
        lines.append(s)
    return "\n".join(lines)


def _strip_urls(text: str) -> str:
    return clean(URL_RE.sub(" ", text or ""))


def _umppa_summary_field(dl: BeautifulSoup | None, key: str) -> str:
    if not dl:
        return ""
    for div in dl.select("div.list"):
        dt = div.find("dt")
        dd = div.find("dd")
        if dt and dd and clean(dt.get_text(" ", strip=True)) == key:
            return clean(dd.get_text(" ", strip=True))
    return ""


def _umppa_detail_sections(soup: BeautifulSoup) -> dict[str, str]:
    secs: dict[str, str] = {}
    for d in soup.select("div.detail"):
        t = d.select_one("h4.title, h3.title, .title")
        txt = d.select_one("div.text")
        if t and txt:
            secs[clean(t.get_text(" ", strip=True))] = txt.get_text("\n", strip=True)
    return secs


def _first_lines(text: str, max_len: int = 100, max_parts: int = 2) -> str:
    parts: list[str] = []
    for ln in (text or "").splitlines():
        s = clean(ln).lstrip(BULLET_CHARS + " ").strip()
        if not s or s.startswith("※"):
            continue
        for pre in ("지원대상", "이용대상", "신청자격", "지원자격", "참여대상", "모집대상", "대상"):
            if s.startswith(pre):
                rest = s[len(pre):]
                if rest == "" or rest[:1] in (" ", ":", "："):
                    s = rest.lstrip(" :：").strip()
                break
        if not s or not re.search(r"[0-9A-Za-z가-힣]", s):
            continue
        parts.append(s)
        if len(" ".join(parts)) >= 40 or len(parts) >= max_parts:
            break
    return squash(" ".join(parts), max_len)


def _format_apply_method(s: str) -> str:
    t = clean(s).replace("&", "·").replace("방문신청", "방문").replace("온라인신청", "온라인")
    t = re.sub(r"\s+", " ", t).strip(" ·")
    if t and not t.endswith("신청"):
        t += " 신청"
    return t


def _district_for_childcare(rec: dict) -> dict | None:
    """통합 게시판 글의 자치구 열(또는 제목 머리말)에서 서울 자치구를 찾는다."""
    if len(rec.get("cells", [])) > 1:
        cell = clean(rec["cells"][1])
        if cell in DISTRICT_BY_NAME:
            return DISTRICT_BY_NAME[cell]
    m = re.search(r"\[([가-힣]{2,4}구)육아종합지원센터\]", rec.get("title", ""))
    if m and m.group(1) in DISTRICT_BY_NAME:
        return DISTRICT_BY_NAME[m.group(1)]
    return None


def collect_childcare_centers(skip_detail: bool = False) -> list[dict]:
    """서울시 '육아종합지원센터 문화행사' 통합 게시판(bbs_no=13)의 25개 자치구 글 전체.

    각 글의 자치구 열을 기준으로 해당 자치구 JSON과 그 구의 육아종합지원센터 핀에 연결한다.
    """
    cutoff = window_cutoff()
    out: list[dict] = []
    seen: set[str] = set()
    fail_streak = 0
    detail_disabled = False
    district_matches = 0
    for page in range(1, 12):
        recs = _umppa_post_list("kium/cult", "13", page)
        if not recs:
            if page == 1:
                raise RuntimeError("육아종합지원센터 통합 게시판 목록 파싱 0건(비정상 응답 의심)")
            break
        fresh = [rec for rec in recs if rec["pst"] not in seen]
        for rec in recs:
            seen.add(rec["pst"])
        if not fresh:
            break
        if max(rec["date"] for rec in fresh if rec["date"]) < cutoff:
            break
        for rec in fresh:
            district = _district_for_childcare(rec)
            if not district:
                continue
            district_matches += 1
            if not rec["date"] or rec["date"] < cutoff:
                continue
            slug, gun = district["slug"], district["name"]
            is_gangnam = slug == "gangnam"
            item_id = f"gncare-{rec['pst']}" if is_gangnam else f"care-{slug}-{rec['pst']}"
            source = "강남구육아종합지원센터" if is_gangnam else f"{gun}육아종합지원센터"
            agency_id = "gangnam-childcare-center" if is_gangnam else f"{slug}-childcare-center"
            url = f"{UMPPA_BASE}/kium/cult/bordContDetail.do?bbs_no=13&pst_no={rec['pst']}"
            base = base_for(item_id, rec["title"], rec["date"])
            body, summary, apply_url = "", "", ""
            if not skip_detail and not base and not detail_disabled:
                try:
                    rd = fetch(url)
                    sd = soup_of(rd)
                    body = _umppa_detail_body(sd)
                    if not body and "오류가 발생하였습니다" in sd.get_text(" ", strip=True):
                        fail_streak += 1
                        if fail_streak >= 3:
                            detail_disabled = True
                            print("    [info] 몽땅정보통 상세 페이지 오류가 계속되어 상세 조회를 잠시 건너뜁니다")
                    else:
                        fail_streak = 0
                    summary = make_summary(_strip_urls(body)) if body else ""
                    if is_gangnam:
                        murl = re.search(r"https?://(?:www\.)?gncare\.go\.kr/[^\s<>\"']+", body or "")
                        if murl:
                            apply_url = murl.group(0).rstrip(".,;")
                    else:
                        others = [u for u in URL_RE.findall(body or "") if "umppa.seoul.go.kr" not in u]
                        if others:
                            apply_url = others[0].rstrip(".,;")
                except Exception as e:  # noqa: BLE001
                    fail_streak += 1
                    if fail_streak >= 3:
                        detail_disabled = True
                        print("    [info] 몽땅정보통 상세 페이지 오류가 계속되어 상세 조회를 잠시 건너뜁니다")
                    print(f"    [warn] 육아종합지원센터 상세 실패: {url} ({e})")
            item = {
                "id": item_id,
                "title": rec["title"],
                "source": source,
                "subSource": "프로그램·행사",
                "category": classify(rec["title"], source, "프로그램·행사", summary),
                "publishedAt": rec["date"],
                "url": url,
                "summary": summary,
                "office": f"{gun}육아종합지원센터",
                "agencyId": agency_id,
                "_district": slug,
            }
            if apply_url:
                item["apply_url"] = apply_url
                item["apply_place"] = f"{gun}육아종합지원센터 온라인 신청"
                item["apply_method"] = "온라인 신청"
            if not skip_detail and not base and body:
                add_meta(item, metadata_from_body(body))
            if base:
                item["_reused"] = True
            out.append(item)
    if district_matches == 0:
        raise RuntimeError("육아종합지원센터 통합 게시판에서 자치구 글을 찾지 못했습니다(비정상 응답 의심)")
    return out


def collect_umppa_notices(skip_detail: bool = False) -> list[dict]:
    cutoff = window_cutoff()
    out: list[dict] = []
    saw_recs = False
    for page in range(1, 8):
        recs = _umppa_post_list("info/noti", "1", page)
        if not recs:
            break
        saw_recs = True
        if max(rec["date"] for rec in recs if rec["date"]) < cutoff:
            break
        for rec in recs:
            if not rec["date"] or rec["date"] < cutoff:
                continue
            url = f"{UMPPA_BASE}/info/noti/bordContDetail.do?bbs_no=1&pst_no={rec['pst']}"
            item_id = f"umppa-{rec['pst']}"
            base = base_for(item_id, rec["title"], rec["date"])
            body, summary = "", ""
            if not skip_detail and not base:
                try:
                    rd = fetch(url)
                    sd = soup_of(rd)
                    body = _umppa_detail_body(sd)
                    summary = make_summary(_strip_urls(body)) if body else ""
                except Exception as e:  # noqa: BLE001
                    print(f"    [warn] 몽땅정보통 공지 상세 실패: {url} ({e})")
            item = {
                "id": item_id,
                "title": rec["title"],
                "source": "탄생육아 몽땅정보통",
                "subSource": "공지사항",
                "category": classify(rec["title"], "탄생육아 몽땅정보통", "공지사항", summary),
                "publishedAt": rec["date"],
                "url": url,
                "summary": summary,
                "office": "서울시 탄생육아 몽땅정보통",
            }
            if not skip_detail and not base and body:
                add_meta(item, metadata_from_body(body))
            if base:
                item["_reused"] = True
            out.append(item)
    if not saw_recs:
        raise RuntimeError("탄생육아 몽땅정보통 공지 목록 파싱 0건(비정상 응답 의심)")
    return out


def collect_umppa_programs(skip_detail: bool = False) -> list[dict]:
    """탄생육아 몽땅정보통 지원사업(임신·출산·육아 혜택) — 구조화된 신청기간/대상/방법."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    r = fetch(f"{UMPPA_BASE}/sprt/bzin/bzmgComtList.do")
    soup = soup_of(r)
    out: list[dict] = []
    for wrap in soup.select("div.info-wrap"):
        h = wrap.select_one("h4.title, h3.title, .title")
        if not h:
            continue
        title = clean(h.get_text(" ", strip=True))
        if not title:
            continue
        badge = wrap.select_one(".badge")
        cat_label = clean(badge.get_text(" ", strip=True)) if badge else "지원사업"
        p = wrap.select_one("p.description")
        ref = p.select_one(".text-reference") if p else None
        ref_txt = clean(ref.get_text(" ", strip=True)) if ref else ""
        desc = clean(p.get_text(" ", strip=True).replace(ref_txt, "")) if p else ""
        links = {clean(a.get_text(" ", strip=True)): a for a in wrap.select("a.btn")}
        intro_a = links.get("사업소개")
        apply_a = links.get("신청하기")
        intro_href = urljoin(UMPPA_ORIGIN, intro_a.get("href", "")) if intro_a else ""
        apply_href = apply_a.get("href", "") if apply_a else ""
        is_internal = "bzmgComtDetail.do" in intro_href and "biz_mng_no=" in intro_href
        item: dict = {
            "title": title,
            "source": "탄생육아 몽땅정보통",
            "subSource": cat_label,
            "category": "혜택·지원",
            "publishedAt": today,
            "hideDate": True,
            "office": "서울시 탄생육아 몽땅정보통",
            "summary": desc,
        }
        if is_internal:
            biz = intro_href.split("biz_mng_no=")[-1].split("&")[0]
            detail_url = intro_href
            item["id"] = f"umppa-biz-{biz}"
            item["url"] = detail_url
            item["apply_place"] = "탄생육아 몽땅정보통 온라인 신청"
            item["apply_url"] = detail_url
            base = base_for(item["id"], title)
            if not skip_detail and not base:
                try:
                    rd = fetch(detail_url)
                    sd = soup_of(rd)
                    dl = sd.select_one("dl.summary")
                    secs = _umppa_detail_sections(sd)
                    sum_period = _umppa_summary_field(dl, "신청기간")
                    sum_method = _umppa_summary_field(dl, "신청방법")
                    deadline = _first_lines(secs.get("신청기한", ""), 70, max_parts=2)
                    if sum_period and deadline and (sum_period == "상시" or not re.search(r"\d", sum_period)):
                        period = squash(f"{sum_period} · {deadline}", 100)
                    else:
                        period = sum_period or deadline
                    if period:
                        item["period"] = period
                    target = _first_lines(secs.get("이용대상", ""), 100)
                    if target:
                        item["target"] = target
                    method = _format_apply_method(sum_method) if sum_method else ""
                    if method:
                        item["apply_method"] = method
                    body_desc = _first_lines(secs.get("사업내용", ""), 150)
                    if body_desc:
                        item["summary"] = make_summary(body_desc) or desc
                    if method and "온라인" not in method:
                        # 온라인 신청이 없는 사업은 문의처(방문처)를 신청처로 보여준다.
                        contact = _first_lines(secs.get("문의처", ""), 80)
                        item["apply_place"] = contact or "방문 신청"
                        item.pop("apply_url", None)
                except Exception as e:  # noqa: BLE001
                    print(f"    [warn] 몽땅정보통 사업 상세 실패: {detail_url} ({e})")
            if base:
                item["_reused"] = True
        else:
            external_url = intro_href if intro_href.startswith("http") else ""
            apply_url = apply_href if apply_href.startswith("http") else ""
            item["id"] = f"umppa-biz-{hashlib.sha1((external_url or title).encode()).hexdigest()[:10]}"
            item["url"] = external_url or apply_url or f"{UMPPA_BASE}/sprt/bzin/bzmgComtList.do"
            item["apply_place"] = "서울시 임신·출산 정보센터 온라인 신청"
            item["apply_method"] = "온라인 신청"
            if apply_url:
                item["apply_url"] = apply_url
            if base_for(item["id"], title):
                item["_reused"] = True
        out.append(item)
    if not out:
        raise RuntimeError("탄생육아 몽땅정보통 지원사업 목록 파싱 0건(비정상 응답 의심)")
    return out


# --------------------------------------------------------------------------
# 9. 보조금24 Open API (행정안전부, api.odcloud.kr/api/gov24/v3/serviceList)
# --------------------------------------------------------------------------
# 전국 1만여 건 전체를 다 싣지 않고, 강남구·서울시 주민(특히 아기·육아·가족·청년·주거·생활)
# 에게 실제로 쓸모 있는 항목만 골라 싣는다.
#   - 강남구(소관기관명에 '강남구')       → agencyId gangnam-gu-office (보건소면 gangnam-health-center)
#   - 서울특별시 본청(소관기관명 == 서울특별시) → agencyId seoul-city-hall
#   - 중앙행정기관(보건복지부 등) 핵심 생활 혜택 → agencyId gov24-portal (online, 지도 핀 없음)
GOV24_API_URL = "https://api.odcloud.kr/api/gov24/v3/serviceList"
GOV24_PER_PAGE = 1000
GOV24_MAX_PAGES = 20
GOV24_SOURCE = "보조금24"

GOV24_CENTRAL_AGENCIES = {
    "보건복지부", "성평등가족부", "여성가족부", "교육부", "고용노동부", "국토교통부",
    "국세청", "질병관리청", "과학기술정보통신부", "기후에너지환경부",
}
# 중앙부처 중 실생활 핵심 혜택(제목 기준 포함 키워드)
GOV24_CENTRAL_INCLUDE = [
    # 임신·출산·육아·가족
    "아동수당", "첫만남", "부모급여", "가정양육", "영유아보육료", "시간제보육", "유아교육비", "틈새돌봄",
    "임산부", "영양플러스", "고위험 임산부", "고위험 산모", "난임", "산모·신생아", "엽산제",
    "임신·출산 진료비", "임산부 외래진료비", "2세미만 영유아", "영유아 발달", "미숙아", "선천성",
    "기저귀", "조제분유", "아동 입원진료비", "어린이 불소", "영유아건강검진", "모자보건", "해산급여",
    "청소년산모", "입양", "가정위탁", "아이돌봄", "한부모", "청소년부모", "양육비", "온가족보듬",
    "육아휴직", "육아기 근로시간", "배우자 출산휴가", "출산전후", "난임치료휴가",
    "고용보험 미적용자 출산급여", "가족돌봄휴가", "아동양육", "아동발달지원계좌", "디딤씨앗",
    # 청년·주거
    "청년월세", "청년주택드림", "버팀목", "전세보증금반환보증", "주거급여", "전세임대", "매입임대",
    "영구임대주택", "행복주택", "장기전세", "주거안정 월세대출", "주거취약계층", "디딤돌", "내집마련",
    "청년 부동산", "청년부동산", "청년내일저축", "청년성장", "청년 일경험", "청년도전",
    "청년 국가기술자격", "신혼",
    # 의료·건강
    "인플루엔자 국가예방접종", "어린이 국가예방접종", "HPV 국가예방접종", "재난적 의료비", "마음투자",
    # 생활지원
    "긴급복지", "생계급여", "차상위 본인부담", "근로·자녀장려금", "국민연금출산크레딧",
    "자산형성지원사업", "자립준비청년", "일상돌봄", "K-패스", "만원의행복보험", "통신요금감면",
    "에너지바우처", "교육급여", "평생교육이용권", "국민내일배움카드", "국민취업지원제도", "구직급여",
    "조기재취업수당", "자립수당",
]
# 기관 운영·시설 지원, 특정 대상(장애·노인·다문화 등) 전용은 빼고 일반 가구가 쓸 만한 것만 남긴다.
GOV24_CENTRAL_EXCLUDE = [
    "운영 지원", "기능보강", "보수교육", "시설", "센터 운영", "사업 운영", "지원센터", "전담기관",
    "후견", "재활", "보조기기", "훈련기관", "교육훈련", "양성", "연구", "학습기업", "컨소시엄", "인턴제",
    "고용장려금지원", "장애", "노인", "치매", "장기요양", "의료급여", "금연", "마약", "중독", "한센",
    "원폭", "사할린", "노숙", "암환자", "희귀질환", "상병수당", "노후", "장제", "가족요양비", "진폐",
    "산재", "외국인", "북한", "난민", "국적", "귀화", "방과후학교", "국가장학금", "학자금대출",
    "학자금 융자", "유학", "멘토링", "특수교육", "대학원", "연구장학", "해외", "지역인재", "예술체육",
    "드림장학", "꿈사다리", "교육연구", "국외체험", "취업 후 상환", "고용안정장려금", "유연근무제",
    "워라밸일자리", "직장어린이집", "법률구조", "다문화",
]
# 서울시 본청 혜택 중 보훈·기념·산업 지원 등 일반 가구와 먼 것만 제외한다.
GOV24_SEOUL_EXCLUDE = [
    "보훈", "참전", "독립유공", "국가유공", "위안부", "대일항쟁기", "민주화운동", "강제동원",
    "농산물 인증", "박물관", "아리수 품질", "스포츠 영재", "소상공인", "대학생 동아리",
    "중증장애인 자산형성", "정신질환자 자립생활주택", "외로움안녕", "서울마음편의점", "인공달팽이관",
    "장애인", "어르신", "동행센터", "이주여성", "다문화", "안심장비",
]
# 이 키워드가 제목에 있으면 분류를 '육아·보건'으로 둔다(나머지는 '혜택·지원').
GOV24_CHILDCARE_WORDS = [
    "영유아", "영아", "유아", "신생아", "산모", "임신", "임산부", "출산", "난임", "육아", "보육",
    "어린이집", "유치원", "아동수당", "양육", "첫만남", "아이돌봄", "어린이", "기저귀", "조제분유",
    "모자보건", "해산급여", "청소년산모", "육아휴직",
]
GOV24_METHOD_MAP = {
    "방문신청": "방문 신청",
    "기타 온라인신청": "온라인 신청",
    "정부24온라인신청": "정부24 온라인 신청",
    "신청불필요": "신청 불필요",
    "직접입력": "",  # 기관이 별도 문구로 적은 경우 — 표시할 문구가 없어 비운다
}


def _gov24_clean(value) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    if s.lower() in ("none", "null", "nan"):
        return ""
    return re.sub(r"\s+", " ", s.replace("\r", " ").replace("\n", " ")).strip()


def _gov24_text(value) -> str:
    """지원대상·신청기한처럼 줄바꿈·○ 불릿이 섞인 긴 문장을 한 줄로 읽기 좋게 정리."""
    s = _gov24_clean(value)
    s = re.sub(r"\s*※\s*.*$", "", s)
    s = re.sub(r"(?:^|\s)[○●◯□■◇◆▶▷ㅇ]\s*", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -·")


def _gov24_clip(text: str, limit: int) -> str:
    s = clean(text)
    if len(s) <= limit:
        return s
    cut = s[:limit]
    sp = cut.rfind(" ")
    if sp > limit * 0.55:
        cut = cut[:sp]
    return cut.rstrip(" ,.;·…") + "…"


def _gov24_apply_method(value) -> str:
    out: list[str] = []
    for tok in re.split(r"\|\|", _gov24_clean(value)):
        tok = tok.strip()
        if not tok:
            continue
        label = GOV24_METHOD_MAP.get(tok, tok)
        if label and label not in out:
            out.append(label)
    return " · ".join(out)


def _gov24_views(value) -> int:
    try:
        return max(0, int(float(str(value).strip() or 0)))
    except (TypeError, ValueError):
        return 0


def _gov24_page(key: str, page: int) -> dict | None:
    """보조금24 목록 한 쪽을 가져온다. 오류 메시지에 인증키가 섞이지 않게 예외 원문은 출력하지 않는다."""
    for attempt in range(3):
        try:
            r = requests.get(
                GOV24_API_URL,
                params={"serviceKey": key, "page": page, "perPage": GOV24_PER_PAGE, "returnType": "JSON"},
                timeout=60,
            )
            if r.status_code == 200:
                payload = r.json()
                if isinstance(payload, dict) and isinstance(payload.get("data"), list):
                    return payload
                print(f"    [warn] 보조금24 {page}쪽: 예상 밖 응답 형식")
            else:
                print(f"    [warn] 보조금24 {page}쪽: HTTP {r.status_code}")
        except Exception as e:  # noqa: BLE001
            print(f"    [warn] 보조금24 {page}쪽 요청 오류: {type(e).__name__}")
        if attempt < 2:
            time.sleep(1.0 * (attempt + 1))
    return None


def classify_gov24_org(org: str) -> tuple[dict | None, bool]:
    """소관기관명이 서울 자치구(또는 그 보건소)이면 (자치구 설정, 보건소 여부)를 돌려준다."""
    norm = re.sub(r"\s+", "", org or "")
    m = re.fullmatch(r"서울특별시([가-힣]{1,4}구)(보건소)?", norm)
    if m and m.group(1) in DISTRICT_BY_NAME:
        return DISTRICT_BY_NAME[m.group(1)], bool(m.group(2))
    return None, False


def collect_datagokr_benefits() -> list[dict]:
    """보조금24 Open API(행정안전부)에서 서울 25개 자치구·서울시·중앙부처의 실생활 혜택을 분류해 만든다."""
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        print("  [info] DATA_GO_KR_KEY 없음 — 보조금24 API 건너뜀")
        mark_failed("gov24", GOV24_SOURCE, "인증키 없음")
        return []

    rows: list[dict] = []
    total = 0
    page = 1
    page_failed = False
    while page <= GOV24_MAX_PAGES:
        payload = _gov24_page(key, page)
        if payload is None:
            page_failed = True
            break
        data = payload.get("data") or []
        rows.extend(data)
        try:
            total = int(payload.get("totalCount") or 0)
        except (TypeError, ValueError):
            total = 0
        if not data or (total and len(rows) >= total):
            break
        page += 1
    if not rows:
        print("    [warn] 보조금24 응답이 비어 있습니다.")
        mark_failed("gov24", GOV24_SOURCE, "응답 없음")
        return []
    if page_failed:
        print(f"    [warn] 보조금24 {page}쪽 조회 실패 — 부분 수집 {len(rows)}건")
        mark_failed("gov24", GOV24_SOURCE, "일부 쪽 조회 실패")
    print(f"    보조금24 원본 {len(rows)}건 조회 (전체 {total or len(rows)}건)")

    today = datetime.now(KST).strftime("%Y-%m-%d")
    out: list[dict] = []
    seen: set[str] = set()
    district_counts: dict[str, int] = {}
    common_counts = {"서울시": 0, "전국": 0}
    skipped_unmatched = 0

    for r in rows:
        sid = _gov24_clean(r.get("서비스ID"))
        title = _gov24_clean(r.get("서비스명"))
        if not sid or not title or sid in seen:
            continue
        org = _gov24_clean(r.get("소관기관명"))
        dept = _gov24_clean(r.get("부서명"))
        field = _gov24_clean(r.get("서비스분야"))
        url = _gov24_clean(r.get("상세조회URL"))
        if not url.startswith("http"):
            continue

        district_cfg, is_health = classify_gov24_org(org)
        if district_cfg:
            slug, gun = district_cfg["slug"], district_cfg["name"]
            if is_health:
                agency_id, level_label, rank_base = f"{slug}-health-center", f"{gun} 보건소", 3
            else:
                agency_id, level_label, rank_base = f"{slug}-gu-office", gun, 3
            level_label = f"{gun} 보건소" if is_health else gun
            bucket = slug
            district_counts[slug] = district_counts.get(slug, 0) + 1
            level_key = slug
        elif org == "서울특별시":
            if any(x in title for x in GOV24_SEOUL_EXCLUDE):
                continue
            agency_id, level_label, rank_base = "seoul-city-hall", "서울시", 2
            bucket = "common"
            level_key = "서울시"
            common_counts["서울시"] += 1
        elif _gov24_clean(r.get("소관기관유형")) == "중앙행정기관" and org in GOV24_CENTRAL_AGENCIES:
            if not any(k in title for k in GOV24_CENTRAL_INCLUDE):
                continue
            if any(x in title for x in GOV24_CENTRAL_EXCLUDE):
                continue
            agency_id, level_label, rank_base = "gov24-portal", "전국", 1
            bucket = "common"
            level_key = "전국"
            common_counts["전국"] += 1
        else:
            skipped_unmatched += 1
            continue
        seen.add(sid)

        summary = make_summary(_gov24_text(r.get("서비스목적요약")), 150)
        target = _gov24_clip(_gov24_text(r.get("지원대상")), 110)
        period = _gov24_clip(_gov24_text(r.get("신청기한")), 80)
        if period == "상시신청":
            period = "상시 신청"
        method = _gov24_apply_method(r.get("신청방법"))
        place = _gov24_clean(r.get("접수기관"))
        office = f"{org} {dept}" if dept else org
        category = "육아·보건" if any(w in title for w in GOV24_CHILDCARE_WORDS) else "혜택·지원"

        item: dict = {
            "id": f"gov24-{sid}",
            "title": title,
            "source": GOV24_SOURCE,
            "subSource": f"{level_label} · {field}" if field else level_label,
            "category": category,
            "publishedAt": today,
            "hideDate": True,
            "url": url,
            "summary": summary,
            "office": office,
            "agencyId": agency_id,
            "_bucket": bucket,
            # 같은 날짜(hideDate) 안에서 자치구 → 서울시 → 전국, 각 단계는 조회수 높은 순.
            "rank": rank_base * 1_000_000_000 + min(_gov24_views(r.get("조회수")), 999_999_999),
            "_gov24mod": _gov24_clean(r.get("수정일시")),
        }
        if method:
            item["apply_method"] = method
        if place:
            item["apply_place"] = place
        item["apply_url"] = url
        if target:
            item["target"] = target
        if period:
            item["period"] = period
        out.append(item)

    mapped_districts = sum(1 for v in district_counts.values() if v > 0)
    print(
        f"    보조금24 전체 {len(out)}건 "
        f"(서울 {mapped_districts}/25개 자치구 {sum(district_counts.values())}건 · "
        f"서울시 {common_counts['서울시']}건 · 전국 {common_counts['전국']}건)"
    )
    return out


# --------------------------------------------------------------------------
# 보조금24 serviceDetail 상세 캐시 + 혜택 카드 메타(배지·태그)
#   - serviceDetail(단건)을 매일 전수 호출하면 느리므로 docs/data/gov24-detail.json 캐시에 담아 두고
#     신규 서비스ID·수정일시(mod)가 바뀐 항목만 다시 조회한다.
#   - 캐시 파일에는 공개 API 응답 값만 저장한다(인증키 절대 저장·출력 금지).
#   - 카드 문구·태그는 docs/data/benefit-tags.json 오버라이드가 자동 추출보다 우선한다.
# --------------------------------------------------------------------------
GOV24_DETAIL_URL = "https://api.odcloud.kr/api/gov24/v3/serviceDetail"
GOV24_DETAIL_FILE = "gov24-detail.json"
GOV24_DETAIL_WORKERS = 6
BENEFIT_TAGS_FILE = "benefit-tags.json"
GOV24_DETAIL_FIELDS = [
    "지원내용", "지원대상", "선정기준", "구비서류", "신청방법", "문의처", "접수기관명", "온라인신청사이트URL", "지원유형",
]
GOV24_DETAIL_LIMITS = {
    "지원내용": 450, "지원대상": 350, "선정기준": 250, "구비서류": 200,
    "신청방법": 220, "문의처": 90, "접수기관명": 60, "온라인신청사이트URL": 200, "지원유형": 30,
}
_BENEFIT_BULLETS = "○●◯□■◇◆•·ㅇ▶▷>⦁ㆍ-–"
_BENEFIT_NUM = r"\d[\d,]*(?:\.\d+)?"
_BENEFIT_TOPICS = "지원|지급|제공|할인|감면|면제|무료|매칭|적립|보조"


def _norm_mod(value) -> str:
    """수정일시 표기를 YYYYMMDD 8자리로 맞춘다(목록 '20261110202941' / 상세 '2026-11-10')."""
    return re.sub(r"\D", "", str(value or ""))[:8]


def _gov24_block(value) -> str:
    """상세 본문(줄바꿈·○ 불릿)을 줄 단위로 정리한다."""
    s = str(value if value is not None else "").replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ")
    out: list[str] = []
    for line in s.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        line = re.sub(rf"^(?:[{re.escape(_BENEFIT_BULLETS)}]+\s*|[-–]\s+)*", "", line).strip()
        line = re.sub(rf"^(?:[{re.escape(_BENEFIT_BULLETS)}]+\s*)+$", "", line).strip()
        if line:
            out.append(line)
    text = "\n".join(out)
    if text.strip().lower() in ("none", "null", "nan"):
        return ""
    return text


def _clip_block(text: str, limit: int) -> str:
    s = (text or "").strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    pos = max(cut.rfind("\n"), cut.rfind(" "))
    if pos > limit * 0.6:
        cut = cut[:pos]
    return cut.rstrip(" ,.;·…\n-") + "…"


def _format_contact(value) -> str:
    """'부서/번호||부서/번호' 형태의 문의처를 '부서 번호, 부서 번호'로 정리한다."""
    s = str(value or "").strip()
    if not s:
        return ""
    groups: list[tuple[str, list[str]]] = []
    for tok in s.split("||"):
        tok = tok.strip()
        if not tok:
            continue
        if "/" in tok:
            dept, num = tok.split("/", 1)
            dept, num = dept.strip(), num.strip()
            for g in groups:
                if g[0] == dept:
                    if num and num not in g[1]:
                        g[1].append(num)
                    break
            else:
                groups.append((dept, [num] if num else []))
        else:
            groups.append(("", [tok]))
    parts: list[str] = []
    for dept, nums in groups:
        if dept and nums:
            parts.append(dept + " " + " / ".join(nums))
        elif dept:
            parts.append(dept)
        elif nums:
            parts.append(" / ".join(nums))
    return _gov24_clip(clean(", ".join(parts)), 90)


def _gov24_detail_fields(row: dict) -> dict:
    fields: dict = {}
    for k in GOV24_DETAIL_FIELDS:
        raw = row.get(k)
        if raw is None:
            continue
        if k == "문의처":
            v = _format_contact(raw)
        else:
            v = _clip_block(_gov24_block(raw), GOV24_DETAIL_LIMITS.get(k, 200))
        if v and v.strip().lower() not in ("none", "null", "nan"):
            fields[k] = v
    return fields


def _gov24_detail(key: str, sid: str) -> dict | None:
    """보조금24 serviceDetail 단건 조회. 요청 실패는 None, 상세 없음은 {}.

    인증키가 URL·예외에 섞일 수 있으므로 예외 원문은 출력하지 않는다.
    """
    for attempt in range(2):
        try:
            r = requests.get(
                GOV24_DETAIL_URL,
                params={"serviceKey": key, "page": 1, "perPage": 5, "returnType": "JSON",
                        "cond[서비스ID::EQ]": sid},
                timeout=30,
            )
            if r.status_code == 200:
                payload = r.json()
                rows = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(rows, list):
                    return rows[0] if rows else {}
                return {}
        except Exception:  # noqa: BLE001
            pass
        if attempt == 0:
            time.sleep(0.6)
    return None


def _load_gov24_detail_cache(path: Path) -> tuple[dict, str]:
    """returns (items, updatedAt)."""
    if not path.exists():
        return {}, ""
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}, ""
    if not isinstance(obj, dict):
        return {}, ""
    items = obj.get("items")
    return (items if isinstance(items, dict) else {}), str(obj.get("updatedAt") or "")


def attach_gov24_details(items: list[dict], data_dir: Path, *, key: str | None = None,
                         fetch_limit: int | None = None) -> dict:
    """보조금24 매핑 항목(gov24-*)에 serviceDetail 상세를 붙인다(증분 캐시).

    - 캐시(docs/data/gov24-detail.json)를 재사용하고 신규 ID·수정일시(mod) 변경분만 단건 조회한다.
    - 조회 실패 시 예전 캐시가 있으면 그대로 쓴다.
    """
    stats = {"total": 0, "cached": 0, "fetched": 0, "failed": 0, "kept_stale": 0, "no_data": 0}
    gov = [it for it in items if str(it.get("id", "")).startswith("gov24-")]
    stats["total"] = len(gov)
    if not gov:
        return stats

    path = data_dir / GOV24_DETAIL_FILE
    old_items, old_updated = _load_gov24_detail_cache(path)
    key = (key if key is not None else os.environ.get("DATA_GO_KR_KEY", "")).strip()
    today = datetime.now(KST).strftime("%Y-%m-%d")

    new_cache: dict[str, dict] = {}
    pending: list[tuple[dict, str, str, dict | None]] = []
    for it in gov:
        sid = it["id"][len("gov24-"):]
        mod = _norm_mod(it.get("_gov24mod"))
        ent = old_items.get(sid)
        if isinstance(ent, dict) and isinstance(ent.get("fields"), dict) and (
            not mod or ent.get("mod") == mod or ent.get("mod") is None
        ):
            # mod 미기록 시드(시안에서 가져온 캐시)는 현재 목록의 mod를 채택한다.
            if ent.get("mod") is None and mod:
                ent = dict(ent, mod=mod)
            new_cache[sid] = ent
            stats["cached"] += 1
            continue
        prev = ent if isinstance(ent, dict) and isinstance(ent.get("fields"), dict) else None
        pending.append((it, sid, mod, prev))

    fetched_any = False
    remaining = pending
    if pending and key:
        todo = pending if fetch_limit is None else pending[:fetch_limit]
        remaining = pending[len(todo):]

        def _work(args: tuple[dict, str, str, dict | None]):
            _it, sid, mod, prev = args
            return args, _gov24_detail(key, sid)

        with ThreadPoolExecutor(max_workers=GOV24_DETAIL_WORKERS) as ex:
            results = list(ex.map(_work, todo))
        for (it, sid, mod, prev), row in results:
            if row is None:
                stats["failed"] += 1
                if prev:
                    new_cache[sid] = prev
                    stats["kept_stale"] += 1
                continue
            fields = _gov24_detail_fields(row)
            if not fields:
                stats["no_data"] += 1
            new_cache[sid] = {"mod": mod, "fetchedAt": today, "fields": fields}
            stats["fetched"] += 1
            fetched_any = True

    for _it, sid, _mod, prev in remaining:
        if prev:
            new_cache[sid] = prev
            stats["kept_stale"] += 1

    # 항목에 상세 필드 붙이기(내부 캐시에는 발췌된 필드만 들어 있다)
    for it in gov:
        sid = it["id"][len("gov24-"):]
        ent = new_cache.get(sid)
        if not ent:
            continue
        for k, v in (ent.get("fields") or {}).items():
            if not v:
                continue
            if k == "신청방법":
                it["신청방법상세"] = v
            else:
                it[k] = v

    payload = {
        "updatedAt": today if (fetched_any or not old_updated) else old_updated,
        "note": ("보조금24 serviceDetail 상세 응답 캐시(공개 데이터). 신규 서비스ID·수정일시 변경분만 다시 조회합니다. "
                 "인증키는 저장하지 않습니다."),
        "count": len(new_cache),
        "items": dict(sorted(new_cache.items())),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    old_text = path.read_text(encoding="utf-8") if path.exists() else None
    if text != old_text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if stats["total"]:
        print(
            f"    보조금24 상세: {stats['total']}건 · 캐시 재사용 {stats['cached']} · 신규 조회 {stats['fetched']} · "
            f"실패 {stats['failed']} · 상세 없음 {stats['no_data']}"
            + ("" if key else " (DATA_GO_KR_KEY 없음 — 상세 조회 건너뜀)")
        )
    return stats


# ---------- 혜택 카드 문구·태그 자동 추출 ----------
_BENEFIT_TYPE_FALLBACK = [
    ("서비스(의료)", "의료비 지원"),
    ("서비스(돌봄)", "돌봄 서비스"),
    ("서비스(일자리)", "일자리 지원"),
    ("현금(감면)", "요금 감면"),
    ("현금(보험)", "보험 지원"),
    ("현금(융자)", "융자 지원"),
    ("현금(장학금)", "장학금 지원"),
    ("기타(상담)", "상담 지원"),
    ("기타(교육)", "교육 지원"),
    ("시설이용", "시설 이용"),
    ("이용권", "이용권 지원"),
    ("현물", "물품 지원"),
    ("현금", "현금 지원"),
]

_BENEFIT_LIFE_RULES = [
    ("임신/출산", re.compile(r"임신|임산부|출산|산후|산모|난임|난자|수유|해산|태아|출생아|배우자\s*출산|임신준비")),
    ("영유아", re.compile(r"영유아|영아|유아|신생아|영·유아|아동수당|어린이집|유치원|보육료|가정양육|첫만남|기저귀|조제분유|육아휴직|육아기|아이돌봄|초등학생|양육수당|어린이|장난감|다둥이|손주")),
    ("청년", re.compile(r"청년|청소년|대학생|사회초년생|19\s*[~∼\-]\s*39|18\s*[~∼\-]\s*34|만\s*19\s*세|만\s*34\s*세|만\s*39\s*세|34세\s*이하|39세\s*이하|20대|30대")),
    ("중장년", re.compile(r"중장년|중년|신중년|장년|40\s*[~∼\-]\s*6[0-4]|만\s*40\s*세|만\s*50\s*세|3040|40세\s*이상|50세\s*이상")),
    ("어르신", re.compile(r"어르신|노인|경로|고령|노년|만\s*65\s*세\s*이상|65세\s*이상|장기요양")),
]

_BENEFIT_COND_RULES = [
    ("취약계층", re.compile(r"기초생활\s*수급|기초\s*수급|기초생계|기초의료|수급자|수급권자|생계급여|주거급여|교육급여|의료급여\s*수급|차상위|저소득|한부모|조손|장애인|장애의\s*정도|국가유공|보훈|취약계층")),
    ("무주택", re.compile(r"무주택")),
    ("소상공인", re.compile(r"소상공인|자영업자|프리랜서|중소기업|소기업|야간근로자|노무제공자|특수형태근로|소상인")),
    ("신혼/다자녀", re.compile(r"신혼|다자녀|다둥이|세쌍둥이|쌍둥이|둘째|셋째|출산|임신|난임|산모|신생아|영아|입양")),
]

_RE_RESIDENCE_DUR = re.compile(
    r"(?:(서울(?:특별시|시)?|[가-힣]{2,4}구))?\s*(?:에\s*)?(?:주민등록(?:상|을)?\s*)?"
    r"(\d+)\s*(일|개월|년)\s*이상"
)
_RE_INCOME = re.compile(r"(?:기준\s*)?중위\s*소득\s*(\d+)\s*%\s*이하|중위\s*(\d+)\s*%\s*이하")
_RE_AGE_RANGE = re.compile(r"(?:만\s*)?(\d{1,2})\s*세\s*(?:에서|부터|[~∼～\-])\s*(\d{1,2})\s*세")
_RE_AGE_BOUND = re.compile(r"만?\s*(\d{1,2})\s*세\s*(이상|미만|이하)")
_RE_MONTH_RANGE = re.compile(r"(\d{1,2})\s*(?:개월)?\s*[~∼～]\s*(\d{2,3})\s*개월")


def _wtxt(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _clip_line(text: str, limit: int) -> str:
    s = _wtxt(text)
    if len(s) <= limit:
        return s
    cut = s[:limit]
    sp = cut.rfind(" ")
    if sp > limit * 0.55:
        cut = cut[:sp]
    return cut.rstrip(" ,.;·…-") + "…"


def _strip_exclusion(t: str) -> str:
    """'수급자·차상위 제외' 처럼 대상에서 빼는 문구는 태그 판정에서 뺀다."""
    s = re.sub(r"(?m)^\s*[※*]?\s*제외[^\n]*", " ", t)
    s = re.sub(r"\([^()\n]{0,40}제외[^()\n]{0,10}\)", " ", s)
    s = re.sub(r"[^.\n]{0,30}(?:제외|제한|불가)", " ", s)
    return s


def benefit_type_badge(kind: str) -> str:
    k = _wtxt(kind)
    for key, label in _BENEFIT_TYPE_FALLBACK:
        if k.startswith(key):
            return label
    return ""


def benefit_money_badge(text: str) -> str:
    """지원내용에서 대표 금액을 뽑아 '최대 100만 원'·'월 30만 원'·'5% 할인' 같은 짧은 배지로 만든다."""
    t = _wtxt(text)
    if not t:
        return ""
    m = re.search(rf"(?:최대|최고)\s*({_BENEFIT_NUM})\s*만\s*원", t)
    if m:
        return f"최대 {m.group(1)}만 원"
    m = re.search(rf"(?:월|매달|매월)\s*(?:최대\s*)?({_BENEFIT_NUM})\s*만\s*원", t)
    if m:
        return f"월 {m.group(1)}만 원"
    m = re.search(rf"({_BENEFIT_NUM})\s*[~∼～]\s*({_BENEFIT_NUM})\s*만\s*원", t)
    if m:
        return f"{m.group(1)}~{m.group(2)}만 원"
    m = re.search(rf"({_BENEFIT_NUM})\s*만\s*원", t)
    if m:
        return f"{m.group(1)}만 원"
    for pm in re.finditer(rf"({_BENEFIT_NUM})\s*%", t):
        pre = t[max(0, pm.start() - 14):pm.start()]
        post = t[pm.end():pm.end() + 10]
        if re.search(r"중위|소득|재산|금리|이율|이자|할증|이내", pre):
            continue
        if "할인" in post:
            return f"{pm.group(1)}% 할인"
        if "감면" in post or "경감" in post:
            return f"{pm.group(1)}% 감면"
        if re.search(r"지원|적립|매칭|보조|면제", post):
            return f"{pm.group(1)}% 지원"
    if re.search(r"전액\s*(?:지원|면제|감면)", t):
        return "전액 지원"
    if "무료" in t:
        return "무료"
    m = re.search(rf"({_BENEFIT_NUM})\s*원", t)
    if m:
        try:
            won = float(m.group(1).replace(",", ""))
            if won >= 10000:
                man = won / 10000
                s = f"{man:.1f}".rstrip("0").rstrip(".")
                return f"{s}만 원"
            return f"{int(won):,}원"
        except ValueError:
            pass
    return ""


def benefit_qual_badge(text: str, region: str = "") -> str:
    """지원대상 문구에서 소득·나이·거주기간 같은 자격 컷을 짧은 배지로 뽑는다."""
    t = _strip_exclusion(_wtxt(text))
    if not t:
        return ""
    parts: list[str] = []

    m = _RE_RESIDENCE_DUR.search(t)
    if m and ("거주" in t[m.end():m.end() + 14] or "주민등록" in m.group(0)):
        area = (m.group(1) or "").strip()
        if area.endswith("특별시"):
            area = "서울"
        if not area:
            area = region if region and region not in ("전국",) else "서울"
        unit = {"일": "일", "개월": "개월", "년": "년"}[m.group(3)]
        parts.append(f"{area} {m.group(2)}{unit} 이상 거주")
    elif re.search(r"서울[^ .]{0,6}(?:거주|주민등록)|서울시에\s*거주", t):
        parts.append("서울 거주")
    elif region and region not in ("서울시", "전국") and re.search(
        rf"{re.escape(region)}[^ .]{{0,6}}거주|{re.escape(region)}에\s*주민등록", t
    ):
        parts.append(f"{region} 거주")

    m = _RE_INCOME.search(t)
    if m:
        pct = m.group(1) or m.group(2)
        parts.append(f"중위 {pct}% 이하")

    m = _RE_AGE_RANGE.search(t)
    if m:
        parts.append(f"만 {m.group(1)}~{m.group(2)}세")
    else:
        m = _RE_AGE_BOUND.search(t)
        if m:
            parts.append(f"만 {m.group(1)}세 {m.group(2)}")
        else:
            m = _RE_MONTH_RANGE.search(t)
            if m:
                parts.append(f"{m.group(1)}~{m.group(2)}개월")

    if "무주택" in t:
        parts.append("무주택")
    if re.search(r"소득\s*(?:기준\s*)?(?:이?\s*)?(?:없|무관|관계\s*없)|소득수준에\s*관계\s*없", t):
        parts.append("소득 무관")
    _low = r"기초생활\s*수급|기초\s*수급|기초생계|기초의료|수급자|수급권자|생계급여|주거급여|교육급여|의료급여\s*수급"
    if re.search(_low, t) and re.search(r"차상위", t):
        parts.append("기초·차상위")
    elif "차상위" in t:
        parts.append("차상위")
    elif re.search(_low, t):
        parts.append("기초수급")
    if "한부모" in t:
        parts.append("한부모")
    if re.search(r"장애인|장애의 정도|등록 장애|중증장애", t):
        parts.append("장애인")
    if re.search(r"신혼", t):
        parts.append("신혼부부")
    if re.search(r"다자녀|다둥이|세쌍둥이|쌍둥이|2자녀\s*이상|셋째", t):
        parts.append("다자녀")
    if re.search(r"초등학생|초등\s*학생|초등\s*1~6|초등\s*저학년|초등학교\s*\d", t):
        parts.append("초등학생")
    elif re.search(r"중\s*•?\s*고등학생|중학생|고등학생|청소년", t):
        parts.append("청소년")
    if re.search(r"대학생", t):
        parts.append("대학생")
    if re.search(r"입학생|신입생|신입", t):
        parts.append("입학생")
    if re.search(r"임산부", t):
        parts.append("임산부")
    if re.search(r"여성", t) and "여성가족" not in t:
        parts.append("여성")
    if re.search(r"남성", t):
        parts.append("남성")
    if re.search(r"구민\s*전체|모든\s*구민|구민이면|주민등록을\s*둔\s*모든\s*주민|모든\s*주민", t):
        parts.append(f"{region} 주민" if region and region not in ("전국",) else "주민")

    out: list[str] = []
    for p in parts:
        if p not in out:
            out.append(p)
    if not out:
        return ""
    return _clip_line(" · ".join(out[:3]), 26)


def _benefit_qual_fallback(target_block: str, target: str) -> str:
    """규칙으로 컷을 못 뽑았으면 지원대상 첫 문장을 짧은 배지로 쓴다."""
    src = str(target_block or "").strip() or _wtxt(target)
    if not src:
        return ""
    first = src.split("\n")[0].strip()
    if re.match(r"^(?:기\s*간|제\s*\d+\s*조|사업\s*기간)", first):
        return ""
    first = re.split(r"[※*]| - |\. |。", first)[0].strip()
    first = re.sub(r"^(?:지원\s*대상|대상|신청\s*대상|지원\s*자격|신청\s*자격)\s*[:：]?\s*", "", first)
    if len(first) < 2:
        return ""
    return _clip_line(first, 18)


def benefit_life_tags(text: str) -> list[str]:
    out = [name for name, rx in _BENEFIT_LIFE_RULES if rx.search(text)]
    return out or ["전체"]


def benefit_cond_tags(text: str) -> list[str]:
    t = _strip_exclusion(text)
    out = [name for name, rx in _BENEFIT_COND_RULES if rx.search(t)]
    if "취약계층" not in out and "무주택" not in out:
        out.insert(0, "누구나")
    return out or ["누구나"]


def benefit_apply_tags(item: dict) -> list[str]:
    m = _wtxt(item.get("apply_method"))
    d = _wtxt(item.get("신청방법상세"))
    both = m + " " + d
    if "신청 불필요" in m or "신청불필요" in m.replace(" ", ""):
        return ["auto"]
    online = "온라인" in m
    visit = "방문" in m
    if not m:
        online = "온라인" in d or bool(item.get("온라인신청사이트URL"))
        visit = "방문" in d
    if online and visit:
        return ["online", "visit"]
    if online:
        return ["online"]
    if visit:
        return ["visit"]
    if "전화" in both:
        return ["phone"]
    if item.get("온라인신청사이트URL"):
        return ["online"]
    return ["visit"]


def benefit_headline(content_block: str, summary: str) -> str:
    lines = [ln.strip() for ln in str(content_block or "").split("\n") if ln.strip()]
    label_only_rx = re.compile(
        r"^(?:지원|사업|신청|대상|내용|기간|방법|장소|문의|접수|기타|지원\s*자격|신청\s*자격|자격)\s*"
        r"(?:내용|대상|기간|방법|장소|문의|접수|기타|방식|절차|요건)?$"
    )
    meta_rx = re.compile(
        r"^(?:사업|신청|접수|지원|모집|운영|문의|접수처|사업\s*기간|사업기간|신청기간|지원기간|"
        r"지원\s*대상|대상|내용|장소|방법|주관|담당|기관|서비스\s*대상|사업\s*내용|지원\s*자격|신청\s*자격|"
        r"선정\s*기준|자격\s*요건)\s*(?:기간|대상|장소|문의|내용|일시|조건|요건)?\s*[:：]"
    )
    amount_rx = re.compile(rf"{_BENEFIT_NUM}\s*(?:만\s*원|원|%)")
    core_rx = re.compile(_BENEFIT_TOPICS)
    amount_line = ""
    core_line = ""
    first_plain = ""
    for ln in lines[:6]:
        if label_only_rx.match(ln):
            continue
        if meta_rx.match(ln) and not amount_rx.search(ln):
            continue
        if not first_plain:
            first_plain = ln
        if not amount_line and amount_rx.search(ln):
            amount_line = ln
        if not core_line and core_rx.search(ln):
            core_line = ln
    src = amount_line or core_line or first_plain or _wtxt(summary)
    src = re.sub(r"^[가-힣\s·]{1,10}[:：]\s*", "", src)
    src = re.sub(r"^(?:지원\s*내용|사업\s*내용|사업목적|지원\s*금액|지원금액|지원\s*대상)\s*[:：]?\s*", "", src)
    return _clip_line(src, 64)


def benefit_who(target_block: str, target: str) -> str:
    src = str(target_block or "").strip() or _wtxt(target)
    s = " ".join(p.strip() for p in src.split("\n") if p.strip())
    s = re.sub(r"^(?:지원\s*대상|대상)\s*[:：]?\s*", "", s)
    return _clip_line(s, 80) or "지원대상 원문 확인"


def benefit_how(item: dict) -> str:
    parts: list[str] = []
    m = _wtxt(item.get("apply_method"))
    if m:
        parts.append(m)
    period = _wtxt(item.get("period"))
    if period:
        parts.append(period)
    return _clip_line(" · ".join(parts), 60) or "원문에서 확인"


def _norm_benefit_title(title: str) -> str:
    """'서울시 … 지원/사업' 같은 앞뒤 수식어를 걷어낸 비교용 제목.

    '서울형 가사서비스'의 '서울'은 이름의 일부이므로 떼지 않는다.
    """
    s = re.sub(r"[\s\W_]+", "", str(title or ""))
    if s.startswith("서울특별시") and len(s) - 5 >= 4:
        s = s[5:]
    elif s.startswith("서울시") and len(s) - 3 >= 4:
        s = s[3:]
    elif s.startswith("서울") and not s.startswith("서울형") and len(s) - 2 >= 4:
        s = s[2:]
    changed = True
    while changed:
        changed = False
        for suf in ("지원사업", "지원", "사업"):
            if s.endswith(suf) and len(s) - len(suf) >= 4:
                s = s[:-len(suf)]
                changed = True
    return s


def _benefit_titles_same(a: str, b: str) -> bool:
    """정규화한 제목이 같은 사업인지. 부분 문자열(접두)만 좋은 제목은 다른 사업으로 본다.

    (예: '산모·신생아건강관리지원'과 '산모·신생아 건강관리 본인부담금'은 다른 사업)
    """
    return bool(a) and bool(b) and a == b


def _load_benefit_tags(path: Path) -> tuple[dict, dict, set[str]]:
    """docs/data/benefit-tags.json — 혜택 카드 문구·태그 수동 오버라이드."""
    if not path.exists():
        return {}, {}, set()
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}, {}, set()
    if not isinstance(obj, dict):
        return {}, {}, set()
    items = obj.get("items") if isinstance(obj.get("items"), dict) else {}
    umppa = obj.get("umppa") if isinstance(obj.get("umppa"), dict) else {}
    skip = {str(x) for x in (obj.get("skip") or []) if x}
    return items, umppa, skip


def _umppa_override(title: str, umppa_cfg: dict) -> dict | None:
    best_k, best_v = "", None
    for k, v in umppa_cfg.items():
        if k and k in title and len(k) > len(best_k) and isinstance(v, dict):
            best_k, best_v = k, v
    return best_v


def _merge_override(auto: dict, override: dict | None) -> dict:
    if not override:
        return auto
    out = dict(auto)
    for k, v in override.items():
        if v not in (None, "", []):
            out[k] = v
    out["manual"] = True
    return out


def apply_benefit_metadata(notices: list[dict], data_dir: Path) -> int:
    """혜택 카드(gov24 전체 + 탄생육아 몽땅정보통 지원사업)에 benefit 메타를 붙인다."""
    items_cfg, umppa_cfg, skip = _load_benefit_tags(data_dir / BENEFIT_TAGS_FILE)
    umppa_source = "탄생육아 몽땅정보통"

    common_gov24 = [n for n in notices if n["source"] == GOV24_SOURCE and n.get("_bucket_final") == "common"]
    common_norms = [_norm_benefit_title(n["title"]) for n in common_gov24]
    # 수동 큐레이션된 몽땅정보통 항목과 제목이 겹치는 보조금24 공통 항목은 카드 중복이므로 숨긴다.
    curated_umppa_norms = {
        _norm_benefit_title(n["title"]) for n in notices
        if n["source"] == umppa_source and (n.get("subSource") or "") != "공지사항"
        and _umppa_override(n["title"], umppa_cfg)
    }

    count = 0
    for it in notices:
        iid = str(it.get("id") or "")
        src = it.get("source") or ""
        meta: dict | None = None

        if src == GOV24_SOURCE:
            region = (it.get("subSource") or "").split(" · ")[0] or "전국"
            if it.get("_bucket_final") == "common" and any(
                _benefit_titles_same(_norm_benefit_title(it["title"]), cn) for cn in curated_umppa_norms
            ):
                meta = None
            else:
                content_block = it.get("지원내용") or ""
                target_block = it.get("지원대상") or ""
                short_target = it.get("target") or ""
                text_all = " ".join([
                    it.get("title") or "", it.get("summary") or "",
                    content_block.replace("\n", " "), target_block.replace("\n", " "), it.get("지원유형") or "",
                ])
                auto = {
                    "benefitBadge": benefit_money_badge(content_block + " " + (it.get("summary") or ""))
                    or benefit_type_badge(it.get("지원유형") or ""),
                    "qualBadge": benefit_qual_badge(target_block or short_target, region)
                    or _benefit_qual_fallback(target_block, short_target),
                    "headline": benefit_headline(content_block, it.get("summary") or "") or (it.get("summary") or ""),
                    "apply": benefit_apply_tags(it),
                    "life": benefit_life_tags(text_all),
                    "cond": benefit_cond_tags(text_all),
                    "who": benefit_who(target_block, short_target),
                    "how": benefit_how(it),
                    "region": region,
                    "sourceLabel": f"보조금24 · {region}",
                }
                meta = _merge_override(auto, items_cfg.get(iid))

        elif src == umppa_source and (it.get("subSource") or "") != "공지사항":
            title = it.get("title") or ""
            override = _umppa_override(title, umppa_cfg)
            norm = _norm_benefit_title(title)
            if title in skip:
                meta = None
            elif not override and any(_benefit_titles_same(norm, cn) for cn in common_norms):
                meta = None  # 보조금24 공통 항목과 같은 사업이면 보조금24(상세 API 있음) 쪽만 보여준다
            else:
                target_block = it.get("target") or ""
                content = it.get("summary") or ""
                text_all = " ".join([title, content, target_block])
                auto = {
                    "benefitBadge": benefit_money_badge(content + " " + target_block),
                    "qualBadge": benefit_qual_badge(target_block, "서울시") or _benefit_qual_fallback(target_block, ""),
                    "headline": benefit_headline("", content) or title,
                    "apply": benefit_apply_tags(it),
                    "life": benefit_life_tags(text_all),
                    "cond": benefit_cond_tags(text_all),
                    "who": benefit_who(target_block, ""),
                    "how": benefit_how(it),
                    "region": "서울시",
                    "sourceLabel": "탄생육아 몽땅정보통",
                }
                meta = _merge_override(auto, override)

        if meta:
            it["benefit"] = meta
            count += 1
        else:
            it.pop("benefit", None)
    return count


# --------------------------------------------------------------------------
# 7일 배지용 파생 메타 (2026-12-28)
#   · deadline    : period(신청기간) 문자열에서 확실히 파싱되는 "종료 날짜"만 YYYY-MM-DD로 추출.
#                   화면은 오늘(KST) 기준 D-0 ~ D-7 인 항목에만 `마감 D-N` 배지를 붙인다.
#                   상시 신청·예산 소진 시까지·"~" 뒤 날짜 없음·월 단위/반복 표현은 추정하지 않는다.
#   · firstSeenAt : hideDate(보조금24·몽땅정보통 상시) 항목의 최초 발견일. docs/data/first-seen.json에
#                   id → YYYY-MM-DD로 영속 보관하고, 화면은 baselineDate 이후·7일 이내 항목만 NEW로 표시한다.
# --------------------------------------------------------------------------
FIRST_SEEN_FILE = "first-seen.json"
FIRST_SEEN_RETENTION_DAYS = 30   # 현재 데이터에 없는(사라진) 항목의 기록은 30일 뒤 정리
FIRST_SEEN_NOTE = (
    "hideDate(보조금24·몽땅정보통 상시) 항목의 최초 발견일(id → YYYY-MM-DD). "
    "baselineDate와 같은 날짜는 최초 배포 때 기존 항목을 백필한 초기 스냅샷이라 NEW로 표시하지 않는다."
)

_D_Y4 = re.compile(r"(?<![\d.])(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})(?!\d)\s*\.?")
_D_KO_Y = re.compile(r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_D_Y2 = re.compile(r"(?<![\d.])['’]?(\d{2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})(?!\d)\s*\.?")
_D_KO = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_D_MD_DOT = re.compile(r"(?<![\d.])(\d{1,2})\s*\.\s*(\d{1,2})(?!\d)\s*\.?")
_D_MD_SLASH = re.compile(r"(?<![\d/])(\d{1,2})\s*/\s*(\d{1,2})(?![\d/])")
_D_CLAUSE_SPLIT = re.compile(r"[/\n]|\d\s*차|[①②③④]")


def _d_valid(y: int, m: int, d: int) -> bool:
    if not (1 <= m <= 12 and 1 <= d <= 31):
        return False
    try:
        datetime(y, m, d)
        return True
    except ValueError:
        return False


def _d_find_dates(text: str) -> list[tuple[int, int, tuple[int, int, int]]]:
    """연도가 명시된 날짜(2026-01-01 · 2026. 1. 1. · 2026년 1월 1일 · '26. 1. 1.)만 찾는다."""
    out: list[tuple[int, int, tuple[int, int, int]]] = []
    i, n = 0, len(text)
    while i < n:
        hit = False
        for pat, two_digit in ((_D_Y4, False), (_D_KO_Y, False), (_D_Y2, True)):
            m = pat.match(text, i)
            if not m:
                continue
            y, mo, d = int(m.group(1)) + (2000 if two_digit else 0), int(m.group(2)), int(m.group(3))
            if _d_valid(y, mo, d):
                out.append((i, m.end(), (y, mo, d)))
                i = m.end()
                hit = True
                break
        if not hit:
            i += 1
    return out


def _d_parse_at(text: str, default_year: int | None) -> tuple[int, int, int, int] | None:
    """text 맨 앞(공백 허용)에서 날짜 하나를 읽는다. 연도 없는 날짜는 default_year로 채운다."""
    s = text.lstrip(" \t,·")
    lead = len(text) - len(s)
    for pat, two_digit in ((_D_Y4, False), (_D_KO_Y, False), (_D_Y2, True)):
        m = pat.match(s)
        if m:
            y, mo, d = int(m.group(1)) + (2000 if two_digit else 0), int(m.group(2)), int(m.group(3))
            return (y, mo, d, lead + m.end()) if _d_valid(y, mo, d) else None
    if default_year is None:
        return None
    for pat in (_D_KO, _D_MD_SLASH, _D_MD_DOT):
        m = pat.match(s)
        if m:
            mo, d = int(m.group(1)), int(m.group(2))
            return (default_year, mo, d, lead + m.end()) if _d_valid(default_year, mo, d) else None
    return None


def parse_deadline(period: str, default_year: int) -> str:
    """신청기간 문자열에서 종료 날짜(YYYY-MM-DD)를 보수적으로 뽑는다. 애매하면 빈 문자열."""
    if not period or not re.search(r"\d", str(period)):
        return ""
    s = str(period).replace("∼", "~").replace("〜", "~")
    cands: list[datetime] = []
    for m in re.finditer("~", s):
        left_chunk = _D_CLAUSE_SPLIT.split(s[:m.start()])[-1]
        right_chunk = _D_CLAUSE_SPLIT.split(s[m.end():])[0]
        left_dates = _d_find_dates(left_chunk)
        if not left_dates:
            continue  # 시작 날짜를 확정할 수 없으면(공고일 등) 추정하지 않는다
        ly, lm, ld = left_dates[-1][2]
        parsed = _d_parse_at(right_chunk, ly)
        if not parsed:
            continue  # '~ 예산 소진 시까지'처럼 종료 날짜가 없는 범위
        y, mo, d, _end = parsed
        has_year = bool(re.match(
            r"[ \t,·]*(?:20\d{2}\s*년|20\d{2}\s*[.\-/]|['’]?\d{2}\s*\.\s*\d{1,2}\s*\.\s*\d{1,2})",
            right_chunk,
        ))
        if not has_year and (mo, d) < (lm, ld):
            y += 1  # 12월 ~ 1월처럼 해를 넘는 범위
        if _d_valid(y, mo, d):
            cands.append(datetime(y, mo, d))
    if not cands and "~" not in s and "까지" in s:
        for ks in [m.start() for m in re.finditer("까지", s)]:
            ds = _d_find_dates(s[:ks])
            if ds:
                y, mo, d = ds[-1][2]
                if _d_valid(y, mo, d):
                    cands.append(datetime(y, mo, d))
    return max(cands).strftime("%Y-%m-%d") if cands else ""


def apply_deadlines(notices: list[dict], default_year: int | None = None) -> int:
    """period가 있는 모든 항목에 deadline(명확한 종료 날짜)을 붙인다. 없으면 키를 지운다."""
    year = default_year or datetime.now(KST).year
    count = 0
    for n in notices:
        dl = parse_deadline(n.get("period") or "", year)
        if dl:
            n["deadline"] = dl
            count += 1
        else:
            n.pop("deadline", None)
    return count


def _read_first_seen(path: Path) -> dict:
    if path.exists():
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        except Exception:  # noqa: BLE001
            pass
    return {}


def apply_first_seen(notices: list[dict], path: Path, today: str) -> dict:
    """hideDate 항목의 최초 발견일을 영속 파일에 기록하고 각 항목에 firstSeenAt을 붙인다.

    파일이 없으면 오늘을 baselineDate로 두고 현재 hideDate 항목 전부를 백필한다(→ 전부 NEW로 뜨지 않음).
    """
    payload = _read_first_seen(path)
    seen = {str(k): str(v) for k, v in (payload.get("seen") or {}).items() if k and v}
    baseline = str(payload.get("baselineDate") or today)
    added = 0
    present: set[str] = set()
    for n in notices:
        if not n.get("hideDate"):
            n.pop("firstSeenAt", None)
            continue
        iid = str(n.get("id") or "")
        if not iid:
            continue
        present.add(iid)
        d = seen.get(iid)
        if not d:
            d = today
            seen[iid] = d
            added += 1
        n["firstSeenAt"] = d
    cutoff = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=FIRST_SEEN_RETENTION_DAYS)).strftime("%Y-%m-%d")
    seen = {k: v for k, v in seen.items() if k in present or v >= cutoff}
    out = {
        "updatedAt": today,
        "baselineDate": baseline,
        "note": FIRST_SEEN_NOTE,
        "seen": dict(sorted(seen.items())),
    }
    _write_json(path, out)
    return {"added": added, "total": len(seen), "baselineDate": baseline}


def reapply_saved_metadata(data_dir: Path, today: str | None = None) -> dict:
    """크롤링 없이 저장된 docs/data JSON에 파생 메타(마감일·최초발견일·수동 문구)만 다시 적용한다."""
    today = today or datetime.now(KST).strftime("%Y-%m-%d")
    items_cfg, umppa_cfg, _skip = _load_benefit_tags(data_dir / BENEFIT_TAGS_FILE)
    targets: list[tuple[Path, dict]] = []
    common_path = data_dir / "common.json"
    if common_path.exists():
        targets.append((common_path, json.loads(common_path.read_text(encoding="utf-8"))))
    districts_dir = data_dir / "districts"
    for p in sorted(districts_dir.glob("*.json")):
        targets.append((p, json.loads(p.read_text(encoding="utf-8"))))
    all_notices: list[dict] = []
    for _p, payload in targets:
        all_notices.extend(payload.get("notices") or [])
    deadline_count = apply_deadlines(all_notices)
    fs = apply_first_seen(all_notices, data_dir / FIRST_SEEN_FILE, today)
    override_count = 0
    for n in all_notices:
        if not isinstance(n.get("benefit"), dict):
            continue
        if n.get("source") == GOV24_SOURCE:
            ov = items_cfg.get(str(n.get("id") or ""))
        elif n.get("source") == "탄생육아 몽땅정보통":
            ov = _umppa_override(n.get("title") or "", umppa_cfg)
        else:
            ov = None
        if ov:
            n["benefit"] = _merge_override(n["benefit"], ov)
            override_count += 1
    for p, payload in targets:
        _write_json(p, payload)
    index_path = data_dir / "districts-index.json"
    if index_path.exists():
        idx = json.loads(index_path.read_text(encoding="utf-8"))
        idx["firstSeenBaseline"] = fs["baselineDate"]
        _write_json(index_path, idx)
    return {
        "notices": len(all_notices), "deadline": deadline_count, "overrides": override_count,
        "firstSeenAdded": fs["added"], "firstSeenTotal": fs["total"], "baselineDate": fs["baselineDate"],
    }


# --------------------------------------------------------------------------
# 서울 열린데이터광장 Open API (자치구 구청·보건소·육아종합지원센터)
# --------------------------------------------------------------------------
SEOUL_OPENAPI_CFG_PATH = Path(__file__).resolve().parent / "seoul_openapi.json"
SEOUL_OPENAPI_URL = "http://openapi.seoul.go.kr:8088/{key}/json/{service}/{start}/{end}/"


def _strip_html(text) -> str:
    """API 본문(HTML 조각)에서 태그를 걷어내고 한 줄 텍스트로 정리한다."""
    if text is None:
        return ""
    s = str(text)
    if "<" in s and ">" in s:
        try:
            s = BeautifulSoup(s, "lxml").get_text(" ", strip=True)
        except Exception:  # noqa: BLE001
            s = re.sub(r"<[^>]+>", " ", s)
    return clean(html_unescape(s))


def _api_date(value) -> str:
    """'2026.10.23' · '20261022110729' · '2026-10-22 10:00' 등에서 YYYY-MM-DD만 뽑는다."""
    s = str(value or "").strip()
    m = re.search(r"(20\d{2})\D?(\d{1,2})\D?(\d{1,2})", s)
    if not m:
        return ""
    y, mo, d = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def _api_raw_id(value) -> str:
    s = str(value if value is not None else "").strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    return s


def _seoul_api_get(key: str, service: str, start: int, end: int) -> dict | None:
    """서울 열린데이터광장 Open API 한 쪽을 가져온다.

    인증키가 URL 경로에 들어가므로 예외 원문·요청 URL을 절대 출력하지 않는다(형식 이름만 남김).
    """
    url = SEOUL_OPENAPI_URL.format(key=key, service=service, start=start, end=end)
    for attempt in range(2):
        try:
            r = requests.get(url, timeout=30)
            if r.status_code == 200:
                payload = r.json()
                if isinstance(payload, dict):
                    return payload
                print(f"    [warn] 서울 열린데이터광장 {service}: 예상 밖 응답 형식")
                return None
            print(f"    [warn] 서울 열린데이터광장 {service}: HTTP {r.status_code}")
        except Exception as e:  # noqa: BLE001
            print(f"    [warn] 서울 열린데이터광장 {service}: {type(e).__name__}")
        if attempt == 0:
            time.sleep(0.8)
    return None


def _seoul_api_rows(payload: dict, service: str) -> tuple[list[dict], int, str]:
    body = payload.get(service)
    if not isinstance(body, dict):
        res = payload.get("RESULT") if isinstance(payload.get("RESULT"), dict) else {}
        return [], 0, str(res.get("CODE") or "NO_DATA")
    rows = body.get("row") if isinstance(body.get("row"), list) else []
    res = body.get("RESULT") if isinstance(body.get("RESULT"), dict) else {}
    try:
        total = int(body.get("list_total_count") or 0)
    except (TypeError, ValueError):
        total = 0
    return rows, total, str(res.get("CODE") or "")


def _mark_seoul_services_failed(only: list[str] | None, reason: str) -> None:
    """서울 Open API를 호출하지 못했을 때(인증키 없음 등) 대상 서비스를 실패로 표시한다."""
    try:
        cfg = json.loads(SEOUL_OPENAPI_CFG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    for svc in cfg.get("services", []):
        name = svc.get("service") or ""
        if not name:
            continue
        if only is not None:
            if name not in only:
                continue
        elif not svc.get("collect"):
            continue
        mark_failed(f"seoulapi:{name}", f"{svc.get('source')}({name})", reason)


_DONG_RE = re.compile(r"([가-힣]{1,4}\d?(?:가)?동)(?![가-힣])")
_EXCLUDE_CACHE: dict[tuple[str, ...], list[re.Pattern]] = {}


def _dong_name(text: str) -> str:
    """'권경미, 목1동' · '목3동주민센터, 목3동' 같은 부서 표기에서 동 이름만 뽑는다(사람 이름은 쓰지 않는다)."""
    s = clean(text)
    if not s:
        return ""
    tail = s.split(",")[-1].strip()
    m = _DONG_RE.search(tail) or _DONG_RE.search(s)
    return m.group(1) if m else ""


def _exclude_patterns(patterns) -> list[re.Pattern]:
    key = tuple(p for p in (patterns or []) if p)
    if key not in _EXCLUDE_CACHE:
        _EXCLUDE_CACHE[key] = [re.compile(p) for p in key]
    return _EXCLUDE_CACHE[key]


def _api_excluded(title: str, patterns) -> bool:
    return any(p.search(title) for p in _exclude_patterns(patterns))


def _api_period(row: dict, spec: dict | None) -> str:
    """강좌·행사처럼 시작·종료 날짜 필드가 따로 있으면 'YYYY-MM-DD ~ YYYY-MM-DD'로 묶는다."""
    if not spec:
        return ""
    start = _api_date(row.get(spec.get("start") or ""))
    end = _api_date(row.get(spec.get("end") or ""))
    if start and end and start != end:
        return f"{start} ~ {end}"
    return start or end


def collect_seoul_openapi(only: list[str] | None = None) -> list[dict]:
    """서울 열린데이터광장 Open API — scripts/seoul_openapi.json에 전수 조사·등록한 서비스.

    SEOUL_DATA_KEY 환경변수가 있을 때만 호출한다(없으면 조용히 건너뛰고 직전 데이터를 유지한다).
    기본은 collect=true(샘플 응답으로 최신 글이 확인된 서비스)만 돌고, 180일 필터·중복 제거는 main에서 한다.
    요청 실패·오류 코드·예상 밖 응답이면 그 서비스를 실패로 표시해 main에서 직전 데이터로 폴백한다.
    """
    key = os.environ.get("SEOUL_DATA_KEY", "").strip()
    if not key:
        print("  [info] SEOUL_DATA_KEY 없음 — 서울 열린데이터광장 Open API 건너뜀")
        _mark_seoul_services_failed(only, "인증키 없음")
        return []
    cfg = json.loads(SEOUL_OPENAPI_CFG_PATH.read_text(encoding="utf-8"))
    page_size = int(cfg.get("pageSize") or 30)
    max_pages = int(cfg.get("maxPages") or 3)
    cutoff = window_cutoff()
    out: list[dict] = []
    called = 0
    skipped_noise = 0
    for svc in cfg.get("services", []):
        name = svc.get("service") or ""
        if not name:
            continue
        if only is not None:
            if name not in only:
                continue
        elif not svc.get("collect"):
            continue
        fmap = svc.get("fields") or {}
        district = svc.get("district") or ""
        if not fmap.get("title") or not fmap.get("date") or district not in DISTRICT_BY_SLUG:
            continue
        if not (fmap.get("url") or svc.get("urlTemplate") or svc.get("fallbackUrl") or svc.get("dongUrls")):
            continue
        called += 1
        got = 0
        failed = False
        fail_reason = ""
        for page in range(max_pages):
            start = page * page_size + 1
            payload = _seoul_api_get(key, name, start, start + page_size - 1)
            if payload is None:
                failed = True
                fail_reason = "요청 실패"
                break
            rows, total, code = _seoul_api_rows(payload, name)
            if not rows:
                if page == 0 and code not in ("INFO-000", "INFO-200"):
                    # INFO-000/INFO-200(데이터 없음)은 정상 0건, 그 외 코드·빈 코드는 비정상 응답
                    print(f"    [warn] 서울 열린데이터광장 {svc.get('source')}({name}): {code or 'NO_DATA'}")
                    failed = True
                    fail_reason = f"응답 {code or 'NO_DATA'}"
                break
            oldest = "9999-99-99"
            for row in rows:
                if not isinstance(row, dict):
                    continue
                title = _strip_html(row.get(fmap["title"]))
                date = _api_date(row.get(fmap["date"]))
                if not title or not date:
                    continue
                if _api_excluded(title, svc.get("excludePatterns")):
                    # 동 주민센터 피드의 통장 모집·주민등록 최고공고 같은 행정 공고만 걸러낸다.
                    skipped_noise += 1
                    continue
                if date < oldest:
                    oldest = date
                if date < cutoff:
                    continue
                dong = clean(str(svc.get("dong") or ""))
                if svc.get("dongField"):
                    dong = _dong_name(str(row.get(svc["dongField"]) or "")) or dong
                raw_id = _api_raw_id(row.get(fmap.get("id"))) if fmap.get("id") else ""
                if not raw_id:
                    raw_id = hashlib.sha1(f"{title}|{date}".encode()).hexdigest()[:10]
                url = ""
                if fmap.get("url"):
                    u = str(row.get(fmap["url"]) or "").strip()
                    if u.startswith("http"):
                        url = re.sub(r":(80|443)(?=/)", "", u)
                if not url and svc.get("urlTemplate"):
                    url = svc["urlTemplate"].format(id=raw_id)
                if not url:
                    url = (svc.get("dongUrls") or {}).get(dong, "") or svc.get("fallbackUrl") or ""
                if not url.startswith("http"):
                    continue
                body_text = _strip_html(row.get(fmap["body"])) if fmap.get("body") else ""
                summary = make_summary(body_text) if body_text else ""
                sub_source = dong or svc.get("subSource") or "공지사항"
                item: dict = {
                    "id": f"seoulapi-{name.lower()}-{raw_id}",
                    "title": title,
                    "source": svc["source"],
                    "subSource": sub_source,
                    "category": classify(title, svc["source"], sub_source, summary),
                    "publishedAt": date,
                    "url": url,
                    "summary": summary,
                    "office": svc["source"],
                    "agencyId": svc.get("agencyId"),
                    "_district": district,
                    "_via": "seoulapi",
                }
                period = _api_period(row, svc.get("periodFields"))
                if period:
                    item["period"] = period
                dept = clean(str(row.get(fmap.get("dept")) or "")) if fmap.get("dept") else ""
                if dept and dept not in svc["source"] and svc.get("target") != "dong":
                    item["office"] = f"{svc['source']} {dept}"
                if fmap.get("views"):
                    v = _gov24_views(row.get(fmap.get("views")))
                    if v:
                        item["rank"] = min(v, 999_999)
                out.append(item)
                got += 1
            if oldest < cutoff or (total and start + page_size - 1 >= total):
                break
        if failed:
            mark_failed(f"seoulapi:{name}", f"{svc.get('source')}({name})", fail_reason)
        tail = " [실패 → 직전 데이터 유지]" if failed else ""
        label = " ".join(x for x in (svc.get("source"), svc.get("dong") or svc.get("subSource")) if x)
        print(f"    · {label} ({name}): {got}건{tail}")
    print(f"    서울 열린데이터광장: 서비스 {called}개 호출 → 최근 {WINDOW_DAYS}일 {len(out)}건"
          + (f" (동 주민센터 행정 공고 {skipped_noise}건 제외)" if skipped_noise else ""))
    return out


def collect_eunpyeong_datagokr() -> list[dict]:
    """공공데이터포털 15128306(은평구청 홈페이지 고시공고 게시판 목록) 연계 확인.

    15128306은 API 유형이 LINK(외부 Open API 연결)라 실제 호출 주소는 서울 열린데이터광장
    openapi.seoul.go.kr:8088의 EminwonPblanc 서비스이고, 필요한 인증키도 data.seoul.go.kr 키(SEOUL_DATA_KEY)다.
    (공공데이터포털 활용신청은 자동승인·무료지만 LINK형이라 DATA_GO_KR_KEY는 호출에 쓰이지 않는다.)
    DATA_GO_KR_KEY·SEOUL_DATA_KEY가 모두 있을 때만 수집하고, 없으면 조용히 건너뛴다.
    """
    if not os.environ.get("DATA_GO_KR_KEY", "").strip():
        print("  [info] DATA_GO_KR_KEY 없음 — 은평구청 data.go.kr 15128306 연결 확인 건너뜀")
        return []
    if not os.environ.get("SEOUL_DATA_KEY", "").strip():
        print("  [info] 은평구청 data.go.kr 15128306은 LINK형(EminwonPblanc) — 필요한 키는 SEOUL_DATA_KEY라 건너뜀")
        return []
    cfg = json.loads(SEOUL_OPENAPI_CFG_PATH.read_text(encoding="utf-8"))
    link = (cfg.get("datagokr_links") or {}).get("eunpyeong_gosi") or {}
    if not link.get("collect"):
        print("  [info] 은평구청 고시공고(EminwonPblanc)는 샘플 확인 결과 최신 글이 2022년이라 기본 비활성")
        return []
    return collect_seoul_openapi(only=[link.get("service") or "EminwonPblanc"])


# --------------------------------------------------------------------------
# 메인
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# 자치구별 기관(관공서) 설정
# --------------------------------------------------------------------------
COMMON_AGENCY_IDS = ["seoul-city-hall", "umppa-portal", "gov24-portal"]
GANGNAM_AGENCY_IDS = [
    "gangnam-gu-office", "gangnam-health-center",
    "gaepo1-dong", "gaepo2-dong", "gaepo3-dong", "gaepo4-dong",
    "gangnam-childcare-center", "gangnam-family-center", "gaepo-library",
]
AGENCY_GROUP_BY_ID = {
    "gangnam-health-center": "강남구 보건소",
    "gaepo1-dong": "개포동 주민센터",
    "gaepo2-dong": "개포동 주민센터",
    "gaepo3-dong": "개포동 주민센터",
    "gaepo4-dong": "개포동 주민센터",
    "gangnam-childcare-center": "강남구육아종합지원센터",
    "gangnam-family-center": "강남구 가족센터",
    "gaepo-library": "개포도서관",
    "seoul-city-hall": "서울시",
    "umppa-portal": "탄생육아 몽땅정보통",
    "gov24-portal": "보조금24",
}
DETAIL_FIELDS = [
    "summary", "office", "apply_place", "apply_url", "apply_method", "target", "period",
    "지원내용", "지원대상", "선정기준", "구비서류", "문의처", "접수기관명", "온라인신청사이트URL", "지원유형",
    "신청방법상세", "benefit",
]


def _assign_pin_layout(agencies: list[dict], center: dict | None) -> None:
    """같은 건물에 있는 기관 핀은 좌우/아래로 살짝 벌리고, 라벨은 서로 반대 방향으로 둔다."""
    placed = [a for a in agencies if a.get("lat") is not None and a.get("lng") is not None]
    used: set[str] = set()
    clusters: list[list[dict]] = []
    for a in placed:
        if a["id"] in used:
            continue
        cluster = [a]
        used.add(a["id"])
        for b in placed:
            if b["id"] in used:
                continue
            if abs(a["lat"] - b["lat"]) < 0.0008 and abs(a["lng"] - b["lng"]) < 0.0008:
                cluster.append(b)
                used.add(b["id"])
        clusters.append(cluster)
    for cl in clusters:
        if len(cl) == 1:
            a = cl[0]
            if center and a is not placed[0]:
                # 구청(지도 중심)에서 먼 쪽이 아니라 가운데 쪽으로 라벨을 붙여 화면 가장자리에서 잘리지 않게 한다.
                dx = (a.get("lng") or 0) - center["lng"]
                dy = (a.get("lat") or 0) - center["lat"]
                if abs(dx) >= abs(dy):
                    pos = "right" if dx < 0 else "left"
                else:
                    pos = "top" if dy < 0 else "bottom"
            else:
                pos = "right"
            a["labelPos"] = pos
            a["labelPosMobile"] = pos
        elif len(cl) == 2:
            for a, (off, pos) in zip(cl, [("left", "left"), ("right", "right")]):
                a["offset"] = off
                a["labelPos"] = pos
                a["labelPosMobile"] = pos
        else:
            for a, (off, pos) in zip(cl[:3], [("left", "left"), ("right", "right"), ("down", "bottom")]):
                a["offset"] = off
                a["labelPos"] = pos
                a["labelPosMobile"] = pos


def _make_agency(aid: str, name: str, short: str, group: str, match_source: str,
                 rec: dict, tone: str, district: str) -> dict:
    a: dict = {
        "id": aid,
        "name": name,
        "shortName": short,
        "group": group,
        "match": {"source": match_source},
        "address": rec.get("address", ""),
        "lat": rec.get("lat"),
        "lng": rec.get("lng"),
        "tone": tone,
        "district": district,
    }
    for k in ("phone", "website", "mapUrl", "googleMapsUrl", "note"):
        if rec.get(k):
            a[k] = rec[k]
    return a


def build_agency_sets(data_dir: Path) -> tuple[list[dict], dict[str, list[dict]], dict]:
    """공통·강남(기존 정밀 핀 유지)·나머지 24개 자치구 기관 목록을 만든다."""
    old_path = data_dir / "agencies.json"
    old_agencies: list[dict] = []
    if old_path.exists():
        try:
            old_obj = json.loads(old_path.read_text(encoding="utf-8"))
            old_agencies = old_obj.get("agencies", []) if isinstance(old_obj, dict) else old_obj
        except Exception:  # noqa: BLE001
            old_agencies = []
    old_by_id = {a.get("id"): a for a in old_agencies if isinstance(a, dict)}

    common_agencies: list[dict] = []
    for aid in COMMON_AGENCY_IDS:
        base = dict(old_by_id.get(aid) or {"id": aid})
        base["group"] = AGENCY_GROUP_BY_ID.get(aid, base.get("group"))
        base["district"] = "common"
        if "match" not in base:
            base["match"] = {"source": base["group"]}
        common_agencies.append(base)

    per_district: dict[str, list[dict]] = {}
    gangnam_agencies: list[dict] = []
    for aid in GANGNAM_AGENCY_IDS:
        base = dict(old_by_id.get(aid) or {"id": aid})
        base["group"] = AGENCY_GROUP_BY_ID.get(aid, base.get("group"))
        base["district"] = "gangnam"
        if "match" not in base:
            base["match"] = {"source": base["group"]}
        if aid == "gangnam-health-center":
            # PC 지도 왼쪽 가장자리에서 '보건소' 라벨이 잘리지 않게 위쪽에 붙인다(모바일은 기존 왼쪽 유지).
            base["labelPos"] = "top"
            base["labelPosMobile"] = base.get("labelPosMobile") or "left"
        gangnam_agencies.append(base)
    per_district["gangnam"] = gangnam_agencies

    for d in SEOUL_DISTRICTS:
        slug, gun = d["slug"], d["name"]
        if slug == "gangnam":
            continue
        off, hea, ch = d["office"], d["health"], d.get("childcare")
        ags: list[dict] = []
        if off:
            ags.append(_make_agency(f"{slug}-gu-office", f"{gun}청", f"{gun}청", f"{gun}청",
                                    f"{gun}청", off, "gangnam", slug))
        if hea:
            ags.append(_make_agency(f"{slug}-health-center", f"{gun} 보건소", "보건소", f"{gun} 보건소",
                                    f"{gun} 보건소", hea, "health", slug))
        if ch:
            ags.append(_make_agency(f"{slug}-childcare-center", f"{gun}육아종합지원센터", "육아지원센터",
                                    f"{gun}육아종합지원센터", f"{gun}육아종합지원센터", ch, "child", slug))
        for a in ags:
            if "match" in a and a["match"].get("source") is None:
                a["match"] = {"source": a["group"]}
        _assign_pin_layout(ags, {"lat": off["lat"], "lng": off["lng"]} if off else None)
        per_district[slug] = ags

    return common_agencies, per_district, {"old_by_id": old_by_id}


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def write_sitemap(path: Path, lastmod: str, districts: list[dict]) -> int:
    """docs/sitemap.xml — 홈 1개 + 서울 25개 자치구 ?district={slug} 25개 + sources.html 1개(총 27)."""
    rows: list[tuple[str, str]] = [(f"{SITE_URL}/", "1.0")]
    for d in districts:
        slug = (d.get("slug") or "").strip()
        if slug:
            rows.append((f"{SITE_URL}/?district={slug}", "0.8"))
    rows.append((f"{SITE_URL}/sources.html", "0.6"))
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, prio in rows:
        lines += [
            "  <url>",
            f"    <loc>{escape(loc)}</loc>",
            f"    <lastmod>{escape(lastmod)}</lastmod>",
            "    <changefreq>daily</changefreq>",
            f"    <priority>{prio}</priority>",
            "  </url>",
        ]
    lines.append("</urlset>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(rows)


# --------------------------------------------------------------------------
# 메인
# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="서울 25개 구 우리 동네 지원금·혜택·행사 데이터 수집")
    ap.add_argument("--data-dir", default=str(DATA_DIR), help="출력 docs/data 디렉터리")
    ap.add_argument("--skip-detail", action="store_true", help="상세 본문 요약 생략")
    ap.add_argument("--refresh-detail", action="store_true", help="기존 항목도 상세 본문을 다시 조회")
    ap.add_argument("--reapply-meta", action="store_true",
                    help="크롤링 없이 저장된 docs/data JSON에 마감일·최초발견일·수동 문구만 다시 적용")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    if args.reapply_meta:
        res = reapply_saved_metadata(data_dir)
        print("[reapply-meta] " + json.dumps(res, ensure_ascii=False))
        return 0

    global BASELINE
    reset_failed()
    BASELINE = load_baseline(data_dir)
    if args.refresh_detail:
        BASELINE = {}
        BASELINE_BUCKET.clear()
    print(f"[collect] 기존 항목 {len(BASELINE)}건을 기준선으로 불러왔습니다")

    started = datetime.now(KST)
    print(f"[collect] 시작 {started.isoformat(timespec='seconds')}")

    all_items: list[dict] = []

    def add(items: list[dict], bucket: str | None = None, district: str | None = None) -> None:
        for it in items:
            if district:
                it["_district"] = district
            if bucket:
                it["_bucket"] = bucket
            all_items.append(it)

    print("  · 강남구청 공지사항 (RSS + 게시판)")
    try:
        add(collect_gangnam_board("B_000001", "ID05_040101", "공지사항", pages=1, skip_detail=args.skip_detail), "gangnam")
    except Exception as e:  # noqa: BLE001
        mark_failed("gangnam:notice", "강남구청 공지사항", type(e).__name__)
        print(f"    [error] 강남구청 공지사항: {e}")

    print("  · 강남구청 행사 (RSS + 게시판)")
    try:
        add(collect_gangnam_board("B_000045", "ID05_040103", "행사안내", pages=1, skip_detail=args.skip_detail), "gangnam")
    except Exception as e:  # noqa: BLE001
        mark_failed("gangnam:event", "강남구청 행사", type(e).__name__)
        print(f"    [error] 강남구청 행사: {e}")

    print("  · 강남구 보건소 공지사항")
    try:
        add(collect_health_center(pages=2, skip_detail=args.skip_detail), "gangnam")
    except Exception as e:  # noqa: BLE001
        mark_failed("gangnam:health", "강남구 보건소", type(e).__name__)
        print(f"    [error] 강남구 보건소: {e}")

    print("  · 개포1~4동 주민센터 새소식")
    for dong, office, mid in CENTERS:
        try:
            add(collect_center(dong, office, mid, pages=2), "gangnam")
        except Exception as e:  # noqa: BLE001
            gp = "gp" + re.sub(r"\D", "", dong)
            mark_failed(f"center:{gp}", f"{dong} 주민센터", type(e).__name__)
            print(f"    [error] {dong}: {e}")

    print("  · 서울시 분야별새소식")
    try:
        add(collect_seoul(max_pages=4, skip_detail=args.skip_detail), "common")
    except Exception as e:  # noqa: BLE001
        mark_failed("seoul", "서울시", type(e).__name__)
        print(f"    [error] 서울시: {e}")

    print("  · 서울 24개 자치구 구청·보건소 공식 게시판")
    try:
        add(collect_seoul_district_boards())
    except Exception as e:  # noqa: BLE001
        # 게시판별 실패는 collect_seoul_district_boards 안에서 이미 표시된다.
        print(f"    [error] 자치구 게시판: {type(e).__name__}: {e}")

    print("  · 서울 열린데이터광장 Open API (은평·영등포·용산·양천·관악·노원 등)")
    try:
        add(collect_seoul_openapi())
    except Exception as e:  # noqa: BLE001
        # 예외 원문에는 요청 URL(인증키 포함)이 들어갈 수 있어 형식 이름만 남긴다.
        print(f"    [error] 서울 열린데이터광장: {type(e).__name__}")
        _mark_seoul_services_failed(None, type(e).__name__)

    print("  · 은평구청 data.go.kr 15128306 연계 (EminwonPblanc)")
    try:
        add(collect_eunpyeong_datagokr())
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 은평구청 data.go.kr 연계: {type(e).__name__}")

    print("  · 강남구 가족센터 (공지사항·프로그램 안내)")
    try:
        add(collect_family_center(skip_detail=args.skip_detail), "gangnam")
    except Exception as e:  # noqa: BLE001
        mark_failed("family:notice", "강남구 가족센터 공지사항", type(e).__name__)
        mark_failed("family:program", "강남구 가족센터 프로그램", type(e).__name__)
        print(f"    [error] 강남구 가족센터: {e}")

    libraries = load_seoul_libraries()
    print(f"  · 서울시교육청 도서관·평생학습관 공지사항 {len(libraries)}곳")
    for lib in libraries:
        unit = _library_unit(lib)
        try:
            if lib["host"] == "gplib":
                # 개포도서관은 기존 수집 함수·id 규칙(gaepo-lib-)을 그대로 쓴다.
                got = collect_gaepo_library(skip_detail=args.skip_detail)
            else:
                got = collect_library(lib, skip_detail=args.skip_detail)
        except Exception as e:  # noqa: BLE001
            mark_failed(unit, lib["name"], type(e).__name__)
            print(f"    [error] {lib['name']}: {type(e).__name__}")
            continue
        add(got, lib.get("district") or None)
        print(f"    · {lib['name']}: {len(got)}건")

    print("  · 서울시 육아종합지원센터 문화행사 통합 게시판 (25개 자치구 전체)")
    try:
        add(collect_childcare_centers(skip_detail=args.skip_detail))
    except Exception as e:  # noqa: BLE001
        mark_failed("childcare", "육아종합지원센터", type(e).__name__)
        print(f"    [error] 육아종합지원센터: {e}")

    print("  · 탄생육아 몽땅정보통 (공지사항·지원사업)")
    try:
        add(collect_umppa_notices(skip_detail=args.skip_detail), "common")
    except Exception as e:  # noqa: BLE001
        mark_failed("umppa:notices", "탄생육아 몽땅정보통 공지사항", type(e).__name__)
        print(f"    [error] 몽땅정보통 공지: {e}")
    try:
        add(collect_umppa_programs(skip_detail=args.skip_detail), "common")
    except Exception as e:  # noqa: BLE001
        mark_failed("umppa:programs", "탄생육아 몽땅정보통 지원사업", type(e).__name__)
        print(f"    [error] 몽땅정보통 지원사업: {e}")

    print("  · 보조금24 Open API (서울 25개 자치구·서울시·전국)")
    try:
        gov24_items = collect_datagokr_benefits()
        if gov24_items:
            # serviceDetail 상세(지원내용·구비서류·문의처 등)를 증분 캐시로 보강한다(실패해도 수집은 계속).
            try:
                attach_gov24_details(gov24_items, data_dir)
            except Exception as e:  # noqa: BLE001
                print(f"    [warn] 보조금24 상세 보강 오류: {type(e).__name__}")
        add(gov24_items)
    except Exception as e:  # noqa: BLE001
        # 예외 원문에는 요청 URL(인증키 포함)이 들어갈 수 있어 형식 이름만 남긴다.
        mark_failed("gov24", "보조금24", type(e).__name__)
        print(f"    [error] 보조금24: {type(e).__name__}")

    # 0) 수집에 실패한 기관·게시판·API 서비스는 직전 커밋 데이터(기준선)의 항목을 그대로 되살린다.
    #    실패 표시가 없는 소스는 정상 수집 결과(180일 초과 제외 포함)를 그대로 반영한다.
    cutoff = datetime.now(KST) - timedelta(days=WINDOW_DAYS)
    cutoff_s = cutoff.strftime("%Y-%m-%d")
    apply_fallback(all_items, BASELINE, BASELINE_BUCKET, FAILED_UNITS, cutoff_s)

    # 1) 최근 WINDOW_DAYS일 이내 게시물만 남긴다(오래된 행사·공지 제외)
    all_items, dropped_old = filter_window(all_items, cutoff_s)

    # 2) 같은 글이 구청 공지와 보건소 공지에 함께 올라오는 경우
    #    제목이 같으면 '{구} 보건소' 표기 1건만 남긴다(강남구 포함 모든 자치구).
    def _norm_title(t: str) -> str:
        return re.sub(r"[\s\W_]+", "", t)

    health_titles_by_gun: dict[str, set[str]] = {}
    for it in all_items:
        if it["source"].endswith(" 보건소"):
            gun = it["source"][: -len(" 보건소")]
            health_titles_by_gun.setdefault(gun, set()).add(_norm_title(it["title"]))
    deduped: list[dict] = []
    dropped_dup = 0
    for it in all_items:
        if it["source"].endswith("구청"):
            gun = it["source"][:-2]
            if _norm_title(it["title"]) in health_titles_by_gun.get(gun, set()):
                dropped_dup += 1
                continue
        deduped.append(it)
    all_items = deduped

    # 2-b) 서울 열린데이터광장 Open API로 들어온 항목이 게시판·다른 소스에서 이미 수집된 같은 글과
    #      겹치면 기존 항목만 남긴다(URL 정규화 또는 (구/버킷, 제목, 날짜) 일치).
    def _norm_url(u: str) -> str:
        try:
            p = urlparse(u)
            host = (p.hostname or "").lower()
            if host.startswith("www."):
                host = host[4:]
            q = "&".join(sorted(f"{k}={v}" for k, vs in parse_qs(p.query).items() for v in vs))
            return f"{host}{p.path.rstrip('/')}" + (f"?{q}" if q else "")
        except Exception:  # noqa: BLE001
            return u

    def _title_key(it: dict) -> tuple[str, str, str]:
        district = it.get("_district") or it.get("_bucket") or ""
        return (district, re.sub(r"[\s\W_]+", "", it["title"]), it["publishedAt"])

    known_urls: set[str] = set()
    known_titles: set[tuple[str, str, str]] = set()
    for it in all_items:
        if it.get("_via") == "seoulapi":
            continue
        known_urls.add(_norm_url(it["url"]))
        known_titles.add(_title_key(it))
    kept: list[dict] = []
    dropped_api_dup = 0
    for it in all_items:
        if it.get("_via") == "seoulapi" and (_norm_url(it["url"]) in known_urls or _title_key(it) in known_titles):
            dropped_api_dup += 1
            continue
        kept.append(it)
    all_items = kept

    # 2-c) 같은 공지를 여러 동 주민센터 게시판에 함께 올린 경우 제목·날짜가 같으면 한 건만 남긴다.
    all_items, dropped_dong_dup = dedupe_shared_dong_notices(all_items)

    # 3) 기준선을 이어 받아 상세 필드 보완 + 내부 키 정리 + 필수 필드 검증
    unique: dict[str, dict] = {}
    for it in all_items:
        for k in ("id", "title", "source", "subSource", "category", "publishedAt", "url"):
            if not it.get(k):
                raise SystemExit(f"필수 필드 누락: {k} / {it}")
        if it["category"] not in CATEGORIES:
            raise SystemExit(f"알 수 없는 분류: {it['category']} / {it['title']}")
        if not it["url"].startswith("http"):
            raise SystemExit(f"잘못된 URL: {it['url']}")

        base = BASELINE.get(it["id"])
        if base and base.get("title") == it["title"] and (
            base.get("publishedAt") == it["publishedAt"] or base.get("hideDate") or it.get("hideDate")
        ):
            if it.get("_reused"):
                for k in DETAIL_FIELDS:
                    if base.get(k):
                        it[k] = base[k]
                    else:
                        it.pop(k, None)
            else:
                for k in DETAIL_FIELDS:
                    if not it.get(k) and base.get(k):
                        it[k] = base[k]
        it.pop("_reused", None)
        it.pop("_via", None)
        it.pop("_gov24mod", None)
        bucket = it.pop("_bucket", None)
        district = it.pop("_district", None)
        it["_bucket_final"] = bucket or district or "gangnam"
        unique[it["id"]] = it

    notices = list(unique.values())

    # 3-b) 혜택 카드 메타(배지·핵심 문구·필터 태그) — benefit-tags.json 오버라이드 우선, 없으면 자동 추출.
    #      보조금24 전체와 탄생육아 몽땅정보통 지원사업만 대상(다른 게시판 공지는 benefit 없음).
    try:
        benefit_count = apply_benefit_metadata(notices, data_dir)
        print(f"    혜택 카드 메타 {benefit_count}건")
    except Exception as e:  # noqa: BLE001
        print(f"    [warn] 혜택 카드 메타 생성 오류: {type(e).__name__}")

    # 3-c) 7일 배지용 파생 메타 — 마감일(period → deadline) · 상시 항목 최초 발견일(first-seen.json → firstSeenAt)
    first_seen_baseline = ""
    try:
        deadline_count = apply_deadlines(notices)
        print(f"    마감일 파싱 {deadline_count}건")
    except Exception as e:  # noqa: BLE001
        print(f"    [warn] 마감일 파싱 오류: {type(e).__name__}")
    try:
        today_s = datetime.now(KST).strftime("%Y-%m-%d")
        fs = apply_first_seen(notices, data_dir / FIRST_SEEN_FILE, today_s)
        first_seen_baseline = fs["baselineDate"]
        print(f"    최초 발견일 {fs['total']}건 (신규 {fs['added']}건 · 기준일 {fs['baselineDate']})")
    except Exception as e:  # noqa: BLE001
        print(f"    [warn] 최초 발견일 기록 오류: {type(e).__name__}")

    # 자치구/common 버킷 분리
    common_items: list[dict] = []
    district_items: dict[str, list[dict]] = {d["slug"]: [] for d in SEOUL_DISTRICTS}
    for it in notices:
        bucket = it.pop("_bucket_final")
        if bucket == "common":
            common_items.append(it)
        elif bucket in district_items:
            district_items[bucket].append(it)
        else:
            print(f"    [warn] 알 수 없는 버킷 {bucket}: {it['id']}")
    common_items = sort_notices(common_items)
    for slug in district_items:
        district_items[slug] = sort_notices(district_items[slug])

    # 4) 기관 목록 만들기 (기존 agencies.json을 먼저 읽어 강남·공통 핀을 그대로 유지)
    common_agencies, per_district_agencies, _meta = build_agency_sets(data_dir)

    finished = datetime.now(KST)
    generated_at = finished.isoformat(timespec="seconds")
    updated_at = finished.strftime("%Y-%m-%d")
    key_configured = bool(os.environ.get("DATA_GO_KR_KEY", "").strip())

    common_summary = summarize_bucket(common_items)
    common_payload = {
        "generatedAt": generated_at,
        "scope": "common",
        "total": len(common_items),
        "sources": common_summary["sources"],
        "categories": CATEGORIES,
        "counts": common_summary["counts"],
        "latest": common_summary["latest"],
        "categoryCounts": common_summary["categoryCounts"],
        "windowDays": WINDOW_DAYS,
        "dataGoKrKeyConfigured": key_configured,
        "agencies": common_agencies,
        "notices": common_items,
    }
    _write_json(data_dir / "common.json", common_payload)

    districts_dir = data_dir / "districts"
    districts_dir.mkdir(parents=True, exist_ok=True)
    index_districts: list[dict] = []
    district_total_sum = 0
    district_counts_own: list[tuple[str, int]] = []
    all_agencies: list[dict] = list(common_agencies)

    for d in SEOUL_DISTRICTS:
        slug, gun, code = d["slug"], d["name"], d["code"]
        items_d = district_items[slug]
        sumry = summarize_bucket(items_d)
        ags = per_district_agencies.get(slug, [])
        all_agencies.extend(ags)

        payload = {
            "generatedAt": generated_at,
            "scope": slug,
            "name": gun,
            "code": code,
            "total": len(items_d),
            "sources": sumry["sources"],
            "categories": CATEGORIES,
            "counts": sumry["counts"],
            "latest": sumry["latest"],
            "categoryCounts": sumry["categoryCounts"],
            "windowDays": WINDOW_DAYS,
            "agencies": ags,
            "notices": items_d,
        }
        _write_json(districts_dir / f"{slug}.json", payload)

        ag_by_id = {a["id"]: a for a in ags}
        office = ag_by_id.get(f"{slug}-gu-office") or ag_by_id.get("gangnam-gu-office") or {}
        health = ag_by_id.get(f"{slug}-health-center") or ag_by_id.get("gangnam-health-center") or {}
        child = ag_by_id.get(f"{slug}-childcare-center") or ag_by_id.get("gangnam-childcare-center") or {}

        def _brief(a: dict) -> dict:
            return {
                "id": a.get("id", ""), "name": a.get("name", ""),
                "address": a.get("address", ""), "lat": a.get("lat"), "lng": a.get("lng"),
            }

        index_districts.append({
            "code": code,
            "slug": slug,
            "name": gun,
            "shortName": gun[:-1] if gun.endswith("구") else gun,
            "center": {"lat": office.get("lat"), "lng": office.get("lng")},
            "office": _brief(office),
            "healthCenter": _brief(health),
            "childcareCenter": _brief(child),
            "counts": {
                "own": len(items_d),
                "common": len(common_items),
                "total": len(items_d) + len(common_items),
                "bySource": sumry["counts"],
                "byCategory": sumry["categoryCounts"],
            },
            "sources": sumry["sources"],
            "latest": max((n["publishedAt"] for n in items_d), default=""),
        })
        district_total_sum += len(items_d)
        district_counts_own.append((gun, len(items_d)))

    seoul_office = next((a for a in common_agencies if a.get("id") == "seoul-city-hall"), {})
    index_payload = {
        "generatedAt": generated_at,
        "updatedAt": updated_at,
        "windowDays": WINDOW_DAYS,
        "districtCount": len(SEOUL_DISTRICTS),
        "firstSeenBaseline": first_seen_baseline,
        "common": {
            "total": len(common_items),
            "counts": common_summary["counts"],
            "categoryCounts": common_summary["categoryCounts"],
            "latest": max((n["publishedAt"] for n in common_items), default=""),
        },
        "seoul": {
            "name": "서울특별시청",
            "lat": seoul_office.get("lat"),
            "lng": seoul_office.get("lng"),
        },
        "districts": index_districts,
    }
    _write_json(data_dir / "districts-index.json", index_payload)
    sitemap_path = data_dir.parent / "sitemap.xml"
    sitemap_count = write_sitemap(sitemap_path, updated_at, index_districts)

    agencies_payload = {
        "updatedAt": updated_at,
        "note": (
            "서울 25개 자치구 구청·보건소·육아종합지원센터와 서울시청·몽땅정보통·보조금24 온라인 포털, "
            "강남구 세부 기관(개포1~4동 주민센터·가족센터·개포도서관)을 담았습니다. "
            "좌표·주소는 scripts/seoul_agencies.json(2026-12-23 maps CLI 조회)과 기존 검증값입니다."
        ),
        "sources": ["Kakao Map (maps CLI)", "Google Maps (maps CLI)", "각 기관 공식 홈페이지"],
        "agencies": all_agencies,
    }
    _write_json(data_dir / "agencies.json", agencies_payload)

    legacy = data_dir / "notices.json"
    if legacy.exists():
        legacy.unlink()

    # 5) 결과 요약
    print("\n=== 서울 25개 자치구 수집 결과 ===")
    for row in index_districts:
        print(f"  - {row['name']}({row['slug']}) 자체 {row['counts']['own']}건 + 공통 {len(common_items)}건 = {row['counts']['total']}건")
    lo = min(district_counts_own, key=lambda x: x[1])
    hi = max(district_counts_own, key=lambda x: x[1])
    print(f"자치구 자체 건수: 최소 {lo[0]} {lo[1]}건 / 최대 {hi[0]} {hi[1]}건 / 합계 {district_total_sum}건")
    print(f"공통(common): {len(common_items)}건 {common_summary['counts']}")
    print(f"최근 {WINDOW_DAYS}일 이전 게시물 제외 {dropped_old}건, 보건소↔구청 중복 정리 {dropped_dup}건, 서울 Open API 중복 정리 {dropped_api_dup}건, 동 주민센터 공유 공고 중복 {dropped_dong_dup}건")
    print(f"기관 {len(all_agencies)}곳 · 파일 {len(index_districts)}개 자치구 + common.json + districts-index.json → {data_dir}")
    print(f"sitemap.xml URL {sitemap_count}개 (홈 1 + 자치구 {len(index_districts)} + sources 1) → {sitemap_path}")

    # 강남 기존 정밀 소스 보존 확인
    gangnam_items = district_items.get("gangnam", [])
    g_counts = summarize_bucket(gangnam_items)["counts"]
    print(f"강남구 자체 소스: {g_counts}")

    backup_note = ""
    if not key_configured:
        backup_note = " (DATA_GO_KR_KEY 없음 — 보조금24는 기존 데이터 유지 확인 필요)"
    print(f"보조금24 인증키 설정: {key_configured}{backup_note}")
    seoul_api_key = bool(os.environ.get("SEOUL_DATA_KEY", "").strip())
    print(f"서울 열린데이터광장 인증키 설정: {seoul_api_key}" + ("" if seoul_api_key else " (SEOUL_DATA_KEY 없음 — 은평·영등포 등 자치구 API 단계 건너뜀)"))

    expected_gangnam = ["강남구청", "강남구 보건소", "개포동 주민센터", "강남구육아종합지원센터", "강남구 가족센터", "개포도서관"]
    missing_g = [s for s in expected_gangnam if g_counts.get(s, 0) == 0]
    if missing_g:
        print(f"[warn] 강남구 소스 0건: {', '.join(missing_g)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
