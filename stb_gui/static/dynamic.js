// Time-history response window: settings, summary and history chart.
// The deformed shape is played in the main window (viewer.js, __stbResponseOverlay).

import {
  chartPalette, dockNote, dockSelect, followHostTheme, hostWindow, openChartDock,
} from "./pane_host.js";

const params = new URLSearchParams(window.location.search);
let modelPath = params.get("path") || "";

const $ = (id) => document.getElementById(id);
// The chart is drawn under the 3D view of the main window.
const dock = openChartDock(() => drawChart());
const el = {
  path: $("dyPath"),
  btnRun: $("btnDyRun"),
  btnSave: $("btnDySave"),
  wave: [$("dyWaveX"), $("dyWaveY"), $("dyWaveZ")],
  scaleIn: [$("dyScaleX"), $("dyScaleY"), $("dyScaleZ")],
  dampType: $("dyDampType"),
  h1: $("dyH1"),
  h1Label: $("dyH1Label"),
  mode1: $("dyMode1"),
  rayleigh: $("dyRayleigh"),
  h2: $("dyH2"),
  mode2: $("dyMode2"),
  dt: $("dyDt"),
  duration: $("dyDuration"),
  node: $("dyNode"),
  staticLc: $("dyStatic"),
  force: $("dyForce"),
  forceMode: $("dyForceMode"),
  forceSize: $("dyForceSize"),
  forceValues: $("dyForceValues"),
  forceNote: $("dyForceNote"),
  btnPlay: $("btnDyPlay"),
  time: $("dyTime"),
  timeLabel: $("dyTimeLabel"),
  speed: $("dySpeed"),
  factor: $("dyFactor"),
  status: $("dyStatus"),
  hint: $("dyHint"),
  warnings: $("dyWarnings"),
  summary: $("dySummary"),
  nonlinear: $("dyNonlinear"),
  springNote: $("dySpringNote"),
  linear: $("dyLinear"),
  pdelta: $("dyPdelta"),
  kdamp: $("dyKdamp"),
  markers: $("dyMarkers"),
  series: dockSelect(dock, "グラフ"),
  chartPeak: dockNote(dock),
  chart: dock.canvas,
  table: $("dyTable"),
};

let view = null;        // last /api/dynamic response
let seriesList = [];    // [{ label, unit, values }]
let cursorTime = 0;
// Forces of every frame, per component, as fetched for the diagram over time.
const forceFrames = new Map();
let forceRequest = 0;

function guiApiOrigin() {
  if (window.__stbGuiOrigin && window.__stbGuiOrigin !== "null") return window.__stbGuiOrigin;
  const host = hostWindow();
  try {
    if (host && host.__stbGuiOrigin) return host.__stbGuiOrigin;
  } catch (_) {
    /* cross-origin */
  }
  const origin = window.location.origin;
  return origin && origin !== "null" ? origin : "";
}

