// Console Vibro : rejeu des essais IMS, diagnostic, validation et outils MCP.
import * as F from "./format.js";
import {
  FAMILY_KEYS, FAMILY_NAMES, RAMP, Tip, familyColor, historyChart, kurtogramChart, lastIndexAtOrBefore,
  sesChart, sparkline, stageIcon, stageStrip, waveChart,
} from "./charts.js";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = F.escapeHtml;

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let msg = `erreur ${res.status}`;
    try {
      const body = await res.json();
      if (body.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch { /* corps non JSON */ }
    throw new Error(msg);
  }
  const type = res.headers.get("content-type") || "";
  return type.includes("json") ? res.json() : res.text();
}

const state = {
  meta: null,
  tests: [],
  test: null,
  hours: [],
  idx: 0,
  asset: null,
  view: "monitor",
  method: null,
  trends: new Map(),
  derived: new Map(),
  info: new Map(),
  sparks: new Map(),
  diag: null,
  diagKey: "",
  reportKey: "",
  reportText: "",
  playing: false,
  ready: false,
  timer: null,
  validation: null,
  tools: null,
  tool: null,
};

const tip = new Tip($("#tooltip"));
const charts = {
  history: historyChart($("#chart-history"), tip),
  ses: sesChart($("#chart-ses"), tip),
  kurtogram: kurtogramChart($("#chart-kurtogram"), tip),
  wave: waveChart($("#chart-wave"), tip),
};

/* ---------------- etat derive ---------------- */

const nowHours = () => state.hours[state.idx] ?? 0;
const nowIso = () => state.test?.timestamps[state.idx];
const famLabel = (f) => state.meta.families[f]?.label ?? f;

function derive(assetId) {
  const tr = state.trends.get(assetId);
  const s = tr.series;
  const n = s.hours.length;
  const lastDiag = new Array(n);
  let d = "";
  let firstAlarm = -1;
  for (let i = 0; i < n; i++) {
    if (s.diagnosis[i]) d = s.diagnosis[i];
    lastDiag[i] = d;
    if (firstAlarm < 0 && s.alarm[i]) firstAlarm = i;
  }
  state.derived.set(assetId, { lastDiag, firstAlarm });
}

function assetIndex(assetId) {
  const tr = state.trends.get(assetId);
  return tr ? lastIndexAtOrBefore(tr.series.hours, nowHours() + 1e-6) : -1;
}

/** Temps de doublement du niveau sur les 12 dernieres heures (meme regle que vibro.fleet). */
function doublingTime(tr, i, stage) {
  if (stage < 2) return null;
  const s = tr.series;
  const tEnd = s.hours[i];
  const xs = [];
  const ys = [];
  for (let k = i; k >= 0 && s.hours[k] > tEnd - 12; k--) {
    if (Number.isFinite(s.hi[k]) && s.hi[k] > 0) {
      xs.push(s.hours[k]);
      ys.push(Math.log(s.hi[k]));
    }
  }
  if (xs.length < 12) return null;
  const mx = xs.reduce((a, b) => a + b, 0) / xs.length;
  const my = ys.reduce((a, b) => a + b, 0) / ys.length;
  let num = 0;
  let den = 0;
  for (let k = 0; k < xs.length; k++) {
    num += (xs[k] - mx) * (ys[k] - my);
    den += (xs[k] - mx) ** 2;
  }
  const slope = den ? num / den : 0;
  return slope > Math.LN2 / 240 ? Math.LN2 / slope : null;
}

const badge = (stage, large = false, label = null) =>
  `<span class="badge s${stage}${large ? " large" : ""}">${stageIcon(stage)}<span>${esc(label ?? state.meta.stages[stage].label)}</span></span>`;

/* ---------------- URL ---------------- */

function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  return {
    test: p.has("test") ? Number(p.get("test")) : null,
    asset: p.get("asset"),
    at: p.get("at"),
    view: p.get("view"),
    method: p.get("method"),
  };
}

let hashTimer = null;
function writeHash() {
  clearTimeout(hashTimer);
  hashTimer = setTimeout(() => {
    const p = new URLSearchParams({ test: state.test.test, asset: state.asset, at: nowIso(), view: state.view });
    if (state.method) p.set("method", state.method);
    history.replaceState(null, "", `#${p}`);
  }, 250);
}

/* ---------------- chargement ---------------- */

function fatal(message) {
  $("main").innerHTML = `<div class="notice" style="margin-top:24px">${esc(message)}</div>`;
}

async function boot() {
  const want = readHash();
  try {
    [state.meta, state.tests] = await Promise.all([api("/api/meta"), api("/api/tests")]);
  } catch (err) {
    fatal(`La console ne répond pas : ${err.message}`);
    return;
  }
  if (!state.tests.length) {
    fatal("Aucune donnée IMS trouvée. Lancer `python scripts/download_data.py --ims`, puis recharger la page.");
    return;
  }
  const select = $("#test-select");
  select.innerHTML = state.tests
    .map((t) => `<option value="${t.test}">${esc(t.label)}, ${F.duration((F.parseTime(t.end) - F.parseTime(t.start)) / 3.6e6)}</option>`)
    .join("");
  bindEvents();
  if (want.method === "kurtogram" || want.method === "cpw") state.method = want.method;
  await selectTest(want.test ?? state.tests[0].test, want);
  setView(["monitor", "diagnosis", "validation", "mcp"].includes(want.view) ? want.view : "monitor", false);
}

