"""木造壁量計算書 as a PDF calculation book (same layout as ``stb report``).

The blocks built by ``wall_quantity_report`` (h / p / ul / table / svg) are
converted into calc_book blocks and rendered by ``calc_book.render_pdf``: cover,
table of contents with bookmarks, page header and footer, § chapters.
"""

import os
import re

from stb_reports.calc_book import cover_fields, program_label
from stb_reports.calc_book.context import _input_id, _read_dat
from stb_reports.calc_book.document import (
    CENTER,
    LEFT,
    RIGHT,
    CalcDocument,
    Cell,
    Column,
    Figure,
    Heading,
    Table,
    Text,
    key_value_table,
)
from stb_reports.calc_book.render_pdf import (
    CELL_PADDING,
    FONT,
    FONT_BOLD,
    FRAME_HEIGHT,
    FRAME_WIDTH,
    register_fonts,
    render_pdf,
    text_width,
)
from stb_reports.wall_quantity_figures import draw_scene

OVERVIEW_TITLE = "建築物の概要"
TEXT_SIZE = 8.0
NOTE_SIZE = 7.5
LIST_INDENT = 8.0
TABLE_FONT = 7.0
WIDE_TABLE_FONT = 6.5
FIGURE_MAX_HEIGHT = FRAME_HEIGHT * 0.62

_NUMBERED = re.compile(r"^\d+(\.\d+)*\.?\s+")
_NUMERIC = re.compile(r"^[-+]?[\d,]*\.?\d+(\s*[*（(].*)?$|^∞$")
_STATUS_WORDS = ("OK", "NG", "1/2超", "仕様選定済", "要検討", "未検討", "構造計算による")
_FULLWIDTH_DIGITS = str.maketrans("0123456789", "０１２３４５６７８９")


def write_wall_quantity_pdf(output_path, mdl, project, report, program_version="") -> int:
    """Render ``report`` (from build_wall_quantity_report) to ``output_path``; return the body page count."""

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    return render_pdf(build_wall_quantity_document(mdl, project, report, program_version), output_path)


def build_wall_quantity_document(mdl, project, report, program_version="") -> CalcDocument:
    b = project.building
    lines = _read_dat(mdl)
    return CalcDocument(
        title=report.title or "壁量計算書",
        project_name=b.name or "-",
        program=program_label(program_version),
        generated_at=report.generated_at.strftime("%Y/%m/%d %H:%M:%S"),
        input_id=_input_id(lines) if lines else "-",
        designer=b.designer.name,
        cover_fields=cover_fields(b, program_version),
        blocks=tuple(to_calc_blocks(report.blocks)),
        subject="壁量計算書",
    )


# ---------------------------------------------------------------------------
# Block conversion


def to_calc_blocks(blocks):
    """HTML-report blocks -> calc_book blocks.

    The report title (h1) opens §1 (建築物の概要); unnumbered h2 before the first
    numbered one (総合判定) stays in that chapter. Every other h2 is a § chapter
    (new page) and h3 its sections; numbers are given again in order.
    """

    register_fonts()   # column widths are measured with the book's font
    out = []
    chapter = 0
    section = 0
    numbered_seen = False
    for blk in blocks:
        kind = blk[0]
        if kind == "h":
            level, text = blk[1], blk[2]
            numbered = bool(_NUMBERED.match(text))
            numbered_seen = numbered_seen or numbered
            if level == 1:
                chapter, section = chapter + 1, 0
                out.append(Heading(1, _chapter_title(chapter, OVERVIEW_TITLE)))
            elif level == 2 and (numbered_seen or chapter == 0):
                chapter, section = chapter + 1, 0
                out.append(Heading(1, _chapter_title(chapter, _strip_number(text))))
            else:
                section += 1
                out.append(Heading(2, "{0}.{1} {2}".format(chapter, section, _strip_number(text))))
        elif kind == "p":
            out.append(Text(blk[1], size=NOTE_SIZE if blk[2] == "note" else TEXT_SIZE))
        elif kind == "ul":
            out.extend(Text("・" + item, size=NOTE_SIZE, indent=LIST_INDENT) for item in blk[1])
        elif kind == "table":
            out.append(_table(blk[1], blk[2], blk[3]))
        elif kind == "svg":
            scene = blk[3] if len(blk) > 3 else None
            if scene is not None:
                out.append(_figure(scene, blk[2]))
        # "break": a § chapter already starts a new page
    return out


def _chapter_title(number, text):
    return "§{0}．{1}".format(str(number).translate(_FULLWIDTH_DIGITS), text)


def _strip_number(text):
    return _NUMBERED.sub("", text, count=1)


def _is_status(text):
    return any(text.startswith(w) for w in _STATUS_WORDS)


def _cell(value):
    text = str(value)
    if text == "-":
        return Cell(text, align=CENTER)
    if _NUMERIC.match(text):
        return Cell(text, align=RIGHT)
    if _is_status(text):
        return Cell(text, align=CENTER, bold=text.startswith("NG") or text in ("要検討", "1/2超"))
    return Cell(text, align=LEFT)


def _header_label(text):
    return text.replace(" (", "\n(")


def _table(head, rows, cls):
    if cls == "kv":
        return key_value_table(rows, width_ratio=0.8)
    size = WIDE_TABLE_FONT if cls == "wide" else TABLE_FONT
    labels = [_header_label(h) for h in head]
    widths = []
    for i, label in enumerate(labels):
        texts = label.split("\n") + [str(r[i]) for r in rows if i < len(r)]
        font = FONT_BOLD
        measured = max(text_width(t, font, size) for t in texts if t) if any(texts) else 0.0
        widths.append(max(measured, size * 2.0) + 2.0 * CELL_PADDING + 2.0)
    natural = sum(widths)
    return Table(
        columns=tuple(Column(label, w, LEFT) for label, w in zip(labels, widths)),
        rows=tuple(tuple(_cell(v) for v in r) for r in rows),
        font_size=size,
        width_ratio=min(1.0, natural * 1.15 / FRAME_WIDTH),
    )


def _figure(scene, caption):
    height = min(FIGURE_MAX_HEIGHT, FRAME_WIDTH * scene.height / scene.width)

    def paint(c, width, h):
        register_fonts()
        draw_scene(c, scene, width, h, font=FONT, font_bold=FONT_BOLD)

    return Figure(height, paint, title=caption)