function guiApiUrl(path) {
  const origin = guiApiOrigin();
  if (!origin) throw new Error("GUI API の接続先を特定できません。");
  return origin + path;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setStatus(text, isError) {
  el.status.textContent = text;
  el.status.classList.toggle("error", !!isError);
  el.status.hidden = !text;
}

function fmt(value, places) {
  return Number.isFinite(value) ? value.toFixed(places) : "—";
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail || detail;
    } catch (_) {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.json();
}

// ---------------------------------------------------------------- main view

function mainOverlay() {
  try {
    const o = hostWindow();
    if (o && o.__stbResponseOverlay) return o.__stbResponseOverlay;
  } catch (_) {
    /* cross-origin */
  }
  return null;
}

function callMain(fn) {
  const overlay = mainOverlay();
  el.hint.textContent = overlay
    ? "グラフをクリックすると、その時刻に移ります。"
    : "メイン画面が見つからないため、変形は表示できません（グラフと表は使えます）。";
  if (!overlay) return null;
  try {
    return fn(overlay);
  } catch (ex) {
    console.error(ex);
    return null;
  }
}

function decodeFrames(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Float32Array(bytes.buffer);
}

function staticLabel() {
  const cases = (view && view.forces.static_load_cases) || [];
  return cases.map((c) => "LC " + c.load_case + (c.factor === 1 ? "" : " x " + c.factor)).join(" + ");
}

function forceOptions() {
  const size = Number(el.forceSize.value);
  return {
    component: el.force.value,
    mode: el.forceMode.value,
    size: Number.isFinite(size) && size > 0 ? size : 1,
    values: el.forceValues.checked,
  };
}

// Yielded springs, drawn as circles in the main window from the frame in
// which each of them first passed a point of its skeleton.
function markerList() {
  if (!view || !el.markers.checked) return [];
  return (view.springs || []).map((s) => ({ at: s.at, events: s.events }));
}

function showInMain() {
  const frames = decodeFrames(view.frames_b64);
  callMain((overlay) => overlay.show(modelPath, {
    nodes: view.nodes,
    elements: view.elements,
    shellEdges: view.shell_edges || [],
    frameTimes: view.frame_times,
    frames: frames,
    maxDisp: view.max_disp_m,
    label: view.waves.map((w) => w.dir + ": " + w.name).join(", "),
    forceEnv: decodeFrames(view.forces.envelope_b64),
    forceStat: view.forces.static_b64 ? decodeFrames(view.forces.static_b64) : null,
    forceStatLabel: staticLabel(),
    markers: markerList(),
  }, { factor: typedFactor(), speed: Number(el.speed.value), force: forceOptions() }));
  applyForce();
  // Nothing typed: show the magnification the main window chose.
  if (!typedFactor()) {
    const state = callMain((overlay) => overlay.state());
    if (state) el.factor.value = String(Number(state.factor.toPrecision(3)));
  }
}

// Sends the force diagram settings to the main window. The diagram over time
// needs the forces of every frame for the component: fetched once, then kept.
async function applyForce() {
  if (!view) return;
  const opts = forceOptions();
  const request = ++forceRequest;
  let note = "";
  if (opts.component && opts.mode === "time") {
    if (!view.forces.frames) {
      note = "モデルが大きいため、時刻ごとの値は保持していません。包絡を表示します。";
      opts.mode = "envelope";
    } else if (!forceFrames.has(opts.component)) {
      el.forceNote.textContent = "読み込み中…";
      try {
        const res = await fetch(guiApiUrl("/api/dynamic/forces?key=" + encodeURIComponent(view.key) +
          "&component=" + encodeURIComponent(opts.component)));
        if (!res.ok) throw new Error("結果が残っていません。もう一度「解析」を押してください。");
        forceFrames.set(opts.component, new Float32Array(await res.arrayBuffer()));
      } catch (ex) {
        if (request !== forceRequest) return;
        el.forceNote.textContent = "エラー: " + ex.message;
        return;
      }
      if (request !== forceRequest || !view) return;
    }
  }
  if (opts.component && opts.mode === "time") {
    callMain((overlay) => overlay.setForceFrames(opts.component, forceFrames.get(opts.component)));
  }
  callMain((overlay) => overlay.set({ force: opts }));
  if (!note && opts.component) {
    const state = callMain((overlay) => overlay.state());
    const unit = opts.component[0] === "M" ? "kNm" : "kN";
    const what = staticLabel() ? staticLabel() + " ＋ 地震動" : "地震動による分のみ";
    note = state && state.force
      ? what + "、最大 " + fmt(state.force.peak, 1) + " " + unit
      : "この成分の部材力はありません。";
  }
  el.forceNote.textContent = note;
  el.forceValues.disabled = !opts.component || opts.mode === "time";
}

// Magnification typed in the box; 0 when it is empty or not a positive number.
function typedFactor() {
  const v = Number(el.factor.value);
  return el.factor.value.trim() !== "" && Number.isFinite(v) && v > 0 ? v : 0;
}

function clearMain() {
  const overlay = mainOverlay();
  if (!overlay) return;
  try {
    overlay.clear();
  } catch (_) {
    /* main window is closing */
  }
}

function setPlaying(playing) {
  // Replaying from the end starts over.
  let time = null;
  if (playing && view && cursorTime >= view.duration - 1e-9) time = 0;
  callMain((overlay) => overlay.set(time == null ? { playing: playing } : { playing: playing, time: time }));
  el.btnPlay.textContent = playing ? "❚❚ 停止" : "▶ 再生";
  el.btnPlay.dataset.playing = playing ? "1" : "";
}

function seek(time) {
  if (!view) return;
  cursorTime = Math.min(Math.max(time, 0), view.duration);
  callMain((overlay) => overlay.set({ time: cursorTime }));
  syncCursor();
}

function syncCursor() {
  el.time.value = String(cursorTime);
  el.timeLabel.textContent = fmt(cursorTime, 2) + " s";
  drawChart();
}

// Follow the animation that runs in the main window.
function pollMain() {
  if (!view) return;
  const state = callMain((overlay) => overlay.state());
  if (!state) return;
  if (el.btnPlay.dataset.playing && !state.playing) {
    el.btnPlay.textContent = "▶ 再生";
    el.btnPlay.dataset.playing = "";
  }
  if (Math.abs(state.time - cursorTime) > 1e-6) {
    cursorTime = state.time;
    syncCursor();
  }
}

// ---------------------------------------------------------------- chart

function buildSeries() {
  seriesList = [];
  for (const d of Object.keys(view.node_disp_m)) {
    if (!view.directions.includes(d)) continue;
    seriesList.push({
      label: "節点 " + view.node + " の変位 " + d,
      unit: "mm",
      values: view.node_disp_m[d].map((v) => v * 1000),
      places: 2,
    });
  }
  for (const d of Object.keys(view.base_shear_kn)) {
    seriesList.push({ label: "ベースシア " + d, unit: "kN", values: view.base_shear_kn[d], places: 1 });
  }
  for (const d of Object.keys(view.node_acc)) {
    if (!view.directions.includes(d)) continue;
    seriesList.push({
      label: "節点 " + view.node + " の絶対加速度 " + d,
      unit: "m/s²",
      values: view.node_acc[d],
      places: 3,
    });
  }
  for (const d of Object.keys(view.ground_acc)) {
    seriesList.push({ label: "地動加速度 " + d, unit: "m/s²", values: view.ground_acc[d], places: 3 });
  }
  // Hysteresis loops of the nonlinear springs: force against deformation.
  if (view.spring_hist) {
    const n = view.spring_hist.count;
    const def = decodeFrames(view.spring_hist.def_b64);
    const force = decodeFrames(view.spring_hist.force_b64);
    const steps = view.times.length;
    view.springs.forEach((s) => {
      if (s.hist == null) return;
      const xs = new Float32Array(steps);
      const ys = new Float32Array(steps);
      for (let k = 0; k < steps; k++) {
        xs[k] = def[k * n + s.hist];
        ys[k] = force[k * n + s.hist];
      }
      seriesList.push({
        label: "履歴: " + springName(s), loop: true, x: xs, values: ys,
        unit: s.force_unit, xUnit: s.def_unit, places: 1,
      });
    });
  }
  const keep = el.series.value;
  el.series.innerHTML = seriesList
    .map((s, i) => '<option value="' + i + '">' + escapeHtml(s.label) + "</option>")
    .join("");
  if (keep && Number(keep) < seriesList.length) el.series.value = keep;
}

function springName(s) {
  if (s.kind === "WALL") return "壁 " + s.id;
  if (s.kind === "AXIAL") return "要素 " + s.id + " 軸" + (s.wall != null ? "（壁 " + s.wall + "）" : "");
  return "要素 " + s.id + " " + s.comp;
}

// A hysteresis loop: force against deformation, with the point of the cursor time.
function drawLoop(g, s, w, h) {
  const left = 60, right = 14, top = 10, bottom = 30;
  const pw = w - left - right;
  const ph = h - top - bottom;
  // The deformation axis covers what was reached (a hinge often turns one
  // way only); the force axis is symmetric about zero.
  let x0 = 0, x1 = 0, yp = 0;
  for (let i = 0; i < s.values.length; i++) {
    x0 = Math.min(x0, s.x[i]);
    x1 = Math.max(x1, s.x[i]);
    yp = Math.max(yp, Math.abs(s.values[i]));
  }
  // A hinge at a rigid end turns one way only; what is left on the other side is round-off.
  if (-x0 < 1e-6 * x1) x0 = 0;
  if (x1 < -1e-6 * x0) x1 = 0;
  const pad = (x1 - x0) * 0.05 || 1;
  const yr = yp > 0 ? yp * 1.1 : 1;
  const x = (v) => left + ((v - (x0 - pad)) / (x1 - x0 + 2 * pad)) * pw;
  const y = (v) => top + ph / 2 - (v / yr) * (ph / 2);
  const pal = chartPalette();
  const sig = (v) => (Math.abs(v) >= 100 ? v.toFixed(0) : Number(v.toPrecision(3)).toString());
  g.font = "11px system-ui, sans-serif";
  g.fillStyle = pal.text;
  g.strokeStyle = pal.grid;
  g.lineWidth = 1;
  g.textAlign = "right";
  g.textBaseline = "middle";
  for (const v of [-yp, 0, yp]) {
    g.beginPath(); g.moveTo(left, y(v)); g.lineTo(left + pw, y(v)); g.stroke();
    g.fillText(sig(v), left - 6, y(v));
  }
  g.textAlign = "center";
  g.textBaseline = "top";
  for (const v of (x0 < 0 && x1 > 0 ? [x0, 0, x1] : [x0, x1])) {
    g.beginPath(); g.moveTo(x(v), top); g.lineTo(x(v), top + ph); g.stroke();
    g.fillText(sig(v), x(v), top + ph + 4);
  }
  g.fillText("変形 (" + s.xUnit + ")", left + pw / 2, top + ph + 16);
  g.strokeStyle = pal.line;
  g.lineWidth = 1.2;
  g.beginPath();
  for (let i = 0; i < s.values.length; i++) {
    if (i === 0) g.moveTo(x(s.x[i]), y(s.values[i]));
    else g.lineTo(x(s.x[i]), y(s.values[i]));
  }
  g.stroke();
  const k = Math.max(0, Math.min(s.values.length - 1, Math.round(cursorTime / view.dt)));
  g.fillStyle = pal.cursor;
  g.beginPath();
  g.arc(x(s.x[k]), y(s.values[k]), 4, 0, 2 * Math.PI);
  g.fill();
  el.chartPeak.textContent = "力 " + sig(-yp) + " 〜 " + sig(yp) + " " + s.unit +
    "、変形 " + sig(x0) + " 〜 " + sig(x1) + " " + s.xUnit + "（点は現在の時刻）";
}

function drawChart() {
  const canvas = el.chart;
  const ratio = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 700;
  const h = canvas.clientHeight || 220;
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
  }
  const g = canvas.getContext("2d");
  g.setTransform(ratio, 0, 0, ratio, 0, 0);
  g.clearRect(0, 0, w, h);
  const s = view ? seriesList[Number(el.series.value) || 0] : null;
  if (!s) return;
  if (s.loop) {
    drawLoop(g, s, w, h);
    return;
  }

  const left = 52, right = 10, top = 10, bottom = 22;
  const pw = w - left - right;
  const ph = h - top - bottom;
  const times = view.times;
  const tEnd = times[times.length - 1] || 1;
  let peak = 0, peakAt = 0;
  for (let i = 0; i < s.values.length; i++) {
    if (Math.abs(s.values[i]) > peak) { peak = Math.abs(s.values[i]); peakAt = i; }
  }
  const range = peak > 0 ? peak * 1.1 : 1;
  const x = (t) => left + (t / tEnd) * pw;
  const y = (v) => top + ph / 2 - (v / range) * (ph / 2);

  const pal = chartPalette();
  g.font = "11px system-ui, sans-serif";
  g.fillStyle = pal.text;
  g.strokeStyle = pal.grid;
  g.lineWidth = 1;
  g.textAlign = "right";
  g.textBaseline = "middle";
  for (const v of [-peak, 0, peak]) {
    g.beginPath();
    g.moveTo(left, y(v));
    g.lineTo(left + pw, y(v));
    g.stroke();
    g.fillText(v.toFixed(s.places), left - 6, y(v));
  }
  g.textAlign = "center";
  g.textBaseline = "top";
  const tick = tEnd <= 5 ? 1 : tEnd <= 20 ? 2 : tEnd <= 60 ? 5 : 10;
  for (let t = 0; t <= tEnd + 1e-9; t += tick) {
    g.fillText(String(t), x(t), top + ph + 5);
  }

  // One point per pixel column is enough: keep the extremes of each column.
  g.strokeStyle = pal.line;
  g.lineWidth = 1.2;
  g.beginPath();
  const per = Math.max(1, Math.floor(s.values.length / (pw * 2)));
  for (let i = 0; i < s.values.length; i += per) {
    let lo = s.values[i], hi = s.values[i];
    for (let k = i + 1; k < Math.min(i + per, s.values.length); k++) {
      if (s.values[k] < lo) lo = s.values[k];
      if (s.values[k] > hi) hi = s.values[k];
    }
    const px = x(times[i]);
    if (i === 0) g.moveTo(px, y(lo));
    else g.lineTo(px, y(lo));
    if (hi !== lo) g.lineTo(px, y(hi));
  }
  g.stroke();

  g.strokeStyle = pal.cursor;
  g.lineWidth = 1.5;
  g.beginPath();
  g.moveTo(x(cursorTime), top);
  g.lineTo(x(cursorTime), top + ph);
  g.stroke();

  const signed = s.values[peakAt];
  el.chartPeak.textContent = "最大 " + signed.toFixed(s.places) + " " + s.unit +
    "（" + fmt(times[peakAt], 2) + " 秒）";
}

