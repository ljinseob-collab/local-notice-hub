#!/usr/bin/env python3
"""
서울 25개 자치구 확장 화면 검증·캡처 스크립트 (Playwright)

  python3 scripts/verify_seoul25.py
  python3 scripts/verify_seoul25.py --url https://notice.mohading.com/
  python3 scripts/verify_seoul25.py --out-dir /workspace/downloads
"""
from __future__ import annotations

import argparse
import asyncio
import functools
import http.server
import json
import threading
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DATA = DOCS / "data"
DEFAULT_OUT = ROOT.parents[1] / "downloads"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def expected_totals() -> tuple[dict[str, int], int]:
    """수집 데이터에서 자치구별 자체 건수와 공통 건수를 읽는다(하드코딩 대신 실제 데이터 기준)."""
    index = _load_json(DATA / "districts-index.json")
    own = {d["slug"]: int(d["counts"]["own"]) for d in index["districts"]}
    return own, int(index["common"]["total"])


def expected_pin_count(slugs: list[str]) -> int:
    """선택한 자치구(+공통)에서 지도에 실제로 그려지는 기관 핀 수."""
    agencies: dict[str, dict] = {}
    for a in _load_json(DATA / "common.json").get("agencies", []):
        agencies[a["id"]] = a
    for slug in slugs:
        for a in _load_json(DATA / "districts" / f"{slug}.json").get("agencies", []):
            agencies.setdefault(a["id"], a)
    return sum(
        1 for a in agencies.values()
        if a.get("lat") is not None and a.get("lng") is not None and not a.get("online")
    )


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


async def state_snapshot(page) -> dict:
    return await page.evaluate(
        """() => ({
          district: document.getElementById('districtSelect').value,
          heading: document.getElementById('pageHeading').textContent,
          total: document.getElementById('totalCount').textContent,
          summary: document.getElementById('resultSummary').textContent,
          scope: document.getElementById('scopeNote').textContent,
          cards: document.querySelectorAll('.notice-card').length,
          markers: [...document.querySelectorAll('.agency-pin')].map(p => p.getAttribute('data-id')),
          center: document.getElementById('map').getAttribute('data-center'),
          zoom: document.getElementById('map').getAttribute('data-zoom'),
          compact: document.getElementById('map').classList.contains('pins-compact'),
          banner: document.getElementById('agencyBanner').hidden ? '' : document.getElementById('bannerName').textContent,
          url: location.search,
          title: document.title,
          canonical: document.querySelector('link[rel="canonical"]') ? document.querySelector('link[rel="canonical"]').getAttribute('href') : '',
          ogUrl: document.querySelector('meta[property="og:url"]') ? document.querySelector('meta[property="og:url"]').getAttribute('content') : '',
        })"""
    )


def center_close(center: str, lat: float, lng: float, tol: float = 0.02) -> bool:
    try:
        a, b = [float(x) for x in center.split(",")]
    except Exception:
        return False
    return abs(a - lat) <= tol and abs(b - lng) <= tol


async def wait_district(page, select_value: str, heading_part: str) -> None:
    await page.wait_for_function(
        """(v) => {
          const sel = document.getElementById('districtSelect');
          return sel && sel.value === v && !sel.disabled &&
            document.getElementById('pageHeading').textContent.includes(v === 'all' ? '서울' : arguments[1] || '');
        }""",
        arg=select_value,
        timeout=20000,
    )


