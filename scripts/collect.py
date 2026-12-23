#!/usr/bin/env python3
"""
강남·개포 동네 공지·혜택 모음 — 공식 사이트 수집 스크립트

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

카드에는 원문/게시판 메타데이터에서 확인되는 항목만 선택 필드로 싣는다.
  office(담당 기관·부서), apply_place(신청처), apply_url, apply_method, target(대상), period(기간)

실행:
  python3 scripts/collect.py                # 수집 → docs/data/notices.json
  python3 scripts/collect.py --skip-detail  # 상세 본문 요약 생략(빠른 확인용)

보조금24 API는 환경변수 DATA_GO_KR_KEY(공공데이터포털 인증키)가 있을 때만 호출한다.
키는 요청 파라미터로만 쓰고 코드·출력·로그에는 남기지 않는다. 키가 없으면 이 단계는 건너뛴다.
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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "data" / "notices.json"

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

    if source == "강남구 보건소":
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
    if source == "강남구육아종합지원센터":
        scores["육아·보건"] += 1.2
    elif source == "강남구 가족센터":
        scores["육아·보건"] += 0.6
    elif source == "개포도서관":
        scores["행사·이벤트"] += 0.3
    elif source == "탄생육아 몽땅정보통":
        scores["혜택·지원"] += 1.5

    for w in NOTICE_WORDS:
        if w in title:
            scores["공지"] += 1.2

    best = max(scores.values())
    # 확실한 키워드(0.75점 이상)가 없으면 출처 기준 기본값으로 돌린다.
    if best < 0.75:
        if source == "강남구 보건소":
            return "육아·보건"
        if source in ("강남구육아종합지원센터", "강남구 가족센터"):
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
        summary, body, detail_dept = "", "", ""
        if not skip_detail and it["publishedAt"] >= cutoff:
            summary, body, detail_dept = _gangnam_detail(url)
        dept = it.get("dept") or detail_dept
        prefix = "gnn" if board == "B_000001" else "gne"
        item = {
            "id": f"{prefix}-{raw_id}",
            "title": it["title"],
            "source": "강남구청",
            "subSource": sub_source,
            "category": classify(it["title"], "강남구청", sub_source, summary),
            "publishedAt": it["publishedAt"],
            "url": url,
            "summary": summary,
            "office": f"강남구청 {dept}" if dept else "강남구청",
        }
        if not skip_detail:
            add_meta(item, metadata_from_body(body))
        out.append(item)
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
        body = ""
        if not skip_detail and it["publishedAt"] >= cutoff:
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
        it["category"] = classify(it["title"], it["source"], it["subSource"], it["summary"])
        if it["category"] == "":
            it["category"] = "육아·보건"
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
            break

    # 상세 페이지에서 담당부서(dd.dept)와 본문에 명시된 신청 정보를 확인한다(최근 180일 글만).
    cutoff = window_cutoff()
    for it in out:
        if skip_detail or it["publishedAt"] < cutoff:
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
                body, summary = "", ""
                if not skip_detail:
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
                if not skip_detail and body:
                    add_meta(item, metadata_from_body(body))
                out.append(item)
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
    for tr in soup.select("#board_tbody tr"):
        a = tr.find("a", attrs={"keyvalue": True})
        if not a:
            continue
        idx = clean(a.get("keyvalue"))
        if not idx or idx in seen:
            continue
        seen.add(idx)
        title = clean(a.get_text(" ", strip=True))
        date = find_date(tr.get_text(" ", strip=True))
        if not title or not date or date < cutoff:
            continue
        url = f"{LIBRARY_BASE}/board/view.do?board_idx={idx}&manage_idx=145&menu_idx=25"
        body, summary, writer = "", "", ""
        if not skip_detail:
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
            "id": f"gaepo-lib-{idx}",
            "title": title,
            "source": "개포도서관",
            "subSource": "공지사항",
            "category": classify(title, "개포도서관", "공지사항", summary),
            "publishedAt": date,
            "url": url,
            "summary": summary,
            "office": f"개포도서관 {unit}" if unit else "개포도서관",
        }
        if not skip_detail and body:
            add_meta(item, metadata_from_body(body))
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


def collect_gangnam_childcare(skip_detail: bool = False) -> list[dict]:
    """강남구육아종합지원센터가 서울시 '육아종합지원센터 문화행사' 통합 게시판에 올린 공식 글."""
    cutoff = window_cutoff()
    out: list[dict] = []
    seen: set[str] = set()
    for page in range(1, 12):
        recs = _umppa_post_list("kium/cult", "13", page)
        if not recs:
            break
        fresh = [rec for rec in recs if rec["pst"] not in seen]
        for rec in recs:
            seen.add(rec["pst"])
        if not fresh:
            break
        if max(rec["date"] for rec in fresh if rec["date"]) < cutoff:
            break
        for rec in fresh:
            if not rec["date"] or rec["date"] < cutoff:
                continue
            district = rec["cells"][1] if len(rec["cells"]) > 1 else ""
            if "강남구" not in district and "강남구육아종합지원센터" not in rec["title"]:
                continue
            url = f"{UMPPA_BASE}/kium/cult/bordContDetail.do?bbs_no=13&pst_no={rec['pst']}"
            body, summary, apply_url = "", "", ""
            if not skip_detail:
                try:
                    rd = fetch(url)
                    sd = soup_of(rd)
                    body = _umppa_detail_body(sd)
                    summary = make_summary(_strip_urls(body)) if body else ""
                    murl = re.search(r"https?://(?:www\.)?gncare\.go\.kr/[^\s<>\"']+", body or "")
                    if murl:
                        apply_url = murl.group(0).rstrip(".,;")
                except Exception as e:  # noqa: BLE001
                    print(f"    [warn] 육아종합지원센터 상세 실패: {url} ({e})")
            item = {
                "id": f"gncare-{rec['pst']}",
                "title": rec["title"],
                "source": "강남구육아종합지원센터",
                "subSource": "프로그램·행사",
                "category": classify(rec["title"], "강남구육아종합지원센터", "프로그램·행사", summary),
                "publishedAt": rec["date"],
                "url": url,
                "summary": summary,
                "office": "강남구육아종합지원센터",
            }
            if apply_url:
                item["apply_url"] = apply_url
                item["apply_place"] = "강남구육아종합지원센터 온라인 신청"
                item["apply_method"] = "온라인 신청"
            if not skip_detail and body:
                add_meta(item, metadata_from_body(body))
            out.append(item)
    return out


def collect_umppa_notices(skip_detail: bool = False) -> list[dict]:
    cutoff = window_cutoff()
    out: list[dict] = []
    for page in range(1, 8):
        recs = _umppa_post_list("info/noti", "1", page)
        if not recs:
            break
        if max(rec["date"] for rec in recs if rec["date"]) < cutoff:
            break
        for rec in recs:
            if not rec["date"] or rec["date"] < cutoff:
                continue
            url = f"{UMPPA_BASE}/info/noti/bordContDetail.do?bbs_no=1&pst_no={rec['pst']}"
            body, summary = "", ""
            if not skip_detail:
                try:
                    rd = fetch(url)
                    sd = soup_of(rd)
                    body = _umppa_detail_body(sd)
                    summary = make_summary(_strip_urls(body)) if body else ""
                except Exception as e:  # noqa: BLE001
                    print(f"    [warn] 몽땅정보통 공지 상세 실패: {url} ({e})")
            item = {
                "id": f"umppa-{rec['pst']}",
                "title": rec["title"],
                "source": "탄생육아 몽땅정보통",
                "subSource": "공지사항",
                "category": classify(rec["title"], "탄생육아 몽땅정보통", "공지사항", summary),
                "publishedAt": rec["date"],
                "url": url,
                "summary": summary,
                "office": "서울시 탄생육아 몽땅정보통",
            }
            if not skip_detail and body:
                add_meta(item, metadata_from_body(body))
            out.append(item)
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
            if not skip_detail:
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
        else:
            external_url = intro_href if intro_href.startswith("http") else ""
            apply_url = apply_href if apply_href.startswith("http") else ""
            item["id"] = f"umppa-biz-{hashlib.sha1((external_url or title).encode()).hexdigest()[:10]}"
            item["url"] = external_url or apply_url or f"{UMPPA_BASE}/sprt/bzin/bzmgComtList.do"
            item["apply_place"] = "서울시 임신·출산 정보센터 온라인 신청"
            item["apply_method"] = "온라인 신청"
            if apply_url:
                item["apply_url"] = apply_url
        out.append(item)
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


def collect_datagokr_benefits() -> list[dict]:
    """보조금24 Open API(행정안전부)에서 강남구·서울시·중앙부처의 실생활 혜택을 골라 만든다."""
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        print("  [info] DATA_GO_KR_KEY 없음 — 보조금24 API 건너뜀")
        return []

    rows: list[dict] = []
    total = 0
    page = 1
    while page <= GOV24_MAX_PAGES:
        payload = _gov24_page(key, page)
        if payload is None:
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
        return []
    print(f"    보조금24 원본 {len(rows)}건 조회 (전체 {total or len(rows)}건)")

    today = datetime.now(KST).strftime("%Y-%m-%d")
    out: list[dict] = []
    seen: set[str] = set()
    level_counts = {"강남구": 0, "서울시": 0, "전국": 0}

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

        if "강남구" in org:
            level = "강남구"
            if "보건소" in org:
                agency_id, level_label, rank_base = "gangnam-health-center", "강남구 보건소", 3
            else:
                agency_id, level_label, rank_base = "gangnam-gu-office", "강남구", 3
        elif org == "서울특별시":
            if any(x in title for x in GOV24_SEOUL_EXCLUDE):
                continue
            level, agency_id, level_label, rank_base = "서울시", "seoul-city-hall", "서울시", 2
        elif _gov24_clean(r.get("소관기관유형")) == "중앙행정기관" and org in GOV24_CENTRAL_AGENCIES:
            if not any(k in title for k in GOV24_CENTRAL_INCLUDE):
                continue
            if any(x in title for x in GOV24_CENTRAL_EXCLUDE):
                continue
            level, agency_id, level_label, rank_base = "전국", "gov24-portal", "전국", 1
        else:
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
            # 같은 날짜(hideDate) 안에서 강남구 → 서울시 → 전국, 각 단계는 조회수 높은 순.
            "rank": rank_base * 1_000_000_000 + min(_gov24_views(r.get("조회수")), 999_999_999),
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
        level_counts[level] += 1

    print(
        f"    보조금24 선별 {len(out)}건 "
        f"(강남구 {level_counts['강남구']} · 서울시 {level_counts['서울시']} · 전국 {level_counts['전국']})"
    )
    return out


# --------------------------------------------------------------------------
# 메인
# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="강남·개포 동네 공지·혜택 모음 데이터 수집")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="출력 JSON 경로")
    ap.add_argument("--skip-detail", action="store_true", help="상세 본문 요약 생략")
    args = ap.parse_args()

    started = datetime.now(KST)
    print(f"[collect] 시작 {started.isoformat(timespec='seconds')}")

    items: list[dict] = []

    print("  · 강남구청 공지사항 (RSS + 게시판)")
    try:
        items += collect_gangnam_board("B_000001", "ID05_040101", "공지사항", pages=1,
                                       skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 강남구청 공지사항: {e}")

    print("  · 강남구청 행사 (RSS + 게시판)")
    try:
        items += collect_gangnam_board("B_000045", "ID05_040103", "행사안내", pages=1,
                                       skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 강남구청 행사: {e}")

    print("  · 강남구 보건소 공지사항")
    try:
        items += collect_health_center(pages=2, skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 강남구 보건소: {e}")

    print("  · 개포1~4동 주민센터 새소식")
    for dong, office, mid in CENTERS:
        try:
            items += collect_center(dong, office, mid, pages=2)
        except Exception as e:  # noqa: BLE001
            print(f"    [error] {dong}: {e}")

    print("  · 서울시 분야별새소식")
    try:
        items += collect_seoul(max_pages=4, skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 서울시: {e}")

    print("  · 강남구 가족센터 (공지사항·프로그램 안내)")
    try:
        items += collect_family_center(skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 강남구 가족센터: {e}")

    print("  · 개포도서관 공지사항")
    try:
        items += collect_gaepo_library(skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 개포도서관: {e}")

    print("  · 강남구육아종합지원센터 (서울시 육아종합지원센터 문화행사 통합 게시판)")
    try:
        items += collect_gangnam_childcare(skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 강남구육아종합지원센터: {e}")

    print("  · 탄생육아 몽땅정보통 (공지사항·지원사업)")
    try:
        items += collect_umppa_notices(skip_detail=args.skip_detail)
        items += collect_umppa_programs(skip_detail=args.skip_detail)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 탄생육아 몽땅정보통: {e}")

    print("  · 보조금24 Open API (강남구·서울시·전국 혜택)")
    try:
        items += collect_datagokr_benefits()
    except Exception as e:  # noqa: BLE001
        # 예외 원문에는 요청 URL(인증키 포함)이 들어갈 수 있어 형식 이름만 남긴다.
        print(f"    [error] 보조금24: {type(e).__name__}")

    # 1) 최근 WINDOW_DAYS일 이내 게시물만 남긴다(오래된 행사·공지 제외)
    cutoff = datetime.now(KST) - timedelta(days=WINDOW_DAYS)
    cutoff_s = cutoff.strftime("%Y-%m-%d")
    before_window = len(items)
    items = [it for it in items if it.get("publishedAt", "") >= cutoff_s]
    dropped_old = before_window - len(items)

    # 2) 같은 글이 강남구청 공지사항과 강남구 보건소 공지에 함께 올라오는 경우가 있어
    #    (같은 CMS 글번호) 제목이 같으면 '강남구 보건소' 표기 1건만 남긴다.
    def _norm_title(t: str) -> str:
        return re.sub(r"[\s\W_]+", "", t)

    health_titles = {_norm_title(it["title"]) for it in items if it["source"] == "강남구 보건소"}
    deduped: list[dict] = []
    dropped_dup = 0
    for it in items:
        if it["source"] == "강남구청" and _norm_title(it["title"]) in health_titles:
            dropped_dup += 1
            continue
        deduped.append(it)
    items = deduped

    # 3) id 중복 방지 + 필수 필드 검증
    unique: dict[str, dict] = {}
    for it in items:
        for k in ("id", "title", "source", "subSource", "category", "publishedAt", "url"):
            if not it.get(k):
                raise SystemExit(f"필수 필드 누락: {k} / {it}")
        if it["category"] not in CATEGORIES:
            raise SystemExit(f"알 수 없는 분류: {it['category']} / {it['title']}")
        if not it["url"].startswith("http"):
            raise SystemExit(f"잘못된 URL: {it['url']}")
        unique[it["id"]] = it

    notices = list(unique.values())
    # 날짜 없는 상시 혜택(hideDate)은 날짜가 있는 공지 뒤로 보낸다.
    # 같은 날짜·hideDate 안에서는 rank(보조금24: 강남구→서울시→전국, 조회수 순)가 높은 항목을 앞에 둔다.
    notices.sort(
        key=lambda x: (0 if x.get("hideDate") else 1, x["publishedAt"], x.get("rank", 0), x["id"]),
        reverse=True,
    )

    counts = {s: sum(1 for n in notices if n["source"] == s) for s in SOURCES}
    latest: dict[str, str] = {}
    for s in SOURCES:
        dates = [n["publishedAt"] for n in notices if n["source"] == s]
        latest[s] = max(dates) if dates else ""
    cat_counts = {c: sum(1 for n in notices if n["category"] == c) for c in CATEGORIES}

    finished = datetime.now(KST)
    payload = {
        "generatedAt": finished.isoformat(timespec="seconds"),
        "total": len(notices),
        "sources": SOURCES,
        "categories": CATEGORIES,
        "counts": counts,
        "latest": latest,
        "categoryCounts": cat_counts,
        "windowDays": WINDOW_DAYS,
        "dataGoKrKeyConfigured": bool(os.environ.get("DATA_GO_KR_KEY", "").strip()),
        "notices": notices,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n=== 출처별 수집 결과 ===")
    key_configured = bool(os.environ.get("DATA_GO_KR_KEY", "").strip())
    missing = []
    for s in SOURCES:
        print(f"  - {s}: {counts[s]}건 (최신 {latest[s] or '없음'})")
        # DATA_GO_KR_KEY 가 없는 로컬 실행에서는 보조금24가 비어 있어도 실패로 보지 않는다.
        if counts[s] == 0 and not (s == GOV24_SOURCE and not key_configured):
            missing.append(s)
    print("=== 분류별 ===")
    for c in CATEGORIES:
        print(f"  - {c}: {cat_counts[c]}건")
    print(f"최근 {WINDOW_DAYS}일 이전 게시물 제외 {dropped_old}건, 보건소↔구청 중복 정리 {dropped_dup}건")
    print(f"총 {len(notices)}건 → {out_path}")

    if missing:
        print(f"[error] 수집 0건 출처: {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
