// Eigenvalue analysis pane: settings and the table of modes. The mode shape is
// drawn in the main window (viewer.js, __stbModalOverlay).
import { followHostTheme, hostWindow } from "./pane_host.js";

const params = new URLSearchParams(window.location.search);
let modelPath = params.get("path") || "";

const el = {
  path: document.getElementById("mdPath"),
  modes: document.getElementById("mdModes"),
  massSource: document.getElementById("mdMassSource"),
  massLc: document.getElementById("mdMassLc"),
  vertical: document.getElementById("mdVertical"),
  btnRun: document.getElementById("btnMdRun"),
  btnSave: document.getElementById("btnMdSave"),
  status: document.getElementById("mdStatus"),
  warnings: document.getElementById("mdWarnings"),
  summary: document.getElementById("mdSummary"),
  table: document.getElementById("mdTable"),
  modeLabel: document.getElementById("mdModeLabel"),
  scale: document.getElementById("mdScale"),
  animate: document.getElementById("mdAnimate"),
  showMass: document.getElementById("mdShowMass"),
  hint: document.getElementById("mdHint"),
  speed: document.getElementById("mdSpeed"),
  speedNote: document.getElementById("mdSpeedNote"),
};

let view = null;       // last /api/modal response
let activeMode = 0;

function guiApiOrigin() {
  if (window.__stbGuiOrigin && window.__stbGuiOrigin !== "null") {
    return window.__stbGuiOrigin;
  }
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

// ---------------------------------------------------------------- main view

// The mode shape is drawn in the main window (viewer.js, __stbModalOverlay);
// this window only holds the settings and the table.
function mainOverlay() {
  try {
    const o = hostWindow();
    if (o && o.__stbModalOverlay) return o.__stbModalOverlay;
  } catch (_) {
    /* cross-origin */
  }
  return null;
}

function displayOptions() {
  return {
    mode: activeMode,
    scale: Number(el.scale.value),
    animate: el.animate.checked,
    speed: Number(el.speed.value),
    showMass: el.showMass.checked,
  };
}

function callMain(fn) {
  const overlay = mainOverlay();
  el.hint.textContent = overlay
    ? "表の行をクリックすると、その次数のモード形に切り替わります。"
    : "メイン画面が見つからないため、モード形は表示できません（表は使えます）。";
  if (!overlay) return;
  try {
    fn(overlay);
  } catch (ex) {
    console.error(ex);
  }
}

// A cycle shorter than about ten screen frames cannot be drawn smoothly: the
// motion looks jerky or seems to stand still. Say so instead of slowing down
// behind the user's back.
function updateSpeedNote() {
  const m = view && view.modes[activeMode];
  const speed = Number(el.speed.value);
  let text = "";
  if (m && el.animate.checked && speed > 0) {
    const cycle = m.period_s / speed;
    if (cycle < 0.17) {
      text = "この次数は 1 往復が " + cycle.toFixed(3) +
        " 秒と短く、画面では滑らかに描けません。「速さ」を遅くしてください。";
    }
  }
  el.speedNote.textContent = text;
  el.speedNote.hidden = !text;
}

function showInMain() {
  callMain((overlay) => overlay.show(modelPath, view, displayOptions()));
}

function updateMain() {
  callMain((overlay) => overlay.set(displayOptions()));
  updateSpeedNote();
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

// ---------------------------------------------------------------- tables

function fmt(value, places) {
  return Number.isFinite(value) ? value.toFixed(places) : "—";
}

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
  const totals = view.directions
    .map((d) => d + " " + fmt(view.total_mass_t[d], 3) + " t")
    .join("、");
  el.summary.innerHTML =
    "質量の出どころ: " + escapeHtml(sources.join("、") || "—") + "<br>" +
    "質量の合計（支点を除く）: " + escapeHtml(totals) + "<br>" +
    "刺激係数 β はモード形の最大並進を 1 としたときの値。";
}

function renderTable() {
  const dirs = view.directions;
  let html = '<table class="modal-table"><thead><tr>';
  html += '<th rowspan="2">次数</th><th rowspan="2">周期 T (s)</th><th rowspan="2">振動数 f (Hz)</th>';
  html += '<th class="group" colspan="' + dirs.length + '">刺激係数 β</th>';
  html += '<th class="group" colspan="' + dirs.length + '">有効質量比</th>';
  html += '<th class="group" colspan="' + dirs.length + '">累積</th></tr><tr>';
  for (let g = 0; g < 3; g++) {
    dirs.forEach((d, i) => {
      html += "<th" + (i === 0 ? ' class="group"' : "") + ">" + d + "</th>";
    });
  }
  html += "</tr></thead><tbody>";
  view.modes.forEach((m, idx) => {
    html += '<tr data-mode="' + idx + '"' + (idx === activeMode ? ' class="active"' : "") + ">";
    html += "<td>" + m.mode + "</td><td>" + fmt(m.period_s, 4) + "</td><td>" + fmt(m.frequency_hz, 4) + "</td>";
    [[m.beta, 3], [m.meff, 3], [m.cum, 3]].forEach(([vals, places]) => {
      dirs.forEach((d, i) => {
        html += "<td" + (i === 0 ? ' class="group-start"' : "") + ">" + fmt(vals[d], places) + "</td>";
      });
    });
    html += "</tr>";
  });
  html += "</tbody></table>";
  el.table.innerHTML = html;
}

function selectMode(idx) {
  if (!view || idx < 0 || idx >= view.modes.length) return;
  activeMode = idx;
  el.table.querySelectorAll("tbody tr").forEach((tr) => {
    tr.classList.toggle("active", Number(tr.dataset.mode) === idx);
  });
  const m = view.modes[idx];
  el.modeLabel.textContent =
    m.mode + " 次: T = " + fmt(m.period_s, 4) + " s（" + fmt(m.frequency_hz, 3) + " Hz）";
  updateMain();
}

el.table.addEventListener("click", (ev) => {
  const tr = ev.target.closest("tr[data-mode]");
  if (tr) selectMode(Number(tr.dataset.mode));
});

// ---------------------------------------------------------------- run

function massLcParam() {
  if (el.massSource.value === "custom") return el.massLc.value.trim() || "none";
  return el.massSource.value;
}

async function run() {
  if (!modelPath) {
    setStatus("モデルが指定されていません。", true);
    return;
  }
  el.btnRun.disabled = true;
  setStatus("解析中…");
  const q = new URLSearchParams({
    path: modelPath,
    modes: String(Math.max(1, parseInt(el.modes.value, 10) || 6)),
    mass_lc: massLcParam(),
    vertical: el.vertical.checked ? "1" : "0",
  });
  try {
    const res = await fetch(guiApiUrl("/api/modal?" + q.toString()));
    if (!res.ok) {
      let detail = res.statusText;
      try {
        detail = (await res.json()).detail || detail;
      } catch (_) {
        /* not JSON */
      }
      throw new Error(detail);
    }
    view = await res.json();
  } catch (ex) {
    view = null;
    el.warnings.innerHTML = "";
    el.summary.innerHTML = "";
    el.table.innerHTML = "";
    el.modeLabel.textContent = "";
    el.btnSave.disabled = true;
    clearMain();
    setStatus("エラー: " + ex.message, true);
    el.btnRun.disabled = false;
    return;
  }
  el.btnRun.disabled = false;
  el.btnSave.disabled = false;
  el.path.textContent = view.path;
  setStatus("");
  activeMode = Math.min(activeMode, view.modes.length - 1);
  renderWarnings();
  renderSummary();
  renderTable();
  showInMain();
  selectMode(activeMode);
}

function saveText() {
  if (!view) return;
  const name = (view.path.split("/").pop() || "model").replace(/\.[^.]*$/, "") + ".eig";
  const blob = new Blob([view.text], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(a.href);
}

el.massSource.addEventListener("change", () => {
  el.massLc.hidden = el.massSource.value !== "custom";
});
el.btnRun.addEventListener("click", () => run());
el.btnSave.addEventListener("click", saveText);
el.modes.addEventListener("keydown", (ev) => { if (ev.key === "Enter") run(); });
el.massLc.addEventListener("keydown", (ev) => { if (ev.key === "Enter") run(); });
el.scale.addEventListener("input", updateMain);
el.animate.addEventListener("change", updateMain);
el.speed.addEventListener("change", updateMain);
el.showMass.addEventListener("change", updateMain);
// Closing this window takes the mode shape off the main view.
window.addEventListener("pagehide", clearMain);

// Called by the main window when it loads another model or reloads this one.
window.__stbModalModelChanged = (path) => {
  if (!path) return;
  if (path !== modelPath) activeMode = 0;
  modelPath = path;
  el.path.textContent = modelPath;
  run();
};

followHostTheme();
el.path.textContent = modelPath;
run();