async function selectTest(no, want = {}) {
  stop();
  state.ready = false;
  const test = state.tests.find((t) => t.test === no) || state.tests[0];
  state.test = test;
  $("#test-select").value = String(test.test);
  const t0 = F.parseTime(test.start);
  state.hours = test.timestamps.map((iso) => (F.parseTime(iso) - t0) / 3.6e6);
  const clock = $("#clock");
  clock.max = String(test.timestamps.length - 1);
  $("#fleet-list").innerHTML = `<li class="loading">Chargement du parc…</li>`;
  try {
    const [fleetInfo, ...trends] = await Promise.all([
      api(`/api/fleet?test=${test.test}`),
      ...test.assets.map((a) => api(`/api/assets/${a}/trend`)),
    ]);
    fleetInfo.forEach((f) => state.info.set(f.asset_id, f));
    test.assets.forEach((a, k) => {
      state.trends.set(a, trends[k]);
      derive(a);
    });
  } catch (err) {
    fatal(`Impossible de charger l'essai ${test.test} : ${err.message}`);
    return;
  }
  state.asset = test.assets.includes(want.asset) ? want.asset : test.assets[0];
  let idx = test.timestamps.length - 1;
  if (want.at) {
    const h = (F.parseTime(want.at) - t0) / 3.6e6;
    const k = lastIndexAtOrBefore(state.hours, h + 1e-6);
    if (k >= 0) idx = k;
  }
  state.idx = idx;
  clock.value = String(idx);
  state.diagKey = "";
  buildFleet();
  drawStrip();
  $("#fleet-note").textContent =
    `Roulements Rexnord ZA-2115 du banc IMS (université de Cincinnati), essai ${test.test}, rejoués comme un parc en service. Le curseur fixe l'instant d'observation : la console ne voit que le passé.`;
  state.ready = true;
  renderAsset();
  onClock();
}

function drawStrip() {
  const n = state.test.timestamps.length;
  const worst = new Array(n).fill(0);
  for (const a of state.test.assets) {
    const s = state.trends.get(a).series;
    for (let i = 0; i < n; i++) {
      const k = lastIndexAtOrBefore(s.hours, state.hours[i] + 1e-6);
      if (k >= 0 && s.stage[k] > worst[i]) worst[i] = s.stage[k];
    }
  }
  stageStrip($("#scrub-strip"), worst);
}

/* ---------------- parc ---------------- */

function buildFleet() {
  const ul = $("#fleet-list");
  ul.innerHTML = "";
  state.sparks.clear();
  for (const a of state.test.assets) {
    const info = state.info.get(a);
    const li = document.createElement("li");
    li.innerHTML = `<button type="button" class="fleet-item" data-asset="${esc(a)}">
        <span class="name">${esc(info.name)}</span><span class="badge-slot"></span>
        <svg class="spark" aria-hidden="true"></svg>
        <span class="sub"></span>
      </button>`;
    ul.appendChild(li);
    state.sparks.set(a, sparkline(li.querySelector(".spark")));
  }
  for (const a of state.test.assets) state.sparks.get(a).render(state.trends.get(a), nowHours());
}

function updateFleet() {
  for (const a of state.test.assets) {
    const btn = $(`.fleet-item[data-asset="${a}"]`);
    if (!btn) continue;
    const tr = state.trends.get(a);
    const i = assetIndex(a);
    const st = i >= 0 ? tr.series.stage[i] : 0;
    btn.classList.remove("s0", "s1", "s2", "s3", "s4");
    btn.classList.add(`s${st}`);
    btn.setAttribute("aria-current", a === state.asset ? "true" : "false");
    const slot = btn.querySelector(".badge-slot");
    if (slot.dataset.stage !== String(st)) {
      slot.dataset.stage = String(st);
      slot.innerHTML = badge(st);
    }
    const diag = i >= 0 ? state.derived.get(a).lastDiag[i] : "";
    const sub = diag
      ? `${famLabel(diag)} (${FAMILY_NAMES[diag]})`
      : st >= 1 ? "Alarme sans défaut identifié" : "Aucun défaut identifié";
    const subEl = btn.querySelector(".sub");
    if (subEl.textContent !== sub) subEl.textContent = sub;
    btn.setAttribute("aria-label", `${state.info.get(a).name} : stade ${st}, ${state.meta.stages[st].label}. ${sub}`);
    state.sparks.get(a).setNow(nowHours());
  }
}

/* ---------------- surveillance ---------------- */

function renderAsset() {
  const a = state.asset;
  charts.history.render(state.trends.get(a), state.meta, Math.max(0, assetIndex(a)));
  renderLegends();
  updateFleet();
  renderMonitorHead();
  renderTable();
}

function renderLegends() {
  const thr = state.meta.threshold_db;
  $("#history-legend").innerHTML = [
    `<li><span class="sw thin"></span>RMS par instantané</li>`,
    `<li><span class="sw"></span>Médiane glissante sur 1 h</li>`,
    `<li><span class="sw dash"></span>Seuils ×${F.num(state.meta.growing_factor, 0)} et ×${F.num(state.meta.danger_factor, 0)} de la référence</li>`,
    `<li><span class="sw tint"></span>Alarme confirmée</li>`,
    `<li><span class="sw hatch"></span>Banc à l'arrêt</li>`,
  ].join("") + [0, 1, 2, 3, 4].map((s) => `<li class="s${s}">${stageIcon(s)}${s} ${esc(state.meta.stages[s].label)}</li>`).join("");
  const grey = `linear-gradient(90deg, ${RAMP[0]}, #6e7884 70%, #6e7884 70%)`;
  $("#signature-legend").innerHTML = `
    <div class="ramp-wrap">
      <div class="ramp" style="background:${grey}"><span class="ramp-tick" style="left:calc(70% - 1px)"></span></div>
      <div class="ramp-scale"><span>0 dB</span><span>seuil ${F.num(thr, 1)} dB</span></div>
    </div>
    <span>au-dessus du seuil, la colonne prend la couleur de sa famille :</span>
    ${FAMILY_KEYS.map((f) => `<span class="key"><span class="sw block" style="--c:${familyColor(f)}"></span>${FAMILY_NAMES[f]}</span>`).join("")}`;
}

