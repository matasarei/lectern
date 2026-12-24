"""Export · DOCX: a Document as a Word file, with python-docx. Tables are tables; an open
question is its text with a comment listing the candidates; page notes, when asked for,
are comments on the page's first block.

A Document read with its layout is written as an exact copy of its pages (exact.py) unless
running text is asked for."""

from __future__ import annotations

import io

import docx
from docx.document import Document as DocxDocument
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from lectern.agent.tools import AgentTool
from lectern.documents.document import (
    DOUBT_MARK,
    Block,
    Document,
    Doubt,
    PageInfo,
    Placed,
    PlacedLine,
    doubt_page,
    removed,
)
from lectern.documents.export import (
    ExportOptions,
    doubt_comment,
    figure_placeholder,
    inline_doubt,
    note_text,
    reading_order,
    segments,
)
from lectern.modules import ToolEnv
from lectern.modules.export_docx.exact import add_page, add_section

AUTHOR = "Lectern"
DEFAULT_DPI = 300.0  # a page image's, when the document doesn't say
FLOW_MARGIN = 56.0  # points, about 2 cm: around running text between exact pages


class DocxExporter:
    format = "docx"
    title = "Export · DOCX"
    extension = ".docx"
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    capabilities = frozenset({"tables", "comments", "layout"})

    def export(self, doc: Document, opts: ExportOptions) -> bytes:
        out = docx.Document()
        out.core_properties.title = doc.title
        if doc.has_layout() and opts.layout != "flow":
            _exact_pages(out, doc, opts)
        else:
            _flow(out, reading_order(doc), opts)
        buffer = io.BytesIO()
        out.save(buffer)
        return buffer.getvalue()


def _flow(
    out: DocxDocument, blocks: list[tuple[Block, str | None, int]], opts: ExportOptions
) -> None:
    for block, note, figure in blocks:
        first = _block(out, block, figure, opts)
        if note is not None and opts.notes == "comment" and first is not None:
            out.add_comment(first, text=note_text(block.page, note), author=AUTHOR)


def _exact_pages(out: DocxDocument, doc: Document, opts: ExportOptions) -> None:
    """Each page as printed. One read without its layout (a handwritten one) is running text on
    a page of its size."""
    doubts = [d for b in doc.blocks for d in b.doubts]
    gone = {b.id for b in doc.blocks if removed(b)}
    printed = _printed(doc)
    unsaid = [d for d in doubts if d.status == "open" and d.id not in printed]
    flowing = reading_order(doc)
    shown: set[str] = set()  # the blocks already written as running text
    for i, page in enumerate(doc.pages):
        dpi = page.dpi or DEFAULT_DPI
        if page.placed is None:
            add_section(out, page.size, dpi, margin=FLOW_MARGIN, first=i == 0)
            here = [x for x in flowing if page.n in (x[0].pages or [x[0].page])]
            _flow(out, [x for x in here if x[0].id not in shown], opts)
            shown |= {block.id for block, _, _ in here}
            if not here:
                out.add_paragraph()
            continue
        runs: list[Run] = []

        def write(paragraph: Paragraph, text: str, runs: list[Run] = runs) -> list[Run]:
            before = len(paragraph.runs)
            _runs(out, paragraph, text, doubts, opts)
            runs += paragraph.runs[before:]
            return paragraph.runs[before:]

        placed = [_without(item, gone) for item in page.placed]
        add_page(out, placed, page.size, dpi, doc.root, write, first=i == 0)
        at = runs[0] if runs else out.paragraphs[-1].add_run()
        _say_the_rest(out, page, at, unsaid, opts)


def _without(item: Placed, blocks: set[str]) -> Placed:
    """The item without the lines of blocks the person removed."""
    kept = [line for line in item.lines if line.block not in blocks]
    return item.model_copy(update={"lines": kept})


def _printed(doc: Document) -> set[str]:
    """The questions whose marks some page prints, as an exact copy or as running text."""
    texts = []
    for page in doc.pages:
        if page.placed is None:
            here = [b for b in doc.blocks if page.n in (b.pages or [b.page])]
            texts += [t for b in here for t in [b.text, *(c for row in b.rows or [] for c in row)]]
        else:
            texts += [line.text for item in page.placed for line in _all_lines(item)]
    return {mark for text in texts for mark in DOUBT_MARK.findall(text)}


def _all_lines(item: Placed) -> list[PlacedLine]:
    return item.lines + [line for cell in item.cells for line in cell.lines]


def _say_the_rest(
    out: DocxDocument, page: PageInfo, at: Run, unsaid: list[Doubt], opts: ExportOptions
) -> None:
    """What a page has to say that isn't in its text, as comments at its top: its note, when
    asked for, and open questions whose words found no line."""
    if page.note.strip() and opts.notes == "comment":
        out.add_comment(at, text=note_text(page.n, page.note), author=AUTHOR)
    for doubt in unsaid:
        if doubt_page(doubt) == page.n:
            text = f"«{doubt.raw}»: {doubt_comment(doubt)}"
            out.add_comment(at, text=text, author=AUTHOR)


def _runs(
    out: DocxDocument, paragraph: Paragraph, text: str, doubts: list[Doubt], opts: ExportOptions
):  # noqa: ANN202
    """Write `text` into the paragraph; returns its first run (where a note can attach)."""
    first = None
    for run_text, doubt in segments(text, doubts) or [("", None)]:
        if doubt is None:
            run = paragraph.add_run(run_text)
        elif opts.open_doubts == "comment":
            run = paragraph.add_run(doubt.raw)
            out.add_comment(run, text=doubt_comment(doubt), author=AUTHOR)
        else:
            run = paragraph.add_run(inline_doubt(doubt))
        first = first or run
    return first


def _block(out: DocxDocument, block: Block, figure: int, opts: ExportOptions):  # noqa: ANN202
    if block.type == "heading":
        return _runs(
            out, out.add_heading(level=min(block.level or 2, 9)), block.text, block.doubts, opts
        )
    if block.type == "table":
        rows = block.rows or []
        if not rows:
            return None
        width = max(len(r) for r in rows)
        table = out.add_table(rows=len(rows), cols=width)
        table.style = "Table Grid"
        first = None
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                paragraph = table.cell(r, c).paragraphs[0]
                run = _runs(out, paragraph, cell, block.doubts, opts)
                if r == 0 and run is not None:
                    run.bold = True
                first = first or run
        return first
    if block.type == "list":
        first = None
        for item in (i for i in block.text.splitlines() if i.strip()):
            run = _runs(out, out.add_paragraph(style="List Bullet"), item, block.doubts, opts)
            first = first or run
        return first
    if block.type == "figure":
        return out.add_paragraph().add_run(figure_placeholder(block, figure))
    return _runs(out, out.add_paragraph(), block.text, block.doubts, opts)


class DocxModule:
    id = "export-docx"

    def tools(self, env: ToolEnv) -> list[AgentTool]:
        return []

    def exporters(self) -> list[DocxExporter]:
        return [DocxExporter()]


module = DocxModule()
