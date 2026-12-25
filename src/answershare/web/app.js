/* AnswerShare dashboard. Plain JS and SVG, no dependencies.
   Every string from the data (brand names, answers, URLs) is inserted with textContent,
   never as HTML, because answers come from AI engines and the open web. */
(() => {
  "use strict";
  const D = window.ANSWERSHARE_DATA;
  const SVGNS = "http://www.w3.org/2000/svg";
  const ENGINE_NAMES = { all: "All engines", gemini: "Gemini", claude: "Claude" };
  const state = { engine: "all", question: null, tries: {}, tables: {} };

  // ---------- helpers ----------
  function el(tag, attrs, ...kids) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return node;
  }
  function s(tag, attrs, ...kids) {
    const node = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined) continue;
      if (k === "text") node.textContent = v;
      else node.setAttribute(k, v);
    }
    for (const kid of kids.flat()) if (kid) node.append(kid);
    return node;
  }
  const $ = (id) => document.getElementById(id);
  const pct = (x) => (x === null || x === undefined ? "n/a" : `${Math.round(x * 100)}%`);
  // Same rule as the memo: half the 95% range as "±15", unless that would reach below 0% or
  // above 100% (the range isn't even around the share); then the range itself, "0% to 30%".
  const shareOf = (r) => (r.rate === undefined ? r.v : r.rate);
  const lopsided = (r) => {
    const share = Math.round(shareOf(r) * 100);
    const half = Math.round((r.hi - r.lo) * 50);
    return share - half < 0 || share + half > 100;
  };
  // A rate over no answers at all has no number: it shows as "n/a", never as 0%.
  const rangeText = (r) => (r.lo === null ? "n/a" : `${pct(r.lo)} to ${pct(r.hi)}`);
  const margin = (r) => (lopsided(r) ? rangeText(r) : `±${Math.round((r.hi - r.lo) * 50)}`);
  const marginPts = (r) => (lopsided(r) ? rangeText(r) : `${margin(r)} pts`);
  const withMargin = (r) => (lopsided(r) ? `${pct(shareOf(r))} (${rangeText(r)})` : `${pct(shareOf(r))} ${margin(r)}`);
  const points = (x) => {
    const v = x * 100;
    return `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v) < 1 ? Math.abs(v).toFixed(1) : Math.round(Math.abs(v))}`;
  };
  const engineName = (e) => ENGINE_NAMES[e] || e.charAt(0).toUpperCase() + e.slice(1);
  const fmtDate = (iso) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  const fmtNum = (x) => (x === null || x === undefined ? "n/a" : Math.round(x).toLocaleString("en-GB"));
  const host = (url) => {
    try { return new URL(url).hostname.replace(/^www\./, "").toLowerCase(); } catch { return (url || "").toLowerCase(); }
  };
  const ownsDomain = (h, domains) => domains.some((d) => h === d || h.endsWith(`.${d}`));

  const P = D.project;
  const BRAND = P.brand.name;
  const RIVALS = P.rivals.map((r) => r.name);
  const runById = Object.fromEntries((D.runs || []).map((r) => [r.id, r]));
  // Runs from the same day are told apart by their label or number.
  const shared = (r) => D.runs.filter((x) => x.date === r.date).length > 1;
  const runDay = (r) => `${fmtDate(r.date)}${shared(r) ? `, ${r.label || `run ${r.id}`}` : ""}`;
  const runName = (id) => {
    const r = runById[id];
    return r.label ? `${fmtDate(r.date)} (${r.label})` : runDay(r);
  };
  const engines = () => (state.engine === "all" ? D.engines : [state.engine]);
  const answersFor = (q, e) => (D.answers || []).filter((a) => a.question === q && a.engine === e)
    .sort((a, b) => a.sample - b.sample);

  // ---------- theme ----------
  const params = new URLSearchParams(location.search);
  const savedTheme = params.get("theme") || (() => { try { return localStorage.getItem("as-theme"); } catch { return null; } })();
  if (savedTheme === "dark" || savedTheme === "light") document.documentElement.dataset.theme = savedTheme;
  $("theme-btn").addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme
      ? document.documentElement.dataset.theme === "dark"
      : matchMedia("(prefers-color-scheme: dark)").matches;
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("as-theme", next); } catch { /* private mode */ }
  });

  // ---------- tooltip ----------
  function tooltip(container) {
    let tip = container.querySelector(":scope > .tooltip");
    if (!tip) { tip = el("div", { class: "tooltip", role: "status" }); container.append(tip); }
    return {
      show(head, rows, x, y) {
        tip.textContent = "";
        tip.append(el("div", { class: "t-head", text: head }));
        for (const r of rows) {
          const key = el("span", { class: "key-line", style: `background:${r.color}` });
          tip.append(el("div", { class: "t-row" }, key, el("b", { text: r.value }), el("span", { text: r.label })));
        }
        const w = container.clientWidth;
        tip.classList.add("show");
        const tw = tip.offsetWidth;
        tip.style.left = `${Math.min(Math.max(0, x), w - tw)}px`;
        tip.style.top = `${y}px`;
      },
      hide() { tip.classList.remove("show"); },
    };
  }

  // ---------- charts ----------
  function linePath(pts) {
    let d = "";
    let pen = false;
    for (const p of pts) {
      if (!p) { pen = false; continue; }
      d += `${pen ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`;
      pen = true;
    }
    return d;
  }

  // The stretches of runs that have a value, as [first, last]. A run without one breaks the line.
  function stretches(values) {
    const out = [];
    values.forEach((v, i) => {
      if (v === null) return;
      const open = out[out.length - 1];
      if (open && open[1] === i - 1) open[1] = i;
      else out.push([i, i]);
    });
    return out;
  }

  function lineChart(hostEl, { dates, names, series, aria, height = 210 }) {
    hostEl.textContent = "";
    const W = Math.max(280, hostEl.clientWidth);
    const H = height;
    const m = { l: 40, r: 104, t: 10, b: 26 };
    const iw = W - m.l - m.r;
    const ih = H - m.t - m.b;
    const n = dates.length;
    const x = (i) => m.l + (n === 1 ? iw / 2 : (i * iw) / (n - 1));
    const y = (v) => m.t + ih - v * ih;
    const svgEl = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": aria });

    for (const t of [0, 0.25, 0.5, 0.75, 1]) {
      svgEl.append(s("line", { x1: m.l, x2: W - m.r + 8, y1: y(t), y2: y(t),
        style: `stroke:var(${t === 0 ? "--axis" : "--grid"});stroke-width:1` }));
      svgEl.append(s("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end", class: "tick", text: `${t * 100}%` }));
    }
    const step = Math.max(1, Math.ceil((46 * n) / Math.max(iw, 1)));
    for (let i = 0; i < n; i += step) {
      svgEl.append(s("text", { x: x(i), y: H - 6, "text-anchor": "middle", class: "tick", text: fmtDate(dates[i]) }));
    }

    const focus = series.find((sr) => sr.focus);
    if (focus) {
      for (const [from, to] of stretches(focus.values)) {
        if (from === to) continue;
        const part = focus.values.slice(from, to + 1);
        const top = part.map((v, i) => [x(from + i), y(v.hi)]);
        const bottom = part.map((v, i) => [x(from + i), y(v.lo)]).reverse();
        svgEl.append(s("path", { d: `${linePath(top)}L${bottom.map((p) => p.join(",")).join("L")}Z`,
          style: "fill:var(--you-wash);stroke:none" }));
      }
    }
    for (const sr of series.filter((x2) => !x2.focus)) {
      svgEl.append(s("path", { d: linePath(sr.values.map((v, i) => (v ? [x(i), y(v.v)] : null))),
        style: "fill:none;stroke:var(--rival);stroke-width:2;stroke-linejoin:round;stroke-linecap:round" }));
    }
    if (focus) {
      svgEl.append(s("path", { d: linePath(focus.values.map((v, i) => (v ? [x(i), y(v.v)] : null))),
        style: "fill:none;stroke:var(--you);stroke-width:2;stroke-linejoin:round;stroke-linecap:round" }));
    }
    // A run with no neighbour to join to would leave no mark, so it gets a dot (and your brand its range).
    for (const sr of series) {
      const color = sr.focus ? "--you" : "--rival";
      for (const [i, to] of stretches(sr.values)) {
        if (i !== to || n === 1) continue;
        const v = sr.values[i];
        if (sr.focus) svgEl.append(s("line", { x1: x(i), x2: x(i), y1: y(v.hi), y2: y(v.lo), style: "stroke:var(--you-wash);stroke-width:8" }));
        svgEl.append(s("circle", { cx: x(i), cy: y(v.v), r: 3, style: `fill:var(${color});stroke:var(--surface);stroke-width:2` }));
      }
    }

    // End labels: your brand, plus the rival named most often at the last run.
    const last = n - 1;
    const labels = [];
    if (focus && focus.values[last]) {
      const v = focus.values[last].v;
      svgEl.append(s("circle", { cx: x(last), cy: y(v), r: 4, style: "fill:var(--you);stroke:var(--surface);stroke-width:2" }));
      labels.push({ y: y(v), text: `${focus.name} ${pct(v)}`, cls: "end-label" });
    }
    const rivalsAtEnd = series.filter((sr) => !sr.focus && sr.values[last]).sort((a, b) => b.values[last].v - a.values[last].v);
    if (rivalsAtEnd.length) {
      const r = rivalsAtEnd[0];
      const ry = y(r.values[last].v);
      if (!labels.length || Math.abs(labels[0].y - ry) >= 15) {
        labels.push({ y: ry, text: `${r.name} ${pct(r.values[last].v)}`, cls: "end-label muted" });
      }
    }
    for (const lb of labels) svgEl.append(s("text", { x: x(last) + 10, y: lb.y + 4, class: lb.cls, text: lb.text }));

    // Crosshair, tooltip and keyboard.
    const cross = s("line", { y1: m.t, y2: m.t + ih, style: "stroke:var(--axis);stroke-width:1", visibility: "hidden" });
    const dotsG = s("g", { visibility: "hidden" });
    svgEl.append(cross, dotsG);
    const hit = s("rect", { x: m.l - 10, y: 0, width: iw + 20, height: H, fill: "transparent" });
    svgEl.append(hit);
    hostEl.append(svgEl);
    const tip = tooltip(hostEl);
    let idx = null;
    function showAt(i) {
      idx = Math.max(0, Math.min(n - 1, i));
      cross.setAttribute("x1", x(idx));
      cross.setAttribute("x2", x(idx));
      cross.setAttribute("visibility", "visible");
      dotsG.textContent = "";
      const rows = [];
      for (const sr of series) {
        const v = sr.values[idx];
        if (!v) continue;
        dotsG.append(s("circle", { cx: x(idx), cy: y(v.v), r: sr.focus ? 4 : 3,
          style: `fill:var(${sr.focus ? "--you" : "--rival"});stroke:var(--surface);stroke-width:2` }));
        rows.push({ v: v.v, focus: sr.focus, color: `var(${sr.focus ? "--you" : "--rival"})`,
          value: sr.focus ? withMargin(v) : pct(v.v), label: sr.name });
      }
      dotsG.setAttribute("visibility", "visible");
      rows.sort((a, b) => (b.focus - a.focus) || (b.v - a.v));
      const left = x(idx) + 14 > W - 180 ? x(idx) - 190 : x(idx) + 14;
      tip.show(`Run of ${names[idx]}`, rows, left, m.t);
    }
    function hide() { cross.setAttribute("visibility", "hidden"); dotsG.setAttribute("visibility", "hidden"); tip.hide(); }
    hit.addEventListener("pointermove", (ev) => {
      const box = svgEl.getBoundingClientRect();
      const px = ((ev.clientX - box.left) * W) / box.width;
      showAt(n === 1 ? 0 : Math.round(((px - m.l) * (n - 1)) / iw));
    });
    hit.addEventListener("pointerleave", hide);
    hostEl.tabIndex = 0;
    hostEl.onfocus = () => showAt(idx === null ? n - 1 : idx);
    hostEl.onblur = hide;
    hostEl.onkeydown = (ev) => {
      if (ev.key === "ArrowLeft") { showAt((idx ?? n - 1) - 1); ev.preventDefault(); }
      if (ev.key === "ArrowRight") { showAt((idx ?? n - 1) + 1); ev.preventDefault(); }
      if (ev.key === "Escape") hide();
    };
  }

  function barChart(hostEl, rows, aria) {
    hostEl.textContent = "";
    const W = Math.max(280, hostEl.clientWidth);
    const labelW = Math.min(120, W * 0.3);
    const right = 46;
    const rowH = 36;
    const barH = 14;
    const top = 4;
    const H = top + rows.length * rowH + 24;
    const iw = W - labelW - right;
    const x = (v) => labelW + v * iw;
    const svgEl = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": aria });
    for (const t of [0, 0.25, 0.5, 0.75, 1]) {
      svgEl.append(s("line", { x1: x(t), x2: x(t), y1: top, y2: H - 22,
        style: `stroke:var(${t === 0 ? "--axis" : "--grid"});stroke-width:1` }));
      svgEl.append(s("text", { x: x(t), y: H - 6, "text-anchor": "middle", class: "tick", text: `${t * 100}%` }));
    }
    const tip = tooltip(hostEl);
    rows.forEach((r, i) => {
      const cy = top + i * rowH + rowH / 2;
      const y0 = cy - barH / 2;
      const x0 = x(0);
      const g = s("g", { class: "bar-row" });
      g.append(s("text", { x: 0, y: cy + 4, class: r.focus ? "end-label" : "end-label muted",
        text: r.name.length > 16 ? `${r.name.slice(0, 15)}…` : r.name }));
      if (!r.n) {
        g.append(s("text", { x: x0 + 7, y: cy + 4, class: "end-label muted", text: "n/a, no answers to count" }));
        svgEl.append(g);
        return;
      }
      const x1 = x(r.rate);
      const w = x1 - x0;
      const color = r.focus ? "var(--you)" : "var(--rival)";
      if (w > 0.5) {
        const rad = Math.min(4, w, barH / 2);
        g.append(s("path", {
          d: `M${x0},${y0}H${x1 - rad}Q${x1},${y0} ${x1},${y0 + rad}V${y0 + barH - rad}Q${x1},${y0 + barH} ${x1 - rad},${y0 + barH}H${x0}Z`,
          style: `fill:${color}`,
        }));
      }
      const wy = cy;
      g.append(s("line", { x1: x(r.lo), x2: x(r.hi), y1: wy, y2: wy, style: "stroke:var(--ink-2);stroke-width:1.5" }));
      for (const v of [r.lo, r.hi]) {
        g.append(s("line", { x1: x(v), x2: x(v), y1: wy - 5, y2: wy + 5, style: "stroke:var(--ink-2);stroke-width:1.5" }));
      }
      g.append(s("text", { x: Math.max(x1, x(r.hi)) + 7, y: cy + 4, class: r.focus ? "end-label" : "end-label muted", text: pct(r.rate) }));
      const hitRect = s("rect", { x: 0, y: cy - rowH / 2, width: W, height: rowH, fill: "transparent", class: "bar-hit",
        tabindex: 0, "aria-label": `${r.name}: ${pct(r.rate)} named, range ${pct(r.lo)} to ${pct(r.hi)}` });
      const focusRing = s("rect", { x: 0, y: cy - rowH / 2 + 2, width: W, height: rowH - 4, rx: 6,
        class: "bar-focus" });
      const show = () => tip.show(r.name, [
        { color, value: withMargin(r), label: "named" },
        { color: "var(--ink-2)", value: `${r.k} of ${r.n}`, label: "answers" },
      ], Math.min(x(r.hi) + 12, W - 190), cy - rowH / 2);
      hitRect.addEventListener("pointerenter", show);
      hitRect.addEventListener("focus", show);
      hitRect.addEventListener("pointerleave", () => tip.hide());
      hitRect.addEventListener("blur", () => tip.hide());
      g.append(hitRect, focusRing);
      svgEl.append(g);
    });
    hostEl.append(svgEl);
  }

  function sparkline(values, w = 220, h = 34) {
    const svgEl = s("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, "aria-hidden": "true" });
    const vals = values.filter((v) => v !== null && v !== undefined);
    if (!stretches(values).some(([from, to]) => to > from)) return svgEl;
    const max = Math.max(...vals, 0.0001);
    const min = Math.min(...vals, 0);
    const x = (i) => 4 + (i * (w - 8)) / (values.length - 1);
    const y = (v) => h - 4 - ((v - min) / (max - min || 1)) * (h - 8);
    svgEl.append(s("path", { d: linePath(values.map((v, i) => (v === null ? null : [x(i), y(v)]))),
      style: "fill:none;stroke:var(--rival);stroke-width:1.5;stroke-linejoin:round" }));
    const li = values.length - 1;
    if (values[li] !== null) {
      svgEl.append(s("circle", { cx: x(li), cy: y(values[li]), r: 3.5, style: "fill:var(--you);stroke:var(--surface);stroke-width:2" }));
    }
    return svgEl;
  }

  function dataTable(head, rows) {
    return el("table", { class: "data" },
      el("thead", {}, el("tr", {}, head.map((h) => el("th", { text: h })))),
      el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c) => el("td", { text: c }))))));
  }

  // ---------- sections ----------
  // Same pick as the memo's bottom line: a real change against ~4 weeks back, else a real
  // change against the last run, else the ~4-week comparison (or the last run's) as it stands.
  function changeFor(e, metric = "mention") {
    const found = [[D.changes_baseline, D.baseline_run], [D.changes, D.previous_run]].map(([table, id]) => {
      const c = table && table[e] && table[e][BRAND] && table[e][BRAND][metric];
      return c && runById[id] ? { c, run: runById[id] } : null;
    }).filter(Boolean);
    return found.find((x) => x.c.real) || found[0] || null;
  }
  // An all-engines comparison only covers the engines both runs used. When that isn't every
  // engine in this run, say which ones it rests on.
  function onlyEngines(c) {
    const used = c.engines || D.engines;
    if (state.engine !== "all" || used.length === D.engines.length) return "";
    return ` (${used.map(engineName).join(" and ")} only; the earlier run can't be compared on the rest)`;
  }

  // "Claude answered 2 of 18 tries", for each engine that stopped part-way or had failed calls.
  function missingText(run) {
    return Object.entries(run.missing || {}).map(([e, [k, n]]) => `${engineName(e)} answered ${k} of ${n} tries`).join(" and ");
  }

  function renderIntro() {
    const latest = D.runs[D.runs.length - 1];
    $("project-name").textContent = P.name;
    $("project-desc").textContent = P.description || "";
    $("run-line").textContent = latest
      ? `Latest run ${fmtDate(latest.date)}${latest.label ? ` (${latest.label})` : ""} · ${D.runs.length} ${D.runs.length === 1 ? "run" : "runs"} · ${latest.answers} ${latest.answers === 1 ? "answer" : "answers"} · ${latest.samples ?? P.samples} ${(latest.samples ?? P.samples) === 1 ? "try" : "tries"} per question`
      : "No runs yet";
    $("demo-banner").hidden = !D.demo;
    $("generated").textContent = `Built ${D.generated_at.slice(0, 10)} by AnswerShare.`;
    const cmp = D.comparisons;
    if (cmp && cmp.headline > 0 && $("real-note")) {
      $("real-note").textContent = "A change is called real when its 95% range leaves out zero and it also passes a "
        + `Benjamini-Hochberg check. The brand's headline comparisons (all engines together) are checked as one group of ${cmp.headline}, `
        + `and the breakdowns (each engine, each rival) as another group of ${cmp.breakdowns}.`;
    }
    const seg = $("engine-filter");
    seg.textContent = "";
    for (const e of ["all", ...D.engines]) {
      seg.append(el("button", { type: "button", "aria-pressed": String(state.engine === e), text: engineName(e),
        onclick: () => { state.engine = e; renderFiltered(); } }));
    }
  }

  function renderHero() {
    const e = state.engine;
    const m = D.metrics[e][BRAND];
    const fig = $("hero-figure");
    fig.textContent = pct(m.mention.rate);
    const counted = m.mention.n > 0;
    if (counted) fig.append(el("span", { class: "range", text: marginPts(m.mention) }));
    $("hero-label").textContent = !counted ? `No answer to count for ${BRAND}` : e === "all"
      ? `of AI answers name ${BRAND}`
      : `of ${engineName(e)}'s answers name ${BRAND}`;
    $("hero-note").textContent = counted
      ? `95% range ${rangeText(m.mention)}, over the ${m.questions} of ${m.asked} questions that don't already name ${BRAND}.`
      : `Every question answered here names ${BRAND}, and an answer about ${BRAND} always names it. Ask at least one question that leaves ${BRAND} out.`;
    const latest = D.runs[D.runs.length - 1];
    if (missingText(latest)) {
      $("hero-note").textContent += ` This run isn't complete: ${missingText(latest)}.${D.engines.length > 1 ? ' An engine that answered less counts for less in "All engines".' : ""}`;
    }
    if (latest.questions < P.questions.length) {
      $("hero-note").textContent += ` This run asked ${latest.questions} of the ${P.questions.length} questions in the project file, so its numbers rest on ${latest.questions === 1 ? "that one" : "those"} alone.`;
    }
    const v = $("hero-verdict");
    v.textContent = "";
    const ch = changeFor(e);
    if (ch) {
      const { c, run } = ch;
      let cls = "neutral";
      let icon = "=";
      let text = `Named: no change beyond the noise since ${runDay(run)}`;
      if (c.real) {
        cls = c.diff > 0 ? "good" : "warn";
        icon = c.diff > 0 ? "↑" : "!";
        text = `Named: ${c.diff > 0 ? "up" : "down"} ${points(c.diff).replace(/^[+−]/, "")} points since ${runDay(run)} (${pct(c.before)} then). A real change.`;
      } else if (c.clear_of_zero) {
        text = `Named: ${points(c.diff)} points since ${runDay(run)}, not beyond the noise once its group of comparisons is counted`;
      }
      v.append(el("span", { class: `verdict ${cls}` }, el("span", { class: "ico", "aria-hidden": "true", text: icon }), text + onlyEngines(c)));
    }
    const rivals = RIVALS.map((r) => [r, D.metrics[e][r]]).filter(([, r]) => counted && r.mention.n).sort((a, b) => b[1].mention.rate - a[1].mention.rate);
    const bl = $("bottom-line");
    bl.textContent = "";
    $("rival-head").hidden = !rivals.length;
    if (rivals.length && rivals[0][1].mention.rate === 0) {
      bl.append(el("p", { class: "bottom-line", text: `None of your tracked rivals is named in these answers${m.mention.k ? "" : " either"}.` }));
    } else if (rivals.length) {
      const [name, rm] = rivals[0];
      const gap = Math.round((rm.mention.rate - m.mention.rate) * 100);
      bl.append(el("p", { class: "bottom-line" },
        el("strong", { text: name }),
        ` is named in ${pct(rm.mention.rate)} (${margin(rm.mention)}) of answers to questions that don't name it, `,
        gap > 0 ? `${gap} points ahead of ${BRAND}.` : gap < 0 ? `${-gap} points behind ${BRAND}.` : `level with ${BRAND}.`));
    }
    const action = firstAction();
    if (action) {
      bl.append(el("p", { class: "hero-note", style: "margin-top:12px" }, el("strong", { text: "First thing Monday: " }), action));
    }
  }

  function firstAction() {
    const lines = (D.memo || "").split("\n");
    const i = lines.findIndex((l) => l.startsWith("## Do this Monday"));
    if (i < 0) return null;
    const item = lines.slice(i + 1).find((l) => /^1\. /.test(l));
    if (!item) return null;
    const m = item.match(/^1\. \*\*(.+?)\*\*/);
    return m ? m[1] : item.slice(3);
  }

  function renderKPIs() {
    const e = state.engine;
    const m = D.metrics[e][BRAND];
    const wrap = $("kpis");
    wrap.textContent = "";
    const hist = (D.history[e] && D.history[e][BRAND]) || [];
    const cite = changeFor(e, "citation");
    const tiles = [
      { label: "Answers that cite your site", rate: m.citation, delta: cite,
        spark: hist.map((h) => h.citation.rate) },
      { label: "Answers that name you first", rate: m.top },
      { label: "Your share of all brand mentions", value: pct(m.voice),
        note: "On questions that name no brand at all" },
    ];
    for (const t of tiles) {
      const value = el("div", { class: "k-value" }, t.value || pct(t.rate.rate));
      if (t.rate && t.rate.n) value.append(el("small", { text: marginPts(t.rate) }));
      const tile = el("div", { class: "kpi" }, el("div", { class: "k-label", text: t.label }), value);
      if (t.delta) {
        const { c, run } = t.delta;
        tile.append(el("div", { class: `k-delta${c.real && c.diff > 0 ? " up" : ""}`,
          text: `${points(c.diff)} pts since ${runDay(run)}${c.real ? ", a real change" : ", not called real"}${onlyEngines(c)}` }));
      } else if (t.note) {
        tile.append(el("div", { class: "k-delta", text: t.note }));
      } else {
        tile.append(el("div", { class: "k-delta", text: t.rate.n ? `${t.rate.k} of ${t.rate.n} answers` : "No answers to count" }));
      }
      if (t.spark && t.spark.length > 1) tile.append(sparkline(t.spark));
      wrap.append(tile);
    }
  }

  function renderTrend() {
    const e = state.engine;
    const hist = D.history[e] || {};
    const runs = (hist[BRAND] || []).map((h) => h.run);
    const dates = (hist[BRAND] || []).map((h) => h.date);
    const legend = $("trend-legend");
    legend.textContent = "";
    legend.append(
      el("span", {}, el("span", { class: "key-line", style: "background:var(--you)" }), BRAND),
      el("span", {}, el("span", { class: "key-band" }), "95% range"),
      ...(RIVALS.length ? [el("span", {}, el("span", { class: "key-line", style: "background:var(--rival)" }), `Rivals (${RIVALS.join(", ")})`)] : []));
    const skipped = e === "all" ? (D.history_skipped || []) : [];
    if (skipped.length) {
      // Runs that didn't use every engine of the latest run would mix engines on this line.
      legend.append(el("span", { text: `Left out: ${skipped.map((r) => `${runDay(runById[r.run])} (${r.engines.map(engineName).join(", ")} only)`).join(", ")}. Pick an engine to see ${skipped.length === 1 ? "it" : "them"}.` }));
    }
    const short = D.runs.filter((r) => runs.includes(r.id) && missingText(r));
    if (short.length) {
      legend.append(el("span", { text: `Not complete: ${short.map((r) => `${runDay(r)} (${missingText(r)})`).join(", ")}.` }));
    }
    const fewer = D.runs.filter((r) => runs.includes(r.id) && r.questions < P.questions.length);
    if (fewer.length) {
      legend.append(el("span", { text: `Asked fewer questions: ${fewer.map((r) => `${runDay(r)} (${r.questions} of ${P.questions.length})`).join(", ")}.` }));
    }
    const uncounted = (hist[BRAND] || []).filter((h) => !h.mention.n).map((h) => runDay(runById[h.run]));
    if (uncounted.length) {
      legend.append(el("span", { text: `No point for ${BRAND}: ${uncounted.join(", ")} (every question answered names ${BRAND}).` }));
    }
    const target = $("trend");
    target.textContent = "";
    if (state.tables.trend) {
      const head = ["Run", `${BRAND} named`, "95% range", `${BRAND} cited`, ...RIVALS.map((r) => `${r} named`)];
      const rows = runs.map((_, i) => {
        const f = hist[BRAND][i];
        return [runName(runs[i]), pct(f.mention.rate), rangeText(f.mention), pct(f.citation.rate),
          ...RIVALS.map((r) => pct(hist[r] && hist[r][i] ? hist[r][i].mention.rate : null))];
      });
      target.style.display = "block";
      target.append(dataTable(head, rows));
      return;
    }
    target.style.display = "";
    for (const [metric, title] of [["mention", "Named in answers"], ["citation", "Site cited as a source"]]) {
      const box = el("div", {});
      const chartHost = el("div", { class: "chart" });
      box.append(el("h3", { text: title }), chartHost);
      target.append(box);
      const series = [BRAND, ...RIVALS].map((b) => ({
        name: b,
        focus: b === BRAND,
        values: runs.map((_, i) => {
          const h = hist[b] && hist[b][i];
          return h && h[metric].n ? { v: h[metric].rate, lo: h[metric].lo, hi: h[metric].hi } : null;
        }),
      }));
      lineChart(chartHost, { dates, names: runs.map(runName), series, aria: `${title} over ${dates.length} runs, ${engineName(e)}` });
    }
  }

  function renderBrands() {
    const e = state.engine;
    const rows = [BRAND, ...RIVALS].map((b) => {
      const r = D.metrics[e][b].mention;
      return { name: b, focus: b === BRAND, rate: r.rate, lo: r.lo, hi: r.hi, k: r.k, n: r.n };
    }).sort((a, b) => (b.rate ?? -1) - (a.rate ?? -1));
    const target = $("brands");
    if (state.tables.brands) {
      target.textContent = "";
      target.append(dataTable(["Brand", "Named", "95% range", "Answers", "Site cited", "Named first"],
        rows.map((r) => {
          const m = D.metrics[e][r.name];
          return [r.name, pct(r.rate), rangeText(r), `${r.k} of ${r.n}`, pct(m.citation.rate), pct(m.top.rate)];
        })));
      return;
    }
    target.className = "chart";
    barChart(target, rows, `Share of answers naming each brand, ${engineName(e)}`);
  }

  function renderSources() {
    const brandDomains = [P.brand, ...P.rivals].flatMap((b) => b.domains);
    const namesBrand = new Map(P.questions.map((q) => [q.id, q.names_brand]));
    const answers = (D.answers || []).filter((a) => engines().includes(a.engine));
    const tally = (keep) => {
      const counts = new Map();
      for (const a of answers) {
        if (!keep(a)) continue;
        const seen = new Set();
        for (const src of a.sources) {
          const h = src.domain || host(src.url);
          if (!h || seen.has(h) || ownsDomain(h, brandDomains)) continue;
          seen.add(h);
          const c = counts.get(h) || { n: 0, urls: new Map() };
          c.n += 1;
          c.urls.set(src.url, (c.urls.get(src.url) || 0) + 1);
          counts.set(h, c);
        }
      }
      return [...counts.entries()].sort((a, b) => b[1].n - a[1].n).slice(0, 6);
    };
    let why = `named a rival but not ${BRAND}`;
    let list = tally((a) => !a.hits[BRAND].mentioned && RIVALS.some((r) => a.hits[r].mentioned));
    const anyRival = answers.some((a) => RIVALS.some((r) => a.hits[r].mentioned));
    if (!list.length && !anyRival) {
      // No tracked rival was named anywhere: show the sources of answers that left you out.
      why = `didn't name ${BRAND}`;
      list = tally((a) => !a.hits[BRAND].mentioned && !namesBrand.get(a.question));
    }
    $("sources-sub").textContent = anyRival
      ? "Sites the engines cited in answers that named a rival but not you. Getting listed there is worth trying first."
      : "No tracked rival was named, so these are the sites cited in answers that didn't name you. Getting listed there is worth trying first.";
    const target = $("sources");
    target.textContent = "";
    if (!list.length) {
      const gaps = answers.filter((a) => !a.hits[BRAND].mentioned && RIVALS.some((r) => a.hits[r].mentioned)).length;
      target.append(el("p", { class: "sub", text: gaps
        ? `${gaps} ${gaps === 1 ? "answer" : "answers"} named a rival but not ${BRAND}, without citing a site.`
        : anyRival ? `No gaps: every answer that named a rival also named ${BRAND}.`
        : `Every answer named ${BRAND}, or cited no other site.` }));
      return;
    }
    const max = list[0][1].n;
    const wrap = el("div", { class: "meter-list" });
    for (const [domain, c] of list) {
      const topUrl = [...c.urls.entries()].sort((a, b) => b[1] - a[1])[0][0];
      wrap.append(el("div", { class: "meter-row" },
        el("div", { class: "m-name", text: domain }),
        el("div", { class: "m-fig", text: `${c.n} ${c.n === 1 ? "answer" : "answers"}` }),
        el("div", { class: "meter-track", role: "img", "aria-label": `${domain}: cited in ${c.n} ${c.n === 1 ? "answer" : "answers"} that ${why}` },
          el("div", { class: "meter-fill", style: `width:${(100 * c.n) / max}%` })),
        el("div", { class: "m-url", text: topUrl })));
    }
    target.append(wrap);
  }

  function questionOrder() {
    const rows = D.matrix.map((row) => {
      const shown = engines().filter((e) => row.engines[e]);
      const k = shown.reduce((t, e) => t + row.engines[e].k, 0);
      const n = shown.reduce((t, e) => t + row.engines[e].n, 0);
      const rivals = shown.reduce((t, e) => t + Object.values(row.engines[e].rivals).reduce((x, y) => x + y, 0), 0);
      return { row, k, n, rivals };
    });
    // Questions this run didn't ask go last; then the ones that name you; then gaps come first.
    return rows.sort((a, b) => ((b.n > 0) - (a.n > 0)) || (a.row.names_brand - b.row.names_brand)
      || (a.k / (a.n || 1) - b.k / (b.n || 1)) || ((b.rivals > 0) - (a.rivals > 0)));
  }

  function renderQuestions() {
    const table = $("questions");
    table.textContent = "";
    const shown = engines();
    table.append(el("thead", {}, el("tr", {}, el("th", { text: "Question" }),
      shown.map((e) => el("th", { text: engineName(e) })), el("th", { text: "Rivals named" }))));
    const body = el("tbody", {});
    for (const { row } of questionOrder()) {
      const tr = el("tr", { class: `q-row${row.names_brand ? " prompted" : ""}`, tabindex: 0,
        onclick: () => openQuestion(row.id),
        onkeydown: (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); openQuestion(row.id); } } });
      const qcell = el("td", { class: "q-text" }, row.text, el("span", { class: "chip", text: row.intent }));
      if (row.names_brand) qcell.append(el("span", { class: "chip", text: "names you, not counted" }));
      tr.append(qcell);
      const rivalTotals = {};
      for (const e of shown) {
        const c = row.engines[e];
        const td = el("td", {});
        if (c) {
          const dots = el("span", { class: "dots", role: "img", "aria-label": `${engineName(e)} named ${BRAND} in ${c.k} of ${c.n} tries` });
          for (const a of answersFor(row.id, e)) dots.append(el("span", { class: `dot${a.hits[BRAND].mentioned ? " on" : ""}` }));
          td.append(dots, el("span", { class: "frac", text: `${c.k}/${c.n}` }));
          for (const [r, k] of Object.entries(c.rivals)) rivalTotals[r] = (rivalTotals[r] || 0) + k;
        } else {
          td.append(el("span", { class: "frac", text: "no data" }));
        }
        tr.append(td);
      }
      const n = shown.reduce((t, e) => t + (row.engines[e] ? row.engines[e].n : 0), 0);
      const top = Object.entries(rivalTotals).sort((a, b) => b[1] - a[1]).slice(0, 3)
        .map(([r, k]) => `${r} ${k}/${n}`).join(", ");
      tr.append(el("td", { class: "rivals-cell", text: top || (n ? "none" : "no data") }));
      body.append(tr);
    }
    table.append(body);
    const latest = D.runs[D.runs.length - 1];
    $("questions-note").textContent = `From the run of ${runDay(latest)}. Gaps (rivals named, you not) are listed first.`;
  }

  function openQuestion(id) {
    state.question = id;
    state.tries = {};
    renderAnswers();
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    $("answers-title").focus({ preventScroll: true });
    $("answers-card").scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
  }

  function termRegex(term) {
    const parts = term.normalize("NFKC").trim().split(/[\s-]+/).filter(Boolean)
      .map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    return new RegExp(`(?<![\\p{L}\\p{N}_])${parts.join("(?:\\s+|\\s*-\\s*)?")}(?![\\p{L}\\p{N}_])`, "giu");
  }

  function highlighted(text) {
    const shown = text.replace(/\*\*/g, "").replace(/^(\s*)[*-] /gm, "$1• ")
      .replace(/^#{1,4} /gm, "").replace(/\[([^\]]*)\]\((https?:\/\/[^)\s]+)\)/g, "$1");
    const urlSpans = [...shown.matchAll(/https?:\/\/[^\s)\]>]+/g)].map((m) => [m.index, m.index + m[0].length]);
    const found = [];
    for (const b of [P.brand, ...P.rivals]) {
      for (const t of b.terms) {
        for (const m of shown.matchAll(termRegex(t))) {
          const s0 = m.index;
          const e0 = s0 + m[0].length;
          if (urlSpans.some(([a, z]) => s0 < z && e0 > a)) continue;
          found.push({ s: s0, e: e0, you: b.name === BRAND });
        }
      }
    }
    found.sort((a, b) => (b.e - b.s) - (a.e - a.s));
    const kept = [];
    for (const f of found) if (!kept.some((k) => f.s < k.e && f.e > k.s)) kept.push(f);
    kept.sort((a, b) => a.s - b.s);
    const out = el("div", { class: "answer-text" });
    let pos = 0;
    for (const k of kept) {
      out.append(shown.slice(pos, k.s), el("mark", { class: k.you ? "you" : "", text: shown.slice(k.s, k.e) }));
      pos = k.e;
    }
    out.append(shown.slice(pos));
    return out;
  }

  function renderAnswers() {
    const select = $("question-select");
    const order = questionOrder();
    if (!state.question || !D.matrix.some((r) => r.id === state.question)) state.question = order.length ? order[0].row.id : null;
    select.textContent = "";
    for (const { row } of order) {
      select.append(el("option", { value: row.id, text: row.text, selected: row.id === state.question }));
    }
    select.onchange = () => { state.question = select.value; state.tries = {}; renderAnswers(); };
    const grid = $("answers");
    grid.textContent = "";
    const brandDomains = P.brand.domains;
    for (const e of engines()) {
      const list = answersFor(state.question, e);
      if (!list.length) continue;
      const pick = state.tries[e] || 1;
      const a = list.find((x) => x.sample === pick) || list[0];
      const tries = el("span", { class: "tries", role: "group", "data-engine": e, "aria-label": `${engineName(e)} tries` });
      for (const x of list) {
        tries.append(el("button", { type: "button", "aria-pressed": String(x.sample === a.sample), text: `Try ${x.sample}`,
          onclick: () => {
            state.tries[e] = x.sample;
            renderAnswers();
            const group = [...grid.querySelectorAll(".tries")].find((g) => g.dataset.engine === e);
            const pressed = group && group.querySelector('button[aria-pressed="true"]');
            if (pressed) pressed.focus({ preventScroll: true });
          } }));
      }
      const hit = a.hits[BRAND];
      const head = el("div", { class: "answer-head" },
        el("span", {}, el("b", { text: engineName(e) }), ` · ${hit.mentioned ? `names ${BRAND}` : `doesn't name ${BRAND}`}${hit.cited ? " · cites your site" : ""}`),
        tries);
      const srcs = el("div", { class: "src-list" });
      for (const src of a.sources) {
        const h = src.domain || host(src.url);
        const yours = ownsDomain(h, brandDomains);
        srcs.append(el("span", { class: `src${yours ? " you" : ""}`, title: src.url, text: h }));
      }
      grid.append(el("article", { class: "answer" }, head, highlighted(a.text), a.sources.length ? srcs : null,
        el("div", { class: "frac", style: "margin-top:8px", text: `Model: ${a.model}${a.sources.length ? ` · ${a.sources.length} ${a.sources.length === 1 ? "source" : "sources"}` : ""}` })));
    }
    if (!grid.childNodes.length) grid.append(el("p", { class: "sub", text: "No answer to this question in the latest run." }));
  }

  function renderFirstParty() {
    const target = $("firstparty");
    target.textContent = "";
    const checks = D.firstparty_check || [];
    if (!checks.length) {
      target.style.display = "block";
      target.append(el("p", { class: "sub", text: "No first-party files set up. Add [[firstparty]] entries to the project file." }));
      return;
    }
    if (state.tables.firstparty) {
      target.style.display = "block";
      target.append(dataTable(["Metric", "Latest", "Before", "Change", "Data through", "Verdict"],
        checks.map((c) => (c.code === "error"
          ? [c.name, "n/a", "n/a", "n/a", "n/a", `Couldn't read the file: ${c.error || "unknown error"}`]
          : [c.name, fmtNum(c.last), fmtNum(c.previous),
            c.change === null || c.change === undefined ? "n/a" : `${Math.round(c.change * 100)}%`,
            c.through || "n/a", c.verdict]))));
      return;
    }
    target.style.display = "";
    for (const c of checks) {
      if (c.code === "error") {
        target.append(el("div", { class: "fp" },
          el("div", { class: "fp-name", text: c.name }),
          el("div", { class: "fp-error-title", text: "Couldn't read this file" }),
          el("div", { class: "fp-delta fp-error-text", text: c.error || "Unknown error" }),
          el("div", { class: "fp-verdict" },
            el("span", { class: "verdict warn", style: "margin-top:0" },
              el("span", { class: "ico", "aria-hidden": "true", text: "!" }), "Left out of the check"))));
        continue;
      }
      const card = el("div", { class: "fp" },
        el("div", { class: "fp-name", text: c.name }),
        el("div", { class: "fp-value", text: fmtNum(c.last) }),
        el("div", { class: "fp-delta", text: `${c.window}${c.change === null || c.change === undefined || c.code === "stale" ? "" : `, ${c.change > 0 ? "+" : ""}${Math.round(c.change * 100)}% on ${c.versus}`}` }));
      if (c.points && c.points.length > 1) card.append(sparkline(c.points.map((p) => p[1]), 240, 40));
      const cls = c.code === "agree" ? "good" : c.code === "differ" || c.code === "stale" ? "warn" : "neutral";
      const icon = c.code === "agree" ? "✓" : c.code === "differ" || c.code === "stale" ? "!" : "–";
      card.append(el("div", { class: "fp-verdict" },
        el("span", { class: `verdict ${cls}`, style: "margin-top:0" }, el("span", { class: "ico", "aria-hidden": "true", text: icon }), c.verdict)));
      target.append(card);
    }
  }

  function inline(text, parent) {
    for (const part of text.split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
      if (!part) continue;
      if (part.startsWith("**") && part.endsWith("**")) parent.append(el("strong", { text: part.slice(2, -2) }));
      else if (part.startsWith("`") && part.endsWith("`")) parent.append(el("code", { text: part.slice(1, -1) }));
      else parent.append(part);
    }
    return parent;
  }

  function renderMemo() {
    const target = $("memo");
    target.textContent = "";
    let list = null;
    let table = null;
    for (const raw of (D.memo || "").split("\n")) {
      const line = raw.trimEnd();
      if (!line) { list = null; table = null; continue; }
      if (line.startsWith("|")) {
        if (/^\|[\s\-|]+\|$/.test(line)) continue;
        const cells = line.slice(1, -1).split("|").map((c) => c.trim());
        if (!table) {
          table = el("table", {});
          table.append(el("tr", {}, cells.map((c) => el("th", { text: c }))));
          target.append(table);
        } else {
          table.append(el("tr", {}, cells.map((c) => inline(c, el("td", {})))));
        }
        continue;
      }
      const ordered = /^\d+\. /.test(line);
      if (ordered || line.startsWith("- ")) {
        if (!list || list.tagName !== (ordered ? "OL" : "UL")) { list = el(ordered ? "ol" : "ul", {}); target.append(list); }
        list.append(inline(line.replace(/^(\d+\. |- )/, ""), el("li", {})));
        continue;
      }
      list = null;
      if (line.startsWith("## ")) target.append(el("h2", { text: line.slice(3) }));
      else if (line.startsWith("# ")) target.append(el("h1", { text: line.slice(2) }));
      else target.append(inline(line, el("p", {})));
    }
  }

  // ---------- wiring ----------
  for (const btn of document.querySelectorAll(".table-toggle")) {
    btn.addEventListener("click", () => {
      const key = btn.dataset.table;
      state.tables[key] = !state.tables[key];
      btn.textContent = state.tables[key] ? "Chart" : "Table";
      ({ trend: renderTrend, brands: renderBrands, firstparty: renderFirstParty })[key]();
    });
  }

  function renderFiltered() {
    for (const b of $("engine-filter").children) b.setAttribute("aria-pressed", String(b.textContent === engineName(state.engine)));
    renderHero();
    renderKPIs();
    renderTrend();
    renderBrands();
    renderSources();
    renderQuestions();
    renderAnswers();
  }

  if (!D || D.empty) {
    $("app").textContent = "";
    $("app").append(el("section", { class: "intro" }, el("h1", { text: "No runs yet" }),
      el("p", { class: "desc", text: "Ask the questions with `uv run answershare run`, then build the dashboard again. If you use a project file of your own with -p, add it to both." })));
    return;
  }
  renderIntro();
  renderFiltered();
  renderFirstParty();
  renderMemo();
  let resizeTimer;
  let lastWidth = window.innerWidth;
  window.addEventListener("resize", () => {
    if (window.innerWidth === lastWidth) return;
    lastWidth = window.innerWidth;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { renderTrend(); renderBrands(); }, 120);
  });
})();
