// Shared by the analysis pages (modal.html, dynamic.html, pushover.html),
// which run in a frame inside a pane of the main window (viewer.js).

// The main window: the parent of the frame (or the opener, if a page is
// opened in a window of its own).
export function hostWindow() {
  try {
    if (window.parent && window.parent !== window) return window.parent;
    if (window.opener && !window.opener.closed) return window.opener;
  } catch (_) {
    /* cross-origin */
  }
  return null;
}

export function hostTheme() {
  try {
    const host = hostWindow();
    return (host && host.document.documentElement.getAttribute("data-theme")) || "dark";
  } catch (_) {
    return "dark";
  }
}

// Takes the theme of the main window, and follows it when it changes.
export function followHostTheme(onChange) {
  const apply = () => {
    document.documentElement.setAttribute("data-theme", hostTheme());
    if (onChange) onChange();
  };
  apply();
  try {
    const host = hostWindow();
    if (host) {
      new MutationObserver(apply).observe(host.document.documentElement, {
        attributes: true, attributeFilter: ["data-theme"],
      });
    }
  } catch (_) {
    /* cross-origin */
  }
}

// Colours of a chart for the current theme.
export function chartPalette() {
  return hostTheme() === "light"
    ? { grid: "#dfe4ee", text: "#5b6577", line: "#2f6fb8", cursor: "#c77a10", fill: "#ffffff" }
    : { grid: "#30303c", text: "#8f8ba0", line: "#6fa8dc", cursor: "#e0a040", fill: "#15151b" };
}

// The chart area under the 3D view of the main window: { bar, canvas, doc }.
// Controls for the chart go into bar (create them with doc). Without a main
// window the chart is put at the end of this page.
export function openChartDock(onResize) {
  try {
    const host = hostWindow();
    if (host && host.__stbChartDock) {
      const dock = host.__stbChartDock.open({ onResize: onResize });
      return { bar: dock.bar, canvas: dock.canvas, doc: dock.bar.ownerDocument };
    }
  } catch (_) {
    /* cross-origin */
  }
  const bar = document.createElement("div");
  bar.className = "pn-chart-bar";
  const canvas = document.createElement("canvas");
  canvas.className = "pn-chart";
  document.body.append(bar, canvas);
  window.addEventListener("resize", onResize);
  return { bar: bar, canvas: canvas, doc: document };
}

// A <label>text <select></select></label> for the chart bar.
export function dockSelect(dock, text) {
  const label = dock.doc.createElement("label");
  label.textContent = text + " ";
  const select = dock.doc.createElement("select");
  label.appendChild(select);
  dock.bar.appendChild(label);
  return select;
}

export function dockNote(dock) {
  const span = dock.doc.createElement("span");
  span.className = "chart-dock-note";
  dock.bar.appendChild(span);
  return span;
}