el.chart.addEventListener("click", (ev) => {
  if (!view) return;
  const shown = seriesList[Number(el.series.value) || 0];
  if (shown && shown.loop) return;       // a loop has no time axis to click on
  const rect = el.chart.getBoundingClientRect();
  const left = 52, right = 10;
  const frac = (ev.clientX - rect.left - left) / (rect.width - left - right);
  setPlaying(false);
  seek(frac * view.duration);
});

// ---------------------------------------------------------------- tables

function renderWarnings() {
  el.warnings.innerHTML = (view.warnings || [])
    .map((w) => '<p class="modal-warning">' + escapeHtml(w) + "</p>")
    .join("");
}

function renderSummary() {
  const sources = (view.mass_load_cases || []).map(
    (c) => "LC " + c.load_case + (c.factor === 1 ? "" : " × " + c.factor)
  );
  if (view.num_nodal_masses) sources.push("NMAS " + view.num_nodal_masses + " 件");
  const totals = view.directions.map((d) => d + " " + fmt(view.total_mass_t[d], 3) + " t").join("、");
  el.summary.innerHTML =
    "質量の出どころ: " + escapeHtml(sources.join("、") || "—") + "（" + escapeHtml(totals) + "）<br>" +
    "時間刻み " + view.dt + " s × " + view.steps + " ステップ（" + fmt(view.duration, 2) + " 秒）、" +
    "エネルギーのつり合い誤差 " + view.energy_error.toExponential(1) +
    (view.nonlinear
      ? "<br>弾塑性（非線形ばね " + view.springs.length + " 個、うち降伏 " +
        view.springs.filter((s) => s.point > 0).length + " 個）" +
        (view.pdelta ? "、P-Δ あり" : "") + (view.tangent_damping ? "、瞬間剛性比例の減衰" : "") +
        "。変位・部材力・壁のせん断力は、長期荷重を載せた状態からの変化です。"
      : "");
}

