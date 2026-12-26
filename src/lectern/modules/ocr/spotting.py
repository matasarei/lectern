"""Read a page with its layout: every line with its place, and tables as tables.

An OCR model with a `spotting` prompt (the catalog's `ocr:` block) gives each line of the page
followed by its four corners, as special tokens from 0 to 1000. The layout model
(lectern.modules.ocr.layout) says which part of the page is a table or a picture. Each table is
then cut out and read again with the `table` prompt, which gives its cells and their spans.

From these the page's text is written in reading order, with tables as HTML, for cleanup to read
like any other reading; the places are kept beside it (`p001.<model>.layout.json`).

Read as one picture with the plain prompt, an invoice came back column by column and without
its last column; read this way it is whole, and no less accurate line by line.
"""

from __future__ import annotations

import asyncio
import dataclasses
import html
import logging
import re
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median

import httpx2
from pydantic import BaseModel, Field

from lectern.catalog.catalog import OcrSettings
from lectern.documents.document import Rule, Style
from lectern.modules.ocr.layout import Box, Kind, Region
from lectern.modules.ocr.recognise import (
    END,
    PageText,
    RecogniseFailed,
    model_input,
    recognise,
    recognise_png,
)

log = logging.getLogger(__name__)

SPOT = re.compile(r"((?:<\|LOC_\d+\|>)+)")
CORNER = re.compile(r"<\|LOC_(\d+)\|>")
FULL = 1000  # a corner's place: thousandths of the page's width or height
CELL = re.compile(r"<(fcel|ecel|lcel|ucel|xcel|nl)>")
NUMBER = re.compile(r"\d+")
# An amount, with its marks: a point or comma between digits, or a space before a group of three.
AMOUNT = re.compile(r"\d+(?:(?:[.,]|[ \u00a0\u202f'’](?=\d{3}(?!\d)))\d+)*")
AMOUNT_MARK = re.compile(r"[^\d]")
SPECIAL = re.compile(r"<\|LOC_\d+\|>|<(?:fcel|ecel|lcel|ucel|xcel|nl)>|</s>")
TABLE_MARGIN = 0.01  # of the page's width, around a table cut out of it
SAME_ROW = 0.5  # two lines sharing this much of the lower one's height stand side by side
NEXT_LINE = 1.2  # a line this many heights below another, or less, goes on from it
IN_TABLE = 0.7  # how alike a line and a cell must be for the line to be the cell's


class SpottedLine(BaseModel):
    text: str
    box: Box
    # What modules/ocr/style.py measured on the scan; none on a page read before it did.
    style: Style | None = None
    baseline: float | None = None
    match: float | None = None  # how like print it looks, from 0 to 1


class TableCell(BaseModel):
    row: int
    col: int
    row_span: int = 1
    col_span: int = 1
    text: str = ""
    lines: list[int] = Field(default_factory=list)  # the spotted lines it is, as in PagePart
    fill: str | None = None  # measured, as the ruled sides are
    borders: str = ""
    rules: dict[str, Rule] = Field(default_factory=dict)


class PagePart(BaseModel):
    """A block of text, a table or a picture, with its lines (indexes into the page's)."""

    kind: Kind
    label: str = ""  # the layout model's; empty for lines it gave no region
    box: Box
    lines: list[int] = Field(default_factory=list)
    cells: list[TableCell] = Field(default_factory=list)
    fill: str | None = None  # the colour behind it, when that isn't the page's
    columns: list[float] = Field(default_factory=list)  # a table's edges, one more than it has
    rows: list[float] = Field(default_factory=list)


class PageLayout(BaseModel):
    """What is where on one page, in its image's pixels; the parts are in reading order."""

    size: tuple[int, int]
    lines: list[SpottedLine] = Field(default_factory=list)
    parts: list[PagePart] = Field(default_factory=list)
    leftovers: list[Box] = Field(default_factory=list)  # ink that is in none of them


