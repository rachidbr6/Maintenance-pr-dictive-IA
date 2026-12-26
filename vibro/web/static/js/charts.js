// Graphiques SVG de la console, ecrits a la main (aucune dependance).
import { num, db, hz, duration, dateTime, day, superscript, exponentOf, escapeHtml, parseTime } from "./format.js";

const NS = "http://www.w3.org/2000/svg";
let uidCounter = 0;
const uid = (prefix) => `${prefix}${++uidCounter}`;

export function el(tag, attrs, parent) {
  const node = document.createElementNS(NS, tag);
  if (attrs) {
    for (const key in attrs) {
      const v = attrs[key];
      if (v !== undefined && v !== null && v !== false) node.setAttribute(key, v);
    }
  }
  if (parent) parent.appendChild(node);
  return node;
}

function text(parent, x, y, content, attrs = {}) {
  const t = el("text", { x, y, ...attrs }, parent);
  t.textContent = content;
  return t;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function size(svg, minW = 240, minH = 60) {
  const r = svg.getBoundingClientRect();
  return { w: Math.max(minW, Math.round(r.width)), h: Math.max(minH, Math.round(r.height)) };
}

export function scale(d0, d1, r0, r1) {
  const k = (r1 - r0) / ((d1 - d0) || 1);
  const s = (v) => r0 + (v - d0) * k;
  s.invert = (p) => d0 + (p - r0) / k;
  s.d = [d0, d1];
  s.r = [r0, r1];
  return s;
}

export function ticks(min, max, count = 5) {
  const span = max - min;
  if (!(span > 0)) return [min];
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const err = raw / mag;
  const step = (err >= 7.5 ? 10 : err >= 3.5 ? 5 : err >= 1.5 ? 2 : 1) * mag;
  const out = [];
  for (let v = Math.ceil(min / step - 1e-9) * step; v <= max + step * 1e-9; v += step) out.push(+v.toFixed(12));
  out.step = step;
  return out;
}

const decimalsFor = (step) => Math.max(0, Math.min(4, -Math.floor(Math.log10(step) + 1e-9)));

export const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export const FAMILY_KEYS = ["BPFO", "BPFI", "BSF"];
export const FAMILY_NAMES = { BPFO: "BPFO", BPFI: "BPFI", BSF: "2×BSF" };
export const familyColor = (f) => css(`--${String(f).toLowerCase()}`);
const STAGE_VARS = ["--good", "--warning", "--warning", "--serious", "--critical"];
export const stageColor = (s) => css(STAGE_VARS[s] ?? "--good");

// Icones d'etat : une forme par stade, pour ne jamais dependre de la seule couleur.
const ICONS = {
  0: '<circle cx="8" cy="8" r="7" style="fill:var(--c)"/><path d="M4.7 8.3l2.2 2.2 4.4-4.8" style="stroke:#0f1317" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
  1: '<circle cx="8" cy="8" r="6.1" fill="none" style="stroke:var(--c)" stroke-width="1.8"/><circle cx="8" cy="8" r="2.3" style="fill:var(--c)"/>',
  2: '<path d="M8 1.3l7.2 12.9H.8z" style="fill:var(--c)"/><path d="M8 5.8v3.9" style="stroke:#0f1317" stroke-width="1.7" stroke-linecap="round"/><circle cx="8" cy="11.9" r="1" style="fill:#0f1317"/>',
  3: '<path d="M8 .8l7.2 7.2L8 15.2.8 8z" style="fill:var(--c)"/><path d="M8 4.6v4.2" style="stroke:#0f1317" stroke-width="1.7" stroke-linecap="round"/><circle cx="8" cy="11.1" r="1" style="fill:#0f1317"/>',
  4: '<path d="M5.1.9h5.8l4.2 4.2v5.8l-4.2 4.2H5.1L.9 10.9V5.1z" style="fill:var(--c)"/><path d="M4.9 8h6.2" style="stroke:#0f1317" stroke-width="2" stroke-linecap="round"/>',
};
export const stageIcon = (s) => `<svg viewBox="0 0 16 16" aria-hidden="true">${ICONS[s] ?? ICONS[0]}</svg>`;

export function lastIndexAtOrBefore(arr, v) {
  if (!arr.length || v < arr[0]) return -1;
  let lo = 0;
  let hi = arr.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (arr[mid] <= v) lo = mid;
    else hi = mid - 1;
  }
  return lo;
}

function nearestIndex(arr, v) {
  const i = lastIndexAtOrBefore(arr, v);
  if (i < 0) return 0;
  if (i >= arr.length - 1) return arr.length - 1;
  return v - arr[i] <= arr[i + 1] - v ? i : i + 1;
}

/** Arrets du banc : ecarts entre instantanes nettement superieurs au pas nominal. */
export function findGaps(t) {
  const dts = [];
  for (let i = 1; i < t.length; i++) dts.push(t[i] - t[i - 1]);
  const sorted = [...dts].sort((a, b) => a - b);
  const step = sorted[Math.floor(sorted.length / 2)] || 1 / 6;
  const limit = Math.max(1, 5 * step);
  const gaps = [];
  for (let i = 1; i < t.length; i++) if (t[i] - t[i - 1] > limit) gaps.push({ i, from: t[i - 1], to: t[i] });
  return { gaps, step };
}

