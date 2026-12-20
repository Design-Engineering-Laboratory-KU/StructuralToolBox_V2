"""PDF structural calculation book."""

from dataclasses import dataclass
import os
from typing import Tuple

from stb_reports.calc_book import chapters_general as general
from stb_reports.calc_book import chapters_results as results
from stb_reports.calc_book import figures
from stb_reports.calc_book.context import ReportContext, build_context
from stb_reports.calc_book.document import CalcDocument, CoverField
from stb_reports.calc_book.render_pdf import render_pdf


@dataclass(frozen=True)
class CalcBook:
    output_path: str
    page_count: int
    warnings: Tuple[str, ...]


def build_document(ctx: ReportContext) -> CalcDocument:
    b = ctx.project.building
    program = program_label(ctx.program_version)
    blocks = []
    blocks.extend(general.chapter_general(ctx, figures))
    blocks.extend(general.chapter_policy(ctx))
    blocks.extend(general.chapter_program(ctx))
    blocks.extend(general.chapter_loads(ctx))
    blocks.extend(general.chapter_preparation(ctx))
    blocks.extend(results.chapter_analysis(ctx))
    blocks.extend(results.chapter_checks(ctx))
    blocks.extend(results.chapters_indices(ctx))
    blocks.extend(results.chapter_foundation(ctx))
    blocks.extend(results.chapter_findings(ctx))
    blocks.extend(results.chapter_echo(ctx))
    return CalcDocument(
        title=ctx.project.report.title or "構造計算書",
        project_name=b.name or "-",
        program=program,
        generated_at=ctx.generated_at.strftime("%Y/%m/%d %H:%M:%S"),
        input_id=ctx.input_id,
        designer=b.designer.name,
        cover_fields=cover_fields(b, ctx.program_version),
        blocks=tuple(blocks),
    )


# What an empty designer field shows, on the cover and in the tables alike.
EMPTY_FIELD = "-"


def program_label(program_version):
    """Header text of every page: ``Structural Toolbox  Ver.x``."""

    return "Structural Toolbox  Ver." + (program_version or "-")


def cover_fields(building, program_version):
    """The cover's program / designer fields, shared by every calculation book."""

    d = building.designer
    return (
        CoverField("プログラムの名称", "Structural Toolbox Ver." + (program_version or "-")),
        CoverField("設計者", d.name or EMPTY_FIELD),
        CoverField("資格", d.qualification or EMPTY_FIELD),
        CoverField("登録番号", d.license_number or EMPTY_FIELD),
        CoverField("連絡先", d.contact or EMPTY_FIELD),
    )


def write_calc_book_pdf(output_path, mdl, project, generated_at=None, program_version="") -> CalcBook:
    """Write the book for an already solved model."""

    ctx = build_context(mdl, project, generated_at=generated_at, program_version=program_version)
    pages = render_pdf(build_document(ctx), output_path)
    pages += append_attachments(output_path, attachment_paths(project))
    return CalcBook(output_path=str(output_path), page_count=pages, warnings=ctx.warnings)


def resolve_attachment_paths(project, items):
    """Attachment paths, with relative ones taken from the project file's folder."""

    base = os.path.dirname(os.path.abspath(project.source_path)) if project.source_path else os.getcwd()
    return [os.path.join(base, item) if not os.path.isabs(item) else item for item in items]


def attachment_paths(project):
    """report.attachments as absolute paths."""

    return resolve_attachment_paths(project, project.report.attachments)


def append_attachments(output_path, paths) -> int:
    """Append PDF files after the book, each with a bookmark; return the pages added."""

    if not paths:
        return 0
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        raise ValueError("添付PDFが見つかりません: " + ", ".join(missing))

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=str(output_path))
    added = 0
    # A bookmark to a page that is not in the file yet is stored as a bare page
    # number, which PDF viewers need not follow. So the pages go in first.
    starts = []
    for path in paths:
        reader = PdfReader(path)
        starts.append(len(writer.pages))
        for page in reader.pages:
            writer.add_page(page)
            added += 1
    bookmarked = [(path, start) for path, start in zip(paths, starts) if start < len(writer.pages)]
    if bookmarked:
        parent = writer.add_outline_item(title="添付資料", page_number=bookmarked[0][1])
        for path, start in bookmarked:
            writer.add_outline_item(title=os.path.basename(path), page_number=start, parent=parent)
    with open(output_path, "wb") as fh:
        writer.write(fh)
    return added
