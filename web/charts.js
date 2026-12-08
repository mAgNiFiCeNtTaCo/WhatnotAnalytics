/* Charts drawn as inline SVG, no outside code.
   - lineChart: lines with gaps where there is no data, an optional range band for estimates, a dashed part for
     the forecast, a reference line ("your usual"), a crosshair with one tooltip for every line.
   - heatmap: 7 weekdays x 24 hours, one colour from light to dark; "no data" cells are left empty.
   - barList: ranked thin bars.
   - table: the plain table twin of a chart.
   Colours come from CSS classes (style.css), so light and dark mode both work. Text never takes a line's colour. */
"use strict";
(function () {
  var NS = "http://www.w3.org/2000/svg";
  var DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

  function el(tag, props) {
    var n = document.createElement(tag), i, k;
    for (k in props || {}) {
      if (k === "text") n.textContent = props[k];
      else if (k === "class") n.className = props[k];
      else n.setAttribute(k, props[k]);
    }
    for (i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c == null || c === false) continue;
      n.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    }
    return n;
  }

  function s(tag, attrs) {
    var n = document.createElementNS(NS, tag), k, i;
    for (k in attrs || {}) {
      if (k === "text") n.textContent = attrs[k];
      else n.setAttribute(k, attrs[k]);
    }
    for (i = 2; i < arguments.length; i++) if (arguments[i]) n.appendChild(arguments[i]);
    return n;
  }

  function isNum(v) { return typeof v === "number" && isFinite(v); }

  /* ---------------------------------------------------------------- the one tooltip */
  var tipEl = null;
  function tip() { return tipEl || (tipEl = document.getElementById("tip")); }
  function showTip(nodes, x, y) {
    var t = tip();
    if (!t) return;
    while (t.firstChild) t.removeChild(t.firstChild);
    nodes.forEach(function (n) { t.appendChild(n); });
    t.hidden = false;
    var w = t.offsetWidth, hgt = t.offsetHeight, vw = document.documentElement.clientWidth;
    var left = x + 14;
    if (left + w > vw - 8) left = Math.max(8, x - w - 14);
    var top = y - hgt - 12;
    if (top < 8) top = y + 16;
    t.style.left = (left + window.scrollX) + "px";
    t.style.top = (top + window.scrollY) + "px";
  }
  function hideTip() { var t = tip(); if (t) t.hidden = true; }
  function tipRow(value, label, cls) {
    return el("div", { class: "tiprow" }, cls ? el("span", { class: "key " + cls }) : null,
      el("strong", { text: value }), el("span", { class: "tiplabel", text: " " + label }));
  }

  /* ---------------------------------------------------------------- scales */
  function niceStep(span, count) {
    var raw = span / Math.max(1, count), mag = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / mag;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * mag;
  }
  function yScale(vals, zero) {
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (!vals.length) { lo = 0; hi = 1; }
    if (zero || (lo >= 0 && lo < hi * 0.4)) lo = Math.min(lo, 0);
    if (hi === lo) { hi = lo + (Math.abs(lo) || 1) * 0.5; lo = lo - (Math.abs(lo) || 1) * 0.5; if (zero) lo = Math.min(0, lo); }
    var step = niceStep(hi - lo, 4);
    var a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, ticks = [], v;
    for (v = a; v <= b + step * 1e-6; v += step) ticks.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    return { lo: a, hi: b, ticks: ticks };
  }

  /* Build a chart that redraws itself to the width it is given (so text keeps its size on a phone). */
  function responsive(node, draw) {
    var last = 0;
    function go() {
      var w = Math.floor(node.clientWidth);
      if (w > 0 && w !== last) { last = w; draw(w); }
    }
    if (window.ResizeObserver) new ResizeObserver(go).observe(node);
    else window.addEventListener("resize", go);
    setTimeout(go, 0);
    return node;
  }

  /* ---------------------------------------------------------------- line chart
     opts: x: [text] (one per position), xLong: [text] (tooltip heading, optional),
           series: [{label, color: 1-8, values: [number|null], low: [..], high: [..], dashFrom: index}],
           fmt: number -> text, ref: {value, label}, markers: bool, zero: bool, height */
  function lineChart(opts) {
    var wrap = el("div", { class: "chart" });
    var plot = el("div", { class: "plot" });
    var series = opts.series || [], n = (opts.x || []).length;
    var fmt = opts.fmt || function (v) { return String(v); };
    var all = [];
    series.forEach(function (se) {
      ["values", "low", "high"].forEach(function (k) {
        (se[k] || []).forEach(function (v) { if (isNum(v)) all.push(v); });
      });
    });
    if (opts.ref && isNum(opts.ref.value)) all.push(opts.ref.value);
    if (!all.length) {
      wrap.appendChild(el("p", { class: "nodata", text: "No data yet." }));
      return wrap;
    }
    if (series.length > 1 || (opts.ref && isNum(opts.ref.value))) {
      var lg = el("div", { class: "legend" });
      series.forEach(function (se) {
        lg.appendChild(el("span", { class: "legitem" }, el("span", { class: "key s" + se.color }), se.label));
      });
      if (series.some(function (se) { return se.low; })) {
        lg.appendChild(el("span", { class: "legitem" }, el("span", { class: "key band" }), "likely range"));
      }
      if (opts.ref && isNum(opts.ref.value)) {
        lg.appendChild(el("span", { class: "legitem" }, el("span", { class: "key refkey" }), opts.ref.label + ": " + fmt(opts.ref.value)));
      }
      wrap.appendChild(lg);
    }
    wrap.appendChild(plot);
    var sc = yScale(all, opts.zero);
    var H = opts.height || 220;

    responsive(plot, function (W) {
      while (plot.firstChild) plot.removeChild(plot.firstChild);
      var tickText = sc.ticks.map(opts.tickFmt || fmt), longest = 0;
      tickText.forEach(function (t) { longest = Math.max(longest, t.length); });
      var m = { l: Math.min(84, 14 + longest * 7), r: 14, t: 10, b: 26 };
      var pw = Math.max(40, W - m.l - m.r), ph = H - m.t - m.b;
      function X(i) { return m.l + (n <= 1 ? pw / 2 : pw * i / (n - 1)); }
      function Y(v) { return m.t + ph - ph * (v - sc.lo) / (sc.hi - sc.lo); }
      var svg = s("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H, role: "img",
        "aria-label": opts.label || "chart" });
      sc.ticks.forEach(function (t, i) {
        svg.appendChild(s("line", { x1: m.l, x2: m.l + pw, y1: Y(t), y2: Y(t), class: t === 0 ? "axis" : "grid" }));
        svg.appendChild(s("text", { x: m.l - 8, y: Y(t) + 4, "text-anchor": "end", class: "tick", text: tickText[i] }));
      });
      var every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(pw / 64)))), i;
      for (i = n - 1; i >= 0; i -= every) {
        var anchor = i === n - 1 && n > 1 ? "end" : i === 0 && n > 1 ? "start" : "middle";
        svg.appendChild(s("text", { x: X(i), y: H - 8, "text-anchor": anchor, class: "tick", text: opts.x[i] }));
      }
      if (opts.ref && isNum(opts.ref.value)) {
        svg.appendChild(s("line", { x1: m.l, x2: m.l + pw, y1: Y(opts.ref.value), y2: Y(opts.ref.value), class: "refline" }));
      }
      series.forEach(function (se) {
        var v = se.values, k, d;
        if (se.low && se.high) {                       // the range band, one piece per run of known values
          var run = [];
          var flush = function () {
            if (run.length > 1) {
              d = run.map(function (j, q) { return (q ? "L" : "M") + X(j) + " " + Y(se.high[j]); }).join(" ");
              d += " " + run.slice().reverse().map(function (j) { return "L" + X(j) + " " + Y(se.low[j]); }).join(" ") + " Z";
              svg.appendChild(s("path", { d: d, class: "bandfill f" + se.color }));
            } else if (run.length === 1) {
              svg.appendChild(s("line", { x1: X(run[0]), x2: X(run[0]), y1: Y(se.low[run[0]]), y2: Y(se.high[run[0]]),
                class: "bandline s" + se.color }));
            }
            run = [];
          };
          for (k = 0; k < n; k++) { if (isNum(se.low[k]) && isNum(se.high[k])) run.push(k); else flush(); }
          flush();
        }
        var dash = isNum(se.dashFrom) ? se.dashFrom : n + 1;
        var solid = "", dashed = "", pen = false;
        for (k = 0; k < n; k++) {                        // a null lifts the pen: gaps stay gaps
          if (!isNum(v[k])) { pen = false; continue; }
          var seg = (pen ? "L" : "M") + X(k) + " " + Y(v[k]) + " ";
          if (k < dash) solid += seg;
          else { if (k === dash && pen) dashed += "M" + X(k - 1) + " " + Y(v[k - 1]) + " L" + X(k) + " " + Y(v[k]) + " "; else dashed += seg; }
          pen = true;
        }
        if (solid) svg.appendChild(s("path", { d: solid, class: "line s" + se.color }));
        if (dashed) svg.appendChild(s("path", { d: dashed, class: "line dashed s" + se.color }));
        for (k = 0; k < n; k++) {                        // dots: every point when asked, else points with no neighbour
          if (!isNum(v[k])) continue;
          var alone = !isNum(v[k - 1]) && !isNum(v[k + 1]);
          if (opts.markers || alone || k >= dash) {
            svg.appendChild(s("circle", { cx: X(k), cy: Y(v[k]), r: 4, class: "dot f" + se.color }));
          }
        }
      });
      var cross = s("line", { y1: m.t, y2: m.t + ph, class: "cross", visibility: "hidden" });
      svg.appendChild(cross);
      var hit = s("rect", { x: m.l, y: m.t, width: pw, height: ph, class: "hit", tabindex: "0" });
      svg.appendChild(hit);
      var at = -1;
      function show(i, cx, cy) {
        at = i;
        cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
        var rows = [el("div", { class: "tiphead", text: (opts.xLong || opts.x)[i] })];
        series.forEach(function (se) {
          var val = isNum(se.values[i]) ? fmt(se.values[i]) : "no data";
          if (se.low && isNum(se.low[i]) && isNum(se.high[i])) val += " (" + fmt(se.low[i]) + " to " + fmt(se.high[i]) + ")";
          rows.push(tipRow(val, se.label, "s" + se.color));
        });
        showTip(rows, cx, cy);
      }
      function move(ev) {
        var box = svg.getBoundingClientRect();
        var i = n <= 1 ? 0 : Math.round((ev.clientX - box.left - m.l) / pw * (n - 1));
        show(Math.max(0, Math.min(n - 1, i)), ev.clientX, ev.clientY);
      }
      function leave() { cross.setAttribute("visibility", "hidden"); hideTip(); at = -1; }
      hit.addEventListener("pointermove", move);
      hit.addEventListener("pointerdown", move);
      hit.addEventListener("pointerleave", leave);
      hit.addEventListener("blur", leave);
      hit.addEventListener("keydown", function (ev) {
        if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
        ev.preventDefault();
        var i = at < 0 ? n - 1 : Math.max(0, Math.min(n - 1, at + (ev.key === "ArrowLeft" ? -1 : 1)));
        var box = svg.getBoundingClientRect();
        show(i, box.left + X(i), box.top + m.t + 20);
      });
      plot.appendChild(svg);
    });
    return wrap;
  }

  /* ---------------------------------------------------------------- heat map (7 x 24)
     opts: cells: [{weekday 0-6 (0 = Monday), hour 0-23, score|null, status: ok|few|no_data, ...}],
           tipRows: cell -> [[value, label]], hourLabel: hour -> text */
  function heatmap(opts) {
    var wrap = el("div", { class: "chart" });
    var plot = el("div", { class: "plot" });
    var grid = {}, scores = [];
    (opts.cells || []).forEach(function (c) {
      grid[c.weekday + ":" + c.hour] = c;
      if (c.status !== "no_data" && isNum(c.score)) scores.push(c.score);
    });
    var lo = scores.length ? Math.min.apply(null, scores) : 0, hi = scores.length ? Math.max.apply(null, scores) : 1;
    function level(v) { return hi === lo ? 3 : 1 + Math.min(4, Math.floor((v - lo) / (hi - lo) * 5)); }
    function hourLabel(hh) { return (opts.hourLabel || function (x) { return x + ":00"; })(hh); }
    var lg = el("div", { class: "legend" },
      el("span", { class: "legitem" }, "lower"),
      el("span", { class: "ramp" }, el("span", { class: "sw h1" }), el("span", { class: "sw h2" }), el("span", { class: "sw h3" }),
        el("span", { class: "sw h4" }), el("span", { class: "sw h5" })),
      el("span", { class: "legitem" }, "higher score"),
      el("span", { class: "legitem" }, el("span", { class: "sw hnone" }), "no data"),
      el("span", { class: "legitem" }, el("span", { class: "sw h3 fewsw" }), opts.fewLabel || "only 1-2 shows: less sure"));
    wrap.appendChild(lg);
    wrap.appendChild(plot);

    responsive(plot, function (W) {
      while (plot.firstChild) plot.removeChild(plot.firstChild);
      var tall = W < 560;                           // phone: hours run down, days across
      var cols = tall ? 7 : 24, rows = tall ? 24 : 7;
      var m = { l: tall ? 44 : 40, t: 22, r: 4, b: 4 };
      var cw = (W - m.l - m.r) / cols, chh = tall ? 22 : Math.max(26, Math.min(40, cw));
      var H = m.t + rows * chh + m.b;
      var svg = s("svg", { width: W, height: H, viewBox: "0 0 " + W + " " + H, role: "img",
        "aria-label": opts.label || "heat map" });
      var r, c;
      for (c = 0; c < cols; c++) {
        if (tall || c % 3 === 0) {
          svg.appendChild(s("text", { x: m.l + c * cw + (tall ? cw / 2 : 2), y: 14, "text-anchor": tall ? "middle" : "start",
            class: "tick", text: tall ? DAYS[c] : hourLabel(c) }));
        }
      }
      for (r = 0; r < rows; r++) {
        if (!tall || r % 2 === 0) {
          svg.appendChild(s("text", { x: m.l - 6, y: m.t + r * chh + chh / 2 + 4, "text-anchor": "end", class: "tick",
            text: tall ? hourLabel(r) : DAYS[r] }));
        }
      }
      for (r = 0; r < rows; r++) {
        for (c = 0; c < cols; c++) {
          (function (day, hour, x, y) {
            var cell = grid[day + ":" + hour] || { weekday: day, hour: hour, status: "no_data", score: null };
            var none = cell.status === "no_data" || !isNum(cell.score);
            var rect = s("rect", { x: x + 1, y: y + 1, width: Math.max(2, cw - 2), height: chh - 2, rx: 3,
              class: "cell " + (none ? "hnone" : "h" + level(cell.score)), tabindex: "0" });
            svg.appendChild(rect);
            if (!none && cell.status === "few") {
              svg.appendChild(s("circle", { cx: x + cw / 2, cy: y + chh / 2, r: 2.5, class: "fewdot" }));
            }
            function over(ev) {
              var rowsOut = [el("div", { class: "tiphead", text: DAYS[day] + " " + hourLabel(hour) })];
              (opts.tipRows ? opts.tipRows(cell) : []).forEach(function (p) { rowsOut.push(tipRow(p[0], p[1])); });
              var b = rect.getBoundingClientRect();
              showTip(rowsOut, ev && ev.clientX ? ev.clientX : b.left + b.width / 2, ev && ev.clientY ? ev.clientY : b.top);
            }
            rect.addEventListener("pointermove", over);
            rect.addEventListener("pointerdown", over);
            rect.addEventListener("focus", function () { over(null); });
            rect.addEventListener("pointerleave", hideTip);
            rect.addEventListener("blur", hideTip);
          })(tall ? c : r, tall ? r : c, m.l + c * cw, m.t + r * chh);
        }
      }
      plot.appendChild(svg);
    });
    return wrap;
  }

  /* ---------------------------------------------------------------- ranked thin bars
     items: [{label, value (number|null), text (shown at the end), note}] */
  function barList(items, opts) {
    opts = opts || {};
    var wrap = el("div", { class: "barlist" });
    var max = 0;
    items.forEach(function (it) { if (isNum(it.value)) max = Math.max(max, Math.abs(it.value)); });
    if (!items.length) { wrap.appendChild(el("p", { class: "nodata", text: "No data yet." })); return wrap; }
    items.forEach(function (it) {
      var pctW = isNum(it.value) && max > 0 ? Math.max(1, Math.abs(it.value) / max * 100) : 0;
      var bar = el("span", { class: "bar " + (opts.cls || "f1") });
      bar.style.width = pctW + "%";
      wrap.appendChild(el("div", { class: "barrow", title: it.note || "" },
        el("span", { class: "barlabel", text: it.label }),
        el("span", { class: "bartrack" }, isNum(it.value) ? bar : null),
        el("span", { class: "barvalue", text: it.text })));
    });
    return wrap;
  }

  /* ---------------------------------------------------------------- the table twin */
  function table(headers, rows, opts) {
    opts = opts || {};
    var t = el("table", { class: "data" + (opts.cls ? " " + opts.cls : "") });
    var tr = el("tr");
    headers.forEach(function (hd, i) { tr.appendChild(el("th", { scope: "col", class: opts.num && opts.num[i] ? "num" : "", text: hd })); });
    t.appendChild(el("thead", null, tr));
    var body = el("tbody");
    rows.forEach(function (r) {
      var row = el("tr");
      r.forEach(function (v, i) {
        var td = el("td", { class: opts.num && opts.num[i] ? "num" : "" });
        if (v && v.nodeType) td.appendChild(v); else td.textContent = v == null ? "no data" : String(v);
        if (v == null) td.className += " none";
        row.appendChild(td);
      });
      body.appendChild(row);
    });
    t.appendChild(body);
    return el("div", { class: "tablewrap" }, t);
  }

  window.WNACharts = { el: el, lineChart: lineChart, heatmap: heatmap, barList: barList, table: table,
    hideTip: hideTip, DAYS: DAYS };
})();