function linePath(xs, ys, sx, sy, breaks) {
  let d = "";
  let pen = false;
  for (let i = 0; i < xs.length; i++) {
    const v = ys[i];
    if (v === null || v === undefined || !Number.isFinite(v)) { pen = false; continue; }
    if (breaks && breaks.has(i)) pen = false;
    d += `${pen ? "L" : "M"}${sx(xs[i]).toFixed(1)},${sy(v).toFixed(1)}`;
    pen = true;
  }
  return d;
}

function hexToRgb(hex) {
  const h = hex.replace("#", "");
  return [0, 2, 4].map((k) => parseInt(h.slice(k, k + 2), 16));
}
function mix(a, b, k) {
  const [r1, g1, b1] = hexToRgb(a);
  const [r2, g2, b2] = hexToRgb(b);
  const c = (x, y) => Math.round(x + (y - x) * k).toString(16).padStart(2, "0");
  return `#${c(r1, r2)}${c(g1, g2)}${c(b1, b2)}`;
}

/** Rampe sequentielle neutre (une seule teinte, du fond vers la lumiere). */
export const RAMP = ["#222a32", "#c2ccd6"];
export const rampColor = (k) => mix(RAMP[0], RAMP[1], Math.max(0, Math.min(1, k)));

function dateTicks(startIso, durationH) {
  const start = parseTime(startIso);
  const days = durationH / 24;
  const every = days <= 10 ? 1 : days <= 21 ? 2 : days <= 45 ? 5 : 7;
  const first = new Date(start);
  first.setHours(24, 0, 0, 0);
  const out = [];
  for (let d = new Date(first); ; d.setDate(d.getDate() + every)) {
    const h = (d - start) / 3.6e6;
    if (h > durationH) break;
    out.push({ h, date: new Date(d) });
  }
  return out;
}

export class Tip {
  constructor(node) { this.node = node; }
  show(html, ev) {
    this.node.innerHTML = html;
    this.node.hidden = false;
    this.move(ev);
  }
  move(ev) {
    const n = this.node;
    const pad = 16;
    const r = n.getBoundingClientRect();
    let x = ev.clientX + pad;
    let y = ev.clientY + pad;
    if (x + r.width > window.innerWidth - 8) x = ev.clientX - r.width - pad;
    if (y + r.height > window.innerHeight - 8) y = ev.clientY - r.height - pad;
    n.style.left = `${Math.max(8, x)}px`;
    n.style.top = `${Math.max(8, y)}px`;
  }
  hide() { this.node.hidden = true; }
}

const tipTable = (title, rows) =>
  `<div class="tt-title">${escapeHtml(title)}</div><table>${rows
    .map(([k, v, color]) => `<tr><td class="k">${color ? `<span class="mk" style="--c:${color}"></span>` : ""}${escapeHtml(k)}</td><td>${escapeHtml(v)}</td></tr>`)
    .join("")}</table>`;

function pointerX(svg, ev) {
  const r = svg.getBoundingClientRect();
  return { x: ev.clientX - r.left, y: ev.clientY - r.top };
}

/* ------------------------------------------------------------------ */
/* Historique empile : niveau, signature, anomalie, stade (axe commun)  */
/* ------------------------------------------------------------------ */

