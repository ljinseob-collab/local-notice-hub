#!/usr/bin/env python3
"""
공지·혜택 모음 화면 검증·캡처 스크립트 (Playwright)

  python3 scripts/screenshot.py                       # 로컬 docs/ 를 띄워서 검증·캡처
  python3 scripts/screenshot.py --url https://...     # 배포된 라이브 URL 검증·캡처

v3(2026-12-28) — 첫 화면은 '💸 지원금·혜택' 탭(원클릭 필터·혜택 카드),
'📢 동네소식·행사' 탭으로 바꾸면 기존 지도·기관 칩·분류 칩·검색·공지 카드 화면이 그대로 나온다.
  · 1280px / 336px 가로 넘침 0px
  · 필터 칩 클릭 → 카드·건수 변화, 새로고침 후에도 localStorage 유지
  · 상세·원문 보기 토글, 소식 탭 지도 핀 10곳·기존 필터/검색·더 보기
"""
from __future__ import annotations

import argparse
import asyncio
import functools
import http.server
import threading
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
OUT = ROOT / "screenshots"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401
        pass


def start_local_server() -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(QuietHandler, directory=str(DOCS))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{port}/"


async def overflow_info(page) -> dict:
    return await page.evaluate(
        """() => {
          const vw = window.innerWidth;
          const bad = [];
          document.querySelectorAll('body *').forEach(el => {
            const r = el.getBoundingClientRect();
            if (r.width > 0 && (r.right > vw + 1 || r.left < -1)) {
              const cs = getComputedStyle(el);
              if (cs.position === 'absolute' && cs.overflow === 'hidden') return;
              // 가로 스크롤 컨테이너(관공서 칩 줄 등) 안쪽 요소는 페이지 넘침으로 보지 않는다.
              let p = el.parentElement, scrollable = false;
              while (p && p !== document.body) {
                const pcs = getComputedStyle(p);
                if ((pcs.overflowX === 'auto' || pcs.overflowX === 'scroll') && p.scrollWidth > p.clientWidth + 1) { scrollable = true; break; }
                p = p.parentElement;
              }
              if (scrollable) return;
              bad.push({tag: el.tagName, cls: el.className && String(el.className).slice(0,40), right: Math.round(r.right), left: Math.round(r.left)});
            }
          });
          return {
            innerWidth: vw,
            scrollWidth: document.documentElement.scrollWidth,
            bodyScrollWidth: document.body.scrollWidth,
            overflow: document.documentElement.scrollWidth > vw + 1,
            offending: bad.slice(0, 8)
          };
        }"""
    )


async def common_checks(page, label: str, errors: list) -> None:
    info = await overflow_info(page)
    print(f"[{label}] overflow={info['overflow']} scrollWidth={info['scrollWidth']} innerWidth={info['innerWidth']} offending={info['offending']}")
    assert not info["overflow"], f"{label}: 가로 넘침 발생 {info}"
    assert not errors, f"{label}: 콘솔 에러 {errors}"


async def benefit_state(page) -> dict:
    return await page.evaluate(
        """() => ({
          missed: Number(document.getElementById('missedCount').textContent),
          cards: document.querySelectorAll('.bcard').length,
          activeChips: [...document.querySelectorAll('.bf-chip.active')].map(b => b.getAttribute('data-row') + '=' + b.textContent),
          resetHidden: document.getElementById('benefitReset').hidden,
          mores: document.getElementById('benefitMore').hidden ? null : document.getElementById('benefitMore').textContent,
          first: (document.querySelector('.bcard') ? document.querySelector('.bcard').innerText.replace(/\\n+/g, ' | ').slice(0, 180) : '')
        })"""
    )


async def open_news_tab(page) -> None:
    await page.click('#tabNews')
    await page.wait_for_selector(".notice-card", timeout=20000)
    await page.wait_for_selector(".agency-pin", state="attached", timeout=20000)
    await page.wait_for_timeout(1200)


