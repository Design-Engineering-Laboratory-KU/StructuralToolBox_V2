import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const params = new URLSearchParams(window.location.search);
const modelPath = params.get("path") || "";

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
  host: document.getElementById("mdCanvasHost"),
};

const COLORS = {
  background: 0x1a1a22,
  ghost: 0x5a5a6c,
  shape: 0x4e8ac6,
  mass: 0xe0a040,
  support: 0x6fbf73,
};

let view = null;       // last /api/modal response
let activeMode = 0;
let span = 1;          // model size, for the display scale

function guiApiOrigin() {
  if (window.__stbGuiOrigin && window.__stbGuiOrigin !== "null") {
    return window.__stbGuiOrigin;
  }
  try {
    if (window.opener && window.opener.__stbGuiOrigin) {
      return window.opener.__stbGuiOrigin;
    }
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

// ---------------------------------------------------------------- 3D view

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio || 1);
renderer.setClearColor(COLORS.background);
el.host.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 10000);
camera.up.set(0, 0, 1);  // the model is Z-up
const controls = new OrbitControls(camera, renderer.domElement);

let ghostLines = null;
let shapeLines = null;
let massPoints = null;
let supportPoints = null;

function resize() {
  const w = el.host.clientWidth || 1;
  const h = el.host.clientHeight || 1;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}

function disposeObject(obj) {
  if (!obj) return;
  scene.remove(obj);
  obj.geometry.dispose();
  obj.material.dispose();
}

function segmentPositions(nodes, elements) {
  const pos = new Float32Array(elements.length * 6);
  elements.forEach((e, k) => {
    for (let c = 0; c < 2; c++) {
      const n = nodes[e[c]];
      pos[k * 6 + c * 3] = n[1];
      pos[k * 6 + c * 3 + 1] = n[2];
      pos[k * 6 + c * 3 + 2] = n[3];
    }
  });
  return pos;
}

function pointCloud(nodes, indices, color, size) {
  const pos = new Float32Array(indices.length * 3);
  indices.forEach((i, k) => {
    pos[k * 3] = nodes[i][1];
    pos[k * 3 + 1] = nodes[i][2];
    pos[k * 3 + 2] = nodes[i][3];
  });
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  return new THREE.Points(
    geo,
    new THREE.PointsMaterial({ color: color, size: size, sizeAttenuation: false })
  );
}

function buildScene(resetCamera) {
  [ghostLines, shapeLines, massPoints, supportPoints].forEach(disposeObject);
  ghostLines = shapeLines = massPoints = supportPoints = null;
  if (!view) return;

  const nodes = view.nodes;
  const box = new THREE.Box3();
  nodes.forEach((n) => box.expandByPoint(new THREE.Vector3(n[1], n[2], n[3])));
  const size = box.getSize(new THREE.Vector3());
  span = Math.max(size.x, size.y, size.z, 1e-6);

  const base = segmentPositions(nodes, view.elements);
  const ghostGeo = new THREE.BufferGeometry();
  ghostGeo.setAttribute("position", new THREE.BufferAttribute(base, 3));
  ghostLines = new THREE.LineSegments(
    ghostGeo,
    new THREE.LineBasicMaterial({ color: COLORS.ghost, transparent: true, opacity: 0.55 })
  );
  scene.add(ghostLines);

  const shapeGeo = new THREE.BufferGeometry();
  shapeGeo.setAttribute("position", new THREE.BufferAttribute(base.slice(), 3));
  shapeLines = new THREE.LineSegments(
    shapeGeo,
    new THREE.LineBasicMaterial({ color: COLORS.shape })
  );
  scene.add(shapeLines);

  const massIdx = [];
  nodes.forEach((n, i) => { if (n[4] > 0) massIdx.push(i); });
  massPoints = pointCloud(nodes, massIdx, COLORS.mass, 6);
  massPoints.userData.indices = massIdx;
  scene.add(massPoints);

  supportPoints = pointCloud(nodes, view.supports, COLORS.support, 7);
  scene.add(supportPoints);

  if (resetCamera) {
    const center = box.getCenter(new THREE.Vector3());
    controls.target.copy(center);
    camera.position.copy(center).add(new THREE.Vector3(-1.1, -1.6, 0.9).multiplyScalar(span * 1.3));
    camera.near = span / 1000;
    camera.far = span * 100;
    camera.updateProjectionMatrix();
    controls.update();
  }
}

// Mode shapes are scaled to a largest translation of 1, so this is the
// largest displacement drawn, as a fraction of the model size.
function displayAmplitude() {
  return (Number(el.scale.value) / 100) * 0.25 * span;
}

function updateShape(phase) {
  if (!view || !shapeLines || !view.shapes.length) return;
  const shape = view.shapes[activeMode];
  const nodes = view.nodes;
  const amp = displayAmplitude() * phase;

  const pos = shapeLines.geometry.attributes.position;
  view.elements.forEach((e, k) => {
    for (let c = 0; c < 2; c++) {
      const n = nodes[e[c]];
      const d = shape[e[c]];
      pos.setXYZ(k * 2 + c, n[1] + d[0] * amp, n[2] + d[1] * amp, n[3] + d[2] * amp);
    }
  });
  pos.needsUpdate = true;

  if (massPoints) {
    massPoints.visible = el.showMass.checked;
    const mp = massPoints.geometry.attributes.position;
    massPoints.userData.indices.forEach((i, k) => {
      const n = nodes[i];
      const d = shape[i];
      mp.setXYZ(k, n[1] + d[0] * amp, n[2] + d[1] * amp, n[3] + d[2] * amp);
    });
    mp.needsUpdate = true;
  }
}

function frame(timeMs) {
  // One cycle every two seconds regardless of the mode's real period.
  const phase = el.animate.checked ? Math.sin((timeMs / 1000) * Math.PI) : 1;
  updateShape(phase);
  controls.update();
  renderer.render(scene, camera);
  window.requestAnimationFrame(frame);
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

async function run(resetCamera) {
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
    buildScene(false);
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
  buildScene(resetCamera);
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
el.btnRun.addEventListener("click", () => run(false));
el.btnSave.addEventListener("click", saveText);
el.modes.addEventListener("keydown", (ev) => { if (ev.key === "Enter") run(false); });
el.massLc.addEventListener("keydown", (ev) => { if (ev.key === "Enter") run(false); });
window.addEventListener("resize", resize);
new ResizeObserver(resize).observe(el.host);

el.path.textContent = modelPath;
resize();
window.requestAnimationFrame(frame);
run(true);