export function historyChart(svg, tip) {
  const id = uid("hist");
  let data = null;
  let meta = null;
  let nowIdx = 0;
  let parts = null;

  function render(d, m, idx) {
    data = d;
    meta = m;
    nowIdx = Math.max(0, idx);
    draw();
  }

  function draw() {
    clear(svg);
    if (!data) return;
    const { w, h } = size(svg, 320, 300);
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    const s = data.series;
    const t = s.hours;
    const n = t.length;
    const thr = meta.threshold_db;
    const ML = 70;
    const MR = w < 560 ? 70 : 112;
    const titleH = 24;
    const gap = 16;
    const axisH = 24;
    const rowH = 15;
    const rowGap = 4;
    const Bh = 3 * rowH + 2 * rowGap;
    const Ch = 62;
    const Dh = 40;
    const Ah = Math.max(90, h - (titleH * 4 + gap * 3 + Bh + Ch + Dh + axisH));
    let y0 = 0;
    const A = { y: y0, top: y0 + titleH, h: Ah }; y0 = A.top + Ah + gap;
    const B = { y: y0, top: y0 + titleH, h: Bh }; y0 = B.top + Bh + gap;
    const C = { y: y0, top: y0 + titleH, h: Ch }; y0 = C.top + Ch + gap;
    const D = { y: y0, top: y0 + titleH, h: Dh }; y0 = D.top + Dh;
    const bottom = y0;
    const x0 = ML;
    const x1 = w - MR;
    const x = scale(0, data.duration_h, x0, x1);
    const pxPerH = (x1 - x0) / data.duration_h;
    const { gaps, step } = findGaps(t);
    const breaks = new Set(gaps.map((g) => g.i));
    const span = (i) => (i + 1 < n ? Math.min(t[i + 1] - t[i], step * 1.5) : step);

    const defs = el("defs", null, svg);
    const hatch = el("pattern", { id: `${id}-hatch`, width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
    el("rect", { width: 6, height: 6, style: `fill:${css("--panel")}` }, hatch);
    el("line", { x1: 0, y1: 0, x2: 0, y2: 6, style: `stroke:${css("--rule-2")}`, "stroke-width": 1.6 }, hatch);
    const pastClip = el("clipPath", { id: `${id}-past` }, defs);
    const pastRect = el("rect", { x: 0, y: 0, width: x(t[nowIdx]) + 0.5, height: bottom + 2 }, pastClip);
    const aClip = el("clipPath", { id: `${id}-a` }, defs);
    el("rect", { x: x0, y: A.top, width: x1 - x0, height: A.h }, aClip);

    const title = (T, main, note) => {
      const tx = el("text", { x: 0, y: T.y + 13 }, svg);
      const a = el("tspan", { class: "track-title" }, tx);
      a.textContent = main;
      if (note) {
        const b = el("tspan", { class: "track-note", dx: 10 }, tx);
        b.textContent = note;
      }
    };
    title(A, "Niveau global", "RMS de l'accélération et médiane glissante sur 1 h");
    title(B, "Signature des défauts", `émergence dans le spectre d'enveloppe, seuil ${num(thr, 1)} dB`);
    title(C, "Score d'anomalie", "Isolation Forest, plus haut = plus anormal");
    title(D, "Stade de dégradation", "0 normal à 4 danger");

    // grille verticale (jours) et axe des temps
    const grid = el("g", { class: "grid" }, svg);
    for (const tk of dateTicks(data.start, data.duration_h)) {
      const X = x(tk.h);
      el("line", { x1: X, x2: X, y1: A.top, y2: bottom }, grid);
      text(svg, X, bottom + 17, day(tk.date), { "text-anchor": "middle", class: "tick-label" });
    }
    el("line", { class: "axis-line", x1: x0, x2: x1, y1: bottom + 0.5, y2: bottom + 0.5 }, svg);

    // --- A : niveau global
    const hiVals = s.hi.filter(Number.isFinite);
    const yMaxA = Math.max(data.danger_rms * 1.18, Math.max(...hiVals) * 1.06);
    const yA = scale(0, yMaxA, A.top + A.h, A.top);
    const tA = ticks(0, yMaxA, 4);
    const dA = decimalsFor(tA.step);
    const gridA = el("g", { class: "grid" }, svg);
    for (const v of tA) {
      el("line", { x1: x0, x2: x1, y1: yA(v), y2: yA(v) }, gridA);
      text(svg, x0 - 8, yA(v) + 4, num(v, dA), { "text-anchor": "end" });
    }
    el("rect", { class: "baseline-band", x: x(0), y: A.top, width: x(data.baseline_hours) - x(0), height: A.h }, svg);
    const refs = [
      [data.baseline_rms, "référence", ""],
      [data.growing_rms, `×${num(meta.growing_factor, 0)} : évolutif`, "strong"],
      [data.danger_rms, `×${num(meta.danger_factor, 0)} : danger`, "strong"],
    ];
    for (const [v, label, cls] of refs) {
      el("line", { class: `ref-line ${cls}`, x1: x0, x2: x1, y1: yA(v), y2: yA(v) }, svg);
      text(svg, x1 + 8, yA(v) + 4, label, { class: "ref-label" });
    }

    const past = el("g", { "clip-path": `url(#${id}-past)` }, svg);
    const aG = el("g", { "clip-path": `url(#${id}-a)` }, past);
    el("path", { class: "trace-raw", d: linePath(t, s.rms, x, yA, breaks) }, aG);
    el("path", { class: "trace", d: linePath(t, s.hi, x, yA, breaks) }, aG);

    // --- B : bandeaux de signature
    const rows = [["bpfo_level", "BPFO"], ["bpfi_level", "BPFI"], ["bsf_level", "BSF"]];
    const low = css("--raised");
    rows.forEach(([key, fam], r) => {
      const top = B.top + r * (rowH + rowGap);
      el("rect", { x: 2, y: top + 3.5, width: 8, height: 8, rx: 1.5, style: `fill:${familyColor(fam)}` }, svg);
      text(svg, 16, top + 11.5, FAMILY_NAMES[fam], { class: "strip-label" });
      el("rect", { x: x0, y: top, width: x1 - x0, height: rowH, style: `fill:${low}`, opacity: 0.55 }, svg);
      const color = familyColor(fam);
      const cells = [];
      let cur = null;
      for (let i = 0; i < n; i++) {
        const v = s[key][i];
        if (!Number.isFinite(v)) continue;
        const a = x(t[i]);
        const b = a + Math.max(span(i) * pxPerH, 0.7);
        const col = Math.floor(a);
        if (cur && col === cur.col) {
          cur.v = Math.max(cur.v, v);
          cur.b = Math.max(cur.b, b);
        } else {
          if (cur) cells.push(cur);
          cur = { col, a, b, v };
        }
      }
      if (cur) cells.push(cur);
      let run = null;
      const flush = () => {
        if (!run) return;
        el("rect", { x: run.a.toFixed(1), y: top, width: Math.max(0.7, run.b - run.a).toFixed(1), height: rowH, style: `fill:${run.fill}`, "fill-opacity": run.op }, past);
      };
      for (const c of cells) {
        let fill;
        let op = 1;
        if (c.v < thr) {
          fill = rampColor((Math.round((Math.max(0, c.v) / thr) * 8) / 8) * 0.3);
        } else {
          fill = color;
          op = 0.6 + 0.4 * (Math.round(Math.min(1, (c.v - thr) / 8) * 4) / 4);
        }
        if (run && run.fill === fill && run.op === op && c.a <= run.b + 0.6) {
          run.b = c.b;
        } else {
          flush();
          run = { a: c.a, b: c.b, fill, op };
        }
      }
      flush();
    });

    // --- C : score d'anomalie
    const an = s.anomaly_score.map((v) => (Number.isFinite(v) ? -v : null));
    const thrA = -data.threshold;
    const anVals = an.filter(Number.isFinite);
    let lo = Math.min(...anVals, thrA);
    let hi = Math.max(...anVals, thrA);
    const pad = (hi - lo) * 0.08 || 0.01;
    lo -= pad;
    hi += pad;
    const yC = scale(lo, hi, C.top + C.h, C.top);
    const tC = ticks(lo, hi, 3);
    const dC = decimalsFor(tC.step);
    const gridC = el("g", { class: "grid" }, svg);
    for (const v of tC) {
      el("line", { x1: x0, x2: x1, y1: yC(v), y2: yC(v) }, gridC);
      text(svg, x0 - 8, yC(v) + 4, num(v, dC), { "text-anchor": "end" });
    }
    let start = -1;
    for (let i = 0; i <= n; i++) {
      const on = i < n && s.alarm[i];
      if (on && start < 0) start = i;
      if (!on && start >= 0) {
        const end = i - 1;
        const bw = Math.max(1, x(t[end]) + span(end) * pxPerH - x(t[start]));
        el("rect", { class: "alarm-band", x: x(t[start]), y: C.top, width: bw, height: C.h }, past);
        el("rect", { class: "alarm-bar", x: x(t[start]), y: C.top - 4, width: bw, height: 3, rx: 1 }, past);
        start = -1;
      }
    }
    el("line", { class: "threshold", x1: x0, x2: x1, y1: yC(thrA), y2: yC(thrA) }, svg);
    text(svg, x1 + 8, yC(thrA) + 4, "seuil", { class: "ref-label" });
    el("path", { class: "trace-thin", d: linePath(t, an, x, yC, breaks) }, past);

    // --- D : stades
    const yD = scale(0, 4, D.top + D.h, D.top + 2);
    let runStart = 0;
    for (let i = 1; i <= n; i++) {
      if (i === n || s.stage[i] !== s.stage[runStart]) {
        const st = s.stage[runStart];
        const a = x(t[runStart]);
        const b = i < n ? x(t[i]) : x(t[n - 1]) + step * pxPerH;
        const top = yD(Math.max(st, 0.3));
        el("rect", { x: a, y: top, width: Math.max(1, b - a), height: D.top + D.h - top, style: `fill:${stageColor(st)}`, opacity: st === 0 ? 0.75 : 0.9 }, past);
        runStart = i;
      }
    }
    for (const v of [0, 2, 4]) text(svg, x0 - 8, yD(v) + 4, String(v), { "text-anchor": "end" });

    // arrets du banc : hachures par-dessus les donnees de chaque piste, titres laisses lisibles
    for (const g of gaps) {
      const gx = x(g.from);
      const gw = Math.max(1, x(g.to) - gx);
      for (const T of [A, B, C, D]) {
        el("rect", { x: gx, y: T.top, width: gw, height: T.h, style: `fill:url(#${id}-hatch)` }, past);
      }
    }
    text(svg, x(0) + 6, A.top + 14, `référence (${num(data.baseline_hours, 0)} h)`, { class: "track-note halo" });

    // curseur "maintenant"
    const nowLine = el("line", { class: "now-line", y1: A.top - 4, y2: bottom }, svg);
    const hiLabel = el("text", { class: "now-label" }, svg);

    // survol
    const hover = el("g", { visibility: "hidden" }, svg);
    const hLine = el("line", { class: "hover-line", y1: A.top, y2: bottom }, hover);
    const dotA = el("circle", { class: "hover-dot", r: 4 }, hover);
    const dotC = el("circle", { class: "hover-dot", r: 3.5 }, hover);
    const hit = el("rect", { class: "hit", x: x0, y: A.top, width: x1 - x0, height: bottom - A.top }, svg);
    hit.addEventListener("pointermove", (ev) => {
      const p = pointerX(svg, ev);
      const hrs = x.invert(p.x);
      const g = gaps.find((gp) => hrs > gp.from && hrs < gp.to);
      if (g && g.to <= t[nowIdx]) {
        hover.setAttribute("visibility", "hidden");
        tip.show(tipTable("Banc à l'arrêt", [["Durée sans mesure", duration(g.to - g.from)], ["Reprise", dateTime(s.timestamp[g.i])]]), ev);
        return;
      }
      if (p.x > x(t[nowIdx]) + 6) {
        hover.setAttribute("visibility", "hidden");
        tip.hide();
        return;
      }
      const i = Math.min(nowIdx, nearestIndex(t, hrs));
      const X = x(t[i]);
      hover.setAttribute("visibility", "visible");
      hLine.setAttribute("x1", X);
      hLine.setAttribute("x2", X);
      if (Number.isFinite(s.hi[i])) {
        dotA.setAttribute("cx", X);
        dotA.setAttribute("cy", Math.max(A.top, yA(s.hi[i])));
      }
      if (Number.isFinite(an[i])) {
        dotC.setAttribute("cx", X);
        dotC.setAttribute("cy", yC(an[i]));
      }
      const st = s.stage[i];
      const diag = s.diagnosis[i];
      tip.show(
        tipTable(dateTime(s.timestamp[i]), [
          ["En service depuis", duration(t[i])],
          ["RMS", num(s.rms[i], 3)],
          ["Médiane 1 h", `${num(s.hi[i], 3)} (${num(s.hi[i] / data.baseline_rms, 1)} × réf.)`],
          ["BPFO", db(s.bpfo_level[i]), familyColor("BPFO")],
          ["BPFI", db(s.bpfi_level[i]), familyColor("BPFI")],
          ["2×BSF", db(s.bsf_level[i]), familyColor("BSF")],
          ["Score d'anomalie", `${num(an[i], 3)}${s.is_anomaly[i] ? ", anormal" : ""}`],
          ["Alarme", s.alarm[i] ? "confirmée" : "non"],
          ["Stade", `${st} : ${meta.stages[st].label}`],
          ["Diagnostic confirmé", diag ? `${FAMILY_NAMES[diag]} (${meta.families[diag].label.toLowerCase()})` : "aucun"],
        ]),
        ev,
      );
    });
    hit.addEventListener("pointerleave", () => {
      hover.setAttribute("visibility", "hidden");
      tip.hide();
    });

    parts = { pastRect, nowLine, hiLabel, x, yA, t, s, x1, A };
    setNow(nowIdx);
  }

  function setNow(idx) {
    nowIdx = Math.max(0, idx);
    if (!parts) return;
    const { pastRect, nowLine, hiLabel, x, yA, t, s, x1, A } = parts;
    const X = x(t[nowIdx]);
    pastRect.setAttribute("width", Math.max(0, X + 0.5));
    nowLine.setAttribute("x1", X);
    nowLine.setAttribute("x2", X);
    const v = s.hi[nowIdx];
    if (Number.isFinite(v)) {
      const right = X + 92 < x1;
      hiLabel.textContent = "médiane 1 h";
      hiLabel.setAttribute("x", right ? X + 7 : X - 7);
      hiLabel.setAttribute("text-anchor", right ? "start" : "end");
      hiLabel.setAttribute("y", Math.max(A.top + 10, Math.min(A.top + A.h - 4, yA(v) - 7)));
    }
  }

  return { render, setNow, redraw: () => data && draw() };
}

/* ------------------------------------------------------------------ */
/* Petites courbes du parc                                             */
/* ------------------------------------------------------------------ */

export function sparkline(svg) {
  const id = uid("spark");
  let rect = null;
  let x = null;
  let data = null;

  function render(d, nowH) {
    data = d;
    clear(svg);
    const { w, h } = size(svg, 120, 20);
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    const t = d.series.hours;
    const ratio = d.series.hi.map((v) => (Number.isFinite(v) ? v / d.baseline_rms : null));
    const maxR = Math.max(4.6, ...ratio.filter(Number.isFinite));
    x = scale(0, d.duration_h, 1, w - 1);
    const y = scale(0, Math.min(maxR, 9), h - 2, 2);
    const clip = el("clipPath", { id: `${id}-c` }, el("defs", null, svg));
    rect = el("rect", { x: 0, y: 0, width: 0, height: h }, clip);
    for (const k of [2, 4]) el("line", { x1: 1, x2: w - 1, y1: y(k), y2: y(k), style: `stroke:${css("--rule-2")}`, "stroke-dasharray": "2 3" }, svg);
    const { gaps } = findGaps(t);
    const breaks = new Set(gaps.map((g) => g.i));
    el("path", { d: linePath(t, ratio, x, (v) => y(Math.min(v, 9)), breaks), fill: "none", style: `stroke:${css("--trace")}`, "stroke-width": 1.5, "stroke-linejoin": "round", "clip-path": `url(#${id}-c)` }, svg);
    setNow(nowH);
  }

  function setNow(hours) {
    if (rect && x) rect.setAttribute("width", Math.max(0, x(hours) + 0.5));
  }

  return { render, setNow, redraw: (nowH) => data && render(data, nowH) };
}

/** Bandeau du curseur : pire stade du parc a chaque instantane (en index, comme le curseur). */
export function stageStrip(svg, stages) {
  clear(svg);
  const { w, h } = size(svg, 40, 4);
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  svg.setAttribute("preserveAspectRatio", "none");
  const n = stages.length;
  const x = scale(0, Math.max(1, n - 1), 0, w);
  el("rect", { x: 0, y: 0, width: w, height: h, style: `fill:${css("--raised")}` }, svg);
  let a = 0;
  for (let i = 1; i <= n; i++) {
    if (i === n || stages[i] !== stages[a]) {
      const st = stages[a];
      if (st > 0) el("rect", { x: x(a), y: 0, width: Math.max(1, x(i - 1) - x(a) + 1), height: h, style: `fill:${stageColor(st)}`, opacity: 0.9 }, svg);
      a = i;
    }
  }
}

/* ------------------------------------------------------------------ */
/* Spectre d'enveloppe et peigne d'harmoniques                         */
/* ------------------------------------------------------------------ */

export function sesChart(svg, tip) {
  let ctx = null;

  function render(c) {
    ctx = c;
    draw();
  }

  function draw() {
    clear(svg);
    if (!ctx) return;
    const { w, h } = size(svg, 320, 200);
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    const { freqs, amps } = ctx.spectrum;
    const ML = 56;
    const MR = 14;
    const MT = 62;
    const MB = 36;
    const fmax = freqs[freqs.length - 1];
    const x = scale(0, fmax, ML, w - MR);
    let ymax = 0;
    for (let i = 0; i < freqs.length; i++) if (freqs[i] > 8 && amps[i] > ymax) ymax = amps[i];
    ymax = (ymax || 1) * 1.08;
    const y = scale(0, ymax, h - MB, MT);
    const e = exponentOf(ymax);
    const unit = 10 ** e;

    const grid = el("g", { class: "grid" }, svg);
    const ty = ticks(0, ymax / unit, 4);
    const dy = decimalsFor(ty.step);
    for (const v of ty) {
      el("line", { x1: ML, x2: w - MR, y1: y(v * unit), y2: y(v * unit) }, grid);
      text(svg, ML - 8, y(v * unit) + 4, num(v, dy), { "text-anchor": "end" });
    }
    text(svg, 0, 13, `amplitude, u.a. × 10${superscript(e)}`, { class: "track-note" });
    const tx = ticks(0, fmax, Math.max(4, Math.round((w - ML - MR) / 90)));
    for (const v of tx) text(svg, x(v), h - MB + 18, num(v, 0), { "text-anchor": "middle" });
    text(svg, w - MR, h - 3, "fréquence (Hz)", { "text-anchor": "end", class: "track-note" });
    el("line", { class: "axis-line", x1: ML, x2: w - MR, y1: h - MB + 0.5, y2: h - MB + 0.5 }, svg);

    // harmoniques de la rotation
    if (ctx.fr > 0) {
      for (let f = ctx.fr; f <= fmax; f += ctx.fr) el("line", { class: "fr-tick", x1: x(f), x2: x(f), y1: h - MB, y2: h - MB - 5 }, svg);
    }

    // peignes
    const labels = [];
    const combs = el("g", { class: "comb" }, svg);
    const dots = [];
    for (const fam of FAMILY_KEYS) {
      const info = ctx.method.families[fam];
      if (!info) continue;
      const color = familyColor(fam);
      const strong = fam === ctx.focus;
      for (const hm of info.harmonics) {
        if (hm.expected_hz > fmax) continue;
        const X = x(hm.expected_hz);
        el("line", { x1: X, x2: X, y1: MT - 4, y2: h - MB, style: `stroke:${color}`, opacity: strong ? 0.95 : 0.4 }, combs);
        labels.push({ X, text: hm.harmonic === 1 ? FAMILY_NAMES[fam] : `×${hm.harmonic}`, color, strong, fam });
        if (hm.found_hz !== null && hm.found_hz !== undefined) dots.push({ hm, color, strong, fam });
      }
    }
    // etiquettes sur trois rangs sans chevauchement
    labels.sort((a, b) => a.X - b.X);
    const rowEnds = [-1e9, -1e9, -1e9];
    for (const lab of labels) {
      const half = lab.text.length * 3.2 + 3;
      let r = rowEnds.findIndex((end) => end < lab.X - half);
      if (r < 0) r = 2;
      rowEnds[r] = lab.X + half;
      const yy = MT - 10 - r * 15;
      el("line", { x1: lab.X, x2: lab.X, y1: yy + 3, y2: MT - 4, style: `stroke:${lab.color}`, opacity: lab.strong ? 0.95 : 0.4 }, combs);
      text(svg, lab.X, yy, lab.text, { "text-anchor": "middle", class: "comb-label", opacity: lab.strong ? 1 : 0.7 });
    }

    // spectre
    el("path", { class: "trace-thin", d: linePath(freqs, amps, x, (v) => Math.max(MT - 2, y(v))) }, svg);

    for (const { hm, color, strong } of dots) {
      const X = x(hm.found_hz);
      const Y = Math.max(MT, y(hm.amplitude));
      el("circle", { class: "peak-dot", cx: X, cy: Y, r: strong ? 4.5 : 3.5, style: `fill:${color}`, opacity: strong ? 1 : 0.65 }, svg);
      if (strong) text(svg, X + 7, Y - 6, db(hm.snr_db), { class: "comb-label" });
    }

    // survol
    const hover = el("g", { visibility: "hidden" }, svg);
    const hl = el("line", { class: "hover-line", y1: MT - 4, y2: h - MB }, hover);
    const hd = el("circle", { class: "hover-dot", r: 4 }, hover);
    const hit = el("rect", { class: "hit", x: ML, y: MT - 4, width: w - MR - ML, height: h - MB - MT + 4 }, svg);
    hit.addEventListener("pointermove", (ev) => {
      const p = pointerX(svg, ev);
      const i = nearestIndex(freqs, x.invert(p.x));
      const f = freqs[i];
      hover.setAttribute("visibility", "visible");
      hl.setAttribute("x1", x(f));
      hl.setAttribute("x2", x(f));
      hd.setAttribute("cx", x(f));
      hd.setAttribute("cy", Math.max(MT, y(amps[i])));
      const rows = [["Amplitude", `${num(amps[i] / unit, 2)} × 10${superscript(e)}`]];
      let near = null;
      for (const fam of FAMILY_KEYS) {
        for (const hm of ctx.method.families[fam]?.harmonics ?? []) {
          const dist = Math.abs(f - hm.expected_hz) / hm.expected_hz;
          if (dist <= 0.02 && (!near || dist < near.dist)) near = { fam, hm, dist };
        }
      }
      if (near) {
        rows.push([`${FAMILY_NAMES[near.fam]} ×${near.hm.harmonic}`, `attendue à ${hz(near.hm.expected_hz)}`, familyColor(near.fam)]);
        rows.push(["Émergence", db(near.hm.snr_db)]);
      }
      if (ctx.fr > 0) {
        const k = Math.round(f / ctx.fr);
        if (k >= 1 && Math.abs(f - k * ctx.fr) <= Math.max(1.5, 0.01 * f)) rows.push(["Rotation", `${k} × fr`]);
      }
      tip.show(tipTable(hz(f), rows), ev);
    });
    hit.addEventListener("pointerleave", () => {
      hover.setAttribute("visibility", "hidden");
      tip.hide();
    });
  }

  return { render, redraw: () => ctx && draw() };
}

/* ------------------------------------------------------------------ */
/* Kurtogramme                                                         */
/* ------------------------------------------------------------------ */

export function kurtogramChart(svg, tip) {
  let ctx = null;

  function render(c) {
    ctx = c;
    draw();
  }

  function draw() {
    clear(svg);
    if (!ctx) return;
    const { w, h } = size(svg, 260, 140);
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    const { levels, best } = ctx.kurtogram;
    const nyq = ctx.fs / 2;
    const ML = 62;
    const MR = 10;
    const MT = 6;
    const MB = 34;
    const rowH = (h - MT - MB) / levels.length;
    const x = scale(0, nyq, ML, w - MR);
    let vmax = 1e-9;
    for (const lv of levels) for (const k of lv.kurtosis) if (Number.isFinite(k) && k > vmax) vmax = k;
    ctx.vmax = vmax;
    const kHz = (f) => {
      const v = Math.round(f / 10) / 100;
      return num(v, Number.isInteger(v) ? 0 : Number.isInteger(Math.round(v * 1000) / 100) ? 1 : 2);
    };
    levels.forEach((lv, r) => {
      const top = MT + r * rowH;
      text(svg, ML - 8, top + rowH / 2 + 4, `${kHz(lv.bandwidth)} kHz`, { "text-anchor": "end" });
      lv.kurtosis.forEach((k, i) => {
        const a = x(i * lv.bandwidth);
        const b = x((i + 1) * lv.bandwidth);
        const cell = el("rect", {
          x: a + 1, y: top + 1, width: Math.max(0.5, b - a - 2), height: Math.max(0.5, rowH - 2), rx: 1.5,
          style: `fill:${rampColor(Math.max(0, k) / vmax)}`,
        }, svg);
        cell.addEventListener("pointermove", (ev) => {
          tip.show(tipTable(`Bande ${kHz(i * lv.bandwidth)} à ${kHz((i + 1) * lv.bandwidth)} kHz`, [
            ["Kurtosis spectral", num(k, 2)],
            ["Largeur de bande", `${kHz(lv.bandwidth)} kHz`],
            ["Niveau de l'arbre", num(lv.level, 1)],
          ]), ev);
        });
        cell.addEventListener("pointerleave", () => tip.hide());
      });
    });
    const bestRow = levels.findIndex((lv) => Math.abs(lv.level - best.level) < 1e-6);
    if (bestRow >= 0) {
      const top = MT + bestRow * rowH;
      el("rect", { x: x(best.low) - 0.5, y: top - 0.5, width: x(best.high) - x(best.low) + 1, height: rowH + 1, rx: 2, fill: "none", style: `stroke:${css("--page")}`, "stroke-width": 4 }, svg);
      el("rect", { x: x(best.low) - 0.5, y: top - 0.5, width: x(best.high) - x(best.low) + 1, height: rowH + 1, rx: 2, class: "band-outline" }, svg);
    }
    for (const v of ticks(0, nyq / 1000, 5)) text(svg, x(v * 1000), h - MB + 17, num(v, 0), { "text-anchor": "middle" });
    text(svg, w - MR, h - 3, "fréquence (kHz)", { "text-anchor": "end", class: "track-note" });
  }

  return { render, redraw: () => ctx && draw() };
}

/* ------------------------------------------------------------------ */
/* Chocs : signal filtre, enveloppe et peigne temporel de la periode    */
/* ------------------------------------------------------------------ */

export function waveChart(svg, tip) {
  let ctx = null;

  function render(c) {
    ctx = c;
    draw();
  }

  function draw() {
    clear(svg);
    if (!ctx) return;
    const { w, h } = size(svg, 260, 140);
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    const ML = 18;
    const MR = 10;
    const MT = 18;
    const MB = 34;
    const { filtered, envelope } = ctx.view;
    const n = envelope.length;
    const ms = (i) => (i / ctx.fs) * 1000;
    const x = scale(0, ms(n - 1), ML, w - MR);
    const y = scale(-1.05, 1.05, h - MB, MT);
    el("line", { class: "axis-line", x1: ML, x2: w - MR, y1: y(0), y2: y(0) }, svg);

    // peigne temporel : un repere par periode du defaut, ancre sur le choc le plus fort
    const marks = [];
    if (ctx.periodMs > 0) {
      let i0 = 0;
      for (let i = 1; i < n; i++) if (envelope[i] > envelope[i0]) i0 = i;
      const t0 = ms(i0);
      const tEnd = ms(n - 1);
      for (let t = t0 - Math.floor(t0 / ctx.periodMs) * ctx.periodMs; t <= tEnd; t += ctx.periodMs) marks.push(t);
      const comb = el("g", { class: "comb" }, svg);
      for (const t of marks) {
        el("line", { x1: x(t), x2: x(t), y1: MT - 10, y2: h - MB, style: `stroke:${ctx.color}`, opacity: 0.35 }, comb);
        el("line", { x1: x(t), x2: x(t), y1: MT - 12, y2: MT - 4, style: `stroke:${ctx.color}`, class: "found" }, comb);
      }
    }

    let d1 = "";
    let d2 = "";
    for (let i = 0; i < n; i++) {
      const X = x(ms(i)).toFixed(1);
      d1 += `${i ? "L" : "M"}${X},${y(filtered[i]).toFixed(1)}`;
      d2 += `${i ? "L" : "M"}${X},${y(envelope[i]).toFixed(1)}`;
    }
    el("path", { class: "trace-raw", d: d1 }, svg);
    el("path", { class: "trace", d: d2, "stroke-width": 1.6 }, svg);
    for (const t of ticks(0, ms(n - 1), 5)) text(svg, x(t), h - MB + 17, num(t, 0), { "text-anchor": "middle" });
    text(svg, w - MR, h - 3, "temps (ms)", { "text-anchor": "end", class: "track-note" });

    const hover = el("circle", { class: "hover-dot", r: 3.5, visibility: "hidden" }, svg);
    const hit = el("rect", { class: "hit", x: ML, y: MT, width: w - ML - MR, height: h - MT - MB }, svg);
    hit.addEventListener("pointermove", (ev) => {
      const p = pointerX(svg, ev);
      const i = Math.max(0, Math.min(n - 1, Math.round((x.invert(p.x) / 1000) * ctx.fs)));
      hover.setAttribute("visibility", "visible");
      hover.setAttribute("cx", x(ms(i)));
      hover.setAttribute("cy", y(envelope[i]));
      const rows = [["Enveloppe (relative)", num(envelope[i], 2)]];
      if (marks.length) {
        const near = marks.reduce((a, b) => (Math.abs(b - ms(i)) < Math.abs(a - ms(i)) ? b : a));
        rows.push(["Écart au repère le plus proche", `${num(ms(i) - near, 2)} ms`]);
      }
      tip.show(tipTable(`t = ${num(ms(i), 2)} ms`, rows), ev);
    });
    hit.addEventListener("pointerleave", () => {
      hover.setAttribute("visibility", "hidden");
      tip.hide();
    });
  }

  return { render, redraw: () => ctx && draw() };
}