function renderSprings() {
  if (!view.nonlinear || view.springs.length === 0) return "";
  const rows = view.springs.map((s, i) => ({ s: s, i: i }))
    .sort((a, b) => b.s.ductility - a.s.ductility);
  let html = '<p class="modal-summary" style="margin-top:10px">非線形ばね（塑性率の大きい順。' +
    "力と変形は長期荷重を含む値。行をクリックすると履歴ループを表示）</p>" +
    '<table class="modal-table"><thead><tr><th>ばね</th><th>塑性率</th><th>降伏 (s)</th>' +
    "<th>最大の力</th><th>最小の力</th><th>最大変形</th><th>最小変形</th><th>累積</th><th>終了時</th><th>単位</th>" +
    "</tr></thead><tbody>";
  rows.forEach(({ s, i }) => {
    const cls = s.point > 0 ? "ps-yielded" + (s.point >= 3 ? " ps-p3" : s.point === 2 ? " ps-p2" : "") : "";
    const d = (v) => (s.def_unit === "rad" ? v.toExponential(2) : fmt(v, 2));
    html += '<tr class="' + cls + '" data-spring="' + i + '"' + (s.hist != null ? ' data-mode="1"' : "") +
      "><td>" + escapeHtml(springName(s)) + "</td><td>" + fmt(s.ductility, 2) + "</td><td>" +
      (s.yield_time == null ? "—" : fmt(s.yield_time, 2)) + "</td><td>" + fmt(s.fmax, 1) + "</td><td>" +
      fmt(s.fmin, 1) + "</td><td>" + d(s.dmax) + "</td><td>" + d(s.dmin) + "</td><td>" +
      d(s.cumulative) + "</td><td>" + d(s.final) + "</td><td>" + s.force_unit + ", " + s.def_unit +
      "</td></tr>";
  });
  return html + "</tbody></table>";
}

