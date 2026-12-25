"""The Document an OCR session publishes (docs/ocr.md, "The Document").

`document.json` is the source of truth: blocks (headings, paragraphs, tables, lists,
signatures, stamps, figures), each with a stable id and its source page, and the doubts in it
with their candidate readings. `document.md` is made from it for the chat to read: every block
starts with an anchor the chat can cite (`{#b3.2 p=3}`), tables stay tables, and open doubts
are marked inline (`⟦1? | open | 10 · 15 · 18⟧`) so a guess is never read as fact.

Where things stand on a page is kept apart from the blocks, in `PageInfo.placed`: the page as
it was printed, for a Word file that looks like the scan. Blocks can't say that, as they leave
running headers out and join what a page break cut in two. A page read without its layout has
none. A block's own `bbox` is always null.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lectern.documents.standard import Family

SCHEMA = "lectern.document/1"
BlockType = Literal["heading", "paragraph", "table", "list", "signature", "stamp", "figure"]
DOUBT_MARK = re.compile(r"\{(d\d+(?:\.\d+)?)\}")  # where a doubt sits: {d3.1}
DOUBT_PAGE = re.compile(r"^d(\d+)\.")


class Doubt(BaseModel):
    id: str  # "d3.1": page 3, first doubt; stays put when other pages change
    raw: str  # what the page seems to say, e.g. "1?"
    status: Literal["open", "resolved"] = "open"
    candidates: list[str] = Field(default_factory=list)
    reason: str = ""
    # the cleanup model, an unsure OCR word, or a word off the same lines elsewhere in the document
    source: Literal["clean", "ocr", "repeat"] = "clean"
    value: str | None = None  # the reading chosen when resolved
    resolved_by: str | None = None


class Block(BaseModel):
    id: str  # "b3.2": page 3, second block
    type: BlockType
    page: int
    pages: list[int] | None = None  # every page it spans, when it continues onto the next
    bbox: list[int] | None = None  # always null: a page's places are PageInfo.placed
    level: int | None = None  # headings: 1-3
    text: str = ""  # {d1} marks a doubt
    rows: list[list[str]] | None = None  # tables; the first row is the header
    label: str | None = None  # figures and stamps: "stamp", "signature", "photo"
    doubts: list[Doubt] = Field(default_factory=list)


Box = tuple[float, float, float, float]  # left, top, right, bottom, in the page image's pixels


class Style(BaseModel):
    """How a printed line is set. The font is the nearest of two everyone has
    (documents/standard.py)."""

    font: Family = "sans"
    size: float = 11.0  # points
    bold: bool = False
    italic: bool = False
    color: str | None = None  # "1F4E79"; None is black
    spacing: float = 0.0  # points between letters, so that the line is as wide as printed


class PlacedLine(BaseModel):
    text: str  # {d1} marks a doubt, which is kept in its block
    bbox: Box
    baseline: float | None = None
    style: Style = Field(default_factory=Style)
    block: str | None = None  # the block it is part of; None for a running header


class Rule(BaseModel):
    """How a table's ruled line looks; as it is here, a plain thin one."""

    width: float = 0.5  # points
    color: str = "808080"


class PlacedCell(BaseModel):
    row: int
    col: int
    row_span: int = 1
    col_span: int = 1
    lines: list[PlacedLine] = Field(default_factory=list)
    fill: str | None = None
    borders: str = ""  # the ruled sides, of "tlbr"
    rules: dict[str, Rule] = Field(default_factory=dict)  # those that are coloured or thick


class Placed(BaseModel):
    """A block of text, a table or a picture where it stands on its page."""

    kind: Literal["text", "table", "picture"]
    bbox: Box
    lines: list[PlacedLine] = Field(default_factory=list)
    fill: str | None = None
    cells: list[PlacedCell] = Field(default_factory=list)
    columns: list[float] = Field(default_factory=list)  # a table's edges: one more than it has
    rows: list[float] = Field(default_factory=list)
    image: str | None = None  # a picture's file, relative to the document's folder
    alt: str = ""  # what a picture says or is
    behind: bool = False  # a picture the page's text is printed on


class PageInfo(BaseModel):
    n: int
    image: str  # relative to the document's folder
    size: tuple[int, int]
    note: str = ""
    blocks: list[str] = Field(default_factory=list)
    failed: str | None = None  # why the page couldn't be cleaned
    dpi: float | None = None  # the image's, which gives the page its size on paper
    placed: list[Placed] | None = None  # None: the page was read without its layout


class Source(BaseModel):
    artifact: str
    pages: int


