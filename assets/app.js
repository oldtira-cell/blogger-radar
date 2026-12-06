/* 파워블로거 레이더 — 화면 로직 */
(function () {
  "use strict";

  var DATA_URL = "data/radar.json";
  var LS = {
    theme: "pradar.theme",
    bookmarks: "pradar.bookmarks",
    memos: "pradar.memos"
  };

  var state = {
    data: null,
    field: "all",
    view: "posts",
    query: "",
    sort: "latest",
    platform: "",
    bookmarksOnly: false,
    bloggerFilter: "",
    bookmarks: loadJSON(LS.bookmarks, []),
    memos: loadJSON(LS.memos, {})
  };

  var el = {};

  function $(id) { return document.getElementById(id); }

  function loadJSON(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) {
      return fallback;
    }
  }

  function saveJSON(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* 저장 불가 환경 */ }
  }

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function num(value) {
    return Number(value || 0).toLocaleString("ko-KR");
  }

  function fieldInfo(id) {
    if (!state.data) return { id: id, emoji: "", label: id };
    var found = (state.data.fields || []).filter(function (f) { return f.id === id; })[0];
    return found || { id: id, emoji: "", label: id };
  }

  function relDate(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    var now = new Date();
    var diff = Math.floor((now - d) / 86400000);
    if (diff <= 0) return "오늘";
    if (diff === 1) return "어제";
    if (diff < 7) return diff + "일 전";
    if (diff < 31) return Math.floor(diff / 7) + "주 전";
    return d.getFullYear() + "." + ("0" + (d.getMonth() + 1)).slice(-2) + "." + ("0" + d.getDate()).slice(-2);
  }

  /* ---------------- 테마 ---------------- */
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    $("themeIcon").textContent = theme === "dark" ? "☀️" : "🌙";
    $("themeToggle").setAttribute("aria-label", theme === "dark" ? "라이트 모드로" : "다크 모드로");
  }

  function initTheme() {
    var saved = localStorage.getItem(LS.theme);
    var theme = saved || "auto";
    if (theme === "auto") {
      theme = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    applyTheme(theme);
  }

  function toggleTheme() {
    var current = document.documentElement.getAttribute("data-theme");
    var next = current === "dark" ? "light" : "dark";
    localStorage.setItem(LS.theme, next);
    applyTheme(next);
  }

  /* ---------------- 필터 ---------------- */
  function filteredPosts() {
    var posts = (state.data.posts || []).slice();
    if (state.field !== "all") posts = posts.filter(function (p) { return p.field === state.field; });
    if (state.platform) posts = posts.filter(function (p) { return p.platform === state.platform; });
    if (state.bloggerFilter) posts = posts.filter(function (p) { return p.blogger_id === state.bloggerFilter; });
    if (state.bookmarksOnly) posts = posts.filter(function (p) { return state.bookmarks.indexOf(p.id) >= 0; });

    var q = state.query.trim().toLowerCase();
    if (q) {
      posts = posts.filter(function (p) {
        var hay = [p.title, p.blogger_name, p.summary, (p.keywords || []).join(" "), p.title_pattern].join(" ").toLowerCase();
        return hay.indexOf(q) >= 0;
      });
    }

    posts.sort(function (a, b) {
      if (state.sort === "chars") return (b.char_count || 0) - (a.char_count || 0);
      if (state.sort === "images") return (b.image_count || 0) - (a.image_count || 0);
      if (state.sort === "headings") return (b.heading_count || 0) - (a.heading_count || 0);
      return String(b.published_at || "").localeCompare(String(a.published_at || ""));
    });
    return posts;
  }

  function filteredBloggers() {
    var list = (state.data.bloggers || []).slice();
    if (state.field !== "all") list = list.filter(function (b) { return b.field === state.field; });
    if (state.platform) list = list.filter(function (b) { return b.platform === state.platform; });
    var q = state.query.trim().toLowerCase();
    if (q) {
      list = list.filter(function (b) {
        return [b.name, b.field, (b.top_keywords || []).join(" ")].join(" ").toLowerCase().indexOf(q) >= 0;
      });
    }
    list.sort(function (a, b) { return (b.activity_score || 0) - (a.activity_score || 0); });
    return list;
  }

  /* ---------------- 렌더: 상단 ---------------- */
  function renderHeader() {
    var d = state.data;
    var posts = d.stats ? d.stats.total_posts : (d.posts || []).length;
    var bloggers = d.stats ? d.stats.total_bloggers : (d.bloggers || []).length;
    $("collectMeta").innerHTML = "마지막 수집 " + esc(d.generated_at_kst || "") +
      " · 글 " + num(posts) + "편 · 블로거 " + num(bloggers) + "명";

    var tabs = [{ id: "all", emoji: "📚", label: "전체", post_count: posts }].concat(d.fields || []);
    $("fieldTabs").innerHTML = tabs.map(function (f) {
      return '<button class="field-tab' + (state.field === f.id ? " is-active" : "") + '" data-field="' + esc(f.id) + '">' +
        esc(f.emoji ? f.emoji + " " : "") + esc(f.label) +
        '<span class="n">' + num(f.post_count) + "</span></button>";
    }).join("");

    $("fieldTabs").querySelectorAll(".field-tab").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.field = btn.getAttribute("data-field");
        state.bloggerFilter = "";
        renderAll();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });

    var insight = (d.insights || {})[state.field] || (d.insights || {}).all || {};
    var platforms = Object.keys(insight.platform_stats || {}).length;
    $("summaryStrip").innerHTML = [
      stat(num(posts), "모은 글"),
      stat(num(insight.blogger_count || bloggers), "파워블로거"),
      stat(num(insight.avg_char_count || 0) + "자", "글 한 편 평균"),
      stat(num(platforms) + "곳", "수집 플랫폼")
    ].join("");
  }

  function stat(value, label) {
    return '<div class="stat"><b>' + esc(value) + "</b><span>" + esc(label) + "</span></div>";
  }

  /* ---------------- 렌더: 가이드 ---------------- */
  function renderGuide() {
    var d = state.data;
    var insight = (d.insights || {})[state.field] || (d.insights || {}).all;
    var caption = state.field === "all" ? "전체 분야 합산" : fieldInfo(state.field).label + " 분야";
    if (!insight) {
      $("guideGrid").innerHTML = '<div class="guide-card wide">아직 이 분야의 분석 데이터가 없습니다.</div>';
      $("guideCaption").textContent = "";
      return;
    }
    $("guideCaption").textContent = caption + " · 글 " + num(insight.post_count) + "편 기준";

    var keywords = (insight.top_keywords || []).slice(0, 12);
    var kwHtml = keywords.length
      ? '<div class="kw-cloud">' + keywords.map(function (k) {
          return '<span class="kw" title="본문 등장 빈도 ' + num(k.count) + '">' + esc(k.word) + "</span>";
        }).join("") + "</div>"
      : '<p class="muted">키워드 없음</p>';

    var platStats = insight.platform_stats || {};
    var platNames = Object.keys(platStats);
    var platLine = platNames.length
      ? "수집 플랫폼: " + platNames.map(function (n) { return n + " " + num(platStats[n]) + "편"; }).join(" · ")
      : "";

    var patterns = (insight.title_pattern_stats || []).slice(0, 4);
    var patternHtml = patterns.length
      ? '<div class="pattern-list">' + patterns.map(function (p) {
          return '<div class="pattern">' +
            '<div class="pattern-top"><span>' + esc(p.pattern) + "</span><em>" + p.ratio + "%</em></div>" +
            '<div class="bar"><i style="width:' + Math.max(4, Math.min(100, p.ratio)) + '%"></i></div>' +
            (p.examples && p.examples[0] ? "<small>예: " + esc(p.examples[0]) + "</small>" : "") +
            "</div>";
        }).join("") + "</div>"
      : '<p class="muted">제목 패턴 데이터 없음</p>';

    var tips = (insight.writing_tips || []).map(function (t, i) {
      var icons = ["📏", "🏷️", "🔑", "🧩"];
      return '<li><span class="i">' + icons[i % icons.length] + "</span><span>" + esc(t) + "</span></li>";
    }).join("");

    var ideaKeywords = keywords.slice(0, 4).map(function (k) { return k.word; });
    var ideaLine = ideaKeywords.length
      ? "이번 주 글감 후보: " + ideaKeywords.map(function (w) { return "‘" + w + "’"; }).join(", ") +
        " 를 조합해 3~4편을 미리 잡아 두면 소재 고민이 줄어듭니다."
      : "";

    var bloggers = (d.bloggers || []).filter(function (b) {
      return state.field === "all" || b.field === state.field;
    }).sort(function (a, b) { return (b.activity_score || 0) - (a.activity_score || 0); }).slice(0, 5);
    var bloggerLine = bloggers.length
      ? '<h3 style="margin-top:14px">분석 중인 파워블로거</h3><div class="kw-cloud">' +
        bloggers.map(function (b) {
          return '<button class="kw kw-btn" data-guide-blogger="' + esc(b.id) + '" title="' + esc(b.platform) + '">' +
            esc(b.name) + '<span class="c">' + num(b.post_count) + "편</span></button>";
        }).join("") + "</div>"
      : "";

    $("guideGrid").innerHTML =
      '<div class="guide-card">' +
        "<h3>인기 키워드</h3>" + kwHtml +
        (ideaLine ? '<p class="muted" style="font-size:12.5px;margin:10px 0 0">' + esc(ideaLine) + "</p>" : "") +
        (platLine ? '<p class="muted" style="font-size:12px;margin:6px 0 0">' + esc(platLine) + "</p>" : "") +
        bloggerLine +
      "</div>" +
      '<div class="guide-card">' +
        "<h3>분량 · 구조</h3>" +
        '<div class="metric-row">' +
          '<div class="metric"><b>' + num(insight.avg_char_count) + "</b><span>평균 글자 수</span></div>" +
          '<div class="metric"><b>' + insight.avg_heading_count + "</b><span>소제목/강조</span></div>" +
          '<div class="metric"><b>' + insight.avg_image_count + "</b><span>이미지</span></div>" +
        "</div>" +
        "<h3 style=\"margin-top:12px\">자주 쓰이는 제목 공식</h3>" + patternHtml +
      "</div>" +
      '<div class="guide-card wide">' +
        "<h3>이렇게 참고해 보세요</h3>" +
        '<ul class="tip-list">' + tips + "</ul>" +
      "</div>";

    $("guideGrid").querySelectorAll("[data-guide-blogger]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.bloggerFilter = btn.getAttribute("data-guide-blogger");
        state.view = "posts";
        setViewButtons();
        renderAll();
        document.getElementById("list").scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
  }

  /* ---------------- 렌더: 목록 ---------------- */
  function renderToolbarState() {
    var platforms = {};
    (state.data.posts || []).forEach(function (p) {
      if (state.field !== "all" && p.field !== state.field) return;
      platforms[p.platform] = (platforms[p.platform] || 0) + 1;
    });
    var names = Object.keys(platforms).sort(function (a, b) { return platforms[b] - platforms[a]; });
    $("platformChips").innerHTML = ['<button class="chip' + (state.platform === "" ? " is-active" : "") + '" data-platform="">전체 플랫폼</button>']
      .concat(names.map(function (name) {
        return '<button class="chip' + (state.platform === name ? " is-active" : "") + '" data-platform="' + esc(name) + '">' +
          esc(name) + ' <span class="count">' + platforms[name] + "</span></button>";
      })).join("");
    $("platformChips").querySelectorAll(".chip").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.platform = btn.getAttribute("data-platform");
        renderAll();
      });
    });
    $("bookmarkCount").textContent = state.bookmarks.length;
    $("bookmarkFilter").classList.toggle("is-active", state.bookmarksOnly);
    $("bookmarkFilter").setAttribute("aria-pressed", state.bookmarksOnly ? "true" : "false");
  }

  function renderList() {
    var list = state.view === "posts" ? filteredPosts() : filteredBloggers();
    var empty = $("emptyState");
    var grid = $("list");

    if (state.view === "posts") {
      var bits = [num(list.length) + "편"];
      if (state.bloggerFilter) bits.push("블로거: " + state.bloggerFilter);
      if (state.query) bits.push("검색: " + state.query);
      $("listMeta").textContent = bits.join(" · ");
    } else {
      $("listMeta").textContent = num(list.length) + "명 · 최근 활동 순";
    }

    if (!list.length) {
      grid.innerHTML = "";
      empty.hidden = false;
      empty.textContent = state.bookmarksOnly
        ? "아직 북마크한 글이 없습니다. 카드의 ⭐를 눌러 참고할 글을 저장해 보세요."
        : "조건에 맞는 결과가 없습니다.";
      return;
    }
    empty.hidden = true;
    grid.innerHTML = state.view === "posts"
      ? list.map(postCard).join("")
      : list.map(bloggerCard).join("");

    grid.querySelectorAll("[data-post]").forEach(function (card) {
      card.addEventListener("click", function (ev) {
        if (ev.target.closest(".star")) return;
        openPost(card.getAttribute("data-post"));
      });
      card.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          openPost(card.getAttribute("data-post"));
        }
      });
    });
    grid.querySelectorAll(".star").forEach(function (btn) {
      btn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        toggleBookmark(btn.getAttribute("data-id"));
      });
    });
    grid.querySelectorAll("[data-blogger]").forEach(function (btn) {
      btn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        state.bloggerFilter = btn.getAttribute("data-blogger");
        state.view = "posts";
        setViewButtons();
        renderAll();
      });
    });
  }

  function postCard(p) {
    var saved = state.bookmarks.indexOf(p.id) >= 0;
    var kws = (p.keywords || []).slice(0, 4).map(function (k) { return "<span>" + esc(k) + "</span>"; }).join("");
    return '<article class="card" role="listitem" tabindex="0" data-post="' + esc(p.id) + '" aria-label="' + esc(p.title) + '">' +
      '<div class="card-top">' +
        '<span class="badge ' + esc(p.platform) + '">' + esc(p.platform) + "</span>" +
        '<span class="badge pattern">' + esc(p.title_pattern) + "</span>" +
        "<span>" + esc(p.blogger_name) + "</span>" +
        "<span>· " + esc(relDate(p.published_at)) + "</span>" +
      "</div>" +
      "<h3>" + esc(p.title) + "</h3>" +
      '<p class="summary">' + esc(p.summary) + "</p>" +
      '<div class="metrics">' +
        "<span class=\"m\"><b>" + num(p.char_count) + "</b>자</span>" +
        "<span class=\"m\">소제목 <b>" + num(p.heading_count) + "</b></span>" +
        "<span class=\"m\">이미지 <b>" + num(p.image_count) + "</b></span>" +
        "<span class=\"m\">" + num(p.reading_minutes) + "분 읽기</span>" +
      "</div>" +
      '<div class="card-foot"><div class="kw-mini">' + kws + "</div>" +
        '<button class="star' + (saved ? " is-on" : "") + '" data-id="' + esc(p.id) + '" ' +
        'aria-label="북마크" aria-pressed="' + (saved ? "true" : "false") + '">' + (saved ? "★" : "☆") + "</button></div>" +
      "</article>";
  }

  function bloggerCard(b) {
    var kws = (b.top_keywords || []).slice(0, 5).map(function (k) { return "<span>" + esc(k) + "</span>"; }).join("");
    return '<article class="card blogger-card" role="listitem">' +
      '<div class="blogger-head"><div><h3>' + esc(b.name) + "</h3>" +
        '<div class="blogger-sub">' + esc(fieldInfo(b.field).emoji + " " + fieldInfo(b.field).label) +
        " · 최근 글 " + esc(relDate(b.last_published_at)) + "</div></div>" +
        '<span class="badge ' + esc(b.platform) + '">' + esc(b.platform) + "</span></div>" +
      '<div class="blogger-stats">' +
        "<div><b>" + num(b.post_count) + "</b><span>분석한 글</span></div>" +
        "<div><b>" + num(b.avg_char_count) + "</b><span>평균 자수</span></div>" +
        "<div><b>" + b.avg_image_count + "</b><span>평균 이미지</span></div>" +
      "</div>" +
      '<div class="kw-mini">' + kws + "</div>" +
      '<div class="blogger-actions">' +
        '<button class="btn primary" data-blogger="' + esc(b.id) + '">이 블로거 글 보기</button>' +
        (b.url ? '<a class="btn" href="' + esc(b.url) + '" target="_blank" rel="noopener noreferrer">블로그 열기 ↗</a>' : "") +
      "</div>" +
      "</article>";
  }

  /* ---------------- 모달 ---------------- */
  function openPost(id) {
    var p = (state.data.posts || []).filter(function (x) { return x.id === id; })[0];
    if (!p) return;
    var insight = (state.data.insights || {})[p.field] || {};
    var saved = state.bookmarks.indexOf(p.id) >= 0;
    var memo = state.memos[p.id] || "";

    var tips = referenceTips(p, insight);
    $("modalTitle").textContent = p.title;
    $("modalBody").innerHTML =
      "<h2 id=\"modalTitle\">" + esc(p.title) + "</h2>" +
      '<div class="meta-line">' +
        '<span class="badge ' + esc(p.platform) + '">' + esc(p.platform) + "</span>" +
        "<span>" + esc(p.blogger_name) + "</span>" +
        "<span>· " + esc(p.published_date || relDate(p.published_at)) + "</span>" +
        "<span>· " + esc(fieldInfo(p.field).emoji + " " + fieldInfo(p.field).label) + "</span>" +
      "</div>" +
      '<div class="modal-section"><h4>본문 요약</h4><div class="summary-box">' + esc(p.summary) + "</div></div>" +
      '<div class="modal-section"><h4>글 구조</h4><div class="structure">' +
        "<div><b>" + num(p.char_count) + "</b><span>공백 포함 자수</span></div>" +
        "<div><b>" + num(p.char_count_no_space) + "</b><span>공백 제외 자수</span></div>" +
        "<div><b>" + num(p.heading_count) + "</b><span>소제목/강조</span></div>" +
        "<div><b>" + num(p.image_count) + "</b><span>이미지</span></div>" +
      "</div></div>" +
      '<div class="modal-section"><h4>제목 패턴 · 키워드</h4>' +
        '<div class="metrics"><span class="m"><b>' + esc(p.title_pattern) + "</b></span>" +
        (p.keywords || []).map(function (k) { return '<span class="m">#' + esc(k) + "</span>"; }).join("") +
        "</div></div>" +
      '<div class="modal-section"><h4>이 글에서 참고할 점</h4><div class="insight-box"><ul>' +
        tips.map(function (t) { return "<li>" + esc(t) + "</li>"; }).join("") +
      "</ul></div></div>" +
      '<div class="modal-section"><h4>내 참고 메모</h4>' +
        '<textarea class="memo" id="memoBox" placeholder="이 글에서 가져갈 구성·표현을 적어 두세요. (이 브라우저에만 저장됩니다)">' + esc(memo) + "</textarea>" +
        '<div class="modal-actions"><span class="save-note" id="saveNote"></span></div>' +
      "</div>" +
      '<div class="modal-actions">' +
        '<a class="btn primary" href="' + esc(p.url) + '" target="_blank" rel="noopener noreferrer">원문 보러 가기 ↗</a>' +
        '<button class="btn" id="modalStar">' + (saved ? "★ 북마크 해제" : "☆ 북마크 저장") + "</button>" +
      "</div>";

    $("modalStar").addEventListener("click", function () {
      toggleBookmark(p.id);
      var on = state.bookmarks.indexOf(p.id) >= 0;
      $("modalStar").textContent = on ? "★ 북마크 해제" : "☆ 북마크 저장";
    });

    var memoBox = $("memoBox");
    var saveTimer = null;
    memoBox.addEventListener("input", function () {
      clearTimeout(saveTimer);
      saveTimer = setTimeout(function () {
        state.memos[p.id] = memoBox.value;
        saveJSON(LS.memos, state.memos);
        var note = $("saveNote");
        if (note) {
          note.textContent = "저장됨";
          setTimeout(function () { if (note) note.textContent = ""; }, 1400);
        }
      }, 400);
    });

    $("modalBackdrop").hidden = false;
    document.body.style.overflow = "hidden";
    $("modalClose").focus();
  }

  function referenceTips(p, insight) {
    var tips = [];
    var avg = insight.avg_char_count || 0;
    var avgHead = insight.avg_heading_count || 0;
    var avgImg = insight.avg_image_count || 0;

    if (avg) {
      var diff = Math.round(((p.char_count - avg) / avg) * 100);
      if (diff > 25) tips.push("이 분야 평균(" + num(avg) + "자)보다 " + diff + "% 긴 글입니다. 한 주제를 깊게 파는 구성으로 참고할 만합니다.");
      else if (diff < -25) tips.push("이 분야 평균(" + num(avg) + "자)보다 짧은 글입니다. 핵심만 빠르게 전달하는 요약형 구성으로 참고해 보세요.");
      else tips.push("분량이 이 분야 평균(" + num(avg) + "자)과 비슷합니다. 무난한 기준점으로 삼기 좋습니다.");
    }

    if (p.heading_count >= 3) tips.push("소제목·강조 구분을 " + p.heading_count + "곳에 두어 긴 글의 호흡을 끊었습니다. 이 구조를 그대로 따라 해 보세요.");
    else if (p.heading_count === 0) tips.push("소제목 없이 문단으로만 이어지는 글입니다. 이 분야 평균은 소제목 " + avgHead + "개이니, 내 글에는 소제목을 넣는 편이 읽기 좋습니다.");
    else tips.push("소제목/강조를 " + p.heading_count + "곳 사용했습니다(분야 평균 " + avgHead + "곳).");

    if (p.image_count > 0) tips.push("이미지 " + p.image_count + "장을 넣었습니다(분야 평균 " + avgImg + "장). 화면 캡처·표·제품 사진을 어디에 배치했는지 보세요.");
    else tips.push("이미지 없이 텍스트만으로 승부한 글입니다. 정보 밀도가 높은 주제에서 쓸 수 있는 방식입니다.");

    var patternTip = {
      "질문형": "질문형 제목 — 독자가 검색창에 넣을 법한 질문을 그대로 제목으로 썼습니다.",
      "숫자·리스트형": "숫자·리스트형 제목 — 개수나 기간을 숫자로 약속해 클릭 이유를 만듭니다.",
      "비교·분석형": "비교·분석형 제목 — 두 대상을 맞세워 판단을 미리 약속합니다.",
      "후기·경험형": "후기·경험형 제목 — 직접 겪은 기간과 결과를 내세워 신뢰를 만듭니다.",
      "정보·가이드형": "정보·가이드형 제목 — 핵심 대상과 결론을 앞세운 가장 일반적인 형식입니다."
    }[p.title_pattern];
    if (patternTip) tips.push(patternTip);

    if (p.keywords && p.keywords.length) {
      tips.push("핵심 키워드 ‘" + p.keywords.slice(0, 3).join(", ") + "’를 제목과 첫 문단, 소제목에 배치해 검색 유입을 노려 볼 수 있습니다.");
    }
    return tips;
  }

  function closeModal() {
    $("modalBackdrop").hidden = true;
    document.body.style.overflow = "";
  }

  function toggleBookmark(id) {
    var i = state.bookmarks.indexOf(id);
    if (i >= 0) state.bookmarks.splice(i, 1);
    else state.bookmarks.push(id);
    saveJSON(LS.bookmarks, state.bookmarks);
    renderToolbarState();
    renderList();
  }

  /* ---------------- 보기 전환 ---------------- */
  function setViewButtons() {
    document.querySelectorAll(".view-tab").forEach(function (btn) {
      var on = btn.getAttribute("data-view") === state.view;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
    });
  }

  function renderAll() {
    renderHeader();
    renderGuide();
    renderToolbarState();
    setViewButtons();
    renderList();
  }

  /* ---------------- 초기화 ---------------- */
  function bindEvents() {
    $("themeToggle").addEventListener("click", toggleTheme);
    $("searchInput").addEventListener("input", function (ev) {
      state.query = ev.target.value;
      renderList();
    });
    $("sortSelect").addEventListener("change", function (ev) {
      state.sort = ev.target.value;
      renderList();
    });
    $("bookmarkFilter").addEventListener("click", function () {
      state.bookmarksOnly = !state.bookmarksOnly;
      renderAll();
    });
    document.querySelectorAll(".view-tab").forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.view = btn.getAttribute("data-view");
        state.bloggerFilter = "";
        setViewButtons();
        renderList();
      });
    });
    $("modalClose").addEventListener("click", closeModal);
    $("modalBackdrop").addEventListener("click", function (ev) {
      if (ev.target === $("modalBackdrop")) closeModal();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !$("modalBackdrop").hidden) closeModal();
    });
  }

  function showLoading() {
    $("list").innerHTML = '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';
  }

  function showError(message) {
    $("list").innerHTML = "";
    var empty = $("emptyState");
    empty.hidden = false;
    empty.innerHTML = "<strong>데이터를 불러오지 못했습니다.</strong><br>" + esc(message) +
      '<br><button class="btn" style="margin-top:12px" onclick="location.reload()">다시 시도</button>';
    $("collectMeta").textContent = "수집 데이터 없음";
  }

  function init() {
    el.list = $("list");
    initTheme();
    bindEvents();
    showLoading();

    fetch(DATA_URL + "?v=" + Date.now())
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();
      })
      .then(function (data) {
        if (!data || !data.posts) throw new Error("radar.json 형식이 올바르지 않습니다");
        state.data = data;
        renderAll();
        $("footMeta").textContent = "수집 시각 " + (data.generated_at_kst || "") +
          " · 요청 " + num(data.stats && data.stats.requests) + "회 · 출처: " + (data.source || "");
      })
      .catch(function (err) {
        showError(err && err.message ? err.message : String(err));
      });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