function renderTable() {
  let html = '<table class="modal-table"><thead><tr>' +
    "<th>方向</th><th>地動の最大 (m/s²)</th><th>最大ベースシア (kN)</th><th>時刻 (s)</th><th>ベースシア係数</th>" +
    "</tr></thead><tbody>";
  view.peaks.forEach((p) => {
    html += "<tr><td>" + p.dir + "</td><td>" + fmt(p.ground_peak, 3) + "</td><td>" +
      fmt(Math.abs(p.base_shear_kn), 1) + "</td><td>" + fmt(p.time_s, 2) + "</td><td>" +
      fmt(p.coefficient, 3) + "</td></tr>";
  });
  html += "</tbody></table>";
  html += renderSprings();
  html += '<p class="modal-summary" style="margin-top:10px">最大変位（全節点）: ' +
    fmt(view.max_disp_m * 1000, 2) + " mm</p>";
  html += '<table class="modal-table"><thead><tr><th>次数</th><th>周期 T (s)</th><th>減衰定数 h</th>' +
    "</tr></thead><tbody>";
  view.modes.forEach((m) => {
    html += "<tr><td>" + m.mode + "</td><td>" + fmt(m.period_s, 4) + "</td><td>" +
      fmt(m.damping, 4) + "</td></tr>";
  });
  html += "</tbody></table>";
  if (view.walls.length > 0) {
    // Shear of the rated walls: ground motion alone, and with the static loads.
    const withStatic = view.walls[0].static_kn != null;
    html += '<p class="modal-summary" style="margin-top:10px">耐力壁（WWLL）のせん断力' +
      "（地震動による分。変形角は |Q| ÷ (壁の剛性 × 高さ)）</p>" +
      '<table class="modal-table"><thead><tr><th>壁</th><th>名前</th><th>最大 (kN)</th><th>最小 (kN)</th>' +
      "<th>変形角</th>" + (withStatic ? "<th>長期 (kN)</th><th>長期＋最大</th><th>長期＋最小</th>" : "") +
      "</tr></thead><tbody>";
    view.walls.forEach((w) => {
      html += "<tr><td>" + w.id + "</td><td>" + escapeHtml(w.name) + "</td><td>" +
        fmt(w.qmax_kn, 2) + "</td><td>" + fmt(w.qmin_kn, 2) + "</td><td>" +
        (w.angle > 1e-12 ? "1/" + Math.round(1 / w.angle) : "—") + "</td>" +
        (withStatic
          ? "<td>" + fmt(w.static_kn, 2) + "</td><td>" + fmt(w.static_kn + w.qmax_kn, 2) +
            "</td><td>" + fmt(w.static_kn + w.qmin_kn, 2) + "</td>"
          : "") + "</tr>";
    });
    html += "</tbody></table>";
  }
  el.table.innerHTML = html;
}

