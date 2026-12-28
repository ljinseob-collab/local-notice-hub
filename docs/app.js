/* 우리 동네 지원금·혜택·행사 (notice.mohading.com) — 프론트엔드 (자치구 전환 + 지도 연동) */
(function () {
  "use strict";

  var INDEX_URL = "data/districts-index.json";
  var COMMON_URL = "data/common.json";
  var DISTRICT_URL_PREFIX = "data/districts/";
  var PAGE_SIZE = 30;
  var BENEFIT_PAGE = 30;
  var MOBILE_QUERY = "(max-width: 999px)";
  var DEFAULT_DISTRICT = "gangnam";

  // v2 1단계 — 혜택 탭 필터(원클릭 칩 3줄). 고른 조건은 localStorage에 저장한다.
  var VIEW_STORE_KEY = "notice-v2-filters-v1";
  var LIFES = ["전체", "임신/출산", "영유아", "청년", "중장년", "어르신"];
  var CONDS = ["전체", "누구나", "신혼/다자녀", "무주택", "소상공인", "취약계층"];
  var APPLYS = ["전체", "온라인 가능", "방문 필요"];
  var B_DEFAULT = { view: "benefit", life: "전체", cond: "전체", apply: "전체" };

  // 7일 배지 (2026-12-28) — NEW · 마감 D-N · 한 카드 최대 3개
  var NEW_WINDOW_DAYS = 7;       // publishedAt(일반)·firstSeenAt(상시) 기준 7일 이내
  var DEADLINE_WINDOW_DAYS = 7;  // 오늘(KST) 기준 D-0 ~ D-7
  var MAX_CARD_BADGES = 3;       // 336px 모바일 줄바꿈 보호
  var TODAY_CACHE = null;
  // 위치 권한이 없거나 실패했을 때 지도의 기본 중심 (강남구 중심)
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
    benefitShown: BENEFIT_PAGE,
    view: B_DEFAULT.view,   // "benefit"(기본, 지원금·혜택) | "news"(동네소식·행사)
    life: B_DEFAULT.life,
    cond: B_DEFAULT.cond,
    apply: B_DEFAULT.apply,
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
    subtitleCount: document.getElementById("subtitleCount"),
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
    loadMore: document.getElementById("loadMore"),
    // v2 탭·혜택
    tabBenefit: document.getElementById("tabBenefit"),
    tabNews: document.getElementById("tabNews"),
    benefitView: document.getElementById("benefitView"),
    newsView: document.getElementById("newsView"),
    missedCount: document.getElementById("missedCount"),
    missedSub: document.getElementById("missedSub"),
    benefitReset: document.getElementById("benefitReset"),
    lifeChips: document.getElementById("lifeChips"),
    condChips: document.getElementById("condChips"),
    applyChips: document.getElementById("applyChips"),
    benefitList: document.getElementById("benefitList"),
    benefitEmpty: document.getElementById("benefitEmpty"),
    benefitEmptyReset: document.getElementById("benefitEmptyReset"),
    benefitMore: document.getElementById("benefitMore")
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
  // GA4 커스텀 이벤트 — gtag가 없으면(광고 차단 등) 조용히 넘어간다.
  function trackEvent(name, params) {
    if (typeof window.gtag === "function") {
      try { window.gtag("event", name, params || {}); } catch (e) { /* 무시 */ }
    }
  }

  function noticeById(id) {
    if (!state.data || !state.data.notices) return null;
    for (var i = 0; i < state.data.notices.length; i++) {
      if (state.data.notices[i].id === id) return state.data.notices[i];
    }
    return null;
  }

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
    if (source.indexOf("주민센터") !== -1) return "주민센터";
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

  // 카드 배지에 쓰는 출처 표기 — 동 이름이 붙은 주민센터 게시판은 중립 이름으로 보여준다
  function sourceBadgeName(source) {
    if (source.indexOf("주민센터") !== -1) return "주민센터";
    return source;
  }

  // 선택한 자치구가 실제로 수집하는 게시판 종류만 골라 중립 안내 문구를 만든다
  function districtBoardSummary(d) {
    if (!d) return "";
    var srcs = (d.sources && d.sources.length) ? d.sources : Object.keys((d.counts && d.counts.bySource) || {});
    var joined = " " + srcs.join(" ") + " ";
    var parts = [];
    if (joined.indexOf("구청") !== -1) parts.push("구청");
    if (joined.indexOf("보건소") !== -1) parts.push("보건소");
    if (joined.indexOf("주민센터") !== -1) parts.push("주민센터");
    if (joined.indexOf("육아종합지원센터") !== -1) parts.push("육아종합지원센터");
    if (joined.indexOf("가족센터") !== -1) parts.push("가족센터");
    if (joined.indexOf("도서관") !== -1) parts.push("도서관");
    return parts.join("·");
  }

  function districtHintText(slug, dmeta) {
    if (slug === "all" || !dmeta) return "서울 25개 자치구 전체 · 구청·보건소·육아종합지원센터";
    var boards = districtBoardSummary(dmeta);
    return dmeta.name + (boards ? " · " + boards : "");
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
  // 7일 배지: 오늘은 Asia/Seoul 기준 YYYY-MM-DD, 날짜 차이는 UTC 자정 기준 정수 일수
  function kstTodayStr() {
    var now = new Date();
    try {
      var parts = new Intl.DateTimeFormat("en-CA", {
        timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit"
      }).formatToParts(now);
      var map = {};
      parts.forEach(function (p) { map[p.type] = p.value; });
      if (map.year && map.month && map.day) return map.year + "-" + map.month + "-" + map.day;
    } catch (e) { /* Intl 미지원 → UTC+9 계산 */ }
    var kst = new Date(now.getTime() + 9 * 3600 * 1000);
    function p2(x) { return (x < 10 ? "0" : "") + x; }
    return kst.getUTCFullYear() + "-" + p2(kst.getUTCMonth() + 1) + "-" + p2(kst.getUTCDate());
  }

  function todayStr() {
    if (!TODAY_CACHE) TODAY_CACHE = kstTodayStr();
    return TODAY_CACHE;
  }

  function ymdToUtc(ymd) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(ymd || ""));
    if (!m) return null;
    return Date.UTC(+m[1], +m[2] - 1, +m[3]);
  }

  function daysBetween(fromYmd, toYmd) {
    var a = ymdToUtc(fromYmd), b = ymdToUtc(toYmd);
    if (a == null || b == null) return null;
    return Math.round((b - a) / 86400000);
  }

  // deadline(명확한 종료 날짜)까지 남은 일수 — 오늘(D-0)부터 D-7까지만
  function deadlineInfo(n) {
    if (!n || !n.deadline) return null;
    var d = daysBetween(todayStr(), n.deadline);
    if (d == null || d < 0 || d > DEADLINE_WINDOW_DAYS) return null;
    return { days: d, text: d === 0 ? "마감 D-Day" : "마감 D-" + d };
  }

  // 일반 소식은 게시일(publishedAt), hideDate(상시 사업)는 firstSeenAt — 초기 스냅샷(baselineDate 이하)은 제외
  function isNewNotice(n) {
    if (!n) return false;
    var d;
    if (n.hideDate) {
      var baseline = (state.index && state.index.firstSeenBaseline) || "";
      if (!n.firstSeenAt || !baseline || n.firstSeenAt <= baseline) return false;
      d = daysBetween(n.firstSeenAt, todayStr());
    } else {
      if (!n.publishedAt) return false;
      d = daysBetween(n.publishedAt, todayStr());
    }
    return d != null && d >= 0 && d <= NEW_WINDOW_DAYS;
  }

  // 우선순위: 마감 D-N → NEW
  function eventBadges(n) {
    var out = [];
    var dl = deadlineInfo(n);
    if (dl) out.push({ kind: "dl", text: dl.text, d0: dl.days === 0 });
    if (isNewNotice(n)) out.push({ kind: "new", text: "NEW" });
    return out;
  }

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

    // 한 카드 최대 3개 배지: 이벤트 배지(마감 → NEW 중 1개) + 기관 + 분류
    var ev = eventBadges(n)[0];
    var evHtml = ev
      ? '<span class="badge ev-' + ev.kind + (ev.d0 ? " d0" : "") + '">' + escapeHtml(ev.text) + '</span>'
      : "";

    return (
      '<li class="card-item">' +
        '<article class="notice-card" data-id="' + escapeHtml(n.id) + '">' +
          '<div class="card-top">' +
            evHtml +
            '<span class="badge ' + srcCls + '">' + escapeHtml(sourceBadgeName(n.source)) + '</span>' +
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

  // ---------- v2: 지원금·혜택 탭 ----------
  function loadViewState() {
    try {
      var s = JSON.parse(localStorage.getItem(VIEW_STORE_KEY) || "null");
      if (!s) return;
      if (LIFES.indexOf(s.life) >= 0) state.life = s.life;
      if (CONDS.indexOf(s.cond) >= 0) state.cond = s.cond;
      if (APPLYS.indexOf(s.apply) >= 0) state.apply = s.apply;
      if (s.view === "news" || s.view === "benefit") state.view = s.view;
    } catch (e) { /* 저장된 값 없음·손상 */ }
  }

  function saveViewState() {
    try {
      localStorage.setItem(VIEW_STORE_KEY, JSON.stringify({
        view: state.view, life: state.life, cond: state.cond, apply: state.apply
      }));
    } catch (e) { /* 저장 불가 시 생략 */ }
  }

  function benefitMatches(b) {
    if (state.life !== "전체" && b.life.indexOf("전체") === -1 && b.life.indexOf(state.life) === -1) return false;
    if (state.cond !== "전체" && b.cond.indexOf(state.cond) === -1) return false;
    if (state.apply === "온라인 가능" && b.apply.indexOf("online") === -1) return false;
    if (state.apply === "방문 필요" && !(b.apply.indexOf("visit") !== -1 && b.apply.indexOf("online") === -1)) return false;
    return true;
  }

  function benefitList() {
    if (!state.data) return [];
    return state.data.notices.filter(function (n) { return n.benefit && benefitMatches(n.benefit); })
      .sort(function (a, b) {
        var oa = a.benefit.order != null ? a.benefit.order : 1e6;
        var ob = b.benefit.order != null ? b.benefit.order : 1e6;
        if (oa !== ob) return oa - ob;
        var ra = a.rank || 0, rb = b.rank || 0;
        if (ra !== rb) return rb - ra;
        return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
      });
  }

  function applyBadgeHtml(ap) {
    ap = ap || [];
    if (ap.indexOf("online") >= 0 && ap.indexOf("visit") >= 0) return '<span class="b ap both">온라인·방문</span>';
    if (ap.indexOf("online") >= 0) return '<span class="b ap online">온라인</span>';
    if (ap.indexOf("visit") >= 0) return '<span class="b ap visit">방문</span>';
    if (ap.indexOf("auto") >= 0) return '<span class="b ap auto">신청 불필요</span>';
    if (ap.indexOf("phone") >= 0) return '<span class="b ap phone">전화 신청</span>';
    return "";
  }

  function benefitDetailHtml(n) {
    var rows = [];
    function row(k, v) { if (v) rows.push("<dt>" + escapeHtml(k) + "</dt><dd>" + escapeHtml(v) + "</dd>"); }
    var hasApi = !!(n["지원내용"] || n["지원대상"]);
    if (hasApi) {
      row("지원내용", n["지원내용"]);
      var targetTxt = n["지원대상"] || n.target || "";
      row("지원대상", targetTxt);
      if (n["선정기준"] && n["선정기준"] !== targetTxt) row("선정기준", n["선정기준"]);
      row("구비서류", n["구비서류"]);
      row("신청방법", n["신청방법상세"] || n.apply_method);
      row("신청기한", n.period);
      row("문의처", n["문의처"]);
      row("접수기관", n["접수기관명"]);
      if (n["지원유형"]) row("지원유형", String(n["지원유형"]).replace(/\|\|/g, " · "));
    } else {
      row("요약", n.summary);
      row("지원대상", n.target);
      row("신청", n.apply_method);
      row("신청기한", n.period);
      row("문의", n.office);
    }
    var url = n["온라인신청사이트URL"];
    if (url && /^https?:\/\//i.test(url)) {
      rows.push('<dt>온라인 신청</dt><dd><a href="' + escapeHtml(url) + '" target="_blank" rel="noopener">' + escapeHtml(url) + " ↗</a></dd>");
    }
    var src = hasApi
      ? "보조금24 Open API serviceDetail 실제 값 (지원내용·지원대상·구비서류·문의처)"
      : (n.source === "보조금24"
        ? "보조금24 목록 요약 기반 — 상세·구비서류는 원문에서 확인"
        : "탄생육아 몽땅정보통 원문 요약 기반 — 상세는 원문에서 확인");
    return '<div class="bdetail" hidden>' +
      '<dl class="dl">' + rows.join("") + "</dl>" +
      '<p class="dsrc">' + escapeHtml(src) + "</p>" +
      '<a class="dorig" href="' + escapeHtml(n.url) + '" target="_blank" rel="noopener">원문에서 확인 ↗</a>' +
      "</div>";
  }

  function benefitCardHtml(n) {
    var b = n.benefit;
    // 한 카드 최대 3개 배지 — 우선순위: 마감 D-N → NEW → 금액 → 신청 방식 → 자격
    var slots = [];
    eventBadges(n).forEach(function (e) {
      slots.push({ type: "ev", html: '<span class="b ev-' + e.kind + (e.d0 ? " d0" : "") + '">' + escapeHtml(e.text) + "</span>" });
    });
    if (b.benefitBadge) slots.push({ type: "money", html: '<span class="b money">' + escapeHtml(b.benefitBadge) + "</span>" });
    var applyHtml = applyBadgeHtml(b.apply);
    if (applyHtml) slots.push({ type: "apply", html: applyHtml });
    if (b.qualBadge) slots.push({ type: "qual", html: '<span class="b qual">' + escapeHtml(b.qualBadge) + "</span>" });
    var leftHtml = "", moneyHtml = "", applyUsed = "";
    slots.slice(0, MAX_CARD_BADGES).forEach(function (s) {
      if (s.type === "money") moneyHtml += s.html;
      else if (s.type === "apply") applyUsed += s.html;
      else leftHtml += s.html;
    });
    var headline = b.headline || b.benefitBadge || "";
    return '<li class="bcard" data-id="' + escapeHtml(n.id) + '">' +
      '<div class="bcard-top">' +
        '<div class="bbadges">' + leftHtml + "</div>" +
        applyUsed +
      "</div>" +
      '<h3 class="btitle">' + escapeHtml(n.title) + '<span class="bregsub">· ' + escapeHtml(b.region || "") + "</span></h3>" +
      '<div class="bhl">' + moneyHtml + '<span class="bhltext">' + escapeHtml(headline) + "</span></div>" +
      '<ol class="blines">' +
        '<li><span class="bnum">1</span><span><span class="bkey">되는 사람</span>' + escapeHtml(b.who || "") + "</span></li>" +
        '<li><span class="bnum">2</span><span><span class="bkey">신청</span>' + escapeHtml(b.how || "") + "</span></li>" +
      "</ol>" +
      '<div class="bmore"><button type="button" class="detail-btn" aria-expanded="false">상세·원문 보기 ▾</button>' +
        '<span class="bregion">' + escapeHtml(b.sourceLabel || "") + "</span></div>" +
      benefitDetailHtml(n) +
      "</li>";
  }

  function chipValuesHtml(values, current, rowId) {
    return values.map(function (v) {
      var on = v === current;
      return '<button type="button" class="bf-chip' + (on ? " active" : "") + '" data-row="' + rowId +
        '" data-value="' + escapeHtml(v) + '" aria-pressed="' + (on ? "true" : "false") + '">' + escapeHtml(v) + "</button>";
    }).join("");
  }

  function renderBenefitChips() {
    if (els.lifeChips) els.lifeChips.innerHTML = chipValuesHtml(LIFES, state.life, "life");
    if (els.condChips) els.condChips.innerHTML = chipValuesHtml(CONDS, state.cond, "cond");
    if (els.applyChips) els.applyChips.innerHTML = chipValuesHtml(APPLYS, state.apply, "apply");
  }

  function renderBenefits() {
    if (!els.benefitList || !state.data) return;
    renderBenefitChips();
    var list = benefitList();
    els.missedCount.textContent = String(list.length);
    if (els.missedSub) {
      els.missedSub.textContent = "지금 고른 조건: 생애주기 " + state.life + " · 조건 " + state.cond + " · 신청 " + state.apply +
        " — 선택한 조건은 이 브라우저에 저장돼요";
    }
    var isDefault = state.life === B_DEFAULT.life && state.cond === B_DEFAULT.cond && state.apply === B_DEFAULT.apply;
    if (els.benefitReset) els.benefitReset.hidden = isDefault;

    var slice = list.slice(0, state.benefitShown);
    els.benefitList.innerHTML = slice.map(benefitCardHtml).join("");
    if (els.benefitEmpty) els.benefitEmpty.hidden = list.length > 0;
    if (els.benefitMore) {
      var remaining = list.length - slice.length;
      if (remaining > 0) {
        els.benefitMore.hidden = false;
        els.benefitMore.textContent = "더 보기 (" + Math.min(BENEFIT_PAGE, remaining) + "건 · 남은 " + remaining + "건)";
      } else {
        els.benefitMore.hidden = true;
      }
    }
  }

  // 지도는 소식 탭을 처음 열 때 만든다(숨겨진 상태에서 Leaflet 크기가 0이 되는 문제 방지).
  function ensureMap() {
    if (state.mapReady) {
      if (map) { try { map.invalidateSize(); } catch (e) { /* 무시 */ } }
      return true;
    }
    var ok = initMap();
    if (ok) {
      rebuildMarkers();
      updateMarkerStates(state.counts);
      applyDefaultView();
    }
    return ok;
  }

  function renderView() {
    var isBenefit = state.view !== "news";
    if (els.tabBenefit) {
      els.tabBenefit.classList.toggle("active", isBenefit);
      els.tabBenefit.setAttribute("aria-selected", isBenefit ? "true" : "false");
    }
    if (els.tabNews) {
      els.tabNews.classList.toggle("active", !isBenefit);
      els.tabNews.setAttribute("aria-selected", isBenefit ? "false" : "true");
    }
    if (els.benefitView) els.benefitView.hidden = !isBenefit;
    if (els.newsView) els.newsView.hidden = isBenefit;
    if (isBenefit) {
      renderBenefits();
    } else if (ensureMap()) {
      render(true);
    }
  }

  function setView(view) {
    if (view !== "benefit" && view !== "news") return;
    if (state.view === view) return;
    state.view = view;
    saveViewState();
    trackEvent("notice_tab_switch", { tab: view, district: state.district });
    renderView();
  }

  function resetBenefitFilters() {
    state.life = B_DEFAULT.life;
    state.cond = B_DEFAULT.cond;
    state.apply = B_DEFAULT.apply;
    state.benefitShown = BENEFIT_PAGE;
    saveViewState();
    renderBenefits();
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
      trackEvent("notice_map_pin_click", { agency: ag.name, district: state.district });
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

    // 부제: '신청 안 하면 못 받는 서울 25개 구' + 서울 25개 구 전체 라이브 건수(자치구 자체 합 + 공통)
    if (els.subtitleCount && state.index) {
      var siteTotal = (state.index.common && state.index.common.total != null ? state.index.common.total : 0);
      state.index.districts.forEach(function (d) {
        siteTotal += (d.counts && d.counts.own != null) ? d.counts.own : 0;
      });
      els.subtitleCount.textContent = siteTotal.toLocaleString("ko-KR") + "건";
    }

    // 제목: 기본 '/'·서울 전체 = '우리 동네 지원금·혜택·행사', 특정 구 직접 선택 = '{구이름} 지원금·혜택·행사'
    var siteHeading = "우리 동네 지원금·혜택·행사";
    var heading, eyebrow, title, metaDesc;
    if (slug === "all" || !explicit) {
      heading = siteHeading;
      eyebrow = "SEOUL 25 DISTRICTS";
      title = siteHeading + " — 서울 25개 구 구청·보건소·육아지원센터·서울시·보조금24 | notice.mohading.com";
      metaDesc = "신청 안 하면 못 받는 서울 25개 구의 지원금·혜택·행사를 한 곳에서 모아 봅니다. 구청·보건소·육아종합지원센터·서울시·탄생육아 몽땅정보통·보조금24의 지원금·혜택·행사를 담당 기관·신청처·대상·기간과 함께 확인하세요.";
      if (slug === "all") {
        els.scopeNote.textContent = "서울 전체 " + total + "건";
      } else {
        // 루트 기본 화면: 보여주는 데이터는 선택된 기본 지역(강남구)이지만 제목은 서울 전체 서비스명
        var ownDefault = state.districtData && state.districtData.total != null ? state.districtData.total : 0;
        var commonDefault = (state.commonIncluded && state.common && state.common.total != null) ? state.common.total : 0;
        els.scopeNote.textContent = "강남구 " + ownDefault + "건" +
          (state.commonIncluded ? (" + 공통 " + commonDefault + "건") : " · 공통 제외");
      }
    } else if (dmeta) {
      heading = dmeta.name + " 지원금·혜택·행사";
      eyebrow = "SEOUL 25 DISTRICTS · " + dmeta.name;
      title = heading + " — " + dmeta.name + "청·보건소·육아지원센터·서울시·보조금24 | notice.mohading.com";
      metaDesc = "신청 안 하면 못 받는 " + dmeta.name + " 지원금·혜택·행사와 " + dmeta.name + "청·보건소·육아종합지원센터·서울시·탄생육아 몽땅정보통·보조금24 혜택을 한 곳에서 모아 봅니다.";
      var own = state.districtData && state.districtData.total != null ? state.districtData.total : 0;
      var commonCount = (state.commonIncluded && state.common && state.common.total != null) ? state.common.total : 0;
      els.scopeNote.textContent = dmeta.name + " " + own + "건" +
        (state.commonIncluded ? (" + 공통 " + commonCount + "건") : " · 공통 제외");
    }
    if (!heading) return;
    if (els.districtHint) els.districtHint.textContent = districtHintText(slug, dmeta);
    els.pageHeading.textContent = heading;
    els.headEyebrow.textContent = eyebrow;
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
    renderBenefits();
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
    var fromSlug = state.district;
    state.district = slug;
    state.explicitDistrict = true;   // 콤보박스에서 고른 구는 제목·canonical 도 그 구 기준으로
    trackEvent("notice_district_change", { district: slug, from_district: fromSlug || "" });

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
      state.benefitShown = BENEFIT_PAGE;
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
      loadViewState();

      var init = initialDistrictFromUrl();
      var slug = init.slug;
      state.district = slug;
      state.explicitDistrict = init.explicit;
      if (els.districtSelect) els.districtSelect.value = slug;
      return loadDistrictData(slug).then(function (data) {
        state.districtData = data;
        applyDataset();
        render(true);
        renderView();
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

  // ---------- v2: 탭·혜택 필터 이벤트 ----------
  if (els.tabBenefit) els.tabBenefit.addEventListener("click", function () { setView("benefit"); });
  if (els.tabNews) els.tabNews.addEventListener("click", function () { setView("news"); });

  document.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    var chip = e.target.closest(".bf-chip");
    if (chip) {
      var row = chip.getAttribute("data-row");
      var val = chip.getAttribute("data-value");
      if (row && val != null && (row === "life" || row === "cond" || row === "apply")) {
        trackEvent("notice_filter_click", { group: row, value: val, district: state.district });
        state[row] = val;
        state.benefitShown = BENEFIT_PAGE;
        saveViewState();
        renderBenefits();
      }
      return;
    }
    var btn = e.target.closest(".detail-btn");
    if (btn) {
      var card = btn.closest(".bcard");
      if (!card) return;
      var det = card.querySelector(".bdetail");
      if (!det) return;
      var open = det.hidden;
      det.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      btn.textContent = open ? "접기 ▴" : "상세·원문 보기 ▾";
      if (open) {
        var exNotice = noticeById(card.getAttribute("data-id"));
        if (exNotice) {
          trackEvent("notice_card_expand", {
            title: exNotice.title, source: exNotice.source, district: state.district
          });
        }
      }
    }
  });

  // 링크 클릭: 의견 배너(notice_feedback_click)와 외부 원문·신청 링크(notice_outbound_click)
  document.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    var a = e.target.closest("a[href]");
    if (!a) return;
    if (a.hasAttribute("data-feedback")) {
      trackEvent("notice_feedback_click", {
        district: state.district,
        placement: a.getAttribute("data-placement") || "footer_banner"
      });
      return;
    }
    var host = a.closest(".bcard, .notice-card");
    if (!host) return;
    var href = a.getAttribute("href") || "";
    if (!/^https?:\/\//i.test(href)) return;
    var n2 = noticeById(host.getAttribute("data-id"));
    trackEvent("notice_outbound_click", {
      title: n2 ? n2.title : "",
      source: n2 ? n2.source : "",
      district: state.district,
      tab: host.classList.contains("bcard") ? "benefit" : "news",
      url: a.href || href
    });
  });

  if (els.benefitReset) els.benefitReset.addEventListener("click", resetBenefitFilters);
  if (els.benefitEmptyReset) els.benefitEmptyReset.addEventListener("click", resetBenefitFilters);
  if (els.benefitMore) els.benefitMore.addEventListener("click", function () {
    state.benefitShown += BENEFIT_PAGE;
    renderBenefits();
  });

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