function renderMonitorHead() {
  const a = state.asset;
  const info = state.info.get(a);
  const tr = state.trends.get(a);
  const i = assetIndex(a);
  const head = $("#monitor-head");
  if (i < 0) {
    head.innerHTML = `<div><h2>${esc(info.name)}</h2><p class="meta">Pas encore de mesure à cet instant.</p></div>`;
    return;
  }
  const s = tr.series;
  const st = s.stage[i];
  const stage = state.meta.stages[st];
  const der = state.derived.get(a);
  const fa = der.firstAlarm >= 0 && der.firstAlarm <= i ? s.timestamp[der.firstAlarm] : null;
  const diag = der.lastDiag[i];
  const dbl = doublingTime(tr, i, st);
  const ratio = s.hi[i] / tr.baseline_rms;
  head.innerHTML = `
    <div>
      <h2>${esc(info.name)}</h2>
      <p class="meta">${esc(info.bearing)} à ${F.num(info.rpm, 0)} tr/min, ${F.duration(s.hours[i])} de fonctionnement observées</p>
    </div>
    <div class="status">${badge(st, true, `Stade ${st} : ${stage.label}`)}</div>
    <p class="action">${esc(stage.action)}</p>
    <dl class="facts">
      <div class="fact"><dt>Niveau global</dt><dd>${F.num(ratio, 1)} fois <small>la référence</small></dd></div>
      <div class="fact"><dt>Première alarme confirmée</dt><dd>${fa ? esc(F.dateTime(fa)) : "aucune"}</dd></div>
      <div class="fact"><dt>Diagnostic confirmé</dt><dd>${diag ? `${esc(famLabel(diag))} <small>${FAMILY_NAMES[diag]}</small>` : "aucun"}</dd></div>
      <div class="fact"><dt>Tendance sur 12 h</dt><dd>${dbl ? `×2 en ${F.duration(dbl)}` : st >= 2 ? "pas de croissance nette" : "sans objet"}</dd></div>
    </dl>`;
}

function renderTable() {
  const box = $("#monitor-table");
  if (!box.closest("details").open) return;
  const a = state.asset;
  const s = state.trends.get(a).series;
  const i = assetIndex(a);
  if (i < 0) { box.innerHTML = ""; return; }
  const rows = [];
  for (let k = i; k >= Math.max(0, i - 11); k--) {
    rows.push(`<tr>
      <td>${esc(F.dateTime(s.timestamp[k]))}</td>
      <td class="num">${F.num(s.rms[k], 3)}</td>
      <td class="num">${F.num(s.hi[k], 3)}</td>
      <td class="num">${F.num(s.bpfo_level[k], 1)}</td>
      <td class="num">${F.num(s.bpfi_level[k], 1)}</td>
      <td class="num">${F.num(s.bsf_level[k], 1)}</td>
      <td class="num">${F.num(-s.anomaly_score[k], 3)}</td>
      <td>${s.alarm[k] ? "confirmée" : s.is_anomaly[k] ? "anormal" : "–"}</td>
      <td>${s.stage[k]} ${esc(state.meta.stages[s.stage[k]].label)}</td>
      <td>${s.diagnosis[k] ? FAMILY_NAMES[s.diagnosis[k]] : "–"}</td>
    </tr>`);
  }
  box.innerHTML = `<div class="table-scroll"><table class="data-table">
    <caption>Les 12 derniers instantanés avant ${esc(F.dateTime(nowIso()))} ; émergences en dB, score d'anomalie positif = anormal</caption>
    <thead><tr><th>Instant</th><th class="num">RMS</th><th class="num">Médiane 1 h</th><th class="num">BPFO</th><th class="num">BPFI</th>
    <th class="num">2×BSF</th><th class="num">Anomalie</th><th>Alarme</th><th>Stade</th><th>Diagnostic</th></tr></thead>
    <tbody>${rows.join("")}</tbody></table></div>`;
}

/* ---------------- horloge et rejeu ---------------- */

function onClock() {
  const iso = nowIso();
  $("#clock-label").innerHTML = `<strong>${esc(F.fullDateTime(iso))}</strong><span>${F.duration(nowHours())} depuis le début de l'essai</span>`;
  $("#clock").setAttribute("aria-valuetext", F.fullDateTime(iso));
  charts.history.setNow(Math.max(0, assetIndex(state.asset)));
  updateFleet();
  renderMonitorHead();
  renderTable();
  if (state.view === "diagnosis") scheduleDiagnosis(state.playing ? 120 : 220);
  writeHash();
}

function setIdx(idx) {
  state.idx = Math.max(0, Math.min(state.test.timestamps.length - 1, idx));
  $("#clock").value = String(state.idx);
  onClock();
}

function play() {
  if (state.playing) { stop(); return; }
  const last = state.test.timestamps.length - 1;
  if (state.idx >= last) setIdx(0);
  state.playing = true;
  const btn = $("#play");
  btn.setAttribute("aria-pressed", "true");
  btn.setAttribute("aria-label", "Mettre le rejeu en pause");
  const step = Math.max(1, Math.round(state.test.timestamps.length / 900));
  state.timer = setInterval(() => {
    const next = Math.min(last, state.idx + step);
    setIdx(next);
    if (next >= last) stop();
  }, 45);
}

function stop() {
  if (!state.playing) return;
  clearInterval(state.timer);
  state.playing = false;
  const btn = $("#play");
  btn.setAttribute("aria-pressed", "false");
  btn.setAttribute("aria-label", "Rejouer l'essai");
  if (state.view === "diagnosis") scheduleDiagnosis(0);
}

/* ---------------- diagnostic ---------------- */

let diagTimer = null;
let diagBusy = false;
let diagAgain = false;

function scheduleDiagnosis(delay = 200) {
  clearTimeout(diagTimer);
  diagTimer = setTimeout(loadDiagnosis, delay);
}

async function loadDiagnosis() {
  if (diagBusy) { diagAgain = true; return; }
  const a = state.asset;
  const at = nowIso();
  const key = `${a}@${at}`;
  diagBusy = true;
  try {
    if (state.diagKey !== key) {
      if (!state.diag) $("#diagnosis-head").innerHTML = `<p class="loading">Analyse du bloc de signal brut…</p>`;
      const d = await api(`/api/assets/${encodeURIComponent(a)}/diagnosis?at=${encodeURIComponent(at)}`);
      state.diag = d;
      state.diagKey = key;
      renderDiagnosis();
    }
    if (!state.playing && state.reportKey !== key) await loadReport(a, at, key);
  } catch (err) {
    $("#diagnosis-head").innerHTML = `<div class="notice">Diagnostic indisponible : ${esc(err.message)}</div>`;
  } finally {
    diagBusy = false;
    if (diagAgain) { diagAgain = false; scheduleDiagnosis(0); }
  }
}