// ---------------------------------------------------------------- run

function updateDampingForm() {
  const type = el.dampType.value;
  el.rayleigh.hidden = type !== "2";
  el.h1Label.hidden = type === "0";
  el.mode1.parentElement.hidden = type === "0";
  el.h1Label.firstChild.textContent = type === "2" ? "h₁ " : "h ";
}

async function loadDefaults() {
  if (!modelPath) return;
  try {
    const d = await fetchJson(guiApiUrl("/api/dynamic/defaults?path=" + encodeURIComponent(modelPath)));
    d.waves.forEach((w, i) => {
      el.wave[i].value = w.file || "";
      el.scaleIn[i].value = String(w.scale);
    });
    el.dt.value = d.dt == null ? "" : String(d.dt);
    el.duration.value = d.duration == null ? "" : String(d.duration);
    el.node.value = d.node == null ? "" : String(d.node);
    el.staticLc.value = d.static_lc || "";
    el.nonlinear.hidden = !(d.springs > 0);
    el.springNote.textContent = d.springs > 0
      ? "非線形ばねの指定が " + d.springs + " 件あります。長期荷重を載せた状態から、ばねの降伏を追って解きます。"
      : "";
    el.pdelta.checked = !!d.pdelta;
    el.kdamp.checked = !!d.tangent_damping;
    el.dampType.value = String(d.damping.type);
    el.h1.value = String(d.damping.h1);
    el.h2.value = String(d.damping.h2);
    el.mode1.value = String(d.damping.mode1);
    el.mode2.value = String(d.damping.mode2);
    updateDampingForm();
    const hasWave = d.waves.some((w) => w.file);
    setStatus(hasWave
      ? "モデルファイルの設定を読み込みました。「解析」を押してください。"
      : "地震波ファイル（.acc）を入力して「解析」を押してください。");
  } catch (ex) {
    setStatus("エラー: " + ex.message, true);
  }
}

