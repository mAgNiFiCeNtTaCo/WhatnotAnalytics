/* WhatnotAnalytics: the one-page app. Plain JavaScript, nothing loaded from outside this PC.
   Everything is built with DOM nodes and textContent (never as HTML text), so no text from a file or from Whatnot
   can ever run as code. */
"use strict";
(function () {
  var C = window.WNACharts, el = C.el;
  var main = document.getElementById("main");
  var S = { status: null, tz: "America/Chicago", phone: false, tab: null, timer: null };

  var TABS = [
    ["overview", "Overview"], ["market", "All sellers"], ["category", "Category"], ["me", "Me vs category"], ["besttimes", "Best times"], ["months", "Months"],
    ["products", "Products"], ["future", "Future"], ["live", "Live"], ["notes", "Notes"], ["import", "Import"],
    ["settings", "Settings"]
  ];
  var GAMES = { yugioh: ["Yu-Gi-Oh", 1], pokemon: ["Pokemon", 2], onepiece: ["One Piece", 3], sports: ["Sports cards", 4],
    whatnot: ["Whatnot", 5] };
  var KIND_LABEL = { release: "Set release", banlist: "Banlist", ycs: "YCS", regional: "Regional", tournament: "Tournament",
    holiday: "Holiday", shopping: "Shopping days", payday: "Payday", tax_season: "Tax refund season",
    social_security: "Social Security payday", promo: "Whatnot promo", other: "Other" };
  var ZONE_LABEL = { "America/New_York": "Eastern", "America/Chicago": "Central", "America/Denver": "Mountain",
    "America/Phoenix": "Arizona (no daylight saving)", "America/Los_Angeles": "Pacific" };

  /* ---------------------------------------------------------------- talking to the server */
  function api(path, opts) {
    opts = opts || {};
    var headers = { "X-WNA": "1" };
    var body = opts.body;
    if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.json); }
    for (var k in opts.headers || {}) headers[k] = opts.headers[k];
    return fetch(path, { method: opts.method || "GET", headers: headers, body: body, credentials: "same-origin" })
      .then(function (r) {
        return r.text().then(function (t) {
          var data = null;
          try { data = t ? JSON.parse(t) : {}; } catch (e) { data = null; }
          if (r.status === 401 && data && data.login) { location.replace("/login"); }
          if (!r.ok) {
            var err = new Error((data && (data.error || data.message)) || "The app answered with an error (" + r.status + ").");
            err.data = data; err.status = r.status;
            throw err;
          }
          return data;
        });
      }, function () {
        throw new Error("Could not reach the app. Is it still running on the PC?");
      });
  }

  /* ---------------------------------------------------------------- words and numbers */
  function isNum(v) { return typeof v === "number" && isFinite(v); }
  function nf(v, d) { return isNum(v) ? v.toLocaleString("en-US", { maximumFractionDigits: d || 0 }) : "no data"; }
  function money(c) {
    if (!isNum(c)) return "no data";
    var big = Math.abs(c) >= 100000;
    return (c < 0 ? "-$" : "$") + (Math.abs(c) / 100).toLocaleString("en-US",
      { minimumFractionDigits: big ? 0 : 2, maximumFractionDigits: big ? 0 : 2 });
  }
  function pct(v, d) {
    if (!isNum(v)) return "no data";
    var t = v.toFixed(d == null ? 0 : d);
    if (parseFloat(t) === 0) t = t.replace("-", "");
    return (parseFloat(t) > 0 ? "+" : "") + t + "%";
  }
  function dollars(c) { return isNum(c) ? (c < 0 ? "-$" : "$") + Math.round(Math.abs(c) / 100).toLocaleString("en-US") : ""; }
  function plainTick(v) { return nf(v, 1); }
  function plainPct(v) { return isNum(v) ? v.toFixed(0) + "%" : "no data"; }
  function dtf(o) { o.timeZone = S.tz; try { return new Intl.DateTimeFormat("en-US", o); } catch (e) { delete o.timeZone; return new Intl.DateTimeFormat("en-US", o); } }
  function when(isoText) {
    if (!isoText) return "never";
    var d = new Date(isoText);
    if (isNaN(d)) return String(isoText);
    return dtf({ weekday: "short", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }).format(d);
  }
  function whenShort(isoText) {
    var d = new Date(isoText);
    return isNaN(d) ? String(isoText || "") : dtf({ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }).format(d);
  }
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function day(text, withYear) {            // 'YYYY-MM-DD' -> 'Dec 3' (no time-zone shifting)
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || "");
    if (!m) return text || "no data";
    return MONTHS[+m[2] - 1] + " " + (+m[3]) + (withYear ? ", " + m[1] : "");
  }
  function hourLabel(hh) { return (hh % 12 === 0 ? 12 : hh % 12) + (hh < 12 ? "am" : "pm"); }
  function slot(weekday, hour) { return C.DAYS[weekday] + " " + hourLabel(hour); }

  /* ---------------------------------------------------------------- building blocks */
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }
  function btn(text, fn, cls) {
    var b = el("button", { type: "button", class: cls || "", text: text });
    b.addEventListener("click", fn);
    return b;
  }
  function badge(text, cls) { return el("span", { class: "badge " + (cls || ""), text: text }); }

  function notice(data) {                   // the plain-words box for "not enough data" and "no data"
    if (!data || data.status === "ok" || !data.status) return null;
    var text = data.message || (data.status === "not_enough_data" ? "Not enough data yet." : "No data yet.");
    if (data.status === "not_enough_data" && isNum(data.need_days) && !/\d+ more day/.test(text)) {
      text += " About " + data.need_days + " more day" + (data.need_days === 1 ? "" : "s") + " needed.";
    }
    var lead = data.status === "not_enough_data" ? "Not enough data yet" : "No data yet";
    if (text.indexOf(lead) === 0) {           // the message already starts with these words: say them once
      text = text.slice(lead.length).replace(/^[.:\s]+/, "");
      text = text.charAt(0).toUpperCase() + text.slice(1);
    }
    return el("div", { class: "notice" }, el("strong", { text: lead + ". " }), text);
  }

  function pick(sources, names) {
    return (sources || []).filter(function (x) { return !names || names.indexOf(x.source) >= 0; });
  }
  function sourceLine(sources) {            // "Source: ... - updated <local time>" + stale warnings
    var box = el("div", { class: "sources" });
    if (!sources || !sources.length) {
      box.appendChild(el("p", { class: "src", text: "Source: no data collected yet." }));
      return box;
    }
    sources.forEach(function (x) {
      box.appendChild(el("p", { class: "src" }, "Source: " + (x.label || x.source) +
        (x.last_updated ? " - updated " + when(x.last_updated) : " - nothing collected yet")));
      if (x.stale_since) {
        box.appendChild(el("p", { class: "stale" }, el("span", { class: "warnicon", "aria-hidden": "true", text: "!" }),
          " Stale since " + when(x.stale_since) + ": this source has not updated, so the numbers may be old."));
      }
    });
    return box;
  }
  function exportLink(name, text) {
    return el("a", { class: "export", href: "/api/export/" + name + ".csv", download: "", text: text || "Export CSV" });
  }

  /* A chart card: title, caption, Estimate badge, the chart, a table twin, source line, Export CSV. */
  function card(o) {
    var head = el("div", { class: "cardhead" }, el("h3", { text: o.title }), o.estimate ? badge("Estimate", "est") : null);
    var c = el("section", { class: "card" + (o.wide ? " wide" : "") }, head);
    if (o.caption) c.appendChild(el("p", { class: "caption", text: o.caption }));
    if (o.body) c.appendChild(o.body);
    if (o.table) {
      var holder = el("div", { class: "twin", hidden: "" });
      var built = false;
      var toggle = btn("Show as a table", function () {
        if (!built) { holder.appendChild(o.table()); built = true; }
        holder.hidden = !holder.hidden;
        toggle.textContent = holder.hidden ? "Show as a table" : "Hide the table";
      }, "link");
      c.appendChild(el("div", { class: "cardtools" }, toggle, o.exportName ? exportLink(o.exportName) : null));
      c.appendChild(holder);
    } else if (o.exportName) {
      c.appendChild(el("div", { class: "cardtools" }, exportLink(o.exportName)));
    }
    if (o.sources !== false) c.appendChild(sourceLine(o.sources));
    return c;
  }

  function load(path, render) {             // fetch one page's data, hold the old view while loading
    main.classList.add("loading");
    var token = S.tab;
    return api(path).then(function (data) {
      if (S.tab !== token) return;
      main.classList.remove("loading");
      clear(main);
      render(data);
    }).catch(function (e) {
      if (S.tab !== token) return;
      main.classList.remove("loading");
      clear(main);
      main.appendChild(errorBox(e));
    });
  }
  function errorBox(e) {
    return el("div", { class: "warnbox" }, el("strong", { text: "This page could not be shown. " }), e.message || String(e));
  }
  function heading(text, sub) {
    return el("div", { class: "pagehead" }, el("h2", { text: text }), sub ? el("p", { class: "muted", text: sub }) : null);
  }
  function formMsg() { return el("p", { class: "formmsg", role: "status" }); }
  function say(node, text, bad) { node.textContent = text; node.className = "formmsg" + (bad ? " bad" : " good"); }

  /* ---------------------------------------------------------------- Overview */
  var VERDICT_WORD = { slower: "Slower than normal", normal: "Normal", busier: "Busier than normal",
    below: "Below your usual", usual: "About your usual", above: "Above your usual" };
  var WHO_WORD = { your_streams: "More likely your streams", category: "More likely the category",
    neither: "Neither looks slow", unknown: "Can't tell yet" };

  function tile(label, value, sub, extra) {
    return el("div", { class: "tile" }, el("p", { class: "tilelabel", text: label }), el("p", { class: "tilevalue", text: value }),
      sub ? el("p", { class: "tilesub", text: sub }) : null, extra || null);
  }

  function overview(d) {
    var cat = d.category || {}, me = d.me || {}, who = d.who || {};
    var hero = el("section", { class: "hero" },
      el("p", { class: "herolabel" }, "The verdict", d.estimate ? badge("Estimate", "est") : null),
      el("p", { class: "headline" + ((d.headline || "").length > 220 ? " long" : ""), text: d.headline || d.message || "No verdict yet: there is not enough data." }));
    // the short headline first; the sentences with the numbers under it
    var details = Array.isArray(d.headline_details) ? d.headline_details.filter(function (t) { return t && t !== d.headline; }) : [];
    if (details.length) {
      var list = el("ul", { class: "headdetails" });
      details.forEach(function (t) { list.appendChild(el("li", { text: t })); });
      hero.appendChild(list);
    }
    main.appendChild(hero);
    var n = d.headline ? null : notice(d);    // the headline already says "no data" / "not enough data"
    if (n) main.appendChild(n);

    var conf = cat.confidence ? cat.confidence.charAt(0).toUpperCase() + cat.confidence.slice(1) : "no data";
    var tiles = el("div", { class: "tiles" },
      tile(!cat.verdict ? "Yu-Gi-Oh category" : cat.is_current_week === false ? "Yu-Gi-Oh category, week of " + day(cat.week_start) + " to " + day(cat.week_end) : "Yu-Gi-Oh category, this week so far",
        cat.verdict ? VERDICT_WORD[cat.verdict] || cat.verdict : "no data",
        cat.verdict && cat.signals_short ? cat.signals_short + " (a rough guide)" : (cat.status === "not_enough_data" && isNum(cat.need_days) ? "about " + cat.need_days + " more days needed" : null),
        badge("Estimate", "est")),
      tile("How sure the app is", conf,
        (cat.confidence === "high" ? "3 or more outside signals agree" : cat.confidence === "medium" ? "2 or more outside signals, most agree" : cat.confidence === "low" ? "1 outside signal, or the signals disagree" : "") +
          (cat.confidence_lowered ? " (lowered: your own tile impressions point the other way)" : "") || null),
      tile("Your recent streams", me.verdict ? VERDICT_WORD[me.verdict] || me.verdict : "no data",
        me.status === "not_enough_data" && isNum(me.need_days) ? "about " + me.need_days + " more days needed" :
          (me.recent_show_ids && me.recent_show_ids.length ? "last " + me.recent_show_ids.length + " stream" + (me.recent_show_ids.length === 1 ? "" : "s") : null)),
      tile("So, is it me or the category?", WHO_WORD[who.answer] || "Can't tell yet", null));
    main.appendChild(tiles);

    var grid = el("div", { class: "grid" });
    main.appendChild(grid);

    // who
    grid.appendChild(card({ title: "Me or the category?", sources: false,
      body: el("div", null, el("p", { class: "lead", text: who.sentence || "Not enough data yet to say." }),
        d.best_hours ? el("p", { text: d.best_hours }) : d.best_time ? el("p", null, el("strong", { text: "Your best time so far: " }), (d.best_time.label || slot(d.best_time.weekday, d.best_time.hour)) + (isNum(d.best_time.shows) ? " (from " + d.best_time.shows + " streams there)" : ""))
          : el("p", { class: "muted", text: d.best_time_note ? "Best time so far: " + d.best_time_note.charAt(0).toLowerCase() + d.best_time_note.slice(1) : "Best time: no data yet." }),
        d.next_bump ? el("p", null, el("strong", { text: "Next likely bump: " }), d.next_bump.title + " (" + (KIND_LABEL[d.next_bump.kind] || d.next_bump.kind) + ", " + day(d.next_bump.date, true) + ")") : el("p", { class: "muted", text: "Next bump: nothing on the calendar yet." })) }));

    // my numbers
    var mrows = [];
    [["peak_viewers", "Peak viewers", nf], ["sales_cents", "Sales", money], ["sales_count", "Orders (paid, no giveaways)", nf],
      ["impressions", "Times Whatnot showed your stream", nf]].forEach(function (r) {
      var m = (me.metrics || {})[r[0]];
      if (!m) { mrows.push([r[1], null, null, null, null]); return; }
      mrows.push([r[1] + (m.unit ? " (" + m.unit + ")" : ""), isNum(m.recent) ? r[2](m.recent, 1) : null, isNum(m.usual_median) ? r[2](m.usual_median, 1) : null,
        isNum(m.usual_mean) ? r[2](m.usual_mean, 1) : null, isNum(m.change_pct) ? pct(m.change_pct) : null]);
    });
    grid.appendChild(card({ title: "Your recent streams vs your usual",
      caption: me.sentence || "Your last streams compared with the middle value (median) of your earlier streams. The average is shown beside it.",
      body: el("div", null, C.table(["", "Recent", "Usual (median)", "Usual (average)", "Change"], mrows, { num: [0, 1, 1, 1, 1] }),
        d.tables_note ? el("p", { class: "caption", text: d.tables_note }) : null),
      sources: pick(d.sources, ["whatnot_api", "whatnot_csv"]), exportName: "shows" }));

    // the parts behind the category verdict
    var parts = cat.parts || [];
    var prow = parts.map(function (p) {
      return [p.label || p.key, p.status === "ok" ? pct(p.change_pct, 1) : null,
        p.status === "ok" && isNum(p.z) ? (p.z > 0 ? "+" : "") + p.z.toFixed(1) + (p.in_score === false ? " (not counted)" : "") : null,
        p.detail || (p.status === "not_enough_data" ? "not enough data yet" : p.status === "no_data" ? "no data" : ""),
        (srcLabel(d.sources, p.source) || p.source || "") + (p.last_updated ? ", updated " + whenShort(p.last_updated) : "")];
    });
    grid.appendChild(card({ title: "What the category estimate is made of", estimate: true, wide: true,
      caption: (cat.sentence ? cat.sentence + " " : "") + (cat.market_note ? cat.market_note + " " : "") + "Each signal is the judged week compared with the middle of the 8 weeks before. " +
        "\"Spread\" says how unusual that change is next to how the signal usually changes: beyond about 1 either way counts as slower or busier. " +
        "Only the outside signals (sealed prices, Google searches, your notes) make the verdict; your own tile impressions are shown for context.",
      body: parts.length ? el("div", null,
          cat.judged_note ? el("p", null, el("strong", { text: cat.judged_note })) : null,
          cat.signals_sentence ? el("p", { class: "muted", text: cat.signals_sentence.charAt(0).toUpperCase() + cat.signals_sentence.slice(1) }) : null,
          C.table(["Signal", "Change", "Spread", "What it says", "Source"], prow, { num: [0, 1, 1, 0, 0] }),
          cat.confidence_lowered && cat.my_impressions && cat.my_impressions.sentence ? el("p", { class: "caption", text: cat.my_impressions.sentence }) : null)
        : el("p", { class: "nodata", text: "No signals yet." }),
      sources: d.sources, exportName: "category_weekly" }));
  }
  function srcLabel(sources, key) {
    var hit = (sources || []).filter(function (x) { return x.source === key; })[0];
    return hit ? hit.label : null;
  }

  /* ---------------------------------------------------------------- Category */
  var FAMILIES = [
    ["price_index", "Sealed product price index", "Prices of booster boxes, bundles and cases, as an index (week-to-week changes chained together). Rising = that game's sealed market is heating up.", ["tcgcsv_daily", "tcgcsv_archive"], "price_index"],
    ["price_heat", "Price heat (this week vs the 8 weeks before)", "How far each game's sealed prices sit above or below their own recent normal, in percent.", ["tcgcsv_daily", "tcgcsv_archive"], "price_index"],
    ["breadth", "Share of products that rose", "Out of each game's sealed products, the percent whose price went up that week. Above 50% = most things rising.", ["tcgcsv_daily", "tcgcsv_archive"], "price_index"],
    ["trends", "Search interest (Google Trends)", "From the Google Trends files you imported. 100 = the busiest week in that download. Only comparable inside one download.", ["google_trends"], "trends"],
    ["notes_live_shows", "Shows live when you looked (your notes)", "The middle value of your notes each week. Weeks without notes are gaps.", ["notes"], "notes"],
    ["notes_top_viewers", "Top viewer count when you looked (your notes)", "The biggest show you saw, middle value per week.", ["notes"], "notes"],
    ["my_impressions_per_hour", "How often Whatnot showed your stream, per hour live", "Tile impressions per hour live. A partial signal: it also depends on your own following.", ["whatnot_api"], "shows"]
  ];
  function unitFmt(unit) {
    if (unit === "cents") return function (v) { return money(v); };
    if (unit === "pct" || unit === "percent" || unit === "%") return function (v) { return nf(v, 1) + "%"; };
    return function (v) { return nf(v, Math.abs(v) < 20 ? 1 : 0); };
  }
  function seriesChart(group, label) {
    var weeks = {};
    group.forEach(function (se) { (se.points || []).forEach(function (p) { weeks[p.week_start] = 1; }); });
    var xs = Object.keys(weeks).sort();
    var fmt = unitFmt(group[0].unit);
    var series = group.map(function (se, i) {
      var by = {};
      (se.points || []).forEach(function (p) { by[p.week_start] = p.value; });
      var g = GAMES[se.game] || [se.label, 1 + i];
      return { label: group.length > 1 ? g[0] : se.label, color: group.length > 1 ? g[1] : 1,
        values: xs.map(function (w) { return isNum(by[w]) ? by[w] : null; }) };
    });
    return {
      chart: C.lineChart({ x: xs.map(function (w) { return day(w); }), xLong: xs.map(function (w) { return "Week of " + day(w, true); }),
        series: series, fmt: fmt, label: label,
        tickFmt: group[0].unit === "cents" ? dollars : /^(pct|percent|%)$/.test(group[0].unit || "") ? function (v) { return nf(v, 1) + "%"; } : plainTick }),
      table: function () {
        return C.table(["Week of"].concat(series.map(function (x) { return x.label; })),
          xs.slice().reverse().map(function (w, i) {
            var k = xs.length - 1 - i;
            return [day(w, true)].concat(series.map(function (x) { return isNum(x.values[k]) ? fmt(x.values[k]) : null; }));
          }), { num: [0].concat(series.map(function () { return 1; })) });
      }
    };
  }
  function category(d) {
    main.appendChild(heading("Category trends", "Yu-Gi-Oh beside Pokemon and One Piece, week by week. Gaps in a line mean there was no data that week."));
    var n = notice(d);
    if (n) main.appendChild(n);
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    var used = {};
    FAMILIES.forEach(function (f) {
      var group = (d.series || []).filter(function (se) { return se.key === f[0] || se.key.indexOf(f[0] + "_") === 0; });
      group.forEach(function (se) { used[se.key] = 1; });
      if (!group.length) return;
      var built = seriesChart(group, f[1]);
      grid.appendChild(card({ title: f[1], caption: f[2], estimate: group.some(function (se) { return se.estimate; }),
        body: built.chart, table: built.table, sources: pick(d.sources, f[3]), exportName: f[4] }));
    });
    (d.series || []).filter(function (se) { return !used[se.key]; }).forEach(function (se) {
      var built = seriesChart([se], se.label);
      grid.appendChild(card({ title: se.label || se.key, estimate: se.estimate, body: built.chart, table: built.table,
        sources: d.sources, exportName: "category_weekly" }));
    });
    if (!(d.series || []).length) grid.appendChild(el("p", { class: "nodata", text: "No category data yet." }));

    var byHour = (d.notes_by_hour || []).slice().sort(function (a, b) { return a.weekday - b.weekday || a.hour - b.hour; });
    grid.appendChild(card({ title: "Your notes by day and hour", wide: true,
      caption: "When you looked and what you saw, grouped by weekday and hour. Middle values (medians).",
      body: byHour.length ? C.table(["When", "Notes", "Shows live (median)", "Top viewers (median)"],
        byHour.map(function (r) { return [slot(r.weekday, r.hour), nf(r.notes), isNum(r.live_shows_median) ? nf(r.live_shows_median, 1) : null,
          isNum(r.top_viewers_median) ? nf(r.top_viewers_median, 1) : null]; }), { num: [0, 1, 1, 1] })
        : el("p", { class: "nodata", text: "No notes yet. Add one on the Notes tab: it takes about 20 seconds." }),
      sources: pick(d.sources, ["notes"]), exportName: "notes" }));
  }

  /* ---------------------------------------------------------------- Me vs category */
  function me(d) {
    main.appendChild(heading("Me vs the category", "Each of your streams beside your usual and the category that week."));
    var n = notice(d);
    if (n) main.appendChild(n);
    var shows = (d.shows || []).slice().sort(function (a, b) { return String(a.started_at).localeCompare(String(b.started_at)); });
    var u = d.usual || {};
    var src = pick(d.sources, ["whatnot_api", "whatnot_csv"]);
    main.appendChild(el("div", { class: "tiles" },
      tile("Streams in your usual", isNum(u.shows) ? nf(u.shows) : "no data", isNum(u.outliers_left_out) ? nf(u.outliers_left_out) + " unusual stream" + (u.outliers_left_out === 1 ? "" : "s") + " left out" : "unusual streams are left out"),
      tile("Usual peak viewers", isNum(u.peak_viewers_median) ? nf(u.peak_viewers_median, 1) : "no data", isNum(u.peak_viewers_mean) ? "average " + nf(u.peak_viewers_mean, 1) : null),
      tile("Usual sales per stream", money(u.sales_cents_median), isNum(u.sales_cents_mean) ? "average " + money(u.sales_cents_mean) : null),
      tile("Usual orders per stream", isNum(u.sales_count_median) ? nf(u.sales_count_median, 1) : "no data", isNum(u.sales_count_mean) ? "average " + nf(u.sales_count_mean, 1) : null)));
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    var xs = shows.map(function (x) { return whenShort(x.started_at).replace(/,.*$/, ""); });
    var xl = shows.map(function (x) { return (x.started_local || when(x.started_at)) + (x.started_estimated ? " (start time estimated)" : "") + (x.outlier ? " - outlier" : ""); });
    function showChart(title, caption, key, fmt, usual) {
      grid.appendChild(card({ title: title, caption: caption,
        body: C.lineChart({ x: xs, xLong: xl, markers: true, zero: true, fmt: fmt, label: title, tickFmt: fmt === money ? dollars : plainTick,
          series: [{ label: title, color: 1, values: shows.map(function (x) { return isNum(x[key]) ? x[key] : null; }) }],
          ref: isNum(usual) ? { value: usual, label: "your usual" } : null }),
        table: function () { return C.table(["Stream", title], shows.slice().reverse().map(function (x) {
          return [x.started_local || when(x.started_at), isNum(x[key]) ? fmt(x[key]) : null]; }), { num: [0, 1] }); },
        sources: src, exportName: "shows" }));
    }
    if (shows.length) {
      showChart("Sales per stream", "Each dot is one stream. A stream with $0 is a real 0; a missing dot means no data.", "sales_cents", money, u.sales_cents_median);
      showChart("Peak viewers per stream", "The most people watching at once.", "peak_viewers", function (v) { return nf(v); }, u.peak_viewers_median);
    }
    var rows = shows.slice().reverse().map(function (x) {
      var flags = el("span", null, x.title || "(no title)",
        x.outlier ? badge("Outlier", "warn") : null, x.zero_sales ? badge("0 sales", "") : null,
        x.started_estimated ? badge("start estimated", "est") : null);
      if (x.outlier && x.outlier_reason) flags.title = x.outlier_reason;
      var vs = x.vs_usual || {};
      return [x.started_local || when(x.started_at), flags, isNum(x.minutes) ? nf(x.minutes) : null,
        isNum(x.peak_viewers) ? nf(x.peak_viewers) + (isNum(vs.peak_viewers_pct) ? " (" + pct(vs.peak_viewers_pct) + ")" : "") : null,
        isNum(x.sales_cents) ? money(x.sales_cents) + (isNum(vs.sales_cents_pct) ? " (" + pct(vs.sales_cents_pct) + ")" : "") : null,
        isNum(x.sales_count) ? nf(x.sales_count) : null, isNum(x.avg_price_cents) ? money(x.avg_price_cents) : null,
        isNum(x.sell_through_pct) ? plainPct(x.sell_through_pct) : null,
        isNum(x.orders_per_100_viewers) ? nf(x.orders_per_100_viewers, 1) : null,
        isNum(x.impressions) ? nf(x.impressions) : null,
        isNum(x.competition_live_shows) ? nf(x.competition_live_shows, 1) : null,
        isNum(x.category_change_pct) ? pct(x.category_change_pct) : null];
    });
    grid.appendChild(card({ title: "Every stream", wide: true,
      caption: "In brackets: how far from your usual. \"Shows live\" comes from your notes around that time; \"Category\" is the category estimate for that week.",
      body: shows.length ? C.table(["When", "Stream", "Minutes", "Peak viewers", "Sales", "Orders", "Average price", "Sell-through",
        "Orders per 100 viewers", "Impressions", "Shows live (notes)", "Category that week"], rows,
        { num: [0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1], cls: "wide" }) : el("p", { class: "nodata", text: "No streams yet." }),
      sources: src, exportName: "shows" }));
    grid.appendChild(el("p", { class: "muted wide" }, "Orders as a file: ", exportLink("orders", "Export orders CSV"), " (no buyer names are ever stored)."));
  }

  /* ---------------------------------------------------------------- All sellers */
  function market(d) {
    main.appendChild(heading("All Yu-Gi-Oh sellers on Whatnot", "Sales across the whole category, as counted by Weftify. It does not see every sale."));
    var n = notice(d);
    if (n) { main.appendChild(n); main.appendChild(sourceLine(pick(d.sources, ["weftify"]))); return; }
    var y = d.yugioh, p = d.period, src = pick(d.sources, ["weftify"]);
    if (p.old) {
      main.appendChild(el("div", { class: "notice" }, el("strong", { text: "These numbers are for " + p.label + ". " }),
        "They cannot show whether the category is slow this week. The app looks for newer ones every day."));
    } else {
      main.appendChild(el("p", { class: "muted", text: "Numbers for " + p.label + "." }));
    }
    main.appendChild(el("div", { class: "tiles" },
      tile("Category sales a day", money(y.sales_per_day_cents), money(y.sales_cents) + " in " + y.days + " days"),
      tile("Sellers with a sale", nf(y.sellers), nf(y.paid_units) + " items sold"),
      tile("Average sale", money(y.avg_sale_cents), "per item"),
      tile("Average seller, per hour live", money(y.per_live_seller_hour_cents), "estimate")));
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);

    var r = d.recent;
    var mine = (d.my_shows || []).slice(0, 12);       // newest first
    grid.appendChild(card({ title: "Your streams beside an average seller", wide: true, estimate: true,
      caption: (r ? "Last " + r.days + " days: you sold " + money(r.sales_cents) + " in " + nf(r.shows) + " stream" + (r.shows === 1 ? "" : "s") +
        ". An average seller live in the same weekday hours sold about " + money(r.average_seller_cents) + " (" + p.label + "). " : "") +
        "A few big sellers can pull that average up.",
      body: mine.length ? C.table(["When", "You vs average", "Yours", "Average seller", "Stream"], mine.map(function (x) {
        return [x.started_local.split(",")[0], isNum(x.pct_of_average) ? nf(x.pct_of_average) + "%" : null, money(x.sales_cents),
          isNum(x.average_seller_cents) ? money(x.average_seller_cents) : null,
          el("span", null, x.title || "(no title)", x.same_dates ? badge("same dates", "") : null)];
      }), { num: [0, 1, 1, 1, 0], cls: "wide" }) : el("p", { class: "nodata", text: "No streams with sales numbers yet." }),
      sources: d.sources }));

    grid.appendChild(card({ title: "When Yu-Gi-Oh sells, per live seller", wide: true, estimate: true,
      caption: (d.top.length ? "Best hours: " + d.top.map(function (t) { return t.label + " (" + money(t.score) + ")"; }).join(", ") + ". " : "") +
        "Category sales in that hour shared over the sellers live. Dotted = too few sellers sold then, so it is not ranked.",
      body: C.heatmap({ cells: d.cells, hourLabel: hourLabel, label: "Category sales per live seller", fewLabel: "few sellers: less sure",
        tipRows: function (c) {
          if (c.status === "no_data") return [["no data", "no sellers seen live"]];
          return [[money(c.score), "per live seller"], [money(c.sales_per_hour_cents), "whole category, that hour"],
            [nf(c.live_sellers, 1), "sellers live (estimate)"], [nf(c.sellers_with_sales), "sellers with a sale"]];
        } }),
      table: function () {
        return C.table(["Slot", "Per live seller", "Whole category", "Sellers live", ""], d.cells.slice().sort(function (a, b) { return (b.score || 0) - (a.score || 0); })
          .map(function (c) { return [c.label, isNum(c.score) ? money(c.score) : null, money(c.sales_per_hour_cents), nf(c.live_sellers, 1), c.status === "few" ? "few sellers: not ranked" : ""]; }),
          { num: [0, 1, 1, 1, 0] });
      },
      sources: src, exportName: "market" }));

    grid.appendChild(card({ title: "Yu-Gi-Oh next to other card games", caption: p.label + ".",
      body: C.table(["Game", "Sales a day", "Sellers", "Average sale", "Per live seller-hour"], d.games.map(function (g) {
        return [g.label, money(g.sales_per_day_cents), nf(g.sellers), money(g.avg_sale_cents), money(g.per_live_seller_hour_cents)]; }), { num: [0, 1, 1, 1, 1] }),
      sources: src }));
    if (d.history.length > 1) {
      grid.appendChild(card({ title: "Yu-Gi-Oh category over time", caption: "One row per period. What Weftify sees can change between periods.",
        body: C.table(["Period", "Sales a day", "Sellers", "Average sale"], d.history.slice().reverse().map(function (g) {
          return [day(g.start_day) + " - " + day(g.end_day, true), money(g.sales_per_day_cents), nf(g.sellers), money(g.avg_sale_cents)]; }), { num: [0, 1, 1, 1] }),
        sources: src }));
    }
  }

  /* ---------------------------------------------------------------- Best times */
  function besttimes(d) {
    main.appendChild(heading("Best times to sell", "From all Yu-Gi-Oh sellers together. Your streams are counted in as one seller."));
    var n = notice(d);
    if (n) { main.appendChild(n); main.appendChild(sourceLine(pick(d.sources, ["weftify"]))); return; }
    var b = d.basis, src = pick(d.sources, ["weftify", "whatnot_api"]);
    main.appendChild(el("div", { class: "notice" }, el("strong", { text: d.sentence })));
    var tiles = el("div", { class: "tiles" });
    d.week.slice(0, 3).forEach(function (w, i) {
      tiles.appendChild(tile(["Best time", "Second", "Third"][i], w.label, money(w.per_hour_cents) + " an hour, " + nf(w.items_per_hour, 1) + " items per seller"));
    });
    tiles.appendChild(tile("How sure", b.sure.charAt(0).toUpperCase() + b.sure.slice(1), nf(b.days) + " days of sales so far, " + day(b.first_day) + " to " + day(b.last_day, true)));
    main.appendChild(tiles);
    main.appendChild(el("p", { class: "caption", text: (b.my_streams ? "Your " + nf(b.my_streams) + " streams make up " + nf(b.my_share_pct, 1) + "% of the hours counted. " : "") +
      "New category numbers are added by themselves when Weftify publishes them." }));
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    grid.appendChild(card({ title: "Your next 7 days", wide: true, estimate: true,
      caption: "The best 3 hours of each day." + (d.on_now.length ? " On all week: " + d.on_now.join(", ") + "." : ""),
      body: C.table(["Day", "Best time", "Vs usual hour", "Per seller, an hour", "Sellers live", "On the calendar"], d.next_days.map(function (w) {
        return [w.date_label, el("span", null, w.hours_label + " ", w.rank <= 3 ? badge("top 3", "good") : w.rank === 7 ? badge("slowest day", "warn") : null),
          pct(w.vs_usual_pct), money(w.per_hour_cents), nf(w.live_sellers, 0), w.events.join(", ")];
      }), { num: [0, 0, 1, 1, 1, 0], cls: "wide" }), sources: d.sources }));
    grid.appendChild(card({ title: "Every hour of the week", wide: true, estimate: true,
      caption: "How each hour sells for one seller, against the usual hour. It counts dollars and number of items equally, so a few expensive cards can't decide it. A few big sellers can still pull an hour up. Dotted = too few sellers sold then, so it is not ranked.",
      body: C.heatmap({ cells: d.cells, hourLabel: hourLabel, label: "Best hours of the week", fewLabel: "few sellers: less sure",
        tipRows: function (c) {
          if (c.status === "no_data") return [["no data", "no sellers seen live"]];
          return [[pct(c.score), "against the usual hour"], [money(c.per_hour_cents), "per live seller"], [nf(c.live_sellers, 1), "sellers live (estimate)"]];
        } }),
      table: function () {
        return C.table(["Hour", "Against usual", "Per live seller", "Sellers live", ""], d.cells.filter(function (c) { return isNum(c.score); }).sort(function (a, c) { return c.score - a.score; })
          .map(function (c) { return [c.label, pct(c.score), money(c.per_hour_cents), nf(c.live_sellers, 1), c.status === "few" ? "few sellers: not ranked" : ""]; }), { num: [0, 1, 1, 1, 0] });
      }, sources: src }));
    grid.appendChild(card({ title: "By time of day", wide: true, estimate: true,
      body: C.table(["Time of day", "Vs usual hour", "Per seller, an hour", "Items, an hour", "Sellers live"], d.blocks.map(function (r) {
        return [r.label, isNum(r.vs_usual_pct) ? pct(r.vs_usual_pct) : null, isNum(r.per_hour_cents) ? money(r.per_hour_cents) : null,
          isNum(r.items_per_hour) ? nf(r.items_per_hour, 1) : null, isNum(r.live_sellers) ? nf(r.live_sellers, 0) : null];
      }), { num: [0, 1, 1, 1, 1] }), sources: src }));
  }

  /* ---------------------------------------------------------------- Months */
  var MONTH_WORD = { better: "Usually better", slower: "Usually slower", mixed: "No clear pattern", no_data: "no data" };
  function months(d) {
    main.appendChild(heading("Months and seasons", "Which months are usually good for Yu-Gi-Oh, and a record of the whole category for every month."));
    var n = notice(d);
    if (n) main.appendChild(n);
    var wiki = pick(d.sources, ["wikipedia"]), L = d.latest;
    if (d.sentence) main.appendChild(el("div", { class: "notice" }, el("strong", { text: d.sentence })));
    main.appendChild(el("div", { class: "tiles" },
      tile("Yu-Gi-Oh interest, " + (L ? L.label : "latest month"), L && isNum(L.yoy_pct) ? pct(L.yoy_pct) : "no data", "against the same month a year before"),
      tile("Next 3 months", d.coming.map(function (m) { return m.label.slice(0, 3); }).join(", "), d.coming.map(function (m) { return MONTH_WORD[m.verdict].toLowerCase(); }).join(", ")),
      tile("Category sales recorded", nf(d.market_months) + " of " + d.months_needed + " months", d.market_months < d.months_needed ? "a full year is needed to compare months on sales" : "a full year recorded")));
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    var short = d.months.map(function (m) { return m.label.slice(0, 3); });
    grid.appendChild(card({ title: "Yu-Gi-Oh interest, month by month", wide: true, estimate: true,
      caption: "People who read the Yu-Gi-Oh card game's Wikipedia page each month. It shows interest, not sales." +
        (d.games.length && L ? " " + L.label + " against a year before: " + d.games.filter(function (g) { return isNum(g.yoy_pct); }).map(function (g) { return g.label + " " + pct(g.yoy_pct); }).join(", ") + "." : ""),
      body: C.lineChart({ x: short, xLong: d.months.map(function (m) { return m.label; }), markers: true, zero: true, label: "Yu-Gi-Oh interest by month", fmt: function (v) { return nf(v); }, tickFmt: plainTick,
        series: d.interest_chart.map(function (y, i) { return { label: String(y.year), color: i + 1, values: y.values }; }) }),
      table: function () { return C.table(["Month"].concat(d.interest_chart.map(function (y) { return String(y.year); })), short.map(function (m, i) {
        return [m].concat(d.interest_chart.map(function (y) { return isNum(y.values[i]) ? nf(y.values[i]) : null; })); }), { num: [0, 1, 1, 1] }); },
      sources: wiki }));
    grid.appendChild(card({ title: "The 12 months", wide: true, estimate: true,
      caption: "Interest against that year's average, over the last 10 years. A month is called better or slower only when at least 8 in 10 years agree, and even then one may be luck.",
      body: C.table(["Month", "Usually", "Against average", "Range over the years", "Years above average", "All sellers, a day"], d.months.map(function (m) {
        return [m.label, m.verdict === "better" ? badge(MONTH_WORD.better, "good") : m.verdict === "slower" ? badge(MONTH_WORD.slower, "warn") : MONTH_WORD[m.verdict],
          isNum(m.vs_average_pct) ? pct(m.vs_average_pct) : null, isNum(m.low_pct) ? pct(m.low_pct) + " to " + pct(m.high_pct) : null, m.years ? m.years_above + " of " + m.years : null,
          isNum(m.market_per_day_cents) ? money(m.market_per_day_cents) : null]; }), { num: [0, 0, 1, 1, 1, 1] }),
      sources: pick(d.sources, ["wikipedia", "weftify"]) }));
    grid.appendChild(card({ title: "The 4 seasons", estimate: true,
      body: C.table(["Season", "Interest against average", "All sellers, a day"], d.seasons.map(function (x) {
        return [x.label + " (" + x.months + ")", isNum(x.vs_average_pct) ? pct(x.vs_average_pct, 1) : null, isNum(x.market_per_day_cents) ? money(x.market_per_day_cents) : null]; }), { num: [0, 1, 1] }),
      sources: pick(d.sources, ["wikipedia", "weftify"]) }));
    d.years.forEach(function (y, i) {
      grid.appendChild(card({ title: String(y.year) + ", month by month", wide: true,
        caption: "All sellers: what the whole category sold a day, over the days Weftify has published. The last two columns are yours.",
        body: C.table(["Month", "All sellers, a day", "Days seen", "Vs a year before", "Interest vs a year before", "Sealed prices vs a year before", "Your streams", "Your sales"], y.months.slice().reverse().map(function (m) {
          return [m.label + (m.so_far ? " (so far)" : ""), isNum(m.market_per_day_cents) ? money(m.market_per_day_cents) : null, m.market_days ? nf(m.market_days) : null,
            isNum(m.market_yoy_pct) ? pct(m.market_yoy_pct) : null, isNum(m.interest_yoy_pct) ? pct(m.interest_yoy_pct) : null, isNum(m.price_yoy_pct) ? pct(m.price_yoy_pct) : null,
            nf(m.streams), m.streams ? money(m.sales_cents) : null];
        }), { num: [0, 1, 1, 1, 1, 1, 1, 1], cls: "wide" }),
        sources: d.sources, exportName: i === 0 ? "months" : null }));
    });
  }

  /* ---------------------------------------------------------------- Products */
  function productTable(items) {
    if (!items || !items.length) return el("p", { class: "nodata", text: "No data yet." });
    return C.table(["Product", "Game", "Set", "Price now", "4 weeks"], items.map(function (p) {
      return [p.name, (GAMES[p.game] || [p.game])[0], p.set_name || "", isNum(p.market_cents) ? money(p.market_cents) : null,
        isNum(p.change_pct_4w) ? pct(p.change_pct_4w, 1) : null];
    }), { num: [0, 0, 0, 1, 1] });
  }
  function eventList(events, canDelete, after) {
    if (!events || !events.length) return el("p", { class: "nodata", text: "Nothing on the calendar yet." });
    var ul = el("ul", { class: "events" });
    events.forEach(function (e) {
      var li = el("li", null, el("span", { class: "evdate", text: day(e.start_date, true) + (e.end_date && e.end_date !== e.start_date ? " to " + day(e.end_date) : "") }),
        el("span", { class: "evtitle", text: e.title }), badge(KIND_LABEL[e.kind] || e.kind, ""),
        e.game && e.game !== "all" ? badge((GAMES[e.game] || [e.game])[0], "") : null,
        e.created_by === "owner" ? badge("added by you", "est") : null);
      if (canDelete && e.created_by === "owner" && isNum(e.id)) {
        li.appendChild(btn("Remove", function () {
          api("/api/events/" + e.id, { method: "DELETE" }).then(after).catch(function (er) { alert(er.message); });
        }, "link danger"));
      }
      ul.appendChild(li);
    });
    return ul;
  }
  function products(d) {
    main.appendChild(heading("Products", "Which sealed products and chase cards are moving, what you sold best, and what is coming."));
    var n = notice(d);
    if (n) main.appendChild(n);
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    var px = pick(d.sources, ["tcgcsv_daily", "tcgcsv_archive"]);
    grid.appendChild(card({ title: "Sealed products rising", caption: "TCGplayer market price now against 4 weeks ago.", body: productTable(d.rising), sources: px, exportName: "price_index" }));
    grid.appendChild(card({ title: "Sealed products falling", caption: "TCGplayer market price now against 4 weeks ago.", body: productTable(d.falling), sources: px, exportName: "price_index" }));
    grid.appendChild(card({ title: "Chase cards rising", caption: "Single cards worth $10 or more.", body: productTable(d.chase_rising), sources: px, exportName: "price_index" }));
    var best = d.my_best_sellers || [];
    grid.appendChild(card({ title: "What you sold best (last 8 weeks)", caption: "By sales value, from your own orders.",
      body: C.barList(best.map(function (b) { return { label: b.title || "(no title)", value: b.sales_cents, text: money(b.sales_cents), note: nf(b.count) + " sold" }; })),
      table: function () { return C.table(["Item", "Sold", "Sales"], best.map(function (b) { return [b.title, nf(b.count), money(b.sales_cents)]; }), { num: [0, 1, 1] }); },
      sources: pick(d.sources, ["whatnot_api", "whatnot_csv"]), exportName: "orders" }));
    grid.appendChild(card({ title: "Coming up", wide: true, body: eventList(d.upcoming), sources: pick(d.sources, ["newsbot", "calendar"]), exportName: "events" }));
  }

  /* ---------------------------------------------------------------- Future */
  function forecastCard(se, fc, sources) {
    var hist = se.history || [], pts = se.points || [];
    var isMoney = /cents/.test(se.key || "");
    var fmt = isMoney ? money : function (v) { return nf(v, Math.abs(v) < 20 ? 1 : 0); };
    var xs = hist.map(function (p) { return p.week_start; }).concat(pts.map(function (p) { return p.week_start; }));
    var values = hist.map(function (p) { return isNum(p.value) ? p.value : null; }).concat(pts.map(function (p) { return isNum(p.mid) ? p.mid : null; }));
    var pad = hist.map(function () { return null; });
    var low = pad.concat(pts.map(function (p) { return isNum(p.low) ? p.low : null; }));
    var high = pad.concat(pts.map(function (p) { return isNum(p.high) ? p.high : null; }));
    var srcNames = /^my_/.test(se.key || "") ? ["whatnot_api", "whatnot_csv", "calendar", "newsbot"] : ["tcgcsv_daily", "tcgcsv_archive", "calendar"];
    return card({ title: se.label || se.key, estimate: true,
      caption: "Solid line: what happened. Dashed line and shaded band: the estimate and its likely range (8 out of 10 past weeks fell inside a band this wide)." + (/^my_/.test(se.key || "") ? " Weeks you did not stream are gaps." : ""),
      body: C.lineChart({ x: xs.map(function (w) { return day(w); }), xLong: xs.map(function (w, i) { return "Week of " + day(w, true) + (i >= hist.length ? " (estimate)" : ""); }),
        series: [{ label: se.label || se.key, color: 1, values: values, low: low, high: high, dashFrom: hist.length }], fmt: fmt, label: se.label,
        tickFmt: isMoney ? dollars : plainTick }),
      table: function () { return C.table(["Week of", "Low", "Middle", "High"], pts.map(function (p) { return [day(p.week_start, true),
        isNum(p.low) ? fmt(p.low) : null, isNum(p.mid) ? fmt(p.mid) : null, isNum(p.high) ? fmt(p.high) : null]; }), { num: [0, 1, 1, 1] }); },
      sources: pick(sources, srcNames), exportName: "forecast" });
  }
  function future(d) {
    main.appendChild(heading("Future", "The calendar for the next weeks and a 2-4 week estimate with its range."));
    var n = notice(d);
    if (n) main.appendChild(n);
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    var fc = d.forecast || {};
    var fn = notice(fc);
    grid.appendChild(card({ title: "How the estimate is made", estimate: true, wide: true, sources: false,
      body: el("div", null, el("p", { class: "lead", text: fc.method || "No estimate yet." }), fn) }));
    (fc.series || []).forEach(function (se) { grid.appendChild(forecastCard(se, fc, fc.sources || d.sources)); });
    var eff = fc.calendar_effects || [];
    if (eff.length) {
      grid.appendChild(card({ title: "What the calendar has done to your weeks", estimate: true,
        caption: "Learned from your own past weeks. 1.00 = no effect; fewer than 2 examples = left at 1.00. A week with several kinds of event uses the one with the biggest effect, not all of them multiplied.",
        body: C.table(["Kind of week", "Multiplier", "Examples"], eff.map(function (e) { return [e.label || KIND_LABEL[e.kind] || e.kind, isNum(e.multiplier) ? "x " + e.multiplier.toFixed(2) + (e.learned === false ? " (not learned yet)" : "") : null, nf(e.examples)]; }), { num: [0, 1, 1] }),
        sources: pick(d.sources, ["whatnot_api", "whatnot_csv", "calendar"]), exportName: "forecast" }));
    }
    var evCard = card({ title: "Calendar", wide: true, caption: "Releases, banlists, tournaments, holidays, paydays and Whatnot promo days.",
      body: eventList(d.events, !S.phone, function () { go("future", true); }), sources: pick(d.sources, ["newsbot", "calendar"]), exportName: "events" });
    grid.appendChild(evCard);
    if (!S.phone) grid.appendChild(eventForm());
  }
  function eventForm() {
    var kind = el("select", { id: "ev-kind" }), game = el("select", { id: "ev-game" });
    ["banlist", "ycs", "regional", "tournament", "release", "promo", "other"].forEach(function (k) { kind.appendChild(el("option", { value: k, text: KIND_LABEL[k] })); });
    [["yugioh", "Yu-Gi-Oh"], ["pokemon", "Pokemon"], ["onepiece", "One Piece"], ["all", "All games"]].forEach(function (g) { game.appendChild(el("option", { value: g[0], text: g[1] })); });
    var title = el("input", { id: "ev-title", type: "text", maxlength: "200", required: "" });
    var start = el("input", { id: "ev-start", type: "date", required: "" }), end = el("input", { id: "ev-end", type: "date" });
    var msg = formMsg();
    var form = el("form", { class: "form" },
      field("What is it?", kind), field("Name", title), field("Date", start), field("Last day (optional)", end), field("Card game", game),
      el("button", { type: "submit", class: "primary", text: "Add to the calendar" }), msg);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      api("/api/events", { method: "POST", json: { kind: kind.value, title: title.value, start_date: start.value, end_date: end.value || null, game: game.value } })
        .then(function () { go("future", true); }).catch(function (e) { say(msg, e.message, true); });
    });
    return card({ title: "Add a date by hand", caption: "For a banlist or YCS date the app doesn't know yet.", body: form, sources: false });
  }
  function field(label, input, hint) {
    var id = input.id || (input.id = "f" + Math.random().toString(36).slice(2, 8));
    return el("div", { class: "field" }, el("label", { for: id, text: label }), input, hint ? el("p", { class: "hint", text: hint }) : null);
  }

  /* ---------------------------------------------------------------- Live */
  function live(d) {
    main.appendChild(heading("Live", "Your own show right now. The category live view is not possible: there is no allowed source for it."));
    var n = notice(d);
    if (n) main.appendChild(n);
    if (d.error && !n) main.appendChild(el("div", { class: "notice", text: d.error }));
    if (d.token === false) main.appendChild(el("div", { class: "notice" }, "No Whatnot token yet, so the app can't see your live show. Add one on the Settings tab (on the PC)."));
    var usual = d.usual_at_this_point;
    if (!d.live) {
      main.appendChild(el("div", { class: "tiles" }, tile("Right now", "Not live", d.checked_at ? "last checked " + when(d.checked_at) : "not checked yet")));
    } else {
      var show = d.show || {};
      main.appendChild(el("div", { class: "tiles" },
        tile("Live now", show.title || "Your show", isNum(d.minutes_in) ? nf(d.minutes_in) + " minutes in" : null),
        tile("Paid orders so far", isNum(d.paid_count) ? nf(d.paid_count) : "no data", usual && isNum(usual.sales_count_median) ? "your usual at this point: " + nf(usual.sales_count_median, 1) : "usual at this point: no data"),
        tile("Sales so far", money(d.paid_cents), usual && isNum(usual.sales_cents_median) ? "your usual at this point: " + money(usual.sales_cents_median) + " (from " + nf(usual.shows) + " streams)" : "usual at this point: no data"),
        tile("Giveaways", isNum(d.giveaways) ? nf(d.giveaways) : "no data", "not counted as sales")));
    }
    var orders = d.orders || [];
    main.appendChild(card({ title: "Orders in this show", wide: true,
      caption: "Checked every 15 seconds while this tab is open. Cancelled and failed orders are dropped. No buyer names.",
      body: orders.length ? C.table(["Time", "Kind", "Status", "Amount"], orders.slice().reverse().map(function (o) {
        return [whenShort(o.created_at), String(o.transaction_type || "").replace(/_/g, " "), String(o.status || "").replace(/_/g, " "), isNum(o.subtotal_cents) ? money(o.subtotal_cents) : null];
      }), { num: [0, 0, 0, 1] }) : el("p", { class: "nodata", text: d.live ? "No orders yet." : "No live show." }),
      sources: pick(d.sources, ["whatnot_api"]), exportName: "orders" }));
    var again = function () {
      if (S.tab !== "live") return;
      if (document.hidden) S.timer = setTimeout(again, 15000); else go("live", true);
    };
    S.timer = setTimeout(again, 15000);
  }

  /* ---------------------------------------------------------------- Notes */
  function numberField(id, label, hint) {
    var input = el("input", { id: id, type: "number", inputmode: "numeric", min: "0", max: "100000", step: "1" });
    return [field(label, input, hint), input];
  }
  function intOrNull(input) {
    var v = input.value.trim();
    if (v === "") return null;
    if (!/^\d+$/.test(v)) throw new Error("Type whole numbers only (or leave the box empty).");
    return parseInt(v, 10);
  }
  function localNow() {
    var d = new Date(), p = function (x) { return (x < 10 ? "0" : "") + x; };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + "T" + p(d.getHours()) + ":" + p(d.getMinutes());
  }
  function notesPage(d) {
    main.appendChild(heading("Notes", "Open Whatnot, look at the Yu-Gi-Oh category, and type what you see. About 20 seconds. It is the only direct reading of how busy the category is."));
    var a = numberField("n-live", "Yu-Gi-Oh shows live right now", "Count them, or leave empty if you didn't count."),
      b = numberField("n-top", "Biggest viewer count you see", "The top Yu-Gi-Oh show's viewers."),
      c = numberField("n-pk", "Pokemon shows live (optional)"), e = numberField("n-op", "One Piece shows live (optional)");
    var whenIn = el("input", { id: "n-when", type: "datetime-local", value: localNow() });
    var note = el("input", { id: "n-note", type: "text", maxlength: "500" });
    var msg = formMsg();
    var form = el("form", { class: "form" }, a[0], b[0], c[0], e[0],
      field("When you looked", whenIn, "Starts at now (this device's clock). Change it for a note about earlier."),
      field("Note (optional)", note), el("button", { type: "submit", class: "primary", text: "Save note" }), msg);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var jobs;
      try {
        var at = whenIn.value ? new Date(whenIn.value) : new Date();
        if (isNaN(at)) throw new Error("The time could not be read.");
        var stamp = at.toISOString().replace(/\.\d+Z$/, "Z");
        var yl = intOrNull(a[1]), yt = intOrNull(b[1]), pk = intOrNull(c[1]), op = intOrNull(e[1]), text = note.value.trim();
        jobs = [];
        if (yl !== null || yt !== null || text) jobs.push({ noted_at: stamp, game: "yugioh", live_shows: yl, top_viewers: yt, note: text || null });
        if (pk !== null) jobs.push({ noted_at: stamp, game: "pokemon", live_shows: pk, top_viewers: null, note: null });
        if (op !== null) jobs.push({ noted_at: stamp, game: "onepiece", live_shows: op, top_viewers: null, note: null });
        if (!jobs.length) throw new Error("Nothing to save: type at least one number.");
      } catch (er) { say(msg, er.message, true); return; }
      jobs.reduce(function (p, j) { return p.then(function () { return api("/api/notes", { method: "POST", json: j }); }); }, Promise.resolve())
        .then(function () { go("notes", true); }).catch(function (er) { say(msg, er.message, true); });
    });
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    grid.appendChild(card({ title: "New note", body: form, sources: false }));
    var list = d.notes || [];
    var rows = list.map(function (x) {
      var del = d.can_delete ? btn("Delete", function () {
        api("/api/notes/" + x.id, { method: "DELETE" }).then(function () { go("notes", true); }).catch(function (er) { alert(er.message); });
      }, "link danger") : "";
      return [x.noted_local || when(x.noted_at), x.game_label || x.game, isNum(x.live_shows) ? nf(x.live_shows) : null,
        isNum(x.top_viewers) ? nf(x.top_viewers) : null, x.note || "", del];
    });
    grid.appendChild(card({ title: "Your notes (last 60 days)",
      caption: "\"no data\" means you didn't count that number; it is never treated as 0.",
      body: list.length ? C.table(["When", "Game", "Shows live", "Top viewers", "Note", ""], rows, { num: [0, 0, 1, 1, 0, 0] })
        : el("p", { class: "nodata", text: "No notes yet." }),
      sources: pick(S.status && S.status.sources.map(function (x) { return { source: x.source, label: x.label, last_updated: x.last_ok_at, stale_since: x.stale_since }; }), ["notes"]),
      exportName: "notes" }));
  }

  /* ---------------------------------------------------------------- Import */
  function importPage() {
    main.appendChild(heading("Import", "Bring in a file you downloaded. Nothing is stored until you press Import."));
    if (S.phone) { main.appendChild(el("div", { class: "notice", text: "Importing files is done on the PC." })); return; }
    var file = el("input", { id: "imp-file", type: "file", accept: ".csv,.txt,text/csv" });
    var msg = formMsg(), out = el("div");
    var form = el("div", { class: "form" }, field("Pick a file", file,
      "Whatnot: the Seller Weekly Orders Report (Seller Hub > Financials > Statements) or a Show Report CSV (Seller Hub > Shipments > the show > Show Actions > Export Show Report). Google Trends: a CSV download. 20 MB at most."), msg);
    file.addEventListener("change", function () {
      clear(out);
      var f = file.files && file.files[0];
      if (!f) return;
      if (f.size > 20 * 1024 * 1024) { say(msg, "That file is over 20 MB, which is more than the app reads.", true); return; }
      say(msg, "Reading " + f.name + " (nothing is stored yet)...");
      api("/api/import/preview", { method: "POST", body: f, headers: { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(f.name) } })
        .then(function (p) { say(msg, ""); showPreview(p, out, msg, file); })
        .catch(function (e) { say(msg, e.message, true); });
    });
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    grid.appendChild(card({ title: "1. Pick a file", body: form, sources: false }));
    grid.appendChild(card({ title: "2. Check the preview, then import", wide: true, body: out, sources: false }));
    out.appendChild(el("p", { class: "nodata", text: "No file picked yet." }));
  }
  function showPreview(p, out, msg, file) {
    clear(out);
    out.appendChild(el("p", { class: "lead", text: (p.kind_label || p.kind || "File") + ": " + (p.file_name || "") }));
    if (p.message) out.appendChild(el("p", { text: p.message }));
    out.appendChild(el("div", { class: "tiles" },
      tile("New rows", nf(p.rows_new), "will be stored"), tile("Duplicates", nf(p.rows_dup), "already in the app: skipped"),
      tile("Problems", nf(p.rows_bad), "rows the app can't read: skipped"),
      tile("Covers", p.date_from ? day(p.date_from, true) : "no data", p.date_to ? "to " + day(p.date_to, true) : null)));
    if ((p.problems || []).length) {
      out.appendChild(el("h4", { text: "Problems (first " + p.problems.length + ")" }));
      out.appendChild(C.table(["Row", "Why it was skipped"], p.problems.map(function (x) { return [x.row == null ? "" : String(x.row), x.reason || ""]; }), { num: [1, 0] }));
    }
    var sample = p.sample || [];
    if (sample.length) {
      var keys = [];
      sample.forEach(function (r) { Object.keys(r).forEach(function (k) { if (keys.indexOf(k) < 0) keys.push(k); }); });
      keys = keys.slice(0, 10);
      out.appendChild(el("h4", { text: "What will be stored (first " + sample.length + " rows)" }));
      out.appendChild(C.table(keys, sample.map(function (r) { return keys.map(function (k) { return r[k] == null ? null : String(r[k]); }); }), { cls: "wide" }));
    }
    if (p.import_id != null) {
      out.appendChild(el("div", { class: "okbox", text: "Imported: " + nf(p.rows_new) + " new rows stored." }));
      return;
    }
    if (!p.rows_new) {
      out.appendChild(el("div", { class: "notice", text: "Nothing new in this file, so there is nothing to import." }));
      return;
    }
    var go2 = btn("Import " + nf(p.rows_new) + " new rows", function () {
      go2.disabled = true;
      api("/api/import/commit", { method: "POST", json: { preview_id: p.preview_id } })
        .then(function (done) { done.file_name = done.file_name || p.file_name; showPreview(done, out, msg, file); file.value = ""; refreshStatus(); })
        .catch(function (e) { go2.disabled = false; say(msg, e.message, true); });
    }, "primary");
    out.appendChild(el("p", null, go2, " ", el("span", { class: "muted", text: "The preview is kept for " + (p.keep_minutes || 15) + " minutes." })));
  }

  /* ---------------------------------------------------------------- Settings */
  function settingsPage() {
    main.appendChild(heading("Settings and data status", null));
    var grid = el("div", { class: "grid" });
    main.appendChild(grid);
    var st = S.status || {};
    grid.appendChild(sourcesCard(st));
    grid.appendChild(collectCard(st));
    if (S.phone) {
      grid.appendChild(card({ title: "On the phone", sources: false, body: el("div", null,
        el("p", { text: "The token, the time zone, the PIN, importing and collecting are changed on the PC." }),
        btn("Log out of this phone", function () { api("/api/logout", { method: "POST", json: {} }).then(function () { location.replace("/login"); }); })) }));
      return;
    }
    var slotT = el("div"), slotZ = el("div"), slotP = el("div");
    grid.appendChild(card({ title: "Whatnot token", sources: false, body: slotT }));
    grid.appendChild(card({ title: "Time zone and your usual", sources: false, body: slotZ }));
    grid.appendChild(card({ title: "Phone page", sources: false, body: slotP }));
    api("/api/settings").then(function (cfg) { tokenForm(slotT, cfg); zoneForm(slotZ, cfg); phoneBox(slotP, cfg); })
      .catch(function (e) { slotT.appendChild(errorBox(e)); });
  }
  function sourcesCard(st) {
    var rows = (st.sources || []).map(function (x) {
      var state = x.never_run ? "not collected yet" : x.stale ? "stale since " + when(x.stale_since) : x.last_ok === false ? "last try failed" : "up to date";
      var cell = el("span", null, badge(state, x.stale || x.last_ok === false ? "warn" : x.never_run ? "" : "good"));
      return [x.label, x.last_ok_at ? when(x.last_ok_at) : null, cell, x.last_error || ""];
    });
    return card({ title: "Where the data comes from", wide: true,
      caption: "Each source, when it last updated, and whether it is behind.",
      body: C.table(["Source", "Last updated", "State", "Last problem"], rows), sources: false });
  }
  function collectCard(st) {
    var box = el("div");
    function draw(c, bf) {
      clear(box);
      box.appendChild(el("p", null, el("strong", { text: "Last collection: " }), st.last_collection ? when(st.last_collection) : "never",
        ". The daily run is at 3:30 pm; a missed run catches up when the PC is on."));
      if (c.message) box.appendChild(el("p", { class: c.ok === false ? "formmsg bad" : "formmsg", text: c.message }));
      if ((c.results || []).length) {
        box.appendChild(C.table(["Source", "Result", "Rows", "Message"], c.results.map(function (r) { return [r.source, r.ok ? "ok" : "problem", r.rows == null ? null : nf(r.rows), r.message]; }), { num: [0, 0, 1, 0] }));
      }
      var done = bf.weeks_done, total = bf.weeks_total;
      box.appendChild(el("p", null, el("strong", { text: "Price history download: " }),
        bf.finished ? "finished." : isNum(done) ? nf(done) + " of about " + nf(total) + " weeks done." : "not started (about " + nf(total) + " weekly files, one time)."));
      if (isNum(done) && total > 0) {
        var m = el("span", { class: "meterfill" });
        m.style.width = Math.min(100, done / total * 100) + "%";
        box.appendChild(el("div", { class: "meter", role: "img", "aria-label": "price history progress" }, m));
      }
      if (S.phone) return;
      var tools = el("p", { class: "btnrow" });
      if (c.running) {
        tools.appendChild(btn("Stop", function () { api("/api/collect", { method: "POST", json: { stop: true } }).then(poll); }));
        tools.appendChild(el("span", { class: "muted", text: " Running..." }));
        setTimeout(function () { if (S.tab === "settings") poll(); }, 3000);
      } else {
        tools.appendChild(btn("Collect now", function () { startCollect(false); }, "primary"));
        if (!bf.finished) tools.appendChild(btn("Collect and continue the price history", function () { startCollect(true); }));
      }
      box.appendChild(tools);
    }
    function startCollect(backfill) {
      api("/api/collect", { method: "POST", json: { backfill: backfill } }).then(poll).catch(function (e) { if (e.data && e.data.collect) poll(); else alert(e.message); });
    }
    function poll() {
      api("/api/collect").then(function (r) {
        draw(r.collect, r.backfill);
        if (!r.collect.running) refreshStatus();
      }).catch(function () {});
    }
    draw(st.collect || {}, st.backfill || {});
    return card({ title: "Collect now", caption: "Fetches what is new from every source, politely (a minute or so).", body: box, sources: false });
  }
  function tokenForm(slotT, cfg) {
    clear(slotT);
    var t = cfg.token || {};
    var state = t.error ? t.error : t.set ? (t.looks_valid ? "A token is saved." : "A token is saved, but it doesn't look like a Whatnot token. Paste it again.") : "No token yet.";
    slotT.appendChild(el("p", null, badge(t.set && t.looks_valid ? "Token saved" : "No token", t.set && t.looks_valid ? "good" : "warn"), " " + state));
    slotT.appendChild(el("p", { text: "The token lets this app read your own shows, show numbers and orders from Whatnot. It stays in one file on this PC, is never shown again, and is only ever sent to api.whatnot.com." }));
    var steps = el("ol", { class: "steps" });
    ["On a computer, open Whatnot and go to Seller Hub, then Seller API (the address is whatnot.com/dashboard/developer). Open the \"Personal access tokens\" tab.",
      "Make a new token just for this app. Name it Whatnot Analytics.",
      "Tick these three permissions: read:shows, read:reports, read:orders.",
      "Leave read:customers off. It only adds buyer names, and this app never stores buyer names.",
      "Whatnot shows the token once. Copy it, paste it below and press Save."].forEach(function (x) { steps.appendChild(el("li", { text: x })); });
    slotT.appendChild(steps);
    var input = el("input", { id: "tok", type: "password", autocomplete: "off", spellcheck: "false", maxlength: "2000" });
    var msg = formMsg();
    var form = el("form", { class: "form" }, field("Paste the token", input, "Starts with wn_"), el("p", { class: "btnrow" },
      el("button", { type: "submit", class: "primary", text: "Save" }),
      t.set ? btn("Remove the token", function () {
        if (!confirm("Remove the saved token? The app stops reading from Whatnot until you paste a new one.")) return;
        api("/api/settings/token", { method: "DELETE" }).then(function (r) { cfg.token = r.token; tokenForm(slotT, cfg); refreshStatus(); }).catch(function (e) { say(msg, e.message, true); });
      }, "danger") : null), msg);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var v = input.value;
      input.value = "";
      api("/api/settings/token", { method: "POST", json: { token: v } })
        .then(function (r) { cfg.token = r.token; tokenForm(slotT, cfg); refreshStatus(); })
        .catch(function (e) { say(msg, e.message, true); });
    });
    slotT.appendChild(form);
  }
  function zoneForm(slotZ, cfg) {
    clear(slotZ);
    var zone = el("select", { id: "zone" });
    (cfg.zones || []).forEach(function (z) {
      var o = el("option", { value: z, text: (ZONE_LABEL[z] || z) + " (" + z + ")" });
      if (z === cfg.timezone) o.selected = true;
      zone.appendChild(o);
    });
    var weeks = el("input", { id: "bw", type: "number", min: "4", max: "26", step: "1", value: String(cfg.baseline_weeks || 8) });
    var msg = formMsg();
    var form = el("form", { class: "form" }, field("Time zone for every time on the pages", zone),
      field("Weeks that make up \"your usual\"", weeks, "8 is the default. Fewer weeks follow recent changes faster; more weeks are steadier."),
      el("button", { type: "submit", class: "primary", text: "Save" }), msg);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      api("/api/settings", { method: "POST", json: { timezone: zone.value, baseline_weeks: parseInt(weeks.value, 10) } })
        .then(function (r) { S.tz = r.timezone; say(msg, "Saved."); refreshStatus(); }).catch(function (e) { say(msg, e.message, true); });
    });
    slotZ.appendChild(form);
    slotZ.appendChild(el("p", { class: "muted", text: "Data folder: " + (cfg.data_folder || "") }));
  }
  function phoneBox(slotP, cfg) {
    clear(slotP);
    var p = cfg.phone || {};
    if (!p.enabled) { slotP.appendChild(el("p", { text: "The phone page is off (the app was started without it)." })); return; }
    slotP.appendChild(el("p", null, badge(p.up ? "On" : "Off", p.up ? "good" : "warn"), " " + (p.up ? "Reachable over Tailscale only." : (p.note || "Not running."))));
    if (p.up) {
      var ul = el("ul");
      (p.urls || []).forEach(function (u) { ul.appendChild(el("li", null, el("code", { text: u }))); });
      slotP.appendChild(el("p", { text: "On your phone (with Tailscale on), open:" }));
      slotP.appendChild(ul);
    }
    slotP.appendChild(el("p", null, "PIN: ", el("strong", { class: "pin", text: p.pin || "" }), p.locked ? badge("locked after wrong tries", "warn") : null));
    if (p.wrong_tries > 0) {
      var mins = Math.ceil((p.locked_seconds_left || 0) / 60);
      slotP.appendChild(el("p", null, badge(nf(p.wrong_tries) + (p.wrong_tries === 1 ? " wrong PIN try" : " wrong PIN tries"), "warn"),
        " since " + (p.wrong_since ? when(p.wrong_since) : "the last good login") + ". " +
        (p.locked ? "The phone login is locked for " + (mins >= 120 ? Math.ceil(mins / 60) + " more hours" : mins + " more minute" + (mins === 1 ? "" : "s")) + "; each lock lasts twice as long as the one before. " : "") +
        "If that wasn't you mistyping, press New PIN."));
    } else {
      slotP.appendChild(el("p", { class: "muted", text: "No wrong PIN tries since the last good login." }));
    }
    slotP.appendChild(el("p", { class: "muted", text: nf(p.phones_logged_in) + " phone(s) logged in. The phone can read everything and add notes; it can't change anything else." }));
    var msg = formMsg();
    slotP.appendChild(el("p", { class: "btnrow" }, btn("New PIN", function () {
      if (!confirm("Make a new PIN? Every phone has to type the new one.")) return;
      api("/api/settings", { method: "POST", json: { new_pin: true } }).then(function (r) { phoneBox(slotP, r); }).catch(function (e) { say(msg, e.message, true); });
    })));
    slotP.appendChild(msg);
    slotP.appendChild(el("p", { class: "muted", text: "First time: Windows Firewall has to let the phone in. Run tools\\phone_firewall.py for the one command." }));
  }

  /* ---------------------------------------------------------------- the frame: tabs, freshness, routing */
  var PAGES = {
    overview: function () { return load("/api/overview", overview); },
    category: function () { return load("/api/category", category); },
    market: function () { return load("/api/market", market); },
    me: function () { return load("/api/me", me); },
    besttimes: function () { return load("/api/plan", besttimes); },
    months: function () { return load("/api/seasons", months); },
    products: function () { return load("/api/products", products); },
    future: function () { return load("/api/future", future); },
    live: function () { return load("/api/live", live); },
    notes: function () { return load("/api/notes", notesPage); },
    import: function () { clear(main); importPage(); },
    settings: function () { return refreshStatus().then(function () { clear(main); settingsPage(); }, function (e) { clear(main); main.appendChild(errorBox(e)); }); }
  };

  function drawTabs() {
    var nav = clear(document.getElementById("tabs"));
    TABS.forEach(function (t) {
      if (S.phone && t[0] === "import") return;
      var a = el("a", { href: "#" + t[0], text: t[1], class: S.tab === t[0] ? "on" : "" });
      if (S.tab === t[0]) a.setAttribute("aria-current", "page");
      nav.appendChild(a);
    });
    var on = nav.querySelector(".on");
    if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest", inline: "center" });
  }
  function go(tab, keepScroll) {
    if (!PAGES[tab]) tab = "overview";
    if (S.timer) { clearTimeout(S.timer); S.timer = null; }
    C.hideTip();
    S.tab = tab;
    drawTabs();
    document.title = "Whatnot Analytics: " + TABS.filter(function (t) { return t[0] === tab; })[0][1];
    if (!keepScroll) window.scrollTo(0, 0);
    PAGES[tab]();
  }
  function refreshStatus() {
    return api("/api/status").then(function (st) {
      S.status = st;
      S.tz = st.timezone || S.tz;
      S.phone = st.client === "phone";
      var f = clear(document.getElementById("fresh"));
      var stale = (st.sources || []).filter(function (x) { return x.stale; });
      f.appendChild(el("span", { text: "Last collection: " + (st.last_collection ? when(st.last_collection) : "never") }));
      if (stale.length) {
        f.appendChild(el("a", { href: "#settings", class: "stalechip" }, el("span", { class: "warnicon", "aria-hidden": "true", text: "!" }),
          " " + stale.length + " source" + (stale.length === 1 ? "" : "s") + " stale"));
      }
      return st;
    });
  }

  window.addEventListener("hashchange", function () { go(location.hash.slice(1)); });
  window.addEventListener("scroll", C.hideTip, { passive: true });
  refreshStatus().then(null, function () { return null; }).then(function () { go(location.hash.slice(1) || "overview"); });
})();