async def read_page(
    client: httpx2.AsyncClient, image: Path, settings: OcrSettings, regions: list[Region] | None
) -> PageText:
    """The page's reading, with its layout when the model can give places and the page was
    looked at (`regions` isn't None). Otherwise, or when the reply can't be used (failed, empty,
    cut off, or a line without its place), the page is read with the plain prompt."""

    async def plain() -> PageText:
        return await recognise(client, image, prompt=settings.prompt, max_side=settings.max_side)

    if settings.spotting is None or settings.table is None or regions is None:
        return await plain()
    try:
        spotted = await recognise(
            client, image, prompt=settings.spotting, max_side=settings.max_side
        )
    except RecogniseFailed:
        return await plain()  # and if the server itself is gone, that says so
    size = await asyncio.to_thread(_size, image)
    lines = None if spotted.cut_off else parse_lines(spotted.text, size)
    if not lines:  # nothing found on a page is worth a second look, too
        read = await plain()
        return dataclasses.replace(read, seconds=round(read.seconds + spotted.seconds, 2))
    replies = [spotted]
    tables: dict[int, list[TableCell]] = {}
    for i, region in enumerate(regions):
        if region.kind != "table":
            continue
        png = await asyncio.to_thread(model_input, image, settings.max_side, _around(region, size))
        try:
            reply = await recognise_png(client, png, prompt=settings.table)
        except RecogniseFailed as exc:
            log.warning("A table couldn't be read apart, so it stays as lines: %s", exc)
            continue
        replies.append(reply)
        cells = [] if reply.cut_off else parse_table(reply.text)
        if cells:
            tables[i] = cells
    layout = arrange(size, lines, regions, tables)
    return PageText(
        text=page_markdown(layout),
        tokens=_tokens(replies),
        prompt_tokens=_total(r.prompt_tokens for r in replies),
        completion_tokens=_total(r.completion_tokens for r in replies),
        seconds=round(sum(r.seconds for r in replies), 2),
        cut_off=False,
        layout=layout.model_dump(mode="json"),
    )


