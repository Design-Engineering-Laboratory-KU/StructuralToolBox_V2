#!/usr/bin/env python3
"""固有値解析のマニュアル（.md）→ HTML（KaTeX 付き）と PDF を生成する。

    python3 docs/build_modal_theory_pdf.py

対象は理論マニュアル（modal_analysis_theory）と、はじめてガイド
（modal_analysis_intro）の 2 冊。

PDF は Google Chrome（または Chromium / Edge）のヘッドレス印刷で作る。数式の
描画に KaTeX を CDN から読むので、ネットワーク接続が必要。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# (ファイル名の幹, 表題)
DOCS = (
    ("modal_analysis_theory", "固有値解析 理論マニュアル"),
    ("modal_analysis_intro", "固有値解析 はじめてガイド"),
    ("dynamic_analysis_theory", "時刻歴応答解析 理論マニュアル"),
    ("pushover_analysis_theory", "荷重増分解析 理論マニュアル"),
    ("shell_element_theory", "シェル要素 理論マニュアル"),
    ("dat_record_reference", "入力ファイル（.dat）レコード書式一覧"),
    ("stiffness_matrix_theory", "剛性マトリックス 理論マニュアル"),
)

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "google-chrome",
    "chromium",
    "chromium-browser",
)

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__TITLE__</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" crossorigin="anonymous">
  <style>
    @page {
      size: A4;
      margin: 20mm 18mm 20mm 18mm;
      @bottom-center { content: counter(page); font-size: 9pt; color: #555; }
      @top-right { content: "Structural Toolbox  __TITLE__"; font-size: 8pt; color: #777; }
    }
    @page :first { @top-right { content: ""; } }
    html { font-size: 10.5pt; }
    body {
      box-sizing: border-box; max-width: 900px; margin: 0 auto; padding: 2rem 1.5rem;
      background: #fff; color: #1b1b1f; line-height: 1.75;
      font-family: "Hiragino Sans", "Yu Gothic", "Noto Sans JP", "BIZ UDGothic", sans-serif;
    }
    h1 { font-size: 1.9rem; margin: 0 0 0.3rem; padding-bottom: 0.5rem; border-bottom: 3px solid #2f4a7a; }
    h2 { font-size: 1.3rem; margin: 2rem 0 0.7rem; padding: 0.2rem 0 0.2rem 0.6rem; border-left: 5px solid #2f4a7a; break-after: avoid; }
    h3 { font-size: 1.08rem; margin: 1.4rem 0 0.5rem; break-after: avoid; }
    p { margin: 0.55rem 0; }
    hr { display: none; }
    ul, ol { padding-left: 1.5rem; margin: 0.5rem 0; }
    li { margin: 0.2rem 0; }
    code { font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 0.88em; background: #eef0f4; padding: 0.08em 0.3em; border-radius: 3px; }
    table { border-collapse: collapse; margin: 0.8rem 0; width: 100%; font-size: 0.93rem; break-inside: avoid; }
    th, td { border: 1px solid #b9bec9; padding: 0.35rem 0.6rem; text-align: left; vertical-align: top; }
    th { background: #e8ecf3; font-weight: 600; }
    .katex { font-size: 1.04em; }
    .katex-display { margin: 0.8rem 0; padding: 0.1rem 0; break-inside: avoid; overflow: visible; }
    pre { background: #f3f4f7; border: 1px solid #d5d9e2; border-radius: 4px; padding: 0.6rem 0.8rem; break-inside: avoid; }
    pre code { background: none; padding: 0; }
    blockquote { margin: 0.8rem 0; padding: 0.4rem 0.9rem; border-left: 4px solid #e0a040; background: #fdf7ea; break-inside: avoid; }
    figure { margin: 1rem 0; text-align: center; break-inside: avoid; }
    figure svg { max-width: 100%; height: auto; font-family: inherit; }
    figcaption { font-size: 0.88rem; color: #444; margin-top: 0.3rem; }
    .doc-meta { color: #555; font-size: 0.9rem; margin: 0 0 1.5rem; }
    @media print {
      body { max-width: none; padding: 0; }
      h2 { break-after: avoid; }
    }
  </style>
  <script src="https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js" crossorigin="anonymous"></script>
</head>
<body>
  <article id="content"></article>
  <script>
    const SOURCE = __MD_JSON__;
    const VERSION = __VERSION_JSON__;

    // Markdown would eat the underscores and backslashes of the formulas, so
    // they are swapped for placeholders first and rendered afterwards.
    const formulas = [];
    function stash(tex, display) {
      formulas.push({ tex: tex, display: display });
      return "@@MATH" + (formulas.length - 1) + "@@";
    }
    let text = SOURCE.replace(/\\$\\$([\\s\\S]+?)\\$\\$/g, (m, tex) => "\\n\\n" + stash(tex, true) + "\\n\\n");
    text = text.replace(/\\$([^$\\n]+?)\\$/g, (m, tex) => stash(tex, false));

    let html = marked.parse(text, { gfm: true });
    html = html.replace(/@@MATH(\\d+)@@/g, (m, i) => {
      const f = formulas[Number(i)];
      return katex.renderToString(f.tex, { displayMode: f.display, throwOnError: false });
    });
    const content = document.getElementById("content");
    content.innerHTML = html;

    const meta = document.createElement("p");
    meta.className = "doc-meta";
    meta.textContent = "Structural Toolbox " + VERSION;
    content.querySelector("h1").after(meta);
    document.documentElement.dataset.rendered = "1";
  </script>
</body>
</html>
"""


def build_html(stem: str, title: str) -> Path:
    md_path = ROOT / (stem + ".md")
    out_path = ROOT / (stem + ".html")
    md_text = md_path.read_text(encoding="utf-8")
    version = (ROOT.parent / "VERSION").read_text(encoding="utf-8").strip()
    html = HTML_TEMPLATE.replace("__MD_JSON__", json.dumps(md_text, ensure_ascii=False))
    html = html.replace("__VERSION_JSON__", json.dumps("v" + version))
    html = html.replace("__TITLE__", title)
    out_path.write_text(html, encoding="utf-8")
    return out_path


def find_chrome() -> str | None:
    for candidate in CHROME_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
        found = shutil.which(candidate)
        if found:
            return found
    return None


def build_pdf(html_path: Path) -> Path:
    out_path = html_path.with_suffix(".pdf")
    chrome = find_chrome()
    if chrome is None:
        raise RuntimeError("Chrome / Chromium / Edge が見つかりません。HTML をブラウザで開いて PDF に印刷してください。")
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [
                chrome,
                "--headless=new",
                "--no-pdf-header-footer",
                "--virtual-time-budget=20000",
                "--user-data-dir=" + profile,
                "--print-to-pdf=" + str(out_path),
                html_path.as_uri(),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return out_path


def main() -> int:
    status = 0
    for stem, title in DOCS:
        html = build_html(stem, title)
        print("HTML:", html)
        try:
            print("PDF: ", build_pdf(html))
        except (RuntimeError, subprocess.CalledProcessError) as ex:
            print("PDF を作れませんでした:", ex, file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