async function loadReport(a, at, key) {
  const box = $("#report-text");
  box.innerHTML = `<p class="loading">Rédaction du rapport…</p>`;
  const md = await api(`/api/assets/${encodeURIComponent(a)}/report?at=${encodeURIComponent(at)}`);
  state.reportText = md;
  state.reportKey = key;
  box.innerHTML = F.markdown(md);
}

function currentMethod() {
  return state.method && state.diag.methods[state.method] ? state.method : state.diag.chosen_method;
}

function renderDiagnosis() {
  const d = state.diag;
  const info = state.info.get(d.asset_id);
  const v = d.verdict;
  const m = currentMethod();
  const method = d.methods[m];
  const chosen = d.methods[d.chosen_method];
  const thr = d.threshold_db;

  $("#diagnosis-head").innerHTML = `
    <div>
      <p class="meta">${esc(info.name)}, instantané du ${esc(F.fullDateTime(d.snapshot))}</p>
      <div class="verdict-line">
        <h2>${esc(v.fault ? `${v.component} (${FAMILY_NAMES[v.fault]})` : "Aucun défaut de roulement identifié")}</h2>
        ${v.fault ? `<span class="key"><span class="sw block" style="--c:${familyColor(v.fault)}"></span>confiance ${esc(v.confidence)}</span>` : ""}
      </div>
    </div>
    <div></div>
    <p class="action">${esc(v.fault ? v.recommendation : "Aucune famille de défaut ne dépasse le seuil de décision ; la surveillance continue.")}</p>
    <dl class="facts">
      <div class="fact"><dt>Score retenu</dt><dd>${F.db(v.score_db)} <small>seuil ${F.num(thr, 1)} dB</small></dd></div>
      <div class="fact"><dt>Marge</dt><dd>${v.margin_db >= 0 ? "+" : ""}${F.db(v.margin_db)}</dd></div>
      <div class="fact"><dt>Méthode retenue</dt><dd>${esc(chosen.label)}</dd></div>
      <div class="fact"><dt>Bande démodulée</dt><dd>${F.num(chosen.band_hz[0] / 1000, 2)} à ${F.num(chosen.band_hz[1] / 1000, 2)} <small>kHz</small></dd></div>
      <div class="fact"><dt>Kurtosis du signal</dt><dd>${F.num(d.indicators.kurtosis, 2)} <small>3 pour un bruit gaussien</small></dd></div>
    </dl>`;

  for (const btn of $$(".segmented button")) {
    const key = btn.dataset.method;
    btn.setAttribute("aria-checked", key === m ? "true" : "false");
    btn.innerHTML = `${key === "kurtogram" ? "Kurtogramme" : "Blanchiment cepstral"}${key === d.chosen_method ? ' <span class="chosen">(retenue)</span>' : ""}`;
  }

  const focus = m === d.chosen_method && v.fault ? v.fault : method.best_family;
  charts.ses.render({ spectrum: d.spectra[m], method, focus, fr: d.shaft_speed_hz });
  $("#ses-caption").textContent =
    `${method.label}, bande ${F.num(method.band_hz[0], 0)} à ${F.num(method.band_hz[1], 0)} Hz ; famille la plus forte : ${FAMILY_NAMES[method.best_family]} à ${F.db(method.best_score_db)}. Les points marquent l'harmonique trouvée dans la tolérance de ±2 %.`;
  $("#ses-legend").innerHTML = FAMILY_KEYS.map((f) => {
    const fam = method.families[f];
    return `<li><span class="sw" style="--c:${familyColor(f)}"></span>${FAMILY_NAMES[f]} (${esc(famLabel(f).toLowerCase())}), ${F.hz(fam.fundamental_hz)} : ${F.db(fam.score_db)}</li>`;
  }).join("") + `<li><span class="sw thin"></span>Harmoniques de la rotation (${F.hz(d.shaft_speed_hz)})</li>`;

  charts.kurtogram.render({ kurtogram: d.kurtogram, fs: d.sampling_rate_hz });
  const b = d.kurtogram.best;
  $("#kurtogram-caption").textContent =
    `Kurtosis spectral par bande ; bande la plus impulsive encadrée : ${F.num(b.low / 1000, 2)} à ${F.num(b.high / 1000, 2)} kHz (kurtosis ${F.num(b.kurtosis, 2)}).`;
  $("#kurtogram-legend").innerHTML = `
    <div class="ramp-wrap">
      <div class="ramp" style="background:linear-gradient(90deg, ${RAMP[0]}, ${RAMP[1]})"></div>
      <div class="ramp-scale"><span>0</span><span>${F.num(Math.max(...d.kurtogram.levels.flatMap((l) => l.kurtosis)), 1)}</span></div>
    </div><span>kurtosis spectral</span>`;

  const waveFam = m === d.chosen_method && v.fault ? v.fault : null;
  const first = waveFam ? method.families[waveFam].harmonics[0] : null;
  const periodHz = first ? first.found_hz ?? first.expected_hz : null;
  charts.wave.render({
    view: d.waveform.views[m],
    fs: d.waveform.fs,
    periodMs: periodHz ? 1000 / periodHz : 0,
    color: waveFam ? familyColor(waveFam) : null,
  });
  const bandText = m === "cpw"
    ? "après blanchiment cepstral (toute la bande)"
    : `dans la bande ${F.num(method.band_hz[0] / 1000, 2)} à ${F.num(method.band_hz[1] / 1000, 2)} kHz`;
  $("#wave-caption").textContent =
    `Les ${F.num(d.waveform.duration_s * 1000, 0)} premières millisecondes du bloc, ${bandText} : signal filtré (gris) et son enveloppe (clair).`
    + (periodHz ? ` Repères espacés d'une période de ${FAMILY_NAMES[waveFam]} mesurée (${F.num(1000 / periodHz, 2)} ms, soit ${F.hz(periodHz)}).` : " Aucun défaut annoncé : pas de repères de période.");

  renderEvidence(d, m);
}

