#!/usr/bin/env python3
"""
강남·개포 동네 공지·혜택 모음 — 공식 사이트 수집 스크립트

수집 출처 (모두 공개된 공식 게시판/새소식 페이지, 로그인·API 키 불필요)
  1. 강남구청 공지사항 / 행사  — gangnam.go.kr 공식 RSS + 게시판 목록
  2. 강남구 보건소 공지사항     — health.gangnam.go.kr 게시판 목록
  3. 개포1~4동 주민센터 새소식  — gangnam.go.kr 주민센터 게시판 목록
  4. 서울시 분야별새소식        — seoul.go.kr/realmnews/ex/exlist.do

실행:
  python3 scripts/collect.py                # 수집 → docs/data/notices.json
  python3 scripts/collect.py --skip-detail  # 상세 본문 요약 생략(빠른 확인용)

DATA_GO_KR_KEY 환경변수가 있으면 보조금24/복지 API 연동 지점(collect_datagokr_benefits)을
호출할 자리를 남겨 둔다. 키가 없으면 이 단계는 건너뛴다.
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

SOURCES = ["강남구청", "강남구 보건소", "개포동 주민센터", "서울시"]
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

    for w in NOTICE_WORDS:
        if w in title:
            scores["공지"] += 1.2

    best = max(scores.values())
    # 확실한 키워드(0.75점 이상)가 없으면 출처 기준 기본값으로 돌린다.
    if best < 0.75:
        if source == "강남구 보건소":
            return "육아·보건"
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
def _gangnam_detail_summary(url: str) -> str:
    try:
        r = fetch(url)
        soup = soup_of(r)
        meta = soup.find("meta", property="og:description")
        desc = meta.get("content", "") if meta else ""
        if not desc:
            box = soup.select_one(".board_detail, .board-view, .bd_view, #contents")
            desc = box.get_text(" ", strip=True) if box else ""
        return make_summary(desc)
    except Exception as e:  # noqa: BLE001
        print(f"    [warn] 본문 요약 실패: {url} ({e})")
        return ""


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
    for raw_id, it in rows.items():
        if not it["title"] or not it["url"] or not it["publishedAt"]:
            continue
        summary = ""
        if not skip_detail:
            summary = _gangnam_detail_summary(it["url"])
        prefix = "gnn" if board == "B_000001" else "gne"
        out.append({
            "id": f"{prefix}-{raw_id}",
            "title": it["title"],
            "source": "강남구청",
            "subSource": sub_source,
            "category": classify(it["title"], "강남구청", sub_source, summary),
            "publishedAt": it["publishedAt"],
            "url": it["url"],
            "summary": summary,
        })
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

    for it in out:
        if skip_detail:
            break
        try:
            r = fetch(it["url"])
            soup = soup_of(r)
            box = soup.select_one("div.com-post-content-01")
            if box:
                it["summary"] = make_summary(box.get_text(" ", strip=True))
        except Exception as e:  # noqa: BLE001
            print(f"    [warn] 보건소 본문 요약 실패: {it['url']} ({e})")
        it["category"] = classify(it["title"], it["source"], it["subSource"], it["summary"])
        it.pop("_raw_id", None)
    for it in out:
        it.pop("_raw_id", None)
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
            })
    return out


# --------------------------------------------------------------------------
# 4. 서울시 분야별새소식 (realmnews)
# --------------------------------------------------------------------------
def collect_seoul(max_pages: int = 4) -> list[dict]:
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
            raw_subject = clean(subj_el.get_text(" ", strip=True))
            m = re.match(r"^\[(\d+)\]\s*(.*)$", raw_subject)
            raw_id = m.group(1) if m else hashlib.sha1(href.encode()).hexdigest()[:10]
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
            })

        if page >= max_pages:
            break
        # 다음 페이지: 페이지의 hidden 폼 값(ptSignature 등)을 그대로 넘긴다.
        params: dict[str, str] = {}
        for form in soup.find_all("form"):
            for inp in form.find_all("input"):
                name = inp.get("name")
                if name and name not in params:
                    params[name] = inp.get("value", "")
        if not params.get("ptSignature"):
            break
        params["fetchStart"] = str(page + 1)
        try:
            r = fetch(url, params=params)
        except Exception as e:  # noqa: BLE001
            print(f"    [warn] 서울시 {page + 1}페이지 실패: {e}")
            break
    return out


# --------------------------------------------------------------------------
# 5. 혜택/지원금 공공 API 연동 지점 (DATA_GO_KR_KEY)
# --------------------------------------------------------------------------
def collect_datagokr_benefits() -> list[dict]:
    """
    보조금24/복지 API 는 공공데이터포털 인증키(DATA_GO_KR_KEY)가 필요하다.
    키가 설정되면 이 함수에서 호출해 같은 스키마의 항목을 반환하도록 확장한다.
    (프로토타입에서는 키가 없으면 아무 것도 하지 않는다.)
    """
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        return []
    # TODO: DATA_GO_KR_KEY 가 준비되면 보조금24/복지서비스 API 호출을 여기에 구현한다.
    #       예) https://apis.data.go.kr/...?serviceKey={key}
    print("  [info] DATA_GO_KR_KEY 감지됨 — 보조금24 API 연동 지점은 아직 미구현(0건)")
    return []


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
        items += collect_seoul(max_pages=4)
    except Exception as e:  # noqa: BLE001
        print(f"    [error] 서울시: {e}")

    print("  · 보조금24 API 연동 지점")
    try:
        items += collect_datagokr_benefits()
    except Exception as e:  # noqa: BLE001
        print(f"    [error] DATA_GO_KR: {e}")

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
    notices.sort(key=lambda x: (x["publishedAt"], x["id"]), reverse=True)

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
    missing = []
    for s in SOURCES:
        print(f"  - {s}: {counts[s]}건 (최신 {latest[s] or '없음'})")
        if counts[s] == 0:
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
