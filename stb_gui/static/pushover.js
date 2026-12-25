// Pushover (load increment) window: settings, the load-displacement curve and
// the springs. The deformed shape, the yielded springs and the force diagram
// of the chosen step are drawn in the main window (viewer.js, __stbResponseOverlay).

import {
  chartPalette, dockNote, dockSelect, followHostTheme, hostWindow, openChartDock,
} from "./pane_host.js";

const params = new URLSearchParams(window.location.search);
let modelPath = params.get("path") || "";

const $ = (id) => document.getElementById(id);
// The chart is drawn under the 3D view of the main window.
const dock = openChartDock(() => drawChart());
const el = {
  path: $("psPath"),
  btnRun: $("btnPsRun"),
  btnSave: $("btnPsSave"),
  staticLc: $("psStatic"),
  lateralLc: $("psLateral"),
  cases: $("psCases"),
  control: $("psControl"),
  targetLabel: $("psTargetLabel"),
  target: $("psTarget"),
  steps: $("psSteps"),
  node: $("psNode"),
  direction: $("psDirection"),
  pdelta: $("psPdelta"),
  btnPlay: $("btnPsPlay"),
  step: $("psStep"),
  stepLabel: $("psStepLabel"),
  factor: $("psFactor"),
  markers: $("psMarkers"),
  force: $("psForce"),
  forceSize: $("psForceSize"),
  forceNote: $("psForceNote"),
  status: $("psStatus"),
  hint: $("psHint"),
  warnings: $("psWarnings"),
  summary: $("psSummary"),
  series: dockSelect(dock, "グラフ"),
  chartNote: dockNote(dock),
  chart: dock.canvas,
  table: $("psTable"),
};

// Steps shown per second while playing.
const PLAY_STEPS_PER_SECOND = 8;
const POINT_COLORS = ["#f0c040", "#e8703c", "#d03050"];

let view = null;        // last /api/pushover response
let spring = null;      // { force, def, ductility, point }: Float32Array (steps + 1, springs)
let seriesList = [];    // [{ label, xLabel, yLabel, x, y, xPlaces, yPlaces }]
let cursorStep = 0;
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

function decodeFloats(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Float32Array(bytes.buffer);
}

function casesLabel(cases) {
  return (cases || [])
    .map((c) => "LC " + c.load_case + (c.factor === 1 ? "" : " × " + c.factor))
    .join(" ＋ ");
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
    ? "グラフをクリックすると、そのステップに移ります。"
    : "メイン画面が見つからないため、変形は表示できません（グラフと表は使えます）。";
  if (!overlay) return null;
  try {
    return fn(overlay);
  } catch (ex) {
    console.error(ex);
    return null;
  }
}

function typedFactor() {
  const v = Number(el.factor.value);
  return el.factor.value.trim() !== "" && Number.isFinite(v) && v > 0 ? v : 0;
}

function forceOptions() {
  const size = Number(el.forceSize.value);
  return {
    component: el.force.value,
    mode: "time",
    size: Number.isFinite(size) && size > 0 ? size : 1,
    values: false,
  };
}

function showInMain() {
  callMain((overlay) => overlay.show(modelPath, {
    kind: "pushover",
    nodes: view.nodes,
    elements: view.elements,
    shellEdges: view.shell_edges || [],
    frameTimes: view.load_factor.map((_, i) => i),
    frames: decodeFloats(view.frames_b64),
    maxDisp: view.max_disp_m,
    label: "",
    stepValues: view.load_factor,
    markers: el.markers.checked ? view.springs.map((s) => ({ at: s.at, events: s.events })) : [],
    forceEnv: decodeFloats(view.forces.envelope_b64),
    forceStat: decodeFloats(view.forces.initial_b64),
    forceStatLabel: "",
  }, { factor: typedFactor(), speed: PLAY_STEPS_PER_SECOND, force: forceOptions() }));
  callMain((overlay) => overlay.set({ time: cursorStep, playing: false }));
  applyForce();
  if (!typedFactor()) {
    const state = callMain((overlay) => overlay.state());
    if (state) el.factor.value = String(Number(state.factor.toPrecision(3)));
  }
}

