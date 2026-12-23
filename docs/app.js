/* 서울 25개 자치구 동네 공지·혜택 모음 — 프론트엔드 (자치구 전환 + 지도 연동) */
(function () {
  "use strict";

  var INDEX_URL = "data/districts-index.json";
  var COMMON_URL = "data/common.json";
  var DISTRICT_URL_PREFIX = "data/districts/";
  var PAGE_SIZE = 30;
  var MOBILE_QUERY = "(max-width: 999px)";
  var DEFAULT_DISTRICT = "gangnam";

  // 위치 권한이 없거나 실패했을 때 지도의 기본 중심 (개포동 일대)
  var DEFAULT_CENTER = [37.4955, 127.0585];

  var state = {
    index: null,           // districts-index.json
    common: null,          // common.json
    district: null,        // slug 또는 "all"
    explicitDistrict: false, // URL 쿼리·콤보박스로 특정 구를 직접 고른 상태인지 (false = 루트 기본 화면)
    districtData: null,    // 현재 자치구 데이터
    cache: {},             // slug | "all" → 데이터
    commonIncluded: true,  // 서울시·전국 공통 포함 여부
    data: null,            // 합쳐진 현재 공지 { notices, total, sources, generatedAt }
    agencies: [],          // 현재 자치구 + 공통 기관
    agency: null,          // 선택된 관공서 id
    source: "전체",
    category: "전체",
    query: "",
    shown: PAGE_SIZE,
    user: null,            // { lat, lng, accuracy }
    counts: {},
    mapReady: false
  };

  var els = {
    appLayout: document.getElementById("appLayout"),
    mapPanel: document.getElementById("mapPanel"),
    map: document.getElementById("map"),
    mapNotice: document.getElementById("mapNotice"),
    agencyStrip: document.getElementById("agencyStrip"),
    locationStatus: document.getElementById("locationStatus"),
    locateBtn: document.getElementById("locateBtn"),
    pageHeading: document.getElementById("pageHeading"),
    headEyebrow: document.getElementById("headEyebrow"),
    headDesc: document.getElementById("headDesc"),
    scopeNote: document.getElementById("scopeNote"),
    districtSelect: document.getElementById("districtSelect"),
    districtHint: document.getElementById("districtHint"),
    commonToggle: document.getElementById("commonToggle"),
    updatedAt: document.getElementById("updatedAt"),
    totalCount: document.getElementById("totalCount"),
    sourceChips: document.getElementById("sourceChips"),
    categoryChips: document.getElementById("categoryChips"),
    searchInput: document.getElementById("searchInput"),
    clearSearch: document.getElementById("clearSearch"),
    quickTags: document.querySelector(".quick-tags"),
    agencyBanner: document.getElementById("agencyBanner"),
    bannerName: document.getElementById("bannerName"),
    bannerAddress: document.getElementById("bannerAddress"),
    bannerDist: document.getElementById("bannerDist"),
    bannerSite: document.getElementById("bannerSite"),
    bannerMap: document.getElementById("bannerMap"),
    bannerNote: document.getElementById("bannerNote"),
    bannerClear: document.getElementById("bannerClear"),
    bannerCount: document.getElementById("bannerCount"),
    resultSummary: document.getElementById("resultSummary"),
    resetFilters: document.getElementById("resetFilters"),
    list: document.getElementById("noticeList"),
    emptyState: document.getElementById("emptyState"),
    emptyReset: document.getElementById("emptyReset"),
    errorState: document.getElementById("errorState"),
    retryLoad: document.getElementById("retryLoad"),
    loadMore: document.getElementById("loadMore")
  };

  var CAT_CLASS = {
    "공지": "cat-공지",
    "행사·이벤트": "cat-행사",
    "혜택·지원": "cat-혜택",
    "육아·보건": "cat-육아"
  };

  // 공식 게시판이 쓰는 말로 검색어를 넓혀 준다(예: '아기' → 육아·보육·임신·출산·어린이…)
  var ALIASES = {
    "아기": ["아기", "영유아", "유아", "어린이", "신생아", "소아", "육아", "보육", "어린이집", "임신", "출산"],
    "아동": ["아동", "어린이", "청소년", "유아"],
    "접종": ["접종", "예방접종", "백신", "독감", "인플루엔자"],
    "축제": ["축제", "페스타", "페스티벌"],
    "무료": ["무료", "감면", "면제"],
    "공연": ["공연", "음악회", "콘서트", "음악극"]
  };

  // ---------- 지도 상태 ----------
  var map = null;
  var markers = {};         // agency.id → L.Marker
  var userLayer = null;     // 내 위치 점 + 정확도 원
  var tileState = null;
  var mobileMq = window.matchMedia ? window.matchMedia(MOBILE_QUERY) : null;

  // ---------- 유틸 ----------
  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function escapeRegExp(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function getTokens() {
    return state.query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  }

  function expandToken(token) {
    return ALIASES[token] || [token];
  }

  function expandTokens(tokens) {
    var out = [];
    tokens.forEach(function (t) {
      expandToken(t).forEach(function (w) {
        if (out.indexOf(w) === -1) out.push(w);
      });
    });
    return out;
  }

  function tokenMatches(hay, token) {
    var words = expandToken(token);
    for (var i = 0; i < words.length; i++) {
      if (hay.indexOf(words[i]) !== -1) return true;
    }
    return false;
  }

  function highlight(text, tokens) {
    var out = escapeHtml(text);
    if (!tokens.length) return out;
    var parts = tokens
      .map(function (t) { return escapeHtml(t); })
      .filter(Boolean)
      .sort(function (a, b) { return b.length - a.length; })
      .map(escapeRegExp);
    if (!parts.length) return out;
    try {
      return out.replace(new RegExp("(" + parts.join("|") + ")", "gi"), "<mark>$1</mark>");
    } catch (e) {
      return out;
    }
  }

  function formatDate(ymd) {
    if (!ymd) return "";
    var p = ymd.split("-");
    if (p.length !== 3) return ymd;
    return p[0] + "." + p[1] + "." + p[2];
  }

  function formatGeneratedAt(iso) {
    if (!iso) return "알 수 없음";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    try {
      return new Intl.DateTimeFormat("ko-KR", {
        timeZone: "Asia/Seoul",
        year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hour12: false
      }).format(d);
    } catch (e) {
      return iso;
    }
  }

  // ---------- 거리 계산 ----------
  function distanceKm(lat1, lng1, lat2, lng2) {
    var toRad = Math.PI / 180;
    var dLat = (lat2 - lat1) * toRad;
    var dLng = (lng2 - lng1) * toRad;
    var a = Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(lat1 * toRad) * Math.cos(lat2 * toRad) *
      Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  function formatDistance(km) {
    var m = km * 1000;
    if (m < 100) return Math.max(1, Math.round(m)) + "m";
    if (m < 1000) return (Math.round(m / 10) * 10) + "m";
    if (km < 10) return km.toFixed(1) + "km";
    return Math.round(km) + "km";
  }

  function distanceToAgency(ag) {
    if (!state.user || !ag || ag.online || ag.lat == null || ag.lng == null) return null;
    return distanceKm(state.user.lat, state.user.lng, ag.lat, ag.lng);
  }

  // ---------- 출처 표시 ----------
  function sourceRank(s) {
    if (/구청$/.test(s)) return 0;
    if (s.indexOf("보건소") !== -1) return 1;
    if (s.indexOf("주민센터") !== -1) return 2;
    if (s.indexOf("육아종합지원센터") !== -1) return 3;
    if (s.indexOf("가족센터") !== -1) return 4;
    if (s.indexOf("도서관") !== -1) return 5;
    if (s === "서울시") return 6;
    if (s === "탄생육아 몽땅정보통") return 7;
    if (s === "보조금24") return 8;
    return 9;
  }

  function sourceLabel(source) {
    if (source === "서울시") return "서울시";
    if (source === "탄생육아 몽땅정보통") return "몽땅정보통";
    if (source === "보조금24") return "보조금24";
    if (source.indexOf("보건소") !== -1) return "보건소";
    if (source.indexOf("육아종합지원센터") !== -1) return "육아지원센터";
    if (source.indexOf("가족센터") !== -1) return "가족센터";
    if (source.indexOf("주민센터") !== -1) return "개포동";
    if (source.indexOf("도서관") !== -1) return "도서관";
    if (source.indexOf("구청") !== -1) return source;
    return source;
  }

  function srcClassFor(source) {
    if (source === "서울시") return "src-seoul";
    if (source.indexOf("보건소") !== -1) return "src-health";
    if (source.indexOf("주민센터") !== -1) return "src-gepo";
    if (source.indexOf("가족센터") !== -1) return "src-family";
    if (source.indexOf("도서관") !== -1) return "src-library";
    if (source.indexOf("육아종합지원센터") !== -1) return "src-childcare";
    if (source.indexOf("구청") !== -1) return "src-gangnam";
    if (source === "탄생육아 몽땅정보통") return "src-umppa";
    if (source === "보조금24") return "src-gov24";
    return "src-gangnam";
  }

  // ---------- 관공서 매칭 ----------
  function agencyById(id) {
    for (var i = 0; i < state.agencies.length; i++) {
      if (state.agencies[i].id === id) return state.agencies[i];
    }
    return null;
  }

  function agencyMatchesNotice(ag, n) {
    if (!ag) return false;
    // 출처가 기관과 1:1로 맞으면 그 기관 소속(예: 보조금24 포털은 보조금24 항목 전체,
    // 강남구청은 강남구청 공지)으로 본다.
    if (ag.match && ag.match.source && n.source === ag.match.source) {
      if (ag.match.subSource && n.subSource !== ag.match.subSource) return false;
      return true;
    }
    // 보조금24로 들어온 자치구·서울시 혜택은 agencyId로 해당 관공서 핀에 연결한다.
    if (n.agencyId) return n.agencyId === ag.id;
    if (!ag.match) return false;
    if (n.source !== ag.match.source) return false;
    if (ag.match.subSource && n.subSource !== ag.match.subSource) return false;
    return true;
  }

  function agenciesForSource(source) {
    if (!source || source === "전체") return [];
    return state.agencies.filter(function (ag) { return ag.group === source; });
  }

  function agencyForNotice(n) {
    if (n.agencyId) {
      var byId = agencyById(n.agencyId);
      if (byId) return byId;
    }
    for (var i = 0; i < state.agencies.length; i++) {
      if (agencyMatchesNotice(state.agencies[i], n)) return state.agencies[i];
    }
    return null;
  }

  function isMobileLayout() {
    return mobileMq ? mobileMq.matches : window.innerWidth <= 999;
  }

  // ---------- 필터 ----------
  function matchesSource(n, filter) {
    if (filter === "전체") return true;
    return n.source === filter;
  }

  function filteredNotices(opts) {
    if (!state.data) return [];
    var ignoreAgency = !!(opts && opts.ignoreAgency);
    var tokens = getTokens();
    var agency = state.agency ? agencyById(state.agency) : null;
    return state.data.notices.filter(function (n) {
      if (!ignoreAgency) {
        if (agency) {
          if (!agencyMatchesNotice(agency, n)) return false;
        } else if (!matchesSource(n, state.source)) {
          return false;
        }
      }
      if (state.category !== "전체" && n.category !== state.category) return false;
      if (tokens.length) {
        var hay = [n.title, n.source, n.subSource, n.category, n.summary || "",
          n.office || "", n.apply_place || "", n.apply_method || "", n.target || "", n.period || ""]
          .join(" ").toLowerCase();
        for (var i = 0; i < tokens.length; i++) {
          if (!tokenMatches(hay, tokens[i])) return false;
        }
      }
      return true;
    });
  }

  // 현재 분류·검색어 기준으로 각 관공서에 해당하는 건수 (지도 핀 뱃지·관공서 칩)
  function agencyCounts() {
    var counts = {};
    state.agencies.forEach(function (ag) { counts[ag.id] = 0; });
    var base = filteredNotices({ ignoreAgency: true });
    base.forEach(function (n) {
      state.agencies.forEach(function (ag) {
        if (agencyMatchesNotice(ag, n)) counts[ag.id]++;
      });
    });
    return counts;
  }

  function hasActiveFilter() {
    return !!state.agency || state.source !== "전체" || state.category !== "전체" || state.query.trim() !== "";
  }

  // ---------- 카드 ----------
  function infoRow(label, valueHtml) {
    return '<div class="info-row"><dt class="info-k">' + label + '</dt>' +
      '<dd class="info-v">' + valueHtml + '</dd></div>';
  }

  function cardInfoHtml(n, tokens) {
    var rows = [];
    if (n.office) rows.push(infoRow("담당", highlight(n.office, tokens)));
    if (n.apply_place || n.apply_method || n.apply_url) {
      var parts = [];
      if (n.apply_method) parts.push('<span class="info-method">' + highlight(n.apply_method, tokens) + '</span>');
      if (n.apply_place) {
        var placeTxt = highlight(n.apply_place, tokens);
        if (n.apply_url && /^https?:\/\//i.test(n.apply_url)) {
          parts.push('<a class="info-link" href="' + escapeHtml(n.apply_url) + '" target="_blank" rel="noopener">' + placeTxt + ' ↗</a>');
        } else {
          parts.push('<span class="info-place">' + placeTxt + '</span>');
        }
      } else if (n.apply_url && /^https?:\/\//i.test(n.apply_url)) {
        parts.push('<a class="info-link" href="' + escapeHtml(n.apply_url) + '" target="_blank" rel="noopener">신청 페이지 ↗</a>');
      }
      if (parts.length) rows.push(infoRow("신청", parts.join(" ")));
    }
    if (n.target) rows.push(infoRow("대상", highlight(n.target, tokens)));
    if (n.period) rows.push(infoRow("기간", highlight(n.period, tokens)));
    if (!rows.length) return "";
    return '<dl class="card-info">' + rows.join("") + '</dl>';
  }

  function cardHtml(n, tokens) {
    var srcCls = srcClassFor(n.source);
    var catCls = CAT_CLASS[n.category] || "cat-공지";
    var title = highlight(n.title, tokens);
    var summary = n.summary ? highlight(n.summary, tokens) : "";
    var url = escapeHtml(n.url);
    var ag = agencyForNotice(n);
    var mapBtn = (ag && !ag.online && ag.lat != null)
      ? '<button type="button" class="map-link-btn" data-map-agency="' + escapeHtml(ag.id) + '" aria-label="' + escapeHtml(ag.name) + ' 지도에서 보기"><span aria-hidden="true">📍</span> 지도에서 보기</button>'
      : "";
    var dateHtml = n.hideDate
      ? ""
      : '<time class="date" datetime="' + escapeHtml(n.publishedAt) + '">' + escapeHtml(formatDate(n.publishedAt)) + '</time>';

    return (
      '<li class="card-item">' +
        '<article class="notice-card">' +
          '<div class="card-top">' +
            '<span class="badge ' + srcCls + '">' + escapeHtml(n.source) + '</span>' +
            '<span class="badge ' + catCls + '">' + escapeHtml(n.category) + '</span>' +
            dateHtml +
          '</div>' +
          '<h2 class="notice-title"><a href="' + url + '" target="_blank" rel="noopener">' + title + '</a></h2>' +
          (summary ? '<p class="notice-summary">' + summary + '</p>' : '') +
          cardInfoHtml(n, tokens) +
          '<div class="card-bottom">' +
            '<span class="subsource">' + escapeHtml(n.subSource) + '</span>' +
            '<span class="card-actions">' + mapBtn +
              '<a class="origin-link" href="' + url + '" target="_blank" rel="noopener" aria-label="' + escapeHtml(n.title) + ' 원문 보기">원문 보기 ↗</a>' +
            '</span>' +
          '</div>' +
        '</article>' +
      '</li>'
    );
  }

  // ---------- 관공서 배너 ----------
  function updateBanner(count) {
    var ag = state.agency ? agencyById(state.agency) : null;
    if (!ag) {
      els.agencyBanner.hidden = true;
      return;
    }
    els.agencyBanner.hidden = false;
    els.agencyBanner.setAttribute("data-tone", ag.tone || "gangnam");
    els.bannerName.textContent = ag.name;
    els.bannerAddress.textContent = ag.address;
    els.bannerCount.textContent = String(count);

    var dist = distanceToAgency(ag);
    if (ag.online) {
      els.bannerDist.hidden = true;
      els.bannerDist.removeAttribute("data-dist");
    } else if (dist != null) {
      els.bannerDist.hidden = false;
      els.bannerDist.classList.remove("is-hint");
      els.bannerDist.textContent = "내 위치에서 " + formatDistance(dist);
      els.bannerDist.setAttribute("data-dist", ag.id);
    } else {
      els.bannerDist.hidden = false;
      els.bannerDist.classList.add("is-hint");
      els.bannerDist.removeAttribute("data-dist");
      els.bannerDist.textContent = "내 위치를 찾으면 여기까지 거리를 알려드려요";
    }

    if (els.bannerSite) {
      if (ag.website) {
        els.bannerSite.hidden = false;
        els.bannerSite.href = ag.website;
        els.bannerSite.textContent = ag.online ? "온라인 포털 열기 ↗" : "기관 홈페이지 ↗";
      } else {
        els.bannerSite.hidden = true;
        els.bannerSite.removeAttribute("href");
      }
    }
    if (els.bannerNote) {
      if (ag.note) {
        els.bannerNote.hidden = false;
        els.bannerNote.textContent = ag.note;
      } else {
        els.bannerNote.hidden = true;
        els.bannerNote.textContent = "";
      }
    }
    if (ag.online || ag.lat == null || !(ag.mapUrl || ag.googleMapsUrl)) {
      els.bannerMap.hidden = true;
    } else {
      els.bannerMap.hidden = false;
      els.bannerMap.href = ag.mapUrl || ag.googleMapsUrl;
    }
  }

  // ---------- 관공서 바로 선택 칩 ----------
  function buildAgencyStrip() {
    if (!els.agencyStrip) return;
    els.agencyStrip.innerHTML = state.agencies.map(function (ag) {
      return (
        '<button type="button" class="agency-chip" data-agency="' + escapeHtml(ag.id) + '" data-tone="' + escapeHtml(ag.tone || "gangnam") + '" aria-pressed="false">' +
          '<span class="agency-chip-dot" aria-hidden="true"></span>' +
          '<span class="agency-chip-name">' + escapeHtml(ag.shortName) + '</span>' +
          '<span class="agency-chip-count">0</span>' +
          '<span class="agency-chip-dist" hidden></span>' +
        '</button>'
      );
    }).join("");
  }

  function updateAgencyStrip(counts) {
    if (!els.agencyStrip) return;
    Array.prototype.forEach.call(els.agencyStrip.querySelectorAll(".agency-chip"), function (btn) {
      var id = btn.getAttribute("data-agency");
      var on = state.agency === id;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");

      var countEl = btn.querySelector(".agency-chip-count");
      var c = counts && counts[id] != null ? counts[id] : 0;
      countEl.textContent = String(c);
      countEl.classList.toggle("zero", c === 0);

      var distEl = btn.querySelector(".agency-chip-dist");
      var dist = distanceToAgency(agencyById(id));
      if (dist != null) {
        distEl.hidden = false;
        distEl.textContent = formatDistance(dist);
      } else {
        distEl.hidden = true;
        distEl.textContent = "";
      }
    });
  }

  function scrollChipIntoView(id) {
    if (!els.agencyStrip) return;
    var btn = els.agencyStrip.querySelector('.agency-chip[data-agency="' + id + '"]');
    if (!btn) return;
    var left = btn.offsetLeft - (els.agencyStrip.clientWidth - btn.offsetWidth) / 2;
    if (els.agencyStrip.scrollWidth > els.agencyStrip.clientWidth) {
      try {
        els.agencyStrip.scrollTo({ left: Math.max(0, left), behavior: "smooth" });
      } catch (e) {
        els.agencyStrip.scrollLeft = Math.max(0, left);
      }
    }
  }

  // ---------- 지도 ----------
  function pinPos(ag) {
    if (isMobileLayout()) return ag.labelPosMobile || ag.labelPos || "right";
    return ag.labelPos || "right";
  }

  function makePinIcon(ag) {
    var offsetAttr = ag.offset ? ' data-offset="' + escapeHtml(ag.offset) + '"' : "";
    var html =
      '<div class="agency-pin" data-tone="' + escapeHtml(ag.tone || "gangnam") + '" data-pos="' + escapeHtml(pinPos(ag)) + '"' + offsetAttr + ' data-id="' + escapeHtml(ag.id) + '">' +
        '<span class="pin-dot" aria-hidden="true"></span>' +
        '<span class="pin-label">' +
          '<span class="pin-name">' + escapeHtml(ag.shortName) + '</span>' +
          '<span class="pin-count">0</span>' +
        '</span>' +
      '</div>';
    return L.divIcon({ className: "agency-pin-wrap", html: html, iconSize: [0, 0], iconAnchor: [0, 0] });
  }

  function addAgencyMarker(ag) {
    if (ag.online || ag.lat == null || ag.lng == null) return;
    var marker = L.marker([ag.lat, ag.lng], {
      icon: makePinIcon(ag),
      keyboard: true,
      title: ag.name,
      zIndexOffset: 100
    });
    marker.on("click", function () {
      selectAgency(ag.id, { scroll: true, fromMap: true });
    });
    marker.addTo(map);
    markers[ag.id] = marker;
  }

  function clearMarkers() {
    if (!map) return;
    Object.keys(markers).forEach(function (id) {
      if (markers[id]) map.removeLayer(markers[id]);
    });
    markers = {};
  }

  function rebuildMarkers() {
    if (!state.mapReady) return;
    clearMarkers();
    state.agencies.forEach(addAgencyMarker);
    buildAgencyStrip();
    updateAgencyStrip(state.counts);
  }

  function updateMarkerStates(counts) {
    if (!state.mapReady) return;
    var ag = state.agency ? agencyById(state.agency) : null;
    var groupAgencies = (!ag && state.source !== "전체") ? agenciesForSource(state.source) : [];

    state.agencies.forEach(function (a) {
      var marker = markers[a.id];
      if (!marker) return;
      var el = marker.getElement();
      if (!el) return;
      var pin = el.querySelector(".agency-pin");
      if (!pin) return;

      var selected = !!(ag && ag.id === a.id);
      var grouped = groupAgencies.some(function (g) { return g.id === a.id; });
      pin.classList.toggle("selected", selected);
      pin.classList.toggle("group", grouped);
      marker.setZIndexOffset(selected ? 1000 : (grouped ? 600 : 100));

      var c = counts && counts[a.id] != null ? counts[a.id] : 0;
      var countEl = pin.querySelector(".pin-count");
      if (countEl) {
        countEl.textContent = String(c);
        countEl.classList.toggle("zero", c === 0);
      }
      var dist = distanceToAgency(a);
      el.setAttribute("title", a.name + (dist != null ? " · 내 위치에서 " + formatDistance(dist) : "") + " · 소식 " + c + "건");
    });
  }

  function refreshPinIcons() {
    if (!state.mapReady) return;
    state.agencies.forEach(function (ag) {
      var marker = markers[ag.id];
      if (marker) marker.setIcon(makePinIcon(ag));
    });
    updateMarkerStates(state.counts);
  }

  function syncMapAttrs() {
    if (!map || !els.map) return;
    try {
      var c = map.getCenter();
      els.map.setAttribute("data-center", c.lat.toFixed(5) + "," + c.lng.toFixed(5));
      els.map.setAttribute("data-zoom", String(map.getZoom()));
    } catch (e) { /* 지도 준비 전 */ }
  }

  function updateCompactPins() {
    if (!map || !els.map) return;
    var compact = state.district === "all" && map.getZoom() < 13;
    els.map.classList.toggle("pins-compact", compact);
    syncMapAttrs();
  }

  function setupTiles() {
    if (tileState) {
      if (tileState.layer) map.removeLayer(tileState.layer);
      clearTimeout(tileState.timer);
    }
    tileState = { layer: null, name: null, loaded: 0, failed: 0, timer: null, gaveUp: false };
    attachTileLayer("osm");
  }

  // 밝은 톤의 OpenStreetMap 타일을 먼저 쓰고, 실패하면 Esri 라이트 그레이로 한 번 더 시도한다.
  // 둘 다 실패하면 지도 배경은 은은한 격자로 두고 핀·라벨·거리 정보는 그대로 쓴다.
  function attachTileLayer(name) {
    var configs = {
      osm: {
        url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        options: {
          maxZoom: 19,
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors'
        }
      },
      esri: {
        url: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        options: {
          maxZoom: 16,
          attribution: 'Tiles &copy; <a href="https://www.esri.com/" target="_blank" rel="noopener">Esri</a> — Esri, HERE, Garmin, &copy; OpenStreetMap contributors'
        }
      }
    };
    var cfg = configs[name];
    tileState.name = name;
    tileState.loaded = 0;
    tileState.failed = 0;
    tileState.layer = L.tileLayer(cfg.url, cfg.options);

    tileState.layer.on("tileload", function () {
      tileState.loaded++;
    });
    tileState.layer.on("tileerror", function (e) {
      tileState.failed++;
      if (e && e.tile) e.tile.style.visibility = "hidden";
      if (tileState.failed >= 3) handleTileProblem();
    });
    tileState.layer.addTo(map);

    clearTimeout(tileState.timer);
    tileState.timer = setTimeout(function () {
      if (tileState.loaded === 0) handleTileProblem();
    }, 6000);
  }

  function handleTileProblem() {
    if (!tileState || tileState.gaveUp) return;
    clearTimeout(tileState.timer);
    if (tileState.name === "osm") {
      if (tileState.layer) map.removeLayer(tileState.layer);
      tileState.layer = null;
      attachTileLayer("esri");
      return;
    }
    tileState.gaveUp = true;
    if (els.mapNotice) {
      els.mapNotice.hidden = false;
      els.mapNotice.textContent = "지도 배경을 불러오지 못했어요. 핀·라벨·거리 정보는 그대로 사용할 수 있어요.";
    }
  }

  function drawUserLocation() {
    if (!state.mapReady || !state.user) return;
    if (userLayer) {
      map.removeLayer(userLayer);
      userLayer = null;
    }
    userLayer = L.layerGroup();
    var acc = state.user.accuracy || 0;
    if (acc > 0 && acc < 1500) {
      L.circle([state.user.lat, state.user.lng], {
        radius: acc, stroke: true, color: "#1f6feb", weight: 1, opacity: 0.35,
        fillColor: "#1f6feb", fillOpacity: 0.10, interactive: false
      }).addTo(userLayer);
    }
    L.circleMarker([state.user.lat, state.user.lng], {
      radius: 15, stroke: false, fillColor: "#1f6feb", fillOpacity: 0.16, interactive: false
    }).addTo(userLayer);
    L.circleMarker([state.user.lat, state.user.lng], {
      radius: 7, stroke: true, color: "#ffffff", weight: 3,
      fillColor: "#1f6feb", fillOpacity: 1, interactive: false
    }).addTo(userLayer);
    userLayer.addTo(map);
  }

  function applyDefaultView() {
    if (!state.mapReady || !state.agencies.length) return;
    var placed = state.agencies.filter(function (a) { return !a.online && a.lat != null && a.lng != null; });
    if (!placed.length) return;

    if (state.district === "all") {
      map.fitBounds(L.latLngBounds(placed.map(function (a) { return [a.lat, a.lng]; })), {
        paddingTopLeft: [14, 14], paddingBottomRight: [14, 14], maxZoom: 11.5
      });
      updateCompactPins();
      return;
    }

    var focusPlaced = placed.filter(function (a) { return a.district !== "common"; });
    if (!focusPlaced.length) focusPlaced = placed;

    if (state.user) {
      var user = state.user;
      var sorted = focusPlaced.slice().sort(function (a, b) {
        return distanceKm(user.lat, user.lng, a.lat, a.lng) - distanceKm(user.lat, user.lng, b.lat, b.lng);
      });
      var nearest = distanceKm(user.lat, user.lng, sorted[0].lat, sorted[0].lng);
      if (nearest > 30) {
        map.setView([user.lat, user.lng], 13);
        return;
      }
      var pts = [[user.lat, user.lng]];
      sorted.forEach(function (a, i) {
        if (i < 3 || distanceKm(user.lat, user.lng, a.lat, a.lng) <= 6) pts.push([a.lat, a.lng]);
      });
      map.fitBounds(L.latLngBounds(pts), {
        paddingTopLeft: [24, 24], paddingBottomRight: [24, 24], maxZoom: 15
      });
      updateCompactPins();
      return;
    }

    var bounds = L.latLngBounds(focusPlaced.map(function (a) { return [a.lat, a.lng]; }));
    var pad = isMobileLayout() ? 14 : 20;
    map.fitBounds(bounds, {
      paddingTopLeft: [pad, pad], paddingBottomRight: [pad, pad], maxZoom: 13.5
    });
    updateCompactPins();
  }

  function focusDistrict(slug, animate) {
    if (!state.mapReady) return;
    if (slug === "all") {
      applyDefaultView();
      return;
    }
    var meta = districtMeta(slug);
    if (!meta || !meta.center || meta.center.lat == null || meta.center.lng == null) {
      applyDefaultView();
      return;
    }
    var target = [meta.center.lat, meta.center.lng];
    if (animate) {
      map.flyTo(target, 13, { duration: 0.5 });
    } else {
      map.setView(target, 13);
    }
    updateCompactPins();
  }

  function initMap() {
    if (typeof L === "undefined" || !els.map) {
      // Leaflet CDN을 불러오지 못한 경우: 지도 패널만 접고 목록은 그대로 쓴다.
      if (els.mapPanel) els.mapPanel.hidden = true;
      if (els.appLayout) els.appLayout.classList.remove("has-map");
      return false;
    }
    // Leaflet이 컨테이너 크기를 재기 전에 2단 레이아웃을 먼저 적용한다.
    if (els.appLayout) els.appLayout.classList.add("has-map");
    map = L.map(els.map, {
      zoomControl: false,
      zoomSnap: 0.5,
      zoomDelta: 0.5,
      wheelPxPerZoomLevel: 90,
      minZoom: 10,
      maxZoom: 18,
      center: DEFAULT_CENTER,
      zoom: 13
    });
    L.control.zoom({ position: "topright" }).addTo(map);
    if (map.attributionControl) map.attributionControl.setPrefix(false);
    map.on("zoomend", updateCompactPins);
    map.on("moveend", syncMapAttrs);

    setupTiles();
    state.mapReady = true;
    map.invalidateSize();
    return true;
  }

  // ---------- 선택/해제 ----------
  function selectAgency(id, opts) {
    opts = opts || {};
    var ag = agencyById(id);
    if (!ag) return;

    state.agency = ag.id;
    state.source = ag.group;
    render(true);
    updateAgencyStrip(state.counts);
    updateMarkerStates(state.counts);
    scrollChipIntoView(ag.id);

    if (state.mapReady && opts.focusMap !== false && !ag.online && ag.lat != null) {
      var inView = map.getBounds().contains([ag.lat, ag.lng]);
      if (!inView) {
        map.flyTo([ag.lat, ag.lng], Math.max(map.getZoom(), 14), { duration: 0.45 });
      } else if (opts.pan) {
        map.panInside([ag.lat, ag.lng], { padding: [40, 40] });
      }
    }

    if (opts.scroll && isMobileLayout()) {
      window.requestAnimationFrame(function () {
        if (!els.agencyBanner.hidden) {
          els.agencyBanner.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    }
  }

  function clearAgencySelection(opts) {
    opts = opts || {};
    state.agency = null;
    if (opts.resetSource) state.source = "전체";
    render(true);
    updateAgencyStrip(state.counts);
    updateMarkerStates(state.counts);
    if (opts.defaultView) applyDefaultView();
  }

  function resetAllFilters() {
    state.source = "전체";
    state.category = "전체";
    state.query = "";
    state.agency = null;
    els.searchInput.value = "";
    render(true);
    updateAgencyStrip(state.counts);
    updateMarkerStates(state.counts);
    applyDefaultView();
  }

  // ---------- 위치 ----------
  function setLocationStatus(text, tone) {
    if (!els.locationStatus) return;
    els.locationStatus.textContent = text;
    if (tone) els.locationStatus.setAttribute("data-tone", tone);
    else els.locationStatus.removeAttribute("data-tone");
  }

  function setLocateBusy(busy) {
    if (!els.locateBtn) return;
    els.locateBtn.disabled = busy;
    els.locateBtn.innerHTML = busy
      ? '<span aria-hidden="true">📍</span> 위치 찾는 중…'
      : '<span aria-hidden="true">📍</span> 내 위치 찾기';
  }

  function findMyLocation(isAuto) {
    if (!("geolocation" in navigator)) {
      setLocationStatus("이 브라우저에서는 위치 기능을 지원하지 않아 기본 위치로 보여드려요.", "warn");
      return;
    }
    setLocateBusy(true);
    setLocationStatus("현재 위치를 확인하고 있어요…", "");

    navigator.geolocation.getCurrentPosition(function (pos) {
      setLocateBusy(false);
      var c = pos.coords;
      state.user = { lat: c.latitude, lng: c.longitude, accuracy: c.accuracy || 0 };
      drawUserLocation();

      var accText = state.user.accuracy > 0 ? " (정확도 ±" + Math.round(state.user.accuracy) + "m)" : "";
      setLocationStatus("🔵 내 위치 기준 거리를 표시하고 있어요" + accText + ".", "ok");
      render(false);
      focusOnUserAndNearby();
      updateAgencyStrip(state.counts);
      updateMarkerStates(state.counts);
      updateBanner(countFromLastRender);
    }, function (err) {
      setLocateBusy(false);
      var msg;
      if (err && err.code === 1) {
        msg = "위치 권한이 허용되지 않아 거리 표시 없이 기본 위치로 보여드려요.";
      } else if (err && err.code === 3) {
        msg = "위치 확인이 늦어져 기본 위치로 보여드려요. 잠시 후 다시 시도해 보세요.";
      } else {
        msg = "위치를 확인할 수 없어 기본 위치로 보여드려요.";
      }
      setLocationStatus(msg, "warn");
      if (!isAuto && state.mapReady && !state.user) applyDefaultView();
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }

  function focusOnUserAndNearby() {
    if (!state.mapReady || !state.user) return;
    applyDefaultView();
  }

  var countFromLastRender = 0;

  // ---------- 렌더 ----------
  function updateChipStates() {
    Array.prototype.forEach.call(els.sourceChips.querySelectorAll(".chip"), function (b) {
      var on = b.getAttribute("data-source") === state.source;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    Array.prototype.forEach.call(els.categoryChips.querySelectorAll(".chip"), function (b) {
      var on = b.getAttribute("data-category") === state.category;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    Array.prototype.forEach.call(document.querySelectorAll(".quick-tag"), function (b) {
      b.classList.toggle("active", b.getAttribute("data-q") === state.query.trim());
    });
    if (els.commonToggle) {
      els.commonToggle.classList.toggle("active", state.commonIncluded);
      els.commonToggle.setAttribute("aria-pressed", state.commonIncluded ? "true" : "false");
    }
    els.clearSearch.hidden = state.query === "";
    els.resetFilters.hidden = !hasActiveFilter();
  }

  function render(resetShown) {
    if (!state.data) return;
    if (resetShown) state.shown = PAGE_SIZE;

    var tokens = expandTokens(getTokens());
    var results = filteredNotices();
    var total = state.data.notices.length;
    var ag = state.agency ? agencyById(state.agency) : null;

    state.counts = agencyCounts();
    countFromLastRender = results.length;

    updateChipStates();
    updateBanner(results.length);
    updateAgencyStrip(state.counts);
    updateMarkerStates(state.counts);

    var prefix = ag ? (ag.name + " · ") : "";

    if (results.length === 0) {
      els.resultSummary.textContent = prefix + "전체 " + total + "건 · 조건에 맞는 공지 0건";
      els.list.innerHTML = "";
      els.emptyState.hidden = false;
      els.loadMore.hidden = true;
      return;
    }

    els.emptyState.hidden = true;
    var slice = results.slice(0, state.shown);
    els.list.innerHTML = slice.map(function (n) { return cardHtml(n, tokens); }).join("");

    els.resultSummary.textContent = prefix + (hasActiveFilter()
      ? "조건에 맞는 공지 " + results.length + "건 (전체 " + total + "건)"
      : "전체 " + total + "건");

    var remaining = results.length - slice.length;
    if (remaining > 0) {
      els.loadMore.hidden = false;
      els.loadMore.textContent = "더 보기 (" + Math.min(PAGE_SIZE, remaining) + "건 · 남은 " + remaining + "건)";
    } else {
      els.loadMore.hidden = true;
    }
  }

  // ---------- 자치구 데이터 ----------
  function fetchJson(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  function districtMeta(slug) {
    if (!state.index || !state.index.districts) return null;
    for (var i = 0; i < state.index.districts.length; i++) {
      if (state.index.districts[i].slug === slug) return state.index.districts[i];
    }
    return null;
  }

  function sortNotices(list) {
    return list.slice().sort(function (a, b) {
      var ga = a.hideDate ? 0 : 1, gb = b.hideDate ? 0 : 1;
      if (ga !== gb) return ga - gb;
      if (a.publishedAt !== b.publishedAt) return a.publishedAt < b.publishedAt ? 1 : -1;
      var ra = a.rank || 0, rb = b.rank || 0;
      if (ra !== rb) return rb - ra;
      return a.id < b.id ? 1 : (a.id > b.id ? -1 : 0);
    });
  }

  function combineDataset() {
    var notices = [];
    var agencies = [];
    var sourceMap = {};
    if (state.districtData) {
      (state.districtData.notices || []).forEach(function (n) {
        notices.push(n);
        sourceMap[n.source] = true;
      });
      (state.districtData.agencies || []).forEach(function (a) {
        if (!agencies.some(function (x) { return x.id === a.id; })) agencies.push(a);
      });
    }
    if (state.common && state.commonIncluded) {
      (state.common.notices || []).forEach(function (n) {
        notices.push(n);
        sourceMap[n.source] = true;
      });
      (state.common.agencies || []).forEach(function (a) {
        if (!agencies.some(function (x) { return x.id === a.id; })) agencies.push(a);
      });
    }
    var sources = Object.keys(sourceMap).sort(function (a, b) {
      return sourceRank(a) - sourceRank(b) || (a < b ? -1 : (a > b ? 1 : 0));
    });
    state.data = {
      notices: sortNotices(notices),
      total: notices.length,
      sources: sources,
      generatedAt: (state.districtData && state.districtData.generatedAt) ||
        (state.common && state.common.generatedAt) || ""
    };
    state.agencies = agencies;
  }

  function buildSourceChips() {
    var sources = (state.data && state.data.sources) || [];
    var html = '<button type="button" class="chip' + (state.source === "전체" ? " active" : "") +
      '" data-source="전체" aria-pressed="' + (state.source === "전체" ? "true" : "false") + '">전체</button>';
    sources.forEach(function (s) {
      var on = state.source === s;
      html += '<button type="button" class="chip' + (on ? " active" : "") + '" data-source="' + escapeHtml(s) +
        '" aria-pressed="' + (on ? "true" : "false") + '">' + escapeHtml(sourceLabel(s)) + '</button>';
    });
    els.sourceChips.innerHTML = html;
  }

  function populateDistrictSelect() {
    if (!els.districtSelect || !state.index) return;
    var html = "";
    state.index.districts.forEach(function (d) {
      var cnt = d.counts && d.counts.total != null ? " (" + d.counts.total + "건)" : "";
      html += '<option value="' + escapeHtml(d.slug) + '">' + escapeHtml(d.name + cnt) + '</option>';
    });
    html += '<option value="all">서울 전체 (25개 자치구)</option>';
    els.districtSelect.innerHTML = html;
  }

  function updateHeader() {
    if (!state.index || !state.data) return;
    var slug = state.district;
    var dmeta = slug === "all" ? null : districtMeta(slug);
    var explicit = !!state.explicitDistrict;   // false = 루트(/) 기본 화면(강남구 데이터)
    var total = state.data.notices.length;
    els.updatedAt.textContent = formatGeneratedAt(state.data.generatedAt || state.index.generatedAt);
    els.totalCount.textContent = String(total);

    // 제목: 기본 '/'·서울 전체 = '서울 동네 공지·혜택 모음', 특정 구 직접 선택 = '{구이름} 공지·혜택 모음'
    var seoulHeading = "서울 동네 공지·혜택 모음";
    var heading, eyebrow, desc, title, metaDesc;
    if (slug === "all" || !explicit) {
      heading = seoulHeading;
      eyebrow = slug === "all" ? "SEOUL 25 DISTRICTS · ALL" : "SEOUL 25 DISTRICTS · GANGNAM · GAEPO";
      title = seoulHeading + " — 서울 25개 자치구 구청·보건소·육아지원센터·서울시·보조금24 | notice.mohading.com";
      metaDesc = "서울 25개 자치구의 구청·보건소·육아종합지원센터와 서울시·탄생육아 몽땅정보통·보조금24의 공지·행사·육아·혜택을 한 곳에서 모아 봅니다.";
      if (slug === "all") {
        desc = "서울 25개 자치구의 구청·보건소·육아종합지원센터와 서울시·탄생육아 몽땅정보통·보조금24의 공식 게시판·Open API를 한 곳에 모았습니다. 지역 선택에서 자치구를 고르면 그 구만 빠르게 불러옵니다.";
        els.scopeNote.textContent = "서울 전체 " + total + "건";
        if (els.districtHint) els.districtHint.textContent = "서울 25개 자치구 전체 보기 · 지도를 확대하면 핀 이름이 보여요";
      } else {
        // 루트 기본 화면: 보여주는 데이터는 강남구(기본 지역)이지만 제목은 서울 전체 서비스명
        desc = "서울 25개 자치구의 구청·보건소·육아종합지원센터와 서울시·탄생육아 몽땅정보통·보조금24의 공식 게시판·Open API를 한 곳에 모았습니다. 지금은 기본 지역인 강남구 소식을 보여드리며, 위 지역 선택에서 다른 자치구나 서울 전체로 바꿀 수 있어요.";
        var ownDefault = state.districtData && state.districtData.total != null ? state.districtData.total : 0;
        var commonDefault = (state.commonIncluded && state.common && state.common.total != null) ? state.common.total : 0;
        els.scopeNote.textContent = "강남구 " + ownDefault + "건" +
          (state.commonIncluded ? (" + 공통 " + commonDefault + "건") : " · 공통 제외");
        if (els.districtHint) els.districtHint.textContent = "기본 화면 · 강남구 · 구청·보건소·육아종합지원센터 · 개포동";
      }
    } else if (dmeta) {
      heading = dmeta.name + " 공지·혜택 모음";
      eyebrow = slug === "gangnam" ? "SEOUL 25 DISTRICTS · GANGNAM · GAEPO" : ("SEOUL 25 DISTRICTS · " + dmeta.name);
      var agNames = (state.districtData && state.districtData.agencies ? state.districtData.agencies : [])
        .map(function (a) { return a.name; });
      var commonNames = (state.commonIncluded && state.common && state.common.agencies)
        ? state.common.agencies.map(function (a) { return a.name; }) : [];
      desc = agNames.concat(commonNames).join(" · ") +
        "의 공식 게시판·Open API를 한 곳에 모았습니다. 카드에서 담당 관공서 · 신청처 · 대상 · 기간을 확인하고, 지도의 관공서 핀을 누르면 그 기관의 소식만 골라 볼 수 있어요.";
      title = heading + " — " + dmeta.name + "청·보건소·육아지원센터·서울시·보조금24 | notice.mohading.com";
      metaDesc = dmeta.name + "청·보건소·육아종합지원센터와 서울시·탄생육아 몽땅정보통·보조금24의 공지·행사·육아·혜택을 한 곳에서 모아 봅니다.";
      var own = state.districtData && state.districtData.total != null ? state.districtData.total : 0;
      var commonCount = (state.commonIncluded && state.common && state.common.total != null) ? state.common.total : 0;
      els.scopeNote.textContent = dmeta.name + " " + own + "건" +
        (state.commonIncluded ? (" + 공통 " + commonCount + "건") : " · 공통 제외");
      if (els.districtHint) {
        els.districtHint.textContent = dmeta.name + " · 구청·보건소·육아종합지원센터" +
          (slug === "gangnam" ? " · 개포동" : "");
      }
    }
    if (!heading) return;
    els.pageHeading.textContent = heading;
    els.headEyebrow.textContent = eyebrow;
    els.headDesc.textContent = desc;
    document.title = title;
    var md = document.querySelector('meta[name="description"]');
    if (md) md.setAttribute("content", metaDesc);
    var ogt = document.querySelector('meta[property="og:title"]');
    if (ogt) ogt.setAttribute("content", heading + " | notice.mohading.com");
    var ogd = document.querySelector('meta[property="og:description"]');
    if (ogd) ogd.setAttribute("content", metaDesc);
    var twt = document.querySelector('meta[name="twitter:title"]');
    if (twt) twt.setAttribute("content", heading + " | notice.mohading.com");
    var twd = document.querySelector('meta[name="twitter:description"]');
    if (twd) twd.setAttribute("content", metaDesc);

    // canonical·og:url 도 현재 선택한 주소에 맞춰 갱신 (루트 기본 = /, 특정 구·서울 전체 = ?district={slug})
    var canonicalUrl = "https://notice.mohading.com/" + (explicit ? "?district=" + encodeURIComponent(slug) : "");
    var canonical = document.querySelector('link[rel="canonical"]');
    if (canonical) canonical.setAttribute("href", canonicalUrl);
    var ogurl = document.querySelector('meta[property="og:url"]');
    if (ogurl) ogurl.setAttribute("content", canonicalUrl);
  }

  function applyDataset() {
    combineDataset();
    if (state.agency && !agencyById(state.agency)) {
      state.agency = null;
      state.source = "전체";
    }
    if (state.source !== "전체" && state.data.sources.indexOf(state.source) === -1) {
      state.source = "전체";
    }
    buildSourceChips();
    updateHeader();
    if (state.mapReady) rebuildMarkers();
    updateChipStates();
  }

  function loadDistrictData(slug) {
    if (state.cache[slug]) return Promise.resolve(state.cache[slug]);
    if (slug === "all") {
      var tasks = state.index.districts.map(function (d) {
        if (state.cache[d.slug]) return Promise.resolve(state.cache[d.slug]);
        return fetchJson(DISTRICT_URL_PREFIX + d.slug + ".json").then(function (data) {
          state.cache[d.slug] = data;
          return data;
        });
      });
      return Promise.all(tasks).then(function (list) {
        var notices = [];
        var agencies = [];
        list.forEach(function (d) {
          (d.notices || []).forEach(function (n) { notices.push(n); });
          (d.agencies || []).forEach(function (a) { agencies.push(a); });
        });
        var combined = {
          slug: "all",
          name: "서울 전체",
          generatedAt: state.index.generatedAt,
          total: notices.length,
          notices: notices,
          agencies: agencies
        };
        state.cache.all = combined;
        return combined;
      });
    }
    return fetchJson(DISTRICT_URL_PREFIX + slug + ".json").then(function (data) {
      state.cache[slug] = data;
      return data;
    });
  }

  function updateUrl(slug) {
    try {
      var url = new URL(window.location.href);
      // 루트 기본 화면만 쿼리를 지운다. 콤보박스·URL로 특정 구를 고른 경우엔 강남구라도 ?district=gangnam 유지
      if (!state.explicitDistrict) url.searchParams.delete("district");
      else url.searchParams.set("district", slug);
      var qs = url.searchParams.toString();
      window.history.replaceState(null, "", url.pathname + (qs ? "?" + qs : "") + url.hash);
    } catch (e) { /* URL API 미지원 시 생략 */ }
  }

  function initialDistrictFromUrl() {
    var val = "";
    try {
      val = (new URLSearchParams(window.location.search).get("district") || "").trim();
    } catch (e) { val = ""; }
    if (!val) return { slug: DEFAULT_DISTRICT, explicit: false };
    if (val === "all" || val === "서울전체" || val === "서울") return { slug: "all", explicit: true };
    if (districtMeta(val)) return { slug: val, explicit: true };
    var ds = (state.index && state.index.districts) || [];
    for (var i = 0; i < ds.length; i++) {
      if (ds[i].name === val || ds[i].shortName === val) return { slug: ds[i].slug, explicit: true };
    }
    return { slug: DEFAULT_DISTRICT, explicit: false };
  }

  function selectDistrict(slug, opts) {
    opts = opts || {};
    if (!state.index) return;
    if (slug !== "all" && !districtMeta(slug)) slug = DEFAULT_DISTRICT;
    if (!opts.force && state.district === slug && state.explicitDistrict) return;

    els.resultSummary.textContent = "공지를 불러오는 중…";
    if (els.districtSelect) els.districtSelect.disabled = true;
    state.district = slug;
    state.explicitDistrict = true;   // 콤보박스에서 고른 구는 제목·canonical 도 그 구 기준으로

    loadDistrictData(slug).then(function (data) {
      state.districtData = data;
      if (!opts.keepFilters) {
        state.agency = null;
        state.source = "전체";
        state.category = "전체";
        state.query = "";
        els.searchInput.value = "";
      }
      state.shown = PAGE_SIZE;
      if (els.districtSelect) {
        els.districtSelect.value = slug;
        els.districtSelect.disabled = false;
      }
      applyDataset();
      if (state.mapReady) {
        if (opts.initial) applyDefaultView();
        else focusDistrict(slug, true);
      }
      render(true);
      updateUrl(slug);
    }).catch(function (err) {
      console.error("지역 데이터 로드 실패:", err);
      if (els.districtSelect) els.districtSelect.disabled = false;
      els.resultSummary.textContent = "공지 데이터를 불러오지 못했어요.";
      els.errorState.hidden = false;
    });
  }

  // ---------- 초기 로드 ----------
  function load() {
    els.errorState.hidden = true;
    Promise.all([fetchJson(INDEX_URL), fetchJson(COMMON_URL)]).then(function (res) {
      state.index = res[0];
      state.common = res[1];
      if (!state.index || !Array.isArray(state.index.districts)) throw new Error("잘못된 지역 색인 형식");
      if (!state.common || !Array.isArray(state.common.notices)) throw new Error("잘못된 공통 데이터 형식");

      populateDistrictSelect();
      initMap();

      var init = initialDistrictFromUrl();
      var slug = init.slug;
      state.district = slug;
      state.explicitDistrict = init.explicit;
      if (els.districtSelect) els.districtSelect.value = slug;
      return loadDistrictData(slug).then(function (data) {
        state.districtData = data;
        applyDataset();
        if (state.mapReady) {
          rebuildMarkers();
          applyDefaultView();
        }
        render(true);
        updateUrl(slug);
        autoLocateIfGranted();
      });
    }).catch(function (err) {
      console.error("공지 데이터 로드 실패:", err);
      els.updatedAt.textContent = "불러오기 실패";
      els.totalCount.textContent = "–";
      els.resultSummary.textContent = "공지 데이터를 불러오지 못했어요.";
      els.list.innerHTML = "";
      els.emptyState.hidden = true;
      els.errorState.hidden = false;
      els.loadMore.hidden = true;
    });
  }

  function autoLocateIfGranted() {
    if (!navigator.permissions || !navigator.permissions.query) return;
    navigator.permissions.query({ name: "geolocation" }).then(function (p) {
      if (p.state === "granted") {
        findMyLocation(true);
      }
      if (p.onchange !== undefined) {
        p.onchange = function () {
          if (p.state === "granted" && !state.user) findMyLocation(true);
        };
      }
    }).catch(function () { /* 권한 API 미지원 → 버튼 클릭 시에만 요청 */ });
  }

  // ---------- 이벤트 ----------
  if (els.districtSelect) {
    els.districtSelect.addEventListener("change", function () {
      selectDistrict(els.districtSelect.value);
    });
  }

  if (els.commonToggle) {
    els.commonToggle.addEventListener("click", function () {
      state.commonIncluded = !state.commonIncluded;
      applyDataset();
      render(true);
    });
  }

  els.sourceChips.addEventListener("click", function (e) {
    var b = e.target.closest("button[data-source]");
    if (!b) return;
    var src = b.getAttribute("data-source");
    state.source = src;

    var group = agenciesForSource(src);
    if (group.length === 1) {
      // 구청·보건소·육아지원센터·서울시 칩은 해당 관공서 선택과 같다.
      state.agency = group[0].id;
      render(true);
      updateAgencyStrip(state.counts);
      updateMarkerStates(state.counts);
      scrollChipIntoView(group[0].id);
      if (state.mapReady && group[0].lat != null && !group[0].online &&
          !map.getBounds().contains([group[0].lat, group[0].lng])) {
        map.flyTo([group[0].lat, group[0].lng], Math.max(map.getZoom(), 14), { duration: 0.45 });
      }
      return;
    }

    state.agency = null;
    render(true);
    updateAgencyStrip(state.counts);
    updateMarkerStates(state.counts);

    if (group.length > 1 && state.mapReady) {
      var placed = group.filter(function (a) { return a.lat != null && a.lng != null; });
      if (placed.length) {
        map.fitBounds(L.latLngBounds(placed.map(function (a) { return [a.lat, a.lng]; })), {
          paddingTopLeft: [30, 30], paddingBottomRight: [30, 30], maxZoom: 14
        });
      }
    }
  });

  els.categoryChips.addEventListener("click", function (e) {
    var b = e.target.closest("button[data-category]");
    if (!b) return;
    state.category = b.getAttribute("data-category");
    render(true);
  });

  if (els.agencyStrip) {
    els.agencyStrip.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-agency]");
      if (!b) return;
      selectAgency(b.getAttribute("data-agency"), { scroll: true });
    });
  }

  els.bannerClear.addEventListener("click", function () {
    clearAgencySelection({ resetSource: true, defaultView: true });
  });

  if (els.locateBtn) {
    els.locateBtn.addEventListener("click", function () {
      findMyLocation(false);
    });
  }

  var searchTimer = null;
  els.searchInput.addEventListener("input", function () {
    var val = els.searchInput.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(function () {
      state.query = val;
      render(true);
    }, 90);
  });
  els.searchInput.addEventListener("keydown", function (e) {
    if (e.key === "Enter") {
      clearTimeout(searchTimer);
      state.query = els.searchInput.value;
      render(true);
    }
  });

  els.clearSearch.addEventListener("click", function () {
    els.searchInput.value = "";
    state.query = "";
    render(true);
    els.searchInput.focus();
  });

  els.quickTags.addEventListener("click", function (e) {
    var b = e.target.closest("button.quick-tag");
    if (!b) return;
    var q = b.getAttribute("data-q") || "";
    // 이미 같은 검색어면 한 번 더 눌러 해제
    if (state.query.trim() === q) {
      state.query = "";
      els.searchInput.value = "";
    } else {
      state.query = q;
      els.searchInput.value = q;
    }
    render(true);
  });

  els.resetFilters.addEventListener("click", resetAllFilters);
  els.emptyReset.addEventListener("click", resetAllFilters);

  els.loadMore.addEventListener("click", function () {
    state.shown += PAGE_SIZE;
    render(false);
  });

  // 카드의 '📍 지도에서 보기' → 해당 관공서 선택 + 핀으로 이동(모바일은 지도로 스크롤)
  els.list.addEventListener("click", function (e) {
    var btn = e.target.closest("button[data-map-agency]");
    if (!btn) return;
    var id = btn.getAttribute("data-map-agency");
    var ag = agencyById(id);
    if (!ag) return;
    selectAgency(id, { scroll: false, focusMap: false });
    if (state.mapReady && ag.lat != null) {
      map.flyTo([ag.lat, ag.lng], Math.max(map.getZoom(), 15), { duration: 0.6 });
    }
    if (isMobileLayout()) {
      window.setTimeout(function () {
        if (els.mapPanel) els.mapPanel.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    }
  });

  els.retryLoad.addEventListener("click", load);

  // 화면 폭이 바뀌면(예: 폴드8 커버↔펼침) 핀 라벨 방향과 지도 크기를 다시 맞춘다.
  if (mobileMq) {
    var onBreakpointChange = function () {
      if (!state.mapReady) return;
      refreshPinIcons();
      map.invalidateSize();
      if (!state.agency && !state.user) applyDefaultView();
      render(false);
    };
    if (mobileMq.addEventListener) mobileMq.addEventListener("change", onBreakpointChange);
    else if (mobileMq.addListener) mobileMq.addListener(onBreakpointChange);
  }

  window.addEventListener("resize", function () {
    if (state.mapReady) map.invalidateSize();
  });

  load();
})();