function resetResult() {
  view = null;
  seriesList = [];
  el.warnings.innerHTML = "";
  el.summary.innerHTML = "";
  el.table.innerHTML = "";
  el.series.innerHTML = "";
  el.chartPeak.textContent = "";
  el.btnSave.disabled = true;
  el.btnPlay.disabled = true;
  el.time.disabled = true;
  forceFrames.clear();
  forceRequest++;
  el.forceNote.textContent = "";
  for (const item of [el.force, el.forceMode, el.forceSize, el.forceValues]) item.disabled = true;
  drawChart();
  clearMain();
}

async function run() {
  if (!modelPath) {
    setStatus("モデルが指定されていません。", true);
    return;
  }
  el.btnRun.disabled = true;
  setStatus("解析中…");
  const q = new URLSearchParams({ path: modelPath, dtype: el.dampType.value });
  ["wx", "wy", "wz"].forEach((key, i) => {
    q.set(key, el.wave[i].value.trim());
    q.set("s" + key[1], el.scaleIn[i].value || "1");
  });
  q.set("h1", el.h1.value || "0");
  q.set("mode1", el.mode1.value || "1");
  if (el.dampType.value === "2") {
    q.set("h2", el.h2.value || "0");
    q.set("mode2", el.mode2.value || "2");
  }
  if (el.dt.value) q.set("dt", el.dt.value);
  if (el.duration.value) q.set("duration", el.duration.value);
  if (el.node.value) q.set("node", el.node.value);
  q.set("static_lc", el.staticLc.value.trim());
  if (!el.nonlinear.hidden) {
    if (el.linear.checked) q.set("linear", "1");
    if (el.pdelta.checked) q.set("pdelta", "1");
    if (el.kdamp.checked) q.set("kdamp", "1");
  }
  forceFrames.clear();
  forceRequest++;
  try {
    view = await fetchJson(guiApiUrl("/api/dynamic?" + q.toString()));
  } catch (ex) {
    resetResult();
    setStatus("エラー: " + ex.message, true);
    el.btnRun.disabled = false;
    return;
  }
  el.btnRun.disabled = false;
  el.btnSave.disabled = false;
  el.btnPlay.disabled = false;
  el.time.disabled = false;
  for (const item of [el.force, el.forceMode, el.forceSize]) item.disabled = false;
  el.time.max = String(view.duration);
  el.time.step = String(view.dt);
  el.path.textContent = view.path;
  setStatus("");
  cursorTime = 0;
  renderWarnings();
  renderSummary();
  renderTable();
  buildSeries();
  showInMain();
  setPlaying(false);
  syncCursor();
}

