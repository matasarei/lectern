"""Export · DOCX: a Document as a Word file, with python-docx. Tables are tables; an open
question is its text with a comment listing the candidates; page notes, when asked for,
are comments on the page's first block.

A Document read with its layout is written as an exact copy of its pages (exact.py) unless
running text is asked for."""

from __future__ import annotations

import io
import re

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
from lectern.modules.export_docx.joined import lines_of, part_on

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
    flowing = _flowing_pages(doc)
    unsaid = _unsaid(doc, flowing)
    for i, page in enumerate(doc.pages):
        dpi = page.dpi or DEFAULT_DPI
        if page.placed is None:
            add_section(out, page.size, dpi, margin=FLOW_MARGIN, first=i == 0)
            _flow(out, flowing[page.n], opts)
            if not flowing[page.n]:
                out.add_paragraph()
            continue
        runs: list[Run] = []

        def write(paragraph: Paragraph, text: str, runs: list[Run] = runs) -> list[Run]:
            before = len(paragraph.runs)
            _runs(out, paragraph, text, doubts, opts)
            runs += paragraph.runs[before:]
            return paragraph.runs[before:]

        placed = _without_removed(doc, page.placed)
        anchor = add_page(out, placed, page.size, dpi, doc.root, write, first=i == 0)
        at = runs[0] if runs else anchor.add_run()
        _say_the_rest(out, page, at, unsaid.get(page.n, []), opts)


def _flowing_pages(doc: Document) -> dict[int, list[tuple[Block, str | None, int]]]:
    """What each page read without its layout says: its blocks, and of one that is on printed
    pages too, only the part they don't have."""
    order = reading_order(doc)
    exact = {page.n for page in doc.pages if page.placed is not None}
    pages: dict[int, list[tuple[Block, str | None, int]]] = {}
    shown: set[tuple[str, tuple[int, int]]] = set()
    for page in doc.pages:
        if page.placed is not None:
            continue
        pages[page.n] = here = []
        for block, note, figure in order:
            if page.n not in (block.pages or [block.page]):
                continue
            note = None if block.page in exact else note  # a printed page says its own
            if not block.pages:
                here.append((block, note, figure))
                continue
            part, which = part_on(doc, block, page)
            if (block.id, which) in shown:
                continue  # it went whole on the page before
            shown.add((block.id, which))
            if not (part.rows if block.type == "table" else part.text):
                continue
            there = _marks([part.text, *(c for row in part.rows or [] for c in row)])
            part.doubts = [d for d in block.doubts if d.id in there]
            here.append((part, note, figure))
    return pages


def _without_removed(doc: Document, placed: list[Placed]) -> list[Placed]:
    """The page without what the person removed: the lines of a removed block, or, on a line it
    shares with others, its words."""
    gone = {b.id for b in doc.blocks if removed(b)}
    marks = {d.id for b in doc.blocks if b.id in gone for d in b.doubts}
    if not gone:
        return placed

    def left(lines: list[PlacedLine]) -> list[PlacedLine]:
        kept = []
        for line in lines:
            text = DOUBT_MARK.sub(lambda m: "" if m[1] in marks else m[0], line.text)
            if line.block in gone or (text != line.text and not re.search(r"\w", text)):
                continue
            kept.append(line.model_copy(update={"text": " ".join(text.split())}))
        return kept

    out = []
    for item in placed:
        cells = [c.model_copy(update={"lines": left(c.lines)}) for c in item.cells]
        lines = left(item.lines)
        if item.kind != "text" or lines:
            out.append(item.model_copy(update={"lines": lines, "cells": cells}))
    return out


def _marks(texts: list[str]) -> set[str]:
    return {mark for text in texts for mark in DOUBT_MARK.findall(text)}


def _unsaid(
    doc: Document, flowing: dict[int, list[tuple[Block, str | None, int]]]
) -> dict[int, list[Doubt]]:
    """The questions, open or answered, whose words no page has, by the page to say them on."""
    printed: set[str] = set()
    for blocks in flowing.values():
        printed |= {doubt.id for block, _, _ in blocks for doubt in block.doubts}
    exact = [page.n for page in doc.pages if page.placed is not None]
    found: set[str] = set()  # the blocks with lines of their own
    for page in doc.pages:
        lines = [line for item in page.placed or [] for line in lines_of(item)]
        printed |= _marks([line.text for line in lines])
        found |= {line.block for line in lines if line.block}
    unsaid: dict[int, list[Doubt]] = {}
    for block in doc.blocks:
        for doubt in block.doubts:
            gone_with_its_lines = removed(block) and block.id in found
            if doubt.id in printed or gone_with_its_lines:
                continue
            pages = [doubt_page(doubt), *(block.pages or [block.page])]
            at = next((n for n in pages if n in exact), None)
            if at is not None:
                unsaid.setdefault(at, []).append(doubt)
    return unsaid


def _say_the_rest(
    out: DocxDocument, page: PageInfo, at: Run, unsaid: list[Doubt], opts: ExportOptions
) -> None:
    """What a page has to say that isn't in its text, as comments at its top: its note, when
    asked for, and questions and answers whose words found no line."""
    if page.note.strip() and opts.notes == "comment":
        out.add_comment(at, text=note_text(page.n, page.note), author=AUTHOR)
    for doubt in unsaid:
        if doubt.status == "open":
            text = f"«{doubt.raw}»: {doubt_comment(doubt)}"
        elif not doubt.value:
            text = f"«{doubt.raw}» was removed, but its place on this page wasn't found."
        else:
            text = (
                f"«{doubt.raw}» was answered «{doubt.value}», but its place on this page "
                "wasn't found."
            )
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