function meter(score, thr, color) {
  const full = thr * 2;
  const k = Math.max(0, Math.min(1, score / full));
  return `<span class="meter"><span class="bar"><span class="fill" style="width:${(k * 100).toFixed(1)}%;--c:${color}"></span><span class="mark" style="left:calc(50% - 1px)"></span></span>${F.db(score)}</span>`;
}

function renderEvidence(d, m) {
  const thr = d.threshold_db;
  const methods = ["kurtogram", "cpw"];
  const names = { kurtogram: "Kurtogramme", cpw: "Blanchiment cepstral" };
  const famRows = FAMILY_KEYS.map((f) => `<tr${d.verdict.fault === f ? ' class="hl"' : ""}>
      <td><span class="swatch" style="--c:${familyColor(f)}"></span>${FAMILY_NAMES[f]} <span class="muted">${esc(famLabel(f).toLowerCase())}</span></td>
      ${methods.map((k) => `<td>${meter(d.methods[k].families[f].score_db, thr, familyColor(f))}</td>`).join("")}
    </tr>`).join("");
  const method = d.methods[m];
  const fam = d.verdict.fault && m === d.chosen_method ? d.verdict.fault : method.best_family;
  const harm = method.families[fam].harmonics.map((hm) => `<tr>
      <td>${hm.harmonic}</td><td class="num">${F.num(hm.expected_hz, 1)}</td>
      <td class="num">${hm.found_hz === null ? "–" : F.num(hm.found_hz, 1)}</td>
      <td class="num">${F.num(hm.snr_db, 1)}</td></tr>`).join("");
  let side = "";
  const sb = d.evidence?.sidebands;
  if (sb) {
    side = `<p class="section-note">Bandes latérales à ±${F.hz(sb.spacing_hz)} autour de la fondamentale : ${F.db(sb.inferieure.snr_db)} et ${F.db(sb.superieure.snr_db)}. Elles signent la modulation attendue (rotation de la bague intérieure, ou de la cage pour une bille).</p>`;
  }
  $("#evidence-panel").innerHTML = `<div class="evidence">
      <h3>Preuves</h3>
      <p>Émergence de chaque harmonique au-dessus du bruit local (médiane d'un anneau de ±0,4 f₀). Une famille est annoncée quand la moyenne de ses deux meilleures harmoniques dépasse ${F.num(thr, 1)} dB ; le trait vertical des jauges marque ce seuil.</p>
      <table class="data-table">
        <thead><tr><th>Famille</th>${methods.map((k) => `<th>${names[k]}${k === d.chosen_method ? " (retenue)" : ""}</th>`).join("")}</tr></thead>
        <tbody>${famRows}</tbody>
      </table>
      <h4>Harmoniques de ${FAMILY_NAMES[fam]}, ${names[m].toLowerCase()}</h4>
      <table class="data-table">
        <thead><tr><th>Rang</th><th class="num">Attendue (Hz)</th><th class="num">Trouvée (Hz)</th><th class="num">Émergence (dB)</th></tr></thead>
        <tbody>${harm}</tbody>
      </table>
      ${side}
    </div>`;
}