async function saveText() {
  if (!view) return;
  let text;
  try {
    const res = await fetch(guiApiUrl("/api/dynamic/text?key=" + encodeURIComponent(view.key)));
    if (!res.ok) throw new Error("結果が残っていません。もう一度「解析」を押してください。");
    text = await res.text();
  } catch (ex) {
    setStatus("エラー: " + ex.message, true);
    return;
  }
  const name = (view.path.split("/").pop() || "model").replace(/\.[^.]*$/, "") + ".dyn";
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(a.href);
}

el.btnRun.addEventListener("click", run);
el.btnSave.addEventListener("click", saveText);
el.dampType.addEventListener("change", updateDampingForm);
el.btnPlay.addEventListener("click", () => setPlaying(!el.btnPlay.dataset.playing));
el.time.addEventListener("input", () => {
  setPlaying(false);
  seek(Number(el.time.value));
});
el.speed.addEventListener("change", () => callMain((o) => o.set({ speed: Number(el.speed.value) })));
el.factor.addEventListener("change", () => {
  const factor = typedFactor();
  callMain((o) => o.set({ factor: factor }));
  if (!factor) {
    // Emptied: back to the automatic value, shown in the box.
    const state = callMain((o) => o.state());
    if (state) el.factor.value = String(Number(state.factor.toPrecision(3)));
  }
});
for (const item of [el.force, el.forceMode, el.forceSize, el.forceValues]) {
  item.addEventListener("change", applyForce);
}
el.series.addEventListener("change", drawChart);
el.markers.addEventListener("change", () => {
  if (view) callMain((overlay) => overlay.set({ markers: markerList() }));
});
// A row of the spring table shows the hysteresis loop of that spring.
el.table.addEventListener("click", (ev) => {
  const row = ev.target.closest("tr[data-spring]");
  if (!row || !view) return;
  const s = view.springs[Number(row.dataset.spring)];
  const at = seriesList.findIndex((item) => item.loop && item.label === "履歴: " + springName(s));
  if (at >= 0) {
    el.series.value = String(at);
    drawChart();
  }
});
// Closing this window takes the response off the main view.
window.addEventListener("pagehide", clearMain);
window.setInterval(pollMain, 100);

// Called by the main window when it loads another model or reloads this one:
// the result on screen no longer belongs to what is open there.
window.__stbModalModelChanged = (path) => {
  if (!path) return;
  modelPath = path;
  el.path.textContent = modelPath;
  resetResult();
  loadDefaults();
};

followHostTheme(() => drawChart());
el.path.textContent = modelPath;
updateDampingForm();
callMain(() => null);
loadDefaults();
