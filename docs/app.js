/* 강남·개포 동네 공지·혜택 모음 — 프론트엔드 */
(function () {
  "use strict";

  var DATA_URL = "data/notices.json";
  var PAGE_SIZE = 30;

  var state = {
    data: null,
    source: "전체",
    category: "전체",
    query: "",
    shown: PAGE_SIZE
  };

  var els = {
    updatedAt: document.getElementById("updatedAt"),
    totalCount: document.getElementById("totalCount"),
    sourceChips: document.getElementById("sourceChips"),
    categoryChips: document.getElementById("categoryChips"),
    searchInput: document.getElementById("searchInput"),
    clearSearch: document.getElementById("clearSearch"),
    quickTags: document.querySelector(".quick-tags"),
    resultSummary: document.getElementById("resultSummary"),
    resetFilters: document.getElementById("resetFilters"),
    list: document.getElementById("noticeList"),
    emptyState: document.getElementById("emptyState"),
    emptyReset: document.getElementById("emptyReset"),
    errorState: document.getElementById("errorState"),
    retryLoad: document.getElementById("retryLoad"),
    loadMore: document.getElementById("loadMore")
  };

  var SRC_CLASS = {
    "강남구청": "src-gangnam",
    "강남구 보건소": "src-health",
    "개포동 주민센터": "src-gepo",
    "서울시": "src-seoul"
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

  // 검색어 하나가 가리키는 동의어 묶음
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

  function matchesSource(n, filter) {
    if (filter === "전체") return true;
    if (filter === "강남구청") return n.source === "강남구청";
    if (filter === "보건소") return n.source === "강남구 보건소";
    if (filter === "개포동") return n.source === "개포동 주민센터";
    if (filter === "서울시") return n.source === "서울시";
    return true;
  }

  function filteredNotices() {
    if (!state.data) return [];
    var tokens = getTokens();
    return state.data.notices.filter(function (n) {
      if (!matchesSource(n, state.source)) return false;
      if (state.category !== "전체" && n.category !== state.category) return false;
      if (tokens.length) {
        var hay = [n.title, n.source, n.subSource, n.category, n.summary || ""]
          .join(" ").toLowerCase();
        for (var i = 0; i < tokens.length; i++) {
          if (!tokenMatches(hay, tokens[i])) return false;
        }
      }
      return true;
    });
  }

  function hasActiveFilter() {
    return state.source !== "전체" || state.category !== "전체" || state.query.trim() !== "";
  }

  function cardHtml(n, tokens) {
    var srcCls = SRC_CLASS[n.source] || "src-gangnam";
    var catCls = CAT_CLASS[n.category] || "cat-공지";
    var title = highlight(n.title, tokens);
    var summary = n.summary ? highlight(n.summary, tokens) : "";
    var url = escapeHtml(n.url);

    return (
      '<li class="card-item">' +
        '<article class="notice-card">' +
          '<div class="card-top">' +
            '<span class="badge ' + srcCls + '">' + escapeHtml(n.source) + '</span>' +
            '<span class="badge ' + catCls + '">' + escapeHtml(n.category) + '</span>' +
            '<time class="date" datetime="' + escapeHtml(n.publishedAt) + '">' + escapeHtml(formatDate(n.publishedAt)) + '</time>' +
          '</div>' +
          '<h2 class="notice-title"><a href="' + url + '" target="_blank" rel="noopener">' + title + '</a></h2>' +
          (summary ? '<p class="notice-summary">' + summary + '</p>' : '') +
          '<div class="card-bottom">' +
            '<span class="subsource">' + escapeHtml(n.subSource) + '</span>' +
            '<a class="origin-link" href="' + url + '" target="_blank" rel="noopener" aria-label="' + escapeHtml(n.title) + ' 원문 보기">원문 보기 ↗</a>' +
          '</div>' +
        '</article>' +
      '</li>'
    );
  }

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
    els.clearSearch.hidden = state.query === "";
    els.resetFilters.hidden = !hasActiveFilter();
  }

  function render(resetShown) {
    if (!state.data) return;
    if (resetShown) state.shown = PAGE_SIZE;

    var tokens = expandTokens(getTokens());
    var results = filteredNotices();
    var total = state.data.total || state.data.notices.length;

    updateChipStates();

    if (results.length === 0) {
      els.resultSummary.textContent = "전체 " + total + "건 · 조건에 맞는 공지 0건";
      els.list.innerHTML = "";
      els.emptyState.hidden = false;
      els.loadMore.hidden = true;
      return;
    }

    els.emptyState.hidden = true;
    var slice = results.slice(0, state.shown);
    els.list.innerHTML = slice.map(function (n) { return cardHtml(n, tokens); }).join("");

    els.resultSummary.textContent = hasActiveFilter()
      ? "조건에 맞는 공지 " + results.length + "건 (전체 " + total + "건)"
      : "전체 " + total + "건";

    var remaining = results.length - slice.length;
    if (remaining > 0) {
      els.loadMore.hidden = false;
      els.loadMore.textContent = "더 보기 (" + Math.min(PAGE_SIZE, remaining) + "건 · 남은 " + remaining + "건)";
    } else {
      els.loadMore.hidden = true;
    }
  }

  function load() {
    els.errorState.hidden = true;
    fetch(DATA_URL, { cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (data) {
        if (!data || !Array.isArray(data.notices)) throw new Error("잘못된 데이터 형식");
        state.data = data;
        els.updatedAt.textContent = formatGeneratedAt(data.generatedAt);
        els.totalCount.textContent = String(data.total != null ? data.total : data.notices.length);
        render(true);
      })
      .catch(function (err) {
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

  // ---------- 이벤트 ----------
  els.sourceChips.addEventListener("click", function (e) {
    var b = e.target.closest("button[data-source]");
    if (!b) return;
    state.source = b.getAttribute("data-source");
    render(true);
  });

  els.categoryChips.addEventListener("click", function (e) {
    var b = e.target.closest("button[data-category]");
    if (!b) return;
    state.category = b.getAttribute("data-category");
    render(true);
  });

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

  els.resetFilters.addEventListener("click", function () {
    state.source = "전체";
    state.category = "전체";
    state.query = "";
    els.searchInput.value = "";
    render(true);
  });
  els.emptyReset.addEventListener("click", function () {
    state.source = "전체";
    state.category = "전체";
    state.query = "";
    els.searchInput.value = "";
    render(true);
  });

  els.loadMore.addEventListener("click", function () {
    state.shown += PAGE_SIZE;
    render(false);
  });

  els.retryLoad.addEventListener("click", load);

  load();
})();