async def run(url: str | None, out_dir: Path, prefix: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    srv = None
    base = url
    if not base:
        srv, base = start_local_server()
    print("대상 URL:", base)
    own, common_n = expected_totals()
    slugs_all = list(own.keys())
    total_all = sum(own.values()) + common_n
    expect_gangnam = own["gangnam"] + common_n
    expect_songpa = own["songpa"] + common_n
    expect_mapo = own["mapo"] + common_n
    print(f"데이터 기준: 강남 {expect_gangnam} · 송파 {expect_songpa} · 마포 {expect_mapo} · 서울 전체 {total_all} · 핀(강남) {expected_pin_count(['gangnam'])} · 핀(서울 전체) {expected_pin_count(slugs_all)}")

    async with async_playwright() as p:
        browser = await p.chromium.launch()

        # ---------- PC 1280px ----------
        ctx = await browser.new_context(viewport={"width": 1280, "height": 900}, locale="ko-KR")
        page = await ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(base, wait_until="networkidle", timeout=60000)
        await page.wait_for_selector(".notice-card", timeout=20000)
        await page.wait_for_selector(".agency-pin", state="attached", timeout=20000)
        await page.wait_for_timeout(1500)

        st = await state_snapshot(page)
        print("[PC] 기본(강남구):", st)
        assert st["district"] == "gangnam"
        assert st["heading"].strip() == "우리 동네 지원금·혜택·행사", f"루트 기본 제목이 우리 동네 지원금·혜택·행사여야 함: {st['heading']}"
        assert st["canonical"] == "https://notice.mohading.com/" and st["ogUrl"] == "https://notice.mohading.com/"
        assert st["total"] == str(expect_gangnam), f"강남구 기본 총 건수가 데이터({expect_gangnam})와 달라야 함: {st['total']}"
        assert len(st["markers"]) == expected_pin_count(["gangnam"]), f"강남구 지도 핀 수 불일치: {len(st['markers'])}"
        assert "gangnam-gu-office" in st["markers"] and "seoul-city-hall" in st["markers"]
        await common_checks(page, "PC-gangnam", errors)
        await page.screenshot(path=str(out_dir / f"{prefix}gangnam-pc.png"))

        # 지역 선택 옵션 수 (25개 구 + 서울 전체 = 26)
        opt_count = await page.evaluate("() => document.querySelectorAll('#districtSelect option').length")
        print("[PC] 지역 선택 옵션 수:", opt_count)
        assert opt_count == 26, f"옵션이 26개여야 함: {opt_count}"

        # 송파구 전환
        await page.select_option("#districtSelect", "songpa")
        await page.wait_for_function(
            "() => { const s=document.getElementById('districtSelect'); return s.value==='songpa' && !s.disabled && document.getElementById('pageHeading').textContent.includes('송파구'); }",
            timeout=20000,
        )
        await page.wait_for_timeout(1100)
        st_songpa = await state_snapshot(page)
        print("[PC] 송파구 전환:", st_songpa)
        assert st_songpa["total"] == str(expect_songpa), f"송파구 총 건수({expect_songpa})와 다름: {st_songpa['total']}"
        assert st_songpa["heading"].strip() == "송파구 지원금·혜택·행사", st_songpa["heading"]
        assert st_songpa["canonical"] == "https://notice.mohading.com/?district=songpa" and st_songpa["ogUrl"] == "https://notice.mohading.com/?district=songpa"
        assert "songpa-gu-office" in st_songpa["markers"] and "songpa-health-center" in st_songpa["markers"]
        assert center_close(st_songpa["center"], 37.51458, 127.10592), f"지도 중심이 송파구청으로 이동해야 함: {st_songpa['center']}"
        assert "district=songpa" in st_songpa["url"]
        await common_checks(page, "PC-songpa", errors)
        await page.screenshot(path=str(out_dir / f"{prefix}songpa-pc.png"))

        # 마포구 전환
        await page.select_option("#districtSelect", "mapo")
        await page.wait_for_function(
            "() => { const s=document.getElementById('districtSelect'); return s.value==='mapo' && !s.disabled && document.getElementById('pageHeading').textContent.includes('마포구'); }",
            timeout=20000,
        )
        await page.wait_for_timeout(1100)
        st_mapo = await state_snapshot(page)
        print("[PC] 마포구 전환:", st_mapo)
        assert st_mapo["total"] == str(expect_mapo), f"마포구 총 건수({expect_mapo})와 다름: {st_mapo['total']}"
        assert st_mapo["heading"].strip() == "마포구 지원금·혜택·행사", st_mapo["heading"]
        assert st_mapo["canonical"] == "https://notice.mohading.com/?district=mapo"
        assert center_close(st_mapo["center"], 37.56621, 126.90196), f"지도 중심이 마포구청이어야 함: {st_mapo['center']}"
        assert "mapo-gu-office" in st_mapo["markers"]
        await common_checks(page, "PC-mapo", errors)

        # 보조금24 필터 (source 칩)
        await page.click('#sourceChips .chip[data-source="보조금24"]')
        await page.wait_for_timeout(400)
        gov = await page.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              cards: document.querySelectorAll('.notice-card').length,
              allGov: [...document.querySelectorAll('.notice-card')].every(c => { const bs = [...c.querySelectorAll('.card-top .badge')].filter(b => !/ev-(dl|new)/.test(b.className)); return bs[0] && bs[0].textContent === '보조금24'; }),
              banner: document.getElementById('bannerName').textContent,
              bannerHidden: document.getElementById('agencyBanner').hidden
            })"""
        )
        print("[PC] 보조금24 필터:", gov)
        assert gov["cards"] > 0 and gov["allGov"] and not gov["bannerHidden"]
        await common_checks(page, "PC-gov24", errors)

        # 공통 끄기/켜기 (마포구 자체 32건 ↔ 269건)
        await page.click("#bannerClear")
        await page.wait_for_timeout(200)
        await page.click("#commonToggle")
        await page.wait_for_timeout(300)
        off = await state_snapshot(page)
        print("[PC] 공통 제외:", off["total"], off["scope"], off["summary"])
        assert off["total"] == str(own["mapo"]), f"마포구 자체 {own['mapo']}건 기대: {off['total']}"
        assert "mapo-gu-office" in off["markers"] and "seoul-city-hall" not in off["markers"]
        await common_checks(page, "PC-mapo-common-off", errors)
        await page.click("#commonToggle")
        await page.wait_for_timeout(300)
        on = await state_snapshot(page)
        print("[PC] 공통 다시 포함:", on["total"], on["scope"])
        assert on["total"] == str(expect_mapo)
        assert "seoul-city-hall" in on["markers"]

        # 서울 전체 보기
        await page.select_option("#districtSelect", "all")
        await page.wait_for_function(
            "() => { const s=document.getElementById('districtSelect'); return s.value==='all' && !s.disabled && document.getElementById('pageHeading').textContent.includes('서울'); }",
            timeout=30000,
        )
        await page.wait_for_timeout(1200)
        st_all = await state_snapshot(page)
        print("[PC] 서울 전체:", {k: st_all[k] for k in ("heading","total","cards","zoom","compact","scope","url")} | {"markers": len(st_all["markers"])})
        assert st_all["total"] == str(total_all), f"서울 전체 {total_all}건 기대: {st_all['total']}"
        assert st_all["heading"].strip() == "우리 동네 지원금·혜택·행사", st_all["heading"]
        assert st_all["canonical"] == "https://notice.mohading.com/?district=all"
        assert len(st_all["markers"]) == expected_pin_count(slugs_all), f"서울 전체 지도 핀 수 불일치: {len(st_all['markers'])}"
        assert "district=all" in st_all["url"]
        await common_checks(page, "PC-all", errors)
        await page.screenshot(path=str(out_dir / f"{prefix}seoul-all-pc.png"))

        # URL 쿼리로 바로 송파구 열기
        page2 = await ctx.new_page()
        errors2: list[str] = []
        page2.on("console", lambda m: errors2.append(m.text) if m.type == "error" else None)
        page2.on("pageerror", lambda e: errors2.append(str(e)))
        await page2.goto(base + "?district=songpa", wait_until="networkidle", timeout=60000)
        await page2.wait_for_selector(".notice-card", timeout=20000)
        await page2.wait_for_timeout(1200)
        q = await state_snapshot(page2)
        print("[PC] ?district=songpa 직접 열기:", q["district"], q["heading"], q["total"])
        assert q["district"] == "songpa" and "송파구" in q["heading"] and q["total"] == str(expect_songpa)
        assert q["canonical"] == "https://notice.mohading.com/?district=songpa"
        await common_checks(page2, "PC-url-songpa", errors2)
        await page2.close()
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
        await pm.goto(base, wait_until="networkidle", timeout=60000)
        await pm.wait_for_selector(".notice-card", timeout=20000)
        await pm.wait_for_selector(".agency-pin", state="attached", timeout=20000)
        await pm.wait_for_timeout(1500)
        st_m = await state_snapshot(pm)
        print("[Mobile336] 강남구:", {k: st_m[k] for k in ("district","total","cards","center","zoom")})
        assert st_m["district"] == "gangnam" and st_m["total"] == str(expect_gangnam)
        await common_checks(pm, "Mobile336-gangnam", errors_m)
        await pm.screenshot(path=str(out_dir / f"{prefix}mobile-336.png"))

        # 모바일에서 지역 전환 + 필터
        await pm.select_option("#districtSelect", "songpa")
        await pm.wait_for_function(
            "() => { const s=document.getElementById('districtSelect'); return s.value==='songpa' && !s.disabled && document.getElementById('pageHeading').textContent.includes('송파구'); }",
            timeout=20000,
        )
        await pm.wait_for_timeout(1100)
        await common_checks(pm, "Mobile336-songpa", errors_m)
        st_m_songpa = await state_snapshot(pm)
        print("[Mobile336] 송파구:", {k: st_m_songpa[k] for k in ("district", "total", "cards")}, {"markers": len(st_m_songpa["markers"])})
        assert st_m_songpa["total"] == str(expect_songpa)
        assert "songpa-health-center" in st_m_songpa["markers"]
        await pm.screenshot(path=str(out_dir / f"{prefix}songpa-mobile-336.png"))
        await pm.click('#categoryChips .chip[data-category="혜택·지원"]')
        await pm.wait_for_timeout(300)
        mres = await pm.evaluate(
            """() => ({
              summary: document.getElementById('resultSummary').textContent,
              cards: document.querySelectorAll('.notice-card').length,
              first: document.querySelector('.notice-card') ? document.querySelector('.notice-card').innerText.replace(/\\n+/g, ' | ').slice(0, 160) : ''
            })"""
        )
        print("[Mobile336] 송파구+혜택·지원:", mres)
        await common_checks(pm, "Mobile336-songpa-filter", errors_m)
        await ctx_m.close()

        await browser.close()

    if srv:
        srv.shutdown()
    print("완료 — 캡처:", out_dir)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="검증할 URL (생략 시 로컬 docs/ 서빙)")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT), help="캡처 저장 폴더")
    ap.add_argument("--prefix", default="notice-seoul25-", help="캡처 파일 접두사")
    args = ap.parse_args()
    asyncio.run(run(args.url, Path(args.out_dir), args.prefix))