class Document(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    schema_: str = Field(default=SCHEMA, alias="schema")
    title: str
    version: int = 1
    source: Source
    pages: list[PageInfo] = Field(default_factory=list)
    blocks: list[Block] = Field(default_factory=list)
    # The document's folder, for an exporter to open its pictures. Never in the file.
    root: Path | None = Field(default=None, exclude=True)

    def to_json(self) -> str:
        return self.model_dump_json(by_alias=True, indent=1)

    @classmethod
    def from_json(cls, text: str) -> Document:
        doc = cls.model_validate_json(text)
        doc.root = None  # the reader's to say, whatever a file holds
        return doc

    def has_layout(self) -> bool:
        return any(page.placed is not None for page in self.pages)

    def open_doubts(self) -> list[Doubt]:
        return [d for b in self.blocks for d in b.doubts if d.status == "open"]


def doubt_page(doubt: Doubt) -> int | None:
    """The page a doubt came from: its id says so (d3.1), whatever block it ended up in."""
    match = DOUBT_PAGE.match(doubt.id)
    return int(match.group(1)) if match else None


def covers_block(block: Block, doubt_id: str) -> bool:
    """The doubt is all the block says: its mark once, and no other word (a table's or a
    figure's text never is). Only such a doubt can be answered by removing its block."""
    mark = f"{{{doubt_id}}}"
    if block.type in ("table", "figure") or block.text.count(mark) != 1:
        return False
    return re.search(r"\w", block.text.replace(mark, "")) is None


def removed(block: Block) -> bool:
    """A block the person removed (an invented fragment): its doubt answered with nothing.
    It stays in document.json, so the answer can be taken back, and is left out of
    everything made from it."""
    return any(
        d.status == "resolved" and d.value == "" and covers_block(block, d.id) for d in block.doubts
    )


def render_markdown(doc: Document) -> str:
    """document.md: what the chat reads."""
    lines = [
        "---",
        f"document: {doc.title} · version {doc.version}",
        f"source: {doc.source.artifact} · {doc.source.pages} pages",
        f"open_questions: {len(doc.open_doubts())}",
        "---",
        "",
    ]
    blocks = {b.id: b for b in doc.blocks}
    figures = 0
    for page in doc.pages:
        if page.note:
            lines += [f"> Note for page {page.n} (from you): {page.note}", ""]
        if page.failed:
            lines += [
                f"{{#p{page.n} p={page.n}}} [Page {page.n} wasn't cleaned: {page.failed}]",
                "",
            ]
        for block_id in page.blocks:
            block = blocks.get(block_id)
            if block is None or block.page != page.n or removed(block):
                continue  # a block continued from an earlier page is written there
            if block.type == "figure":
                figures += 1
            lines += [_render_block(block, figures), ""]
    return "\n".join(lines).rstrip() + "\n"


def render_page(doc: Document, number: int) -> str | None:
    """One page's blocks as document.md writes them, or None when the page isn't in the
    Document. A block that began on an earlier page is shown here too."""
    page = next((p for p in doc.pages if p.n == number), None)
    if page is None:
        return None
    if page.failed:
        return f"[Page {number} wasn't cleaned: {page.failed}]"
    blocks = {b.id: b for b in doc.blocks}
    figures = [b.id for b in doc.blocks if b.type == "figure"]
    parts = [
        _render_block(blocks[i], figures.index(i) + 1 if i in figures else 0)
        for i in page.blocks
        if i in blocks and not removed(blocks[i])
    ]
    return "\n\n".join(parts)


def _anchor(block: Block, kind: str = "") -> str:
    pages = f"{block.page}→{block.pages[-1]}" if block.pages else str(block.page)
    return f"{{#{block.id} p={pages}{' ' + kind if kind else ''}}}"


def _render_block(block: Block, figure_number: int) -> str:
    text = _with_doubts(block.text, block.doubts)
    if block.type == "heading":
        return f"{'#' * min(max(block.level or 2, 1), 6)} {text} {_anchor(block)}"
    if block.type == "table":
        return f"{_anchor(block, 'table')}\n" + _table(block)
    if block.type == "list":
        items = [f"- {item}" for item in text.splitlines() if item.strip()]
        return f"{_anchor(block, 'list')}\n" + "\n".join(items)
    if block.type == "figure":
        label = block.label or "image"
        return f"{_anchor(block, 'figure')} [Image {figure_number}: {label} · no cut-out yet]"
    if block.type in ("signature", "stamp"):
        return f"{_anchor(block, block.type)} {text}".rstrip()
    return f"{_anchor(block)} {text}"


def _table(block: Block) -> str:
    rows = [
        [_with_doubts(cell, block.doubts).replace("|", "\\|") for cell in row]
        for row in (block.rows or [])
    ]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    out += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(out)


def _with_doubts(text: str, doubts: list[Doubt]) -> str:
    """{d1} becomes the chosen reading once resolved, or ⟦raw | open | a · b⟧ while open."""
    by_id = {d.id: d for d in doubts}

    def mark(match: re.Match[str]) -> str:
        doubt = by_id.get(match.group(1))
        if doubt is None:
            return match.group(0)
        if doubt.status == "resolved" and doubt.value is not None:
            return doubt.value
        candidates = " · ".join(doubt.candidates)
        return f"⟦{doubt.raw} | open{' | ' + candidates if candidates else ''}⟧"

    return DOUBT_MARK.sub(mark, text)