function downloadReport() {
  if (!state.reportText) return;
  const blob = new Blob([state.reportText], { type: "text/markdown;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `rapport-${state.asset}-${(state.diag?.snapshot || nowIso()).replaceAll(":", "-")}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/* ---------------- validation ---------------- */

async function loadValidation() {
  const root = $("#validation-root");
  if (state.validation) return;
  root.innerHTML = `<p class="loading">Chargement des résultats…</p>`;
  try {
    state.validation = await api("/api/validation");
    renderValidation();
  } catch (err) {
    root.innerHTML = `<div class="notice">Résultats indisponibles : ${esc(err.message)}</div>`;
  }
}

const CLASS_NAMES = { N: "Sain", IR: "Bague intérieure", B: "Bille", OR: "Bague extérieure" };
const PRED_NAMES = { None: "aucun", BPFI: "BPFI", BSF: "2×BSF", BPFO: "BPFO" };
const EXPECTED = { N: "None", IR: "BPFI", B: "BSF", OR: "BPFO" };

function matrix(conf, title) {
  const cols = ["None", "BPFI", "BSF", "BPFO"];
  const body = Object.keys(CLASS_NAMES).map((cls) => {
    const row = conf[cls];
    const total = cols.reduce((a, c) => a + (row[c] || 0), 0) || 1;
    return `<tr><th class="row" scope="row">${CLASS_NAMES[cls]}</th>${cols.map((c) => {
      const v = row[c] || 0;
      const k = v / total;
      const diag = EXPECTED[cls] === c;
      return `<td class="${diag ? "diag" : ""}" style="background:${k ? `color-mix(in srgb, #c2ccd6 ${Math.round(8 + k * 52)}%, #1d242b)` : "#1d242b"};color:${k > 0.55 ? "#0f1317" : "var(--ink)"}">${v}<span style="color:inherit;opacity:.75">${F.pct(k)}</span></td>`;
    }).join("")}</tr>`;
  }).join("");
  return `<div>
    <h4>${esc(title)}</h4>
    <p class="matrix-axis">Lignes : défaut réel ; colonnes : défaut annoncé</p>
    <table class="matrix"><thead><tr><th></th>${cols.map((c) => `<th scope="col">${PRED_NAMES[c]}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table>
  </div>`;
}

function renderValidation() {
  const { cwru, ims, calibration } = state.validation;
  const parts = [];
  const thr = state.meta.threshold_db;
  if (calibration) {
    const n = calibration.n_per_config * calibration.configs.length;
    parts.push(`<p class="lead">Le seuil de décision de <strong>${F.num(thr, 1)} dB</strong> a été fixé sur ${F.num(n, 0)} signaux sains simulés (99ᵉ centile, soit environ ${F.pct(calibration.target_false_alarm)} de fausses alarmes visées), avant tout passage sur des données réelles, puis gelé. Les deux bancs publics ci-dessous ont servi à mesurer, pas à régler.</p>`);
  }
  if (cwru) {
    const w = cwru.windows_1s;
    const r = cwru.records;
    const misses = cwru.rows.filter((row) => row.fault !== "N" && row.predicted !== row.expected);
    parts.push(`<section class="panel">
      <h2>Banc CWRU : défauts calibrés</h2>
      <p class="section-note">${esc(cwru.dataset)} ; ${r.N.n + r.faults.n} enregistrements découpés en fenêtres de 1 s. Le diagnostic doit nommer la bonne famille, pas seulement détecter.</p>
      <div class="figures">
        <div class="figure"><strong>${w.N.correct}/${w.N.n}</strong><span>fenêtres saines sans fausse alarme</span></div>
        <div class="figure"><strong>${w.faults.correct}/${w.faults.n}</strong><span>fenêtres de défaut bien nommées</span></div>
        <div class="figure"><strong>${F.pct(w.faults.correct / w.faults.detected, 1)}</strong><span>des défauts annoncés sont les bons</span></div>
        <div class="figure"><strong>${r.faults.correct}/${r.faults.n}</strong><span>enregistrements de défaut bien nommés</span></div>
      </div>
      <div class="matrix-wrap">
        ${matrix(cwru.confusion_windows_1s, "Fenêtres de 1 s")}
        ${matrix(cwru.confusion_records, "Enregistrements complets")}
      </div>
      <p class="section-note" style="margin-top:14px">Les défauts de bille restent le point faible (${r.B.correct}/${r.B.n} enregistrements) : leur signature à 2×BSF est faible et modulée par la cage, un constat partagé par les études de référence sur ce banc.</p>
      <details class="table-view"><summary>Enregistrements mal classés (${misses.length})</summary>
        <div class="table-scroll"><table class="data-table">
          <thead><tr><th>Enregistrement</th><th>Défaut réel</th><th>Annoncé</th><th class="num">Score (dB)</th><th class="num">Vitesse (tr/min)</th></tr></thead>
          <tbody>${misses.map((row) => `<tr><td>${esc(row.name)}</td><td>${CLASS_NAMES[row.fault]}</td><td>${PRED_NAMES[row.predicted ?? "None"]}</td><td class="num">${F.num(row.score_db, 1)}</td><td class="num">${F.num(row.rpm, 0)}</td></tr>`).join("")}</tbody>
        </table></div>
      </details>
    </section>`);
  }
  if (ims) {
    const before = (h) => (h === null || h === undefined ? "–" : `${F.duration(h)} avant`);
    const rows = ims.assets.map((a) => {
      let note;
      if (a.outcome) {
        note = a.diagnosis_correct
          ? `${FAMILY_NAMES[a.outcome]} identifié ${F.duration(a.first_diagnosis_h_before_end)} avant la fin`
          : "défaut non identifié";
      } else if (a.first_alarm_h_before_end !== null && a.first_alarm_h_before_end <= 24) {
        note = "alarme dans les dernières heures, probablement la diaphonie du palier défaillant";
      } else if (a.alarm_onsets_before_final_24h > 0) {
        note = `${a.alarm_onsets_before_final_24h} épisodes d'alarme isolés après des redémarrages, aucun défaut confirmé`;
      } else {
        note = "aucune alarme";
      }
      if (a.outcome && a.alarm_onsets_before_final_24h > 5) note += ` ; ${a.alarm_onsets_before_final_24h} épisodes d'alarme de niveau 1 auparavant (redémarrages du banc)`;
      const name = a.asset_id.replace(/^ims(\d)-p(\d)$/, "Essai $1, palier $2");
      return `<tr>
        <td>${esc(name)}</td>
        <td>${a.outcome ? `${famLabel(a.outcome)} (${FAMILY_NAMES[a.outcome]})` : '<span class="muted">sain en fin d\'essai</span>'}</td>
        <td class="num">${F.duration(a.duration_h)}</td>
        <td class="num">${before(a.first_alarm_h_before_end)}</td>
        <td class="num">${a.first_diagnosis ? `${FAMILY_NAMES[a.first_diagnosis]}, ${before(a.first_diagnosis_h_before_end)}` : "–"}</td>
        <td class="num">${before(a.stage_reached_h_before_end["3"])}</td>
        <td class="num">${before(a.stage_reached_h_before_end["4"])}</td>
        <td>${esc(note)}</td></tr>`;
    }).join("");
    parts.push(`<section class="panel">
      <h2>Banc IMS : essais de vie jusqu'à la ruine</h2>
      <p class="section-note">${esc(ims.dataset)}. Chaque roulement est suivi comme une machine en service : Isolation Forest entraîné sur ses ${F.num(ims.baseline_hours, 0)} premières heures, alarme confirmée à 3 instantanés sur 4, puis diagnostic d'enveloppe confirmé. Les durées sont comptées avant la fin de l'essai.</p>
      <div class="table-scroll"><table class="data-table">
        <thead><tr><th>Palier</th><th>État constaté en fin d'essai</th><th class="num">Durée suivie</th><th class="num">Première alarme</th><th class="num">Premier diagnostic</th><th class="num">Stade 3</th><th class="num">Stade 4</th><th>Lecture</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
    </section>`);
    const rul = ims.rul_experiment;
    if (rul) {
      parts.push(`<section class="panel">
        <h2>Pourquoi pas de durée de vie résiduelle en heures</h2>
        <p class="section-note">Sur ${esc(rul.asset_id.replace(/^ims(\d)-p(\d)$/, "le palier $2 de l'essai $1"))}, on a projeté le niveau global jusqu'au seuil de danger à plusieurs instants avant son franchissement réel, avec deux fenêtres d'ajustement exponentiel. Erreur absolue médiane : <strong>${F.duration(rul.median_abs_error_h)}</strong> ; ${F.pct(rul.share_without_estimate)} des instants sans estimation exploitable. Le défaut se lisse puis repart : un chiffre en heures donnerait une fausse précision à un technicien. La console et le serveur MCP raisonnent donc en stades et en fenêtres d'intervention.</p>
        <div class="table-scroll"><table class="data-table">
          <thead><tr><th class="num">Instant (h avant le danger)</th><th>Ajustement</th><th class="num">Estimation</th><th class="num">Intervalle 10 à 90 %</th><th class="num">Erreur</th></tr></thead>
          <tbody>${rul.rows.map((row) => `<tr>
            <td class="num">${F.num(row.hours_before_danger, 0)} h</td><td>${esc(row.fit)}</td>
            <td class="num">${row.predicted_h === null ? '<span class="muted">non exploitable</span>' : F.duration(row.predicted_h)}</td>
            <td class="num">${row.low_h === null ? "–" : `${F.duration(row.low_h)} à ${F.duration(row.high_h)}`}</td>
            <td class="num">${row.error_h === null ? "–" : `${row.error_h > 0 ? "+" : ""}${F.num(row.error_h, 1)} h`}</td></tr>`).join("")}</tbody>
        </table></div>
      </section>`);
    }
  }
  if (calibration) {
    parts.push(`<section class="panel">
      <h2>Calibration du seuil sur signaux sains</h2>
      <p class="section-note">${F.num(calibration.n_per_config, 0)} signaux sains simulés par configuration (bruit, résonances, harmoniques de rotation, sans défaut). Le seuil global est le 99ᵉ centile de l'ensemble (${F.db(calibration.quantile_db, 2)}), arrondi à ${F.num(calibration.threshold_db, 1)} dB.</p>
      <div class="table-scroll"><table class="data-table">
        <thead><tr><th>Roulement</th><th class="num">Échantillonnage</th><th class="num">Durée</th><th class="num">Médiane</th><th class="num">99ᵉ centile</th><th class="num">Maximum</th></tr></thead>
        <tbody>${calibration.configs.map((c) => `<tr><td>${esc(c.bearing)}</td><td class="num">${F.num(c.fs_hz / 1000, 1)} kHz</td><td class="num">${F.num(c.duration_s, 0)} s</td>
          <td class="num">${F.db(c.p50_db)}</td><td class="num">${F.db(c.p99_db)}</td><td class="num">${F.db(c.max_db)}</td></tr>`).join("")}</tbody>
      </table></div>
    </section>`);
  }
  parts.push(`<section class="credits">
    <p>Données : Case Western Reserve University Bearing Data Center (enregistrements téléchargés depuis le site de l'université, non redistribués ici) ; NASA Prognostics Data Repository, IMS Bearing Data : J. Lee, H. Qiu, G. Yu, J. Lin et Rexnord Technical Services, IMS, University of Cincinnati (2007). Aucune donnée industrielle d'OCP n'est utilisée.</p>
  </section>`);
  $("#validation-root").innerHTML = `<div class="validation">${parts.join("")}</div>`;
}

/* ---------------- outils MCP ---------------- */

const DEMO_FILE = { path: "demo/bpfo_6205_12k.csv", sampling_rate_hz: 12000, rpm: 1797, bearing: "SKF 6205-2RS", units: "m/s2" };

async function loadTools() {
  if (state.tools) return;
  const list = $("#mcp-tools");
  list.innerHTML = `<li class="loading">Ouverture de la session MCP…</li>`;
  try {
    state.tools = await api("/api/mcp/tools");
  } catch (err) {
    list.innerHTML = "";
    $("#mcp-detail").innerHTML = `<div class="notice">Serveur MCP indisponible : ${esc(err.message)}. Lancer la console sans la variable VIBRO_NO_MCP.</div>`;
    return;
  }
  list.innerHTML = state.tools.map((t) => `<li><button type="button" data-tool="${esc(t.name)}">
      <span class="tool-name">${esc(t.name)}</span>
      <span class="tool-desc">${esc((t.description || "").split(/\n\s*\n/)[0].replace(/\s+/g, " "))}</span></button></li>`).join("");
  selectTool(state.tools.find((t) => t.name === "diagnose_bearing")?.name ?? state.tools[0].name);
}

function defaultValue(name, schema) {
  const preset = {
    asset_id: state.asset,
    at: nowIso(),
    bearing: "Rexnord ZA-2115",
    rpm: 2000,
    indicator: "rms",
    max_points: 60,
  };
  if (state.tool === "analyze_signal_file" && name in DEMO_FILE) return DEMO_FILE[name];
  if (name in preset) return preset[name];
  return schema.default ?? "";
}

function fieldType(schema) {
  if (schema.type) return schema.type;
  const t = (schema.anyOf || []).map((s) => s.type).find((x) => x && x !== "null");
  return t || "string";
}

function fieldEnum(schema) {
  return schema.enum || (schema.anyOf || []).find((s) => s.enum)?.enum || null;
}

function selectTool(name) {
  state.tool = name;
  for (const b of $$("#mcp-tools button")) b.setAttribute("aria-current", b.dataset.tool === name ? "true" : "false");
  const tool = state.tools.find((t) => t.name === name);
  const props = tool.input_schema?.properties || {};
  const required = new Set(tool.input_schema?.required || []);
  const fields = Object.entries(props).map(([key, schema]) => {
    const type = fieldType(schema);
    const val = defaultValue(key, schema);
    const optional = !required.has(key);
    const choices = fieldEnum(schema);
    let input;
    if (choices) {
      const opts = (optional ? ['<option value="">(aucune)</option>'] : [])
        .concat(choices.map((c) => `<option value="${esc(c)}"${String(val) === String(c) ? " selected" : ""}>${esc(c)}</option>`));
      input = `<select id="f-${key}" name="${key}">${opts.join("")}</select>`;
    } else if (type === "boolean") {
      input = `<select id="f-${key}" name="${key}"><option value="true"${val === true ? " selected" : ""}>oui</option><option value="false"${val === false ? " selected" : ""}>non</option></select>`;
    } else {
      input = `<input id="f-${key}" name="${key}" ${type === "number" || type === "integer" ? `type="number" step="${type === "integer" ? 1 : "any"}"` : 'type="text"'} value="${esc(val ?? "")}" autocomplete="off">`;
    }
    return `<div class="field">
        <label for="f-${key}"><code>${esc(key)}</code>${optional ? ' <span class="hint">facultatif</span>' : ""}</label>
        ${input}
        ${schema.description ? `<span class="hint">${esc(schema.description)}</span>` : ""}
      </div>`;
  }).join("");
  $("#mcp-detail").innerHTML = `
    <h3 style="font-family:var(--code);font-size:15px">${esc(tool.name)}</h3>
    <div class="report" style="max-height:none;margin-top:6px">${F.markdown(tool.description || "")}</div>
    <form class="tool-form" id="tool-form">${fields || '<p class="hint">Aucun paramètre.</p>'}
      <div><button type="submit" class="btn primary">Appeler l'outil</button></div>
    </form>
    <div id="tool-result"></div>
    <div class="config-snippet">
      <h4>Brancher le serveur sur Claude Desktop</h4>
      <p>Ajouter ce bloc à claude_desktop_config.json, en adaptant les chemins du dépôt et des données :</p>
      <pre class="code">${esc(JSON.stringify({ mcpServers: { vibro: { command: "C:/chemin/vers/Maintenance-pr-dictive-IA/.venv/Scripts/python.exe", args: ["-m", "vibro.mcp_server"], env: { VIBRO_DATA: "C:/chemin/vers/Maintenance-pr-dictive-IA/data" } } } }, null, 2))}</pre>
    </div>`;
  $("#tool-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    callTool(tool, props, required);
  });
}

async function callTool(tool, props, required) {
  const args = {};
  for (const [key, schema] of Object.entries(props)) {
    const node = $(`#f-${CSS.escape(key)}`);
    const raw = node.value.trim();
    const type = fieldType(schema);
    if (!raw && !required.has(key)) continue;
    if (type === "number") args[key] = Number(raw.replace(",", "."));
    else if (type === "integer") args[key] = parseInt(raw, 10);
    else if (type === "boolean") args[key] = raw === "true";
    else args[key] = raw;
  }
  const box = $("#tool-result");
  const request = { jsonrpc: "2.0", method: "tools/call", params: { name: tool.name, arguments: args } };
  box.innerHTML = `<div class="result-head"><h4>Requête MCP</h4><span>JSON-RPC sur stdio</span></div>
    <pre class="code">${esc(JSON.stringify(request, null, 2))}</pre><p class="loading" style="margin-top:10px">Appel en cours…</p>`;
  const t0 = performance.now();
  try {
    const res = await api("/api/mcp/call", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: tool.name, arguments: args }),
    });
    const ms = Math.round(performance.now() - t0);
    let body;
    if (res.is_error) {
      body = `<p class="error-text">${esc(res.text.join("\n") || "erreur")}</p>`;
    } else if (res.structured) {
      body = `<pre class="code">${esc(JSON.stringify(res.structured, null, 2))}</pre>`;
    } else {
      body = `<div class="report panel" style="max-height:420px">${F.markdown(res.text.join("\n"))}</div>`;
    }
    box.innerHTML = `<div class="result-head"><h4>Requête MCP</h4><span>JSON-RPC sur stdio</span></div>
      <pre class="code">${esc(JSON.stringify(request, null, 2))}</pre>
      <div class="result-head"><h4>${res.is_error ? "Erreur renvoyée par l'outil" : "Résultat"}</h4><span>${ms} ms</span></div>${body}`;
  } catch (err) {
    box.innerHTML = `<p class="error-text">${esc(err.message)}</p>`;
  }
}