def _size(image: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(image) as page:
        return page.size


def _around(region: Region, size: tuple[int, int]) -> tuple[int, int, int, int]:
    margin = TABLE_MARGIN * size[0]
    x0, y0, x1, y1 = region.box
    return (
        max(0, int(x0 - margin)), max(0, int(y0 - margin)),
        min(size[0], int(x1 + margin) + 1), min(size[1], int(y1 + margin) + 1),
    )  # fmt: skip


def _total(counts: Iterable[int | None]) -> int | None:
    known = [c for c in counts if c is not None]
    return sum(known) if known else None


def _tokens(replies: list[PageText]) -> list[tuple[str, float]] | None:
    """The replies' tokens for `unsure_words`: a place or a cell's mark is no word, and ends
    the one before it."""
    if all(r.tokens is None for r in replies):
        return None
    out: list[tuple[str, float]] = []
    for reply in replies:
        for token, logprob in reply.tokens or []:
            if SPECIAL.fullmatch(token.strip()):
                if out and out[-1][0] != "\n":
                    out.append(("\n", 0.0))
            else:
                out.append((token, logprob))
        out.append(("\n", 0.0))
    return out


def parse_lines(text: str, size: tuple[int, int]) -> list[SpottedLine] | None:
    """The lines of a spotting reply, or None when some text has no place: a reading that
    can't say where a line is can't promise it found every line either."""
    pieces = SPOT.split(text.replace(END, ""))
    lines = []
    for i in range(0, len(pieces), 2):
        words = " ".join(pieces[i].split())
        corners = CORNER.findall(pieces[i + 1]) if i + 1 < len(pieces) else []
        if not words:
            continue
        if len(corners) != 8:
            return None
        xs = [min(int(c), FULL) * size[0] / FULL for c in corners[0::2]]
        ys = [min(int(c), FULL) * size[1] / FULL for c in corners[1::2]]
        lines.append(SpottedLine(text=words, box=(min(xs), min(ys), max(xs), max(ys))))
    return lines


def parse_table(text: str) -> list[TableCell]:
    """The cells of a table reply: `<fcel>` starts a cell and `<ecel>` is an empty one;
    `<lcel>` is more of the cell to its left, `<ucel>` of the one above, `<xcel>` of both;
    `<nl>` ends a row. Empty when the reply isn't a table."""
    pieces = CELL.split(text.replace(END, ""))
    owners: dict[tuple[int, int], TableCell] = {}
    cells: list[TableCell] = []
    row = col = 0
    for mark, content in zip(pieces[1::2], pieces[2::2], strict=True):
        if mark == "nl":
            row, col = row + 1, 0
            continue
        left, above = owners.get((row, col - 1)), owners.get((row - 1, col))
        owner = above if mark in ("ucel", "xcel") else left if mark == "lcel" else None
        # Only a whole rectangle can be one cell: a mark that would make another shape is
        # taken as a cell of its own.
        if owner is not None and mark == "ucel" and owner.col != col:
            owner = None
        if owner is not None:
            owner.row_span = max(owner.row_span, row - owner.row + 1)
            owner.col_span = max(owner.col_span, col - owner.col + 1)
        else:
            owner = TableCell(row=row, col=col, text=" ".join(content.split()))
            cells.append(owner)
        owners[(row, col)] = owner
        col += 1
    return cells if any(c.text for c in cells) and _one_owner_each(cells) else []


def _one_owner_each(cells: list[TableCell]) -> bool:
    """No place of the table is held by two cells."""
    held: set[tuple[int, int]] = set()
    for cell in cells:
        for r in range(cell.row, cell.row + cell.row_span):
            for c in range(cell.col, cell.col + cell.col_span):
                if (r, c) in held:
                    return False
                held.add((r, c))
    return True


def arrange(
    size: tuple[int, int],
    lines: list[SpottedLine],
    regions: list[Region],
    tables: dict[int, list[TableCell]],
) -> PageLayout:
    """Every line in one part of the page, and the parts in reading order. Lines outside
    every region are grouped by their places: none is left out."""
    parts = [
        # A table whose cells couldn't be read is its lines.
        PagePart(kind="text" if r.kind == "table" and i not in tables else r.kind,
                 label=r.label, box=r.box, cells=tables.get(i, []))
        for i, r in enumerate(regions)
    ]  # fmt: skip
    loose: list[int] = []
    for n, line in enumerate(lines):
        x, y = (line.box[0] + line.box[2]) / 2, (line.box[1] + line.box[3]) / 2
        inside = [p for p in parts if p.box[0] <= x <= p.box[2] and p.box[1] <= y <= p.box[3]]
        # A table's lines are its own, whatever else was found inside it. Otherwise the smallest
        # region that holds the line: a caption inside a wide block is the caption's.
        part = min(inside, key=lambda p: (p.kind != "table", _area(p.box)), default=None)
        if part is None:
            loose.append(n)
        else:
            part.lines.append(n)
    for part in parts:
        if part.kind == "table":
            strays = _claim(part, lines)
            part.lines = [n for n in part.lines if n not in strays]
            loose += strays
    parts = [p for p in parts if p.lines or p.kind != "text"]
    for group in _grouped(loose, lines):
        box = _around_all([lines[n].box for n in group])
        parts.append(PagePart(kind="text", box=box, lines=group))
    for part in parts:
        part.lines = [n for row in rows_of(part.lines, lines) for n in row]
    heights = [line.box[3] - line.box[1] for line in lines]
    return PageLayout(
        size=size, lines=lines, parts=in_reading_order(parts, median(heights) if heights else 1.0)
    )


def _area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _around_all(boxes: list[Box]) -> Box:
    return (
        min(b[0] for b in boxes), min(b[1] for b in boxes),
        max(b[2] for b in boxes), max(b[3] for b in boxes),
    )  # fmt: skip


def _claim(table: PagePart, lines: list[SpottedLine]) -> list[int]:
    """Give each of a table's lines to the cell it is, and return the ones that are no
    cell's: a title the table's reading left out, a row it missed. Each cell takes only as
    much text as it holds, so a value read twice on the page and once in the table is missed
    once, not never."""
    cells = table.cells
    room = [len(_letters(cell.text)) for cell in cells]
    left = sorted(table.lines, key=lambda n: -len(lines[n].text))
    # Exact matches first, over the whole table: a line read a letter differently mustn't take
    # the cell another line is. Then the longest first: they are the surest.
    for enough in (1.0, IN_TABLE):
        waiting, left = left, []
        for n in waiting:
            line = lines[n].text
            size = len(_letters(line))
            scores = [
                _alike(line, cell.text) if room[i] >= size / 2 else 0.0
                for i, cell in enumerate(cells)
            ]
            best = max(range(len(cells)), key=lambda i: (scores[i], -_distance(lines[n], i, table)))
            if scores[best] >= enough:
                cells[best].lines.append(n)
                room[best] -= size
            else:
                left.append(n)
    # Or a row given as one line: its words are those of the row's cells that have no line.
    rows = [
        Counter(w for c in cells if c.row == row and not c.lines for w in _words(c.text))
        for row in {c.row for c in cells}
    ]
    return [
        n
        for n in left
        if len(words := _words(lines[n].text)) < 2 or not any(Counter(words) <= r for r in rows)
    ]


def _words(text: str) -> list[str]:
    return text.casefold().split()


def _letters(text: str) -> str:
    return "".join(text.split()).casefold()


def _alike(line_text: str, cell_text: str) -> float:
    """How surely the line is the cell's text, or one line of it, from 0 to 1. Its numbers must
    be the cell's: "200.00" is nearly "100.00" letter by letter, and another value."""
    line, cell = _letters(line_text), _letters(cell_text)
    if not line or not cell:
        return 0.0
    if line == cell:
        return 1.0
    # With their spaces ("05.01.2026 100" is two numbers) or without ("5 000" read as "5000"),
    # or as amounts ("1880.00" read for "1,880.00", and "18.80" isn't it).
    if not (
        _numbers_in(line_text, cell_text)
        or _numbers_in(line, cell)
        or _amounts(line_text) <= _amounts(cell_text)
    ):
        return 0.0
    if line in cell:
        return 0.95
    whole = SequenceMatcher(None, line, cell, autojunk=False)
    if len(cell) <= 1.5 * len(line):
        return min(whole.ratio(), 0.99)
    # One line of a cell that has several, read a letter differently.
    same = whole.get_matching_blocks()
    run, total = max(m.size for m in same), sum(m.size for m in same)
    return 0.9 if run >= 0.6 * len(line) and total >= 0.9 * len(line) else 0.0


def _numbers_in(line: str, cell: str) -> bool:
    return Counter(NUMBER.findall(line)) <= Counter(NUMBER.findall(cell))


def _amounts(text: str) -> Counter[str]:
    return Counter(_amount(found) for found in AMOUNT.findall(text))


def _amount(text: str) -> str:
    """An amount without its thousands marks: "1,880.00", "1.880,00", "1 880,00" and "1880.00"
    are all "1880.00". The last point or comma is the decimal one unless three digits follow it
    ("1,880" is 1880, "18.80" is not). What isn't an amount, a date, stays as it is."""
    groups, marks = NUMBER.findall(text), AMOUNT_MARK.findall(text)
    point, decimals = None, ""
    if marks and marks[-1] in ".," and len(groups[-1]) != 3:
        point, decimals = marks.pop(), "." + groups.pop()
    # The thousands marks: one kind, not the decimal one, between groups of three.
    if marks and (
        len(set(marks)) > 1
        or marks[0] == point
        or len(groups[0]) > 3
        or any(len(group) != 3 for group in groups[1:])
    ):
        return text
    return "".join(groups) + decimals


def _distance(line: SpottedLine, cell: int, table: PagePart) -> float:
    """How far a line is from where a cell should be, were all rows and columns alike: which
    of two equal cells ("100.00" twice in a row) it is."""
    rows = max(c.row + c.row_span for c in table.cells)
    columns = max(c.col + c.col_span for c in table.cells)
    x0, y0, x1, y1 = table.box
    place = table.cells[cell]
    across = ((line.box[0] + line.box[2]) / 2 - x0) / (x1 - x0)
    down = ((line.box[1] + line.box[3]) / 2 - y0) / (y1 - y0)
    return abs(across - (place.col + place.col_span / 2) / columns) + abs(
        down - (place.row + place.row_span / 2) / rows
    )


def _grouped(numbers: list[int], lines: list[SpottedLine]) -> list[list[int]]:
    """Lines no region holds, gathered into blocks: one right under another, over a common
    stretch of the page and of about the same height."""
    groups: list[list[int]] = []
    for n in sorted(numbers, key=lambda n: lines[n].box[1]):
        x0, y0, x1, y1 = lines[n].box
        for group in groups:
            above = lines[group[-1]].box
            height = above[3] - above[1]
            overlap = min(x1, above[2]) - max(x0, above[0])
            alike = 0.6 <= (y1 - y0) / max(height, 1.0) <= 1.7
            if alike and overlap > 0 and -0.5 * height <= y0 - above[3] <= NEXT_LINE * height:
                group.append(n)
                break
        else:
            groups.append([n])
    return groups


def rows_of(numbers: list[int], lines: list[SpottedLine]) -> list[list[int]]:
    """A block's lines from top to bottom; those side by side are one row, left to right."""
    rows: list[list[int]] = []
    for n in sorted(numbers, key=lambda n: lines[n].box[1] + lines[n].box[3]):
        box = lines[n].box
        if rows:
            last = lines[rows[-1][0]].box
            both = min(box[3], last[3]) - max(box[1], last[1])
            apart = all(box[0] >= lines[m].box[2] or box[2] <= lines[m].box[0] for m in rows[-1])
            if apart and both > SAME_ROW * min(box[3] - box[1], last[3] - last[1]):
                rows[-1].append(n)
                continue
        rows.append([n])
    return [sorted(row, key=lambda n: lines[n].box[0]) for row in rows]


def in_reading_order(parts: list[PagePart], line_height: float) -> list[PagePart]:
    """Parts as a person reads them: from top to bottom, and columns of running text one
    after another. Short things side by side (a form's labels and values) are read across."""
    if len(parts) < 2:
        return parts
    columns = _split(parts, axis=0)
    if _is_columns(parts, line_height):
        return [p for column in columns for p in in_reading_order(column, line_height)]
    bands = _split(parts, axis=1)
    if len(bands) > 1:
        # Bands that together make columns (a title above two of them) are one block.
        for start in range(len(bands)):
            rest = [p for band in bands[start:] for p in band]
            if start and _is_columns(rest, line_height):
                before = [p for band in bands[:start] for p in band]
                return in_reading_order(before, line_height) + in_reading_order(rest, line_height)
        return [p for band in bands for p in in_reading_order(band, line_height)]
    if len(columns) > 1:
        return [p for column in columns for p in in_reading_order(column, line_height)]
    return sorted(parts, key=lambda p: (p.box[1], p.box[0]))


def _is_columns(parts: list[PagePart], line_height: float) -> bool:
    """Side by side, and every one a stack of text: more than a line or two deep."""
    columns = _split(parts, axis=0)
    return len(columns) > 1 and all(
        _span(column) > 8 * line_height and len({n for p in column for n in p.lines}) > 4
        for column in columns
    )


def _span(parts: list[PagePart]) -> float:
    return max(p.box[3] for p in parts) - min(p.box[1] for p in parts)


def _split(parts: list[PagePart], axis: int) -> list[list[PagePart]]:
    """Parts apart from each other along an axis (0: columns, 1: bands). A box may reach a
    little into its neighbour's: they are found, not drawn."""
    groups: list[list[PagePart]] = []
    end = float("-inf")
    for part in sorted(parts, key=lambda p: p.box[axis]):
        slack = 0.1 * (part.box[axis + 2] - part.box[axis])
        if groups and part.box[axis] + slack < end:
            groups[-1].append(part)
        else:
            groups.append([part])
        end = max(end, part.box[axis + 2])
    return groups


def page_markdown(layout: PageLayout) -> str:
    """The page's text as cleanup reads it: blocks a blank line apart, tables as HTML."""
    blocks = []
    for part in layout.parts:
        if part.kind == "table":
            blocks.append(table_html(part.cells))
        elif part.lines:
            rows = rows_of(part.lines, layout.lines)
            blocks.append("\n".join(" ".join(layout.lines[n].text for n in row) for row in rows))
    return "\n\n".join(blocks)


def table_html(cells: list[TableCell]) -> str:
    rows: dict[int, list[str]] = {}
    for cell in sorted(cells, key=lambda c: (c.row, c.col)):
        spans = "".join(
            f' {name}="{span}"'
            for name, span in (("rowspan", cell.row_span), ("colspan", cell.col_span))
            if span > 1
        )
        text = html.escape(cell.text, quote=False)
        rows.setdefault(cell.row, []).append(f"<td{spans}>{text}</td>")
    lines = "\n".join(f"<tr>{''.join(row)}</tr>" for row in rows.values())
    return f"<table>\n{lines}\n</table>"