// The force diagram of a step needs the forces of every step for the
// component: fetched once, then kept.
async function applyForce() {
  if (!view) return;
  const opts = forceOptions();
  const request = ++forceRequest;
  if (opts.component && !forceFrames.has(opts.component)) {
    el.forceNote.textContent = "読み込み中…";
    try {
      const res = await fetch(guiApiUrl("/api/pushover/forces?key=" + encodeURIComponent(view.key) +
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
  if (opts.component) {
    callMain((overlay) => overlay.setForceFrames(opts.component, forceFrames.get(opts.component)));
  }
  callMain((overlay) => overlay.set({ force: opts }));
  let note = "";
  if (opts.component) {
    const state = callMain((overlay) => overlay.state());
    const unit = opts.component[0] === "M" ? "kNm" : "kN";
    note = state && state.force
      ? "表示中のステップの値（全ステップでの最大 " + fmt(state.force.peak, 1) + " " + unit + " に合わせた大きさ）"
      : "この成分の部材力はありません。";
  }
  el.forceNote.textContent = note;
}

function clearMain() {
  const overlay = mainOverlay();
  if (!overlay) return;
  try {
    overlay.clear("pushover");
  } catch (_) {
    /* main window is closing */
  }
}

function setPlaying(playing) {
  let time = null;
  if (playing && view && cursorStep >= view.steps) time = 0;
  callMain((overlay) => overlay.set(time == null ? { playing: playing } : { playing: playing, time: time }));
  el.btnPlay.textContent = playing ? "❚❚ 停止" : "▶ 再生";
  el.btnPlay.dataset.playing = playing ? "1" : "";
}

function seek(step) {
  if (!view) return;
  cursorStep = Math.min(Math.max(Math.round(step), 0), view.steps);
  callMain((overlay) => overlay.set({ time: cursorStep }));
  syncCursor();
}

function syncCursor() {
  const s = Math.min(Math.max(Math.round(cursorStep), 0), view.steps);
  el.step.value = String(s);
  el.stepLabel.textContent = "ステップ " + s + " / " + view.steps +
    "（荷重倍率 " + fmt(view.load_factor[s], 4) + "、変位 " + fmt(view.control_disp_mm[s], 2) + " mm）";
  drawChart();
  renderTable();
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
  const step = Math.floor(state.time + 1e-6);
  if (step !== Math.round(cursorStep)) {
    cursorStep = step;
    syncCursor();
  }
}

// ---------------------------------------------------------------- chart

function buildSeries() {
  const dir = view.control_direction;
  const xLabel = "節点 " + view.control_node + " の変位 " + dir + " (mm)";
  seriesList = [{
    label: "荷重倍率 － 代表点の変位",
    xLabel: xLabel, yLabel: "荷重倍率",
    x: view.control_disp_mm, y: view.load_factor, xPlaces: 1, yPlaces: 3,
  }];
  for (const d of ["X", "Y"]) {
    const v = view.base_shear_kn[d];
    if (!v.some((q) => Math.abs(q) > 1e-9)) continue;
    seriesList.push({
      label: "ベースシア " + d + " － 代表点の変位",
      xLabel: xLabel, yLabel: "ベースシア " + d + " (kN)",
      x: view.control_disp_mm, y: v, xPlaces: 1, yPlaces: 1,
    });
  }
  (view.levels || []).forEach((lv) => {
    for (const d of ["X", "Y"]) {
      if (!lv.shear_kn[d].some((q) => Math.abs(q) > 1e-9)) continue;
      seriesList.push({
        label: "層せん断力 " + d + " － 層間変形角（Z = " + lv.z + " m の下の層）",
        xLabel: "層間変形角 (×1/1000 rad)", yLabel: "層せん断力 " + d + " (kN)",
        x: lv.drift[d].map((r) => r * 1000), y: lv.shear_kn[d], xPlaces: 2, yPlaces: 1,
      });
    }
  });
  const keep = el.series.value;
  el.series.innerHTML = seriesList
    .map((s, i) => '<option value="' + i + '">' + escapeHtml(s.label) + "</option>")
    .join("");
  if (keep && Number(keep) < seriesList.length) el.series.value = keep;
}

// Plot area and scales of the chart on screen, shared by drawing and clicking.
function chartFrame(s, w, h) {
  const left = 58, right = 14, top = 12, bottom = 34;
  let x0 = 0, x1 = 0, y0 = 0, y1 = 0;
  for (let i = 0; i < s.x.length; i++) {
    x0 = Math.min(x0, s.x[i]); x1 = Math.max(x1, s.x[i]);
    y0 = Math.min(y0, s.y[i]); y1 = Math.max(y1, s.y[i]);
  }
  if (x1 - x0 < 1e-12) x1 = x0 + 1;
  if (y1 - y0 < 1e-12) y1 = y0 + 1;
  const padX = (x1 - x0) * 0.04, padY = (y1 - y0) * 0.08;
  x0 -= x0 < 0 ? padX : 0; x1 += x1 > 0 ? padX : 0;
  y0 -= y0 < 0 ? padY : 0; y1 += y1 > 0 ? padY : 0;
  const pw = w - left - right, ph = h - top - bottom;
  return {
    left, top, pw, ph, x0, x1, y0, y1,
    px: (v) => left + ((v - x0) / (x1 - x0)) * pw,
    py: (v) => top + ph - ((v - y0) / (y1 - y0)) * ph,
  };
}

function niceTicks(lo, hi, count) {
  const span = hi - lo;
  const raw = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((m) => m >= raw) || raw;
  const ticks = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) {
    ticks.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  }
  return ticks;
}

function drawChart() {
  const canvas = el.chart;
  const ratio = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 700;
  const h = canvas.clientHeight || 260;
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
  }
  const g = canvas.getContext("2d");
  g.setTransform(ratio, 0, 0, ratio, 0, 0);
  g.clearRect(0, 0, w, h);
  const s = view ? seriesList[Number(el.series.value) || 0] : null;
  if (!s) return;
  const f = chartFrame(s, w, h);

  const pal = chartPalette();
  g.font = "11px system-ui, sans-serif";
  g.fillStyle = pal.text;
  g.strokeStyle = pal.grid;
  g.lineWidth = 1;
  g.textAlign = "right";
  g.textBaseline = "middle";
  for (const v of niceTicks(f.y0, f.y1, 5)) {
    g.beginPath();
    g.moveTo(f.left, f.py(v));
    g.lineTo(f.left + f.pw, f.py(v));
    g.stroke();
    g.fillText(String(Number(v.toPrecision(6))), f.left - 6, f.py(v));
  }
  g.textAlign = "center";
  g.textBaseline = "top";
  for (const v of niceTicks(f.x0, f.x1, 6)) {
    g.beginPath();
    g.moveTo(f.px(v), f.top);
    g.lineTo(f.px(v), f.top + f.ph);
    g.stroke();
    g.fillText(String(Number(v.toPrecision(6))), f.px(v), f.top + f.ph + 4);
  }
  g.fillText(s.xLabel, f.left + f.pw / 2, f.top + f.ph + 18);
  g.save();
  g.translate(12, f.top + f.ph / 2);
  g.rotate(-Math.PI / 2);
  g.fillText(s.yLabel, 0, -6);
  g.restore();

  g.strokeStyle = pal.line;
  g.lineWidth = 1.5;
  g.beginPath();
  for (let i = 0; i < s.x.length; i++) {
    if (i === 0) g.moveTo(f.px(s.x[i]), f.py(s.y[i]));
    else g.lineTo(f.px(s.x[i]), f.py(s.y[i]));
  }
  g.stroke();

  // A dot at each step in which a spring passed a point of its skeleton
  // (the highest point reached in that step decides the colour).
  const byStep = new Map();
  for (const ev of view.order) {
    byStep.set(ev.step, Math.max(byStep.get(ev.step) || 0, ev.point));
  }
  for (const [step, point] of byStep) {
    g.fillStyle = POINT_COLORS[Math.min(point, POINT_COLORS.length) - 1];
    g.beginPath();
    g.arc(f.px(s.x[step]), f.py(s.y[step]), 3.5, 0, Math.PI * 2);
    g.fill();
  }

  const c = Math.min(Math.max(Math.round(cursorStep), 0), s.x.length - 1);
  g.strokeStyle = pal.line;
  g.fillStyle = pal.fill;
  g.lineWidth = 2;
  g.beginPath();
  g.arc(f.px(s.x[c]), f.py(s.y[c]), 5.5, 0, Math.PI * 2);
  g.fill();
  g.stroke();

  let peak = 0;
  for (let i = 1; i < s.y.length; i++) if (Math.abs(s.y[i]) > Math.abs(s.y[peak])) peak = i;
  el.chartNote.textContent = "最大 " + s.y[peak].toFixed(s.yPlaces) + "（ステップ " + peak +
    "、横軸 " + s.x[peak].toFixed(s.xPlaces) + "）";
}

el.chart.addEventListener("click", (ev) => {
  if (!view) return;
  const s = seriesList[Number(el.series.value) || 0];
  if (!s) return;
  const rect = el.chart.getBoundingClientRect();
  const f = chartFrame(s, rect.width, rect.height);
  const mx = ev.clientX - rect.left, my = ev.clientY - rect.top;
  let best = 0, bestD = Infinity;
  for (let i = 0; i < s.x.length; i++) {
    const d = (f.px(s.x[i]) - mx) ** 2 + (f.py(s.y[i]) - my) ** 2;
    if (d < bestD) { bestD = d; best = i; }
  }
  setPlaying(false);
  seek(best);
});

// ---------------------------------------------------------------- tables

function renderWarnings() {
  el.warnings.innerHTML = (view.warnings || [])
    .map((w) => '<p class="modal-warning">' + escapeHtml(w) + "</p>")
    .join("");
}

function renderSummary() {
  let peak = 0;
  for (let i = 1; i < view.load_factor.length; i++) {
    if (Math.abs(view.load_factor[i]) > Math.abs(view.load_factor[peak])) peak = i;
  }
  const first = view.order.length ? view.order[0] : null;
  el.summary.innerHTML =
    "先に載せた荷重: " + escapeHtml(casesLabel(view.static_load_cases) || "なし") +
    "　増やした荷重: 荷重倍率 ×（" + escapeHtml(casesLabel(view.lateral_load_cases)) + "）" +
    "　P-Δ 効果: " + (view.pdelta ? "あり" : "なし") + "<br>" +
    "非線形ばね " + view.springs.length + " 個、うち降伏 " + view.yielded[view.steps] + " 個。" +
    (first
      ? "最初の降伏はステップ " + first.step + "（荷重倍率 " + fmt(view.load_factor[first.step], 4) + "）。"
      : "降伏したばねはありません。") +
    "最大の荷重倍率 " + fmt(view.load_factor[peak], 4) + "（ステップ " + peak + "、変位 " +
    fmt(view.control_disp_mm[peak], 2) + " mm）";
}

function springName(s) {
  if (s.kind === "EJNT") return "部材 " + s.id + " の材端 " + s.comp;
  if (s.kind === "AXIAL") return (s.wall != null ? "耐力壁 " + s.wall + " のブレース（部材 " + s.id + "）" : "部材 " + s.id + " の軸");
  return "耐力壁 " + s.id;
}

const MAX_SPRING_ROWS = 300;

function renderTable() {
  if (!view) return;
  const step = Math.min(Math.max(Math.round(cursorStep), 0), view.steps);
  const n = view.springs.length;
  let html = "";

  if (n > 0) {
    const rows = [];
    for (let i = 0; i < n; i++) {
      const k = step * n + i;
      rows.push({ i: i, point: spring.point[k], duct: spring.ductility[k] });
    }
    // Yielded springs first, the most strained on top.
    rows.sort((a, b) => (b.point - a.point) || (b.duct - a.duct) || (a.i - b.i));
    const shown = rows.slice(0, MAX_SPRING_ROWS);
    html += '<p class="modal-summary ps-table-note">ステップ ' + step + " のばね（降伏したものから順。" +
      "塑性率は、降伏変形に対する最大変形の比）" +
      (rows.length > shown.length ? "　※ " + rows.length + " 個のうち上位 " + shown.length + " 個" : "") + "</p>" +
      '<table class="modal-table"><thead><tr><th>ばね</th><th>力</th><th>降伏耐力</th><th>変形</th>' +
      "<th>塑性率</th><th>折れ点</th><th>降伏したステップ</th></tr></thead><tbody>";
    for (const r of shown) {
      const s = view.springs[r.i];
      const k = step * n + r.i;
      const cls = r.point > 0 ? ' class="ps-yielded ps-p' + Math.min(r.point, 3) + '"' : "";
      const at = s.events.length ? s.events[0][0] : null;
      html += "<tr" + cls + "><td>" + escapeHtml(springName(s)) + "</td><td>" +
        fmt(spring.force[k], 2) + " " + s.force_unit + "</td><td>" + fmt(s.yield_force, 2) + "</td><td>" +
        (s.def_unit === "rad" ? spring.def[k].toExponential(3) : fmt(spring.def[k], 3)) + " " + s.def_unit +
        "</td><td>" + fmt(r.duct, 2) + "</td><td>" + (r.point > 0 ? r.point : "—") + "</td><td>" +
        (at == null ? "—" : at) + "</td></tr>";
    }
    html += "</tbody></table>";
  }

  if (view.levels) {
    html += '<p class="modal-summary ps-table-note">ステップ ' + step + " の層（層せん断力は増やした荷重による分、" +
      "層間変形角はステップ 0 からの変化）</p>" +
      '<table class="modal-table"><thead><tr><th>Z (m)</th><th>QX (kN)</th><th>QY (kN)</th>' +
      "<th>層間変形角 X</th><th>層間変形角 Y</th></tr></thead><tbody>";
    const angle = (r) => (Math.abs(r) > 1e-12 ? "1/" + Math.round(1 / Math.abs(r)) : "—");
    for (const lv of view.levels) {
      html += "<tr><td>" + fmt(lv.z, 3) + "</td><td>" + fmt(lv.shear_kn.X[step], 2) + "</td><td>" +
        fmt(lv.shear_kn.Y[step], 2) + "</td><td>" + angle(lv.drift.X[step]) + "</td><td>" +
        angle(lv.drift.Y[step]) + "</td></tr>";
    }
    html += "</tbody></table>";
  }

  if (view.walls.length > 0) {
    html += '<p class="modal-summary ps-table-note">ステップ ' + step + " の耐力壁（WWLL）のせん断力</p>" +
      '<table class="modal-table"><thead><tr><th>壁</th><th>名前</th><th>Q (kN)</th></tr></thead><tbody>';
    for (const wl of view.walls) {
      html += "<tr><td>" + wl.id + "</td><td>" + escapeHtml(wl.name) + "</td><td>" +
        fmt(wl.shear_kn[step], 2) + "</td></tr>";
    }
    html += "</tbody></table>";
  }
  el.table.innerHTML = html;
}

// ---------------------------------------------------------------- run

// The target means something else for each kind of control (a displacement
// in mm, or a load factor), so each kind keeps its own value.
const targetOf = { "0": "1", "1": "" };
let shownControl = null;

function updateControlForm() {
  const kind = el.control.value;
  if (shownControl !== null && shownControl !== kind) {
    targetOf[shownControl] = el.target.value;
    el.target.value = targetOf[kind];
  }
  shownControl = kind;
  const disp = kind === "1";
  el.targetLabel.textContent = disp ? "目標変位 (mm)" : "最大の荷重倍率";
  el.target.placeholder = disp ? "" : "1";
}

async function loadDefaults() {
  if (!modelPath) return;
  try {
    const d = await fetchJson(guiApiUrl("/api/pushover/defaults?path=" + encodeURIComponent(modelPath)));
    el.staticLc.value = d.static_lc || "";
    el.lateralLc.value = d.lateral_lc || "";
    el.control.value = String(d.control);
    el.target.value = d.target == null ? "" : String(d.target);
    // The file gives the target of its own kind of control; the other kind
    // starts from a load factor of 1, or an empty displacement.
    targetOf["0"] = "1";
    targetOf["1"] = "";
    targetOf[String(d.control)] = el.target.value;
    shownControl = String(d.control);
    el.steps.value = String(d.steps);
    el.node.value = d.node == null ? "" : String(d.node);
    el.direction.value = d.direction || "";
    el.pdelta.checked = !!d.pdelta;
    updateControlForm();
    el.cases.textContent = "このモデルの荷重ケース: " + (d.load_cases
      .map((c) => c.load_case + (c.name ? "（" + c.name + "）" : "")).join("、") || "なし");
    if (d.springs === 0) {
      setStatus("このモデルには非線形ばね（NLEJ、NLAX、NLWW）がありません。解析はできますが、弾性のままです。");
    } else if (d.lateral_lc) {
      setStatus("モデルファイルの設定を読み込みました。「解析」を押してください。");
    } else {
      setStatus("増やす荷重ケースと目標を入力して「解析」を押してください（非線形ばね " + d.springs + " 個）。");
    }
  } catch (ex) {
    setStatus("エラー: " + ex.message, true);
  }
}

function resetResult() {
  view = null;
  spring = null;
  seriesList = [];
  el.warnings.innerHTML = "";
  el.summary.innerHTML = "";
  el.table.innerHTML = "";
  el.series.innerHTML = "";
  el.chartNote.textContent = "";
  el.btnSave.disabled = true;
  el.btnPlay.disabled = true;
  el.step.disabled = true;
  el.stepLabel.textContent = "ステップ 0";
  forceFrames.clear();
  forceRequest++;
  el.forceNote.textContent = "";
  for (const item of [el.force, el.forceSize]) item.disabled = true;
  drawChart();
  clearMain();
}

async function run() {
  if (!modelPath) {
    setStatus("モデルが指定されていません。", true);
    return;
  }
  if (!el.lateralLc.value.trim()) {
    setStatus("増やす荷重ケース（水平）を入力してください。", true);
    return;
  }
  if (el.control.value === "1" && !el.target.value.trim()) {
    setStatus("目標変位 (mm) を入力してください。", true);
    return;
  }
  el.btnRun.disabled = true;
  setStatus("解析中…");
  const q = new URLSearchParams({
    path: modelPath,
    static_lc: el.staticLc.value.trim(),
    lateral_lc: el.lateralLc.value.trim(),
    control: el.control.value,
    steps: el.steps.value || "50",
    direction: el.direction.value,
    pdelta: el.pdelta.checked ? "1" : "0",
  });
  if (el.target.value.trim()) q.set("target", el.target.value.trim());
  if (el.node.value.trim()) q.set("node", el.node.value.trim());
  forceFrames.clear();
  forceRequest++;
  let data;
  try {
    data = await fetchJson(guiApiUrl("/api/pushover?" + q.toString()));
  } catch (ex) {
    resetResult();
    setStatus("エラー: " + ex.message, true);
    el.btnRun.disabled = false;
    return;
  }
  view = data;
  spring = {
    force: decodeFloats(view.spring_force_b64),
    def: decodeFloats(view.spring_def_b64),
    ductility: decodeFloats(view.spring_ductility_b64),
    point: decodeFloats(view.spring_point_b64),
  };
  el.btnRun.disabled = false;
  el.btnSave.disabled = false;
  el.btnPlay.disabled = false;
  el.step.disabled = false;
  for (const item of [el.force, el.forceSize]) item.disabled = false;
  el.step.max = String(view.steps);
  el.path.textContent = view.path;
  setStatus("");
  // Start at the last step: the state the analysis ended in.
  cursorStep = view.steps;
  renderWarnings();
  renderSummary();
  buildSeries();
  showInMain();
  setPlaying(false);
  syncCursor();
}

async function saveText() {
  if (!view) return;
  let text;
  try {
    const res = await fetch(guiApiUrl("/api/pushover/text?key=" + encodeURIComponent(view.key) +
      "&step=" + Math.round(cursorStep)));
    if (!res.ok) throw new Error("結果が残っていません。もう一度「解析」を押してください。");
    text = await res.text();
  } catch (ex) {
    setStatus("エラー: " + ex.message, true);
    return;
  }
  const name = (view.path.split("/").pop() || "model").replace(/\.[^.]*$/, "") + ".psh";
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
el.control.addEventListener("change", updateControlForm);
el.btnPlay.addEventListener("click", () => setPlaying(!el.btnPlay.dataset.playing));
el.step.addEventListener("input", () => {
  setPlaying(false);
  seek(Number(el.step.value));
});
el.factor.addEventListener("change", () => {
  const factor = typedFactor();
  callMain((o) => o.set({ factor: factor }));
  if (!factor) {
    const state = callMain((o) => o.state());
    if (state) el.factor.value = String(Number(state.factor.toPrecision(3)));
  }
});
el.markers.addEventListener("change", () => {
  if (!view) return;
  callMain((o) => o.set({
    markers: el.markers.checked ? view.springs.map((s) => ({ at: s.at, events: s.events })) : [],
  }));
});
for (const item of [el.force, el.forceSize]) item.addEventListener("change", applyForce);
el.series.addEventListener("change", drawChart);
// Closing this window takes the picture off the main view.
window.addEventListener("pagehide", clearMain);
window.setInterval(pollMain, 100);

// Called by the main window when it loads another model or reloads this one.
window.__stbModalModelChanged = (path) => {
  if (!path) return;
  modelPath = path;
  el.path.textContent = modelPath;
  resetResult();
  loadDefaults();
};

// Legend of the dots on the curve.
{
  const legend = dock.doc.createElement("span");
  legend.className = "chart-dock-note";
  [["降伏（第 1 折れ点）", POINT_COLORS[0]], ["第 2 折れ点", POINT_COLORS[1]],
    ["第 3 折れ点以降", POINT_COLORS[2]]].forEach(([text, color]) => {
    const dot = dock.doc.createElement("span");
    dot.className = "chart-dock-dot";
    dot.style.background = color;
    legend.append(dot, text);
  });
  dock.bar.appendChild(legend);
}
followHostTheme(() => drawChart());
el.path.textContent = modelPath;
updateControlForm();
callMain(() => null);
loadDefaults();