/* ---------------- vues ---------------- */

function setView(view, focus = true) {
  state.view = view;
  for (const tab of $$(".tabs [role=tab]")) {
    const on = tab.dataset.view === view;
    tab.setAttribute("aria-selected", on ? "true" : "false");
    tab.tabIndex = on ? 0 : -1;
    if (on && focus) tab.focus();
  }
  for (const v of ["monitor", "diagnosis", "validation", "mcp"]) $(`#view-${v}`).hidden = v !== view;
  tip.hide();
  if (view === "monitor") {
    charts.history.redraw();
    charts.history.setNow(Math.max(0, assetIndex(state.asset)));
  }
  if (view === "diagnosis") {
    if (state.diag) renderDiagnosis();
    scheduleDiagnosis(0);
  }
  if (view === "validation") loadValidation();
  if (view === "mcp") loadTools();
  writeHash();
}

function selectAsset(a) {
  if (a === state.asset) return;
  state.asset = a;
  state.diagKey = "";
  renderAsset();
  if (state.view === "diagnosis") scheduleDiagnosis(0);
  writeHash();
}

function bindEvents() {
  $("#test-select").addEventListener("change", (ev) => selectTest(Number(ev.target.value)));
  $("#clock").addEventListener("input", (ev) => {
    stop();
    setIdx(Number(ev.target.value));
  });
  $("#play").addEventListener("click", play);
  $("#fleet-list").addEventListener("click", (ev) => {
    const btn = ev.target.closest(".fleet-item");
    if (btn) selectAsset(btn.dataset.asset);
  });
  const tabs = $$(".tabs [role=tab]");
  for (const tab of tabs) {
    tab.addEventListener("click", () => setView(tab.dataset.view));
    tab.addEventListener("keydown", (ev) => {
      const k = tabs.indexOf(tab);
      if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
        ev.preventDefault();
        const next = tabs[(k + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
        setView(next.dataset.view);
      }
    });
  }
  for (const btn of $$(".segmented button")) {
    btn.addEventListener("click", () => {
      state.method = btn.dataset.method;
      if (state.diag) renderDiagnosis();
      writeHash();
    });
  }
  $("#report-download").addEventListener("click", downloadReport);
  $("#mcp-tools").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button[data-tool]");
    if (btn) selectTool(btn.dataset.tool);
  });
  $("#monitor-table").closest("details").addEventListener("toggle", renderTable);
  document.addEventListener("keydown", (ev) => {
    if (ev.target.closest("input, select, textarea")) return;
    if (ev.key === " " && !ev.target.closest("button")) {
      ev.preventDefault();
      play();
    }
  });

  let resizeTimer = null;
  const ro = new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (!state.ready) return;
      drawStrip();
      for (const a of state.test.assets) state.sparks.get(a)?.redraw(nowHours());
      if (state.view === "monitor") {
        charts.history.redraw();
        charts.history.setNow(Math.max(0, assetIndex(state.asset)));
      }
      if (state.view === "diagnosis") {
        charts.ses.redraw();
        charts.kurtogram.redraw();
        charts.wave.redraw();
      }
    }, 120);
  });
  ro.observe($("main"));
  ro.observe($(".fleet"));
}

boot();