async def run(url: str | None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    srv = None
    if not url:
        srv, url = start_local_server()
    print("대상 URL:", url)

    async with async_playwright() as p:
        browser = await p.chromium.launch()

        # ---------- PC 1280px ----------
        ctx = await browser.new_context(viewport={"width": 1280, "height": 900}, locale="ko-KR")
        page = await ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(url, wait_until="networkidle", timeout=60000)
        await page.wait_for_selector(".bcard", timeout=20000)
        await page.wait_for_timeout(800)

        # --- 혜택 탭(기본) ---
        await common_checks(page, "PC-benefit", errors)
        base = await benefit_state(page)
        print("[PC] 혜택 탭 기본:", base)
        assert base["missed"] > 0 and base["cards"] > 0, "혜택 카드가 떠야 함"
        assert base["activeChips"] == ["life=전체", "cond=전체", "apply=전체"], base["activeChips"]
        assert base["resetHidden"] is True, "기본값일 때는 조건 초기화가 숨겨져야 함"
        meta = await page.evaluate(
            """() => ({
              updated: document.getElementById('updatedAt').textContent,
              total: document.getElementById('totalCount').textContent,
              tabs: [...document.querySelectorAll('.view-tab')].map(t => t.textContent.trim() + ':' + t.classList.contains('active'))
            })"""
        )
        print("[PC] meta:", meta)
        await page.screenshot(path=str(OUT / "live-pc-1280-benefit.png"))

        # 필터: 영유아 → 건수 감소, 초기화 노출
        await page.click('.bf-chip[data-row="life"][data-value="영유아"]')
        await page.wait_for_timeout(250)
        f1 = await benefit_state(page)
        print("[PC] 생애주기=영유아:", f1)
        assert 0 < f1["missed"] < base["missed"], f"영유아 필터 건수({f1['missed']})가 전체({base['missed']})보다 적어야 함"
        assert f1["resetHidden"] is False and "life=영유아" in f1["activeChips"]
        await page.screenshot(path=str(OUT / "live-pc-1280-benefit-filter.png"))

        # 조건·가구 / 신청 방식 칩도 동작
        await page.click('.bf-chip[data-row="apply"][data-value="온라인 가능"]')
        await page.wait_for_timeout(200)
        f1b = await benefit_state(page)
        print("[PC] + 신청=온라인 가능:", f1b["missed"], f1b["activeChips"])
        assert f1b["missed"] <= f1["missed"]

        # 새로고침 후 localStorage 유지
        await page.reload(wait_until="networkidle", timeout=60000)
        await page.wait_for_selector(".bcard", timeout=20000)
        await page.wait_for_timeout(600)
        f2 = await benefit_state(page)
        print("[PC] 새로고침 후:", f2["missed"], f2["activeChips"])
        assert f2["missed"] == f1b["missed"] and f2["activeChips"] == f1b["activeChips"], "필터가 새로고침 후에도 유지돼야 함"

        # 조건 초기화 → 기본 건수로 복귀
        await page.click("#benefitReset")
        await page.wait_for_timeout(250)
        f3 = await benefit_state(page)
        print("[PC] 조건 초기화 후:", f3["missed"], f3["activeChips"])
        assert f3["missed"] == base["missed"] and f3["resetHidden"] is True

        # 상세·원문 보기 토글
        await page.click(".bcard .detail-btn")
        await page.wait_for_timeout(200)
        det = await page.evaluate(
            """() => {
              const d = document.querySelector('.bcard .bdetail');
              return { open: !d.hidden, rows: d.querySelectorAll('dt').length, orig: d.querySelector('.dorig') ? d.querySelector('.dorig').href : '' };
            }"""
        )
        print("[PC] 상세 토글:", det)
        assert det["open"] and det["rows"] >= 2 and det["orig"].startswith("http")
        await page.screenshot(path=str(OUT / "live-pc-1280-benefit-detail.png"))
        await page.click(".bcard .detail-btn")
        await page.wait_for_timeout(150)
        assert await page.evaluate("() => document.querySelector('.bcard .bdetail').hidden")

        # 더 보기
        if f3["mores"]:
            before_cards = await page.evaluate("() => document.querySelectorAll('.bcard').length")
            await page.click("#benefitMore")
            await page.wait_for_timeout(250)
            after_cards = await page.evaluate("() => document.querySelectorAll('.bcard').length")
            print(f"[PC] 혜택 더 보기: {before_cards} → {after_cards}")
            assert after_cards > before_cards
        await common_checks(page, "PC-benefit-after-interactions", errors)

        # --- 소식 탭(기존 화면 이관 확인) ---
        await open_news_tab(page)
        await common_checks(page, "PC-news", errors)
        pin_count = await page.evaluate("() => document.querySelectorAll('.agency-pin').length")
        print("[PC] 지도 핀 개수:", pin_count)
        assert pin_count == 10, f"지도 핀 10곳(기존 7 + 육아지원센터·가족센터·개포도서관)이 떠야 함(현재 {pin_count})"
        news_meta = await page.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              cards: document.querySelectorAll('.notice-card').length,
              first: document.querySelector('.notice-card').innerText.replace(/\\n+/g, ' | ').slice(0, 160)
            })"""
        )
        print("[PC] 소식 탭:", news_meta)
        await page.screenshot(path=str(OUT / "live-pc-1280-news-top.png"))

        # 기관 필터: 보건소
        await page.click('#sourceChips .chip[data-source="강남구 보건소"]')
        await page.wait_for_timeout(200)
        health = await page.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              allHealth: [...document.querySelectorAll('.notice-card')].every(c => { const bs = [...c.querySelectorAll('.card-top .badge')].filter(b => !/ev-(dl|new)/.test(b.className)); return bs[0] && bs[0].textContent === '강남구 보건소'; }),
              cards: document.querySelectorAll('.notice-card').length
            })"""
        )
        print("[PC] 보건소 필터:", health)
        assert health["allHealth"] and health["cards"] > 0

        # 기관 필터: 가족센터(신규)
        await page.click('#sourceChips .chip[data-source="강남구 가족센터"]')
        await page.wait_for_timeout(200)
        fam = await page.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              allFamily: [...document.querySelectorAll('.notice-card')].every(c => { const bs = [...c.querySelectorAll('.card-top .badge')].filter(b => !/ev-(dl|new)/.test(b.className)); return bs[0] && bs[0].textContent === '강남구 가족센터'; }),
              banner: document.getElementById('bannerName').textContent,
              cards: document.querySelectorAll('.notice-card').length
            })"""
        )
        print("[PC] 가족센터 필터:", fam)
        assert fam["allFamily"] and fam["cards"] > 0 and fam["banner"] == "강남구 가족센터"

        # 온라인 포털 기관(몽땅정보통): 지도 핀 없이 배지·목록으로만 선택
        await page.click('#sourceChips .chip[data-source="탄생육아 몽땅정보통"]')
        await page.wait_for_timeout(200)
        portal = await page.evaluate(
            """() => ({
              banner: document.getElementById('bannerName').textContent,
              mapHidden: document.getElementById('bannerMap').hidden,
              distHidden: document.getElementById('bannerDist').hidden,
              cards: document.querySelectorAll('.notice-card').length,
              info: document.querySelectorAll('.card-info .info-row').length,
              noTime: [...document.querySelectorAll('.notice-card')].filter(c => !c.querySelector('time.date')).length
            })"""
        )
        print("[PC] 몽땅정보통(온라인) 선택:", portal)
        assert portal["banner"] == "탄생육아 몽땅정보통" and portal["mapHidden"] and portal["distHidden"]
        assert portal["cards"] > 0 and portal["info"] > 0
        await page.click("#bannerClear")
        await page.wait_for_timeout(200)

        # 카드의 '📍 지도에서 보기' → 해당 관공서 선택·핀 강조
        await page.wait_for_selector(".map-link-btn", timeout=5000)
        await page.click(".map-link-btn")
        await page.wait_for_timeout(400)
        maplink = await page.evaluate(
            """() => ({
              bannerHidden: document.getElementById('agencyBanner').hidden,
              bannerName: document.getElementById('bannerName').textContent,
              selectedPin: document.querySelectorAll('.agency-pin.selected').length
            })"""
        )
        print("[PC] 지도에서 보기 버튼:", maplink)
        assert maplink["bannerHidden"] is False and maplink["selectedPin"] == 1
        await page.click("#bannerClear")
        await page.wait_for_timeout(200)

        # 기관 전체 + 분류 '육아·보건'
        await page.click('#sourceChips .chip[data-source="전체"]')
        await page.click('#categoryChips .chip[data-category="육아·보건"]')
        await page.wait_for_timeout(200)
        care = await page.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              allCare: [...document.querySelectorAll('.notice-card')].every(c => { const bs = [...c.querySelectorAll('.card-top .badge')].filter(b => !/ev-(dl|new)/.test(b.className)); return bs[1] && bs[1].textContent === '육아·보건'; })
            })"""
        )
        print("[PC] 육아·보건 필터:", care)
        assert care["allCare"]

        # 분류 전체 + 검색 '접종'
        await page.click('#categoryChips .chip[data-category="전체"]')
        await page.fill("#searchInput", "접종")
        await page.wait_for_timeout(300)
        search = await page.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              titles: [...document.querySelectorAll('.notice-title')].slice(0,5).map(t => t.textContent),
              marks: document.querySelectorAll('mark').length
            })"""
        )
        print("[PC] 검색 '접종':", search)
        assert search["marks"] > 0
        await page.screenshot(path=str(OUT / "live-pc-1280-search.png"))

        # 빠른 태그 '아기' (기존 검색어 대체, 동의어 확장으로 육아·보건 글이 나와야 함)
        await page.click('.quick-tag[data-q="아기"]')
        await page.wait_for_timeout(300)
        baby = await page.evaluate("() => ({summary: document.getElementById('resultSummary').textContent, cards: document.querySelectorAll('.notice-card').length})")
        print("[PC] 빠른 태그 '아기':", baby)
        assert baby["cards"] > 0
        await page.click("#clearSearch")
        await page.wait_for_timeout(200)

        # 검색 결과 없음 → 빈 상태
        await page.fill("#searchInput", "존재하지않는검색어xyz")
        await page.wait_for_timeout(300)
        empty_visible = await page.is_visible("#emptyState")
        print("[PC] 빈 상태 표시:", empty_visible)
        assert empty_visible
        await page.click("#emptyReset")
        await page.wait_for_timeout(300)

        # 더 보기 (검색 초기화로 결과가 30건보다 많아야 버튼이 보인다)
        before = await page.evaluate("() => document.querySelectorAll('.notice-card').length")
        await page.click("#loadMore")
        await page.wait_for_timeout(300)
        after = await page.evaluate("() => document.querySelectorAll('.notice-card').length")
        print(f"[PC] 더 보기: {before} → {after}")
        assert after > before

        # 지도 핀 클릭 → 해당 관공서 소식만 필터링
        await page.click('.agency-pin[data-id="gaepo2-dong"] .pin-label')
        await page.wait_for_timeout(500)
        mapres = await page.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              bannerHidden: document.getElementById('agencyBanner').hidden,
              bannerName: document.getElementById('bannerName').textContent,
              cards: document.querySelectorAll('.notice-card').length,
              allGePo2: [...document.querySelectorAll('.card-bottom .subsource')].every(s => s.textContent === '개포2동')
            })"""
        )
        print("[PC] 개포2동 핀 클릭:", mapres)
        assert mapres["bannerHidden"] is False and mapres["bannerName"] == "개포2동 주민센터"
        assert mapres["cards"] > 0 and mapres["allGePo2"]
        await page.screenshot(path=str(OUT / "live-pc-1280-map-agency.png"))
        await page.click("#bannerClear")
        await page.wait_for_timeout(300)

        # 혜택 탭으로 복귀 → 소식 탭 재진입(지도 재사용)
        await page.click("#tabBenefit")
        await page.wait_for_timeout(300)
        back = await page.evaluate("() => ({benefitHidden: document.getElementById('benefitView').hidden, newsHidden: document.getElementById('newsView').hidden, cards: document.querySelectorAll('.bcard').length})")
        print("[PC] 혜택 탭 복귀:", back)
        assert back["benefitHidden"] is False and back["newsHidden"] is True and back["cards"] > 0
        await page.click("#tabNews")
        await page.wait_for_timeout(600)
        assert await page.evaluate("() => document.querySelectorAll('.agency-pin').length") == 10
        await common_checks(page, "PC-after-interactions", errors)
        await ctx.close()

        # ---------- 모바일 336px (폴드8 커버 화면) ----------
        ctx_m = await browser.new_context(
            viewport={"width": 336, "height": 740}, device_scale_factor=2,
            is_mobile=True, has_touch=True, locale="ko-KR"
        )
        pm = await ctx_m.new_page()
        errors_m: list[str] = []
        pm.on("console", lambda m: errors_m.append(m.text) if m.type == "error" else None)
        pm.on("pageerror", lambda e: errors_m.append(str(e)))
        await pm.goto(url, wait_until="networkidle", timeout=60000)
        await pm.wait_for_selector(".bcard", timeout=20000)
        await pm.wait_for_timeout(800)
        await common_checks(pm, "Mobile336-benefit", errors_m)
        mb = await benefit_state(pm)
        print("[Mobile336] 혜택 탭 기본:", mb["missed"], mb["cards"], mb["activeChips"])
        assert mb["missed"] > 0 and mb["cards"] > 0
        await pm.screenshot(path=str(OUT / "live-mobile-336-benefit.png"))

        # 필터 후
        await pm.click('.bf-chip[data-row="life"][data-value="영유아"]')
        await pm.wait_for_timeout(300)
        mf = await benefit_state(pm)
        print("[Mobile336] 생애주기=영유아:", mf["missed"], mf["cards"])
        assert 0 < mf["missed"] < mb["missed"]
        await common_checks(pm, "Mobile336-benefit-filter", errors_m)
        await pm.screenshot(path=str(OUT / "live-mobile-336-benefit-filter.png"))

        # 상세 펼침 후에도 넘침 0
        await pm.click(".bcard .detail-btn")
        await pm.wait_for_timeout(250)
        assert await pm.evaluate("() => !document.querySelector('.bcard .bdetail').hidden")
        await common_checks(pm, "Mobile336-benefit-detail", errors_m)
        await pm.screenshot(path=str(OUT / "live-mobile-336-benefit-detail.png"))

        # 소식 탭
        await open_news_tab(pm)
        await common_checks(pm, "Mobile336-news", errors_m)
        await pm.screenshot(path=str(OUT / "live-mobile-336-news-top.png"))
        await pm.evaluate("() => document.querySelector('.result-bar').scrollIntoView({block:'start'})")
        await pm.wait_for_timeout(300)
        await pm.screenshot(path=str(OUT / "live-mobile-336-list.png"))

        # 모바일 검색 + 필터 동작
        await pm.click('#sourceChips .chip[data-source="개포동 주민센터"]')
        await pm.wait_for_timeout(200)
        await pm.click('.quick-tag[data-q="지원"]')
        await pm.wait_for_timeout(300)
        mres = await pm.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              cards: document.querySelectorAll('.notice-card').length,
              first: document.querySelector('.notice-card').innerText.replace(/\\n+/g, ' | ').slice(0, 160)
            })"""
        )
        print("[Mobile336] 개포동+지원:", mres)
        await common_checks(pm, "Mobile336-after-filter", errors_m)
        await pm.evaluate("() => window.scrollTo(0, 0)")
        await pm.wait_for_timeout(200)
        await pm.screenshot(path=str(OUT / "live-mobile-336-search.png"))
        await ctx_m.close()

        await browser.close()

    if srv:
        srv.shutdown()
    print("완료 — 스크린샷:", OUT)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="검증할 라이브 URL (생략 시 로컬 docs/ 서빙)")
    args = ap.parse_args()
    asyncio.run(run(args.url))
