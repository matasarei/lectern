"""A paragraph or table that runs over a page break is one block, but in an exact copy its pages
may be written two ways: one as printed, line by line, and another (a handwritten page, say) as
running text. The running text then has only the part the printed pages don't."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from lectern.documents.document import Block, Document, PageInfo, Placed

OFF = 3  # words a part may be off its place and still be one run with the rest
HYPHENS = ("-", "\u00ad")


def lines_of(item: Placed):  # noqa: ANN201
    return item.lines + [line for cell in item.cells for line in cell.lines]


def part_on(doc: Document, block: Block, page: PageInfo) -> tuple[Block, tuple[int, int]]:
    """The block as far as this page has it, and which of its words or rows that is: all but what
    the nearest printed pages before and after have."""
    size = len(block.rows or []) if block.type == "table" else len(block.text.split())
    pages = [p for p in doc.pages if p.placed is not None and p.n in (block.pages or [])]
    before = max((p for p in pages if p.n < page.n), key=lambda p: p.n, default=None)
    after = min((p for p in pages if p.n > page.n), key=lambda p: p.n, default=None)
    if block.type == "table":
        keys = [_row_key(row) for row in block.rows or []]
        start = _place(keys, _rows(before, block))[1] if before else 0
        there = _rows(after, block) if after else []
        if keys and there[:1] == keys[:1]:
            there = there[1:]  # the header again: the table began on an earlier page
        end = _place(keys, there)[0] if after else size
        end = max(start, end if end >= 0 else size)
        return block.model_copy(update={"rows": (block.rows or [])[start:end]}), (start, end)
    spans = [m.span() for m in re.finditer(r"\S+", block.text)]
    words = [block.text[a:b] for a, b in spans]
    start, end, first, last = 0, size, 0, len(block.text)
    if before and (read := _words(before, block)):
        start = max(0, _place(words, read, whole=True)[1])
        first = spans[start][0] if start < size else len(block.text)
        half = read[-1].rstrip("".join(HYPHENS))
        if read[-1].endswith(HYPHENS) and start and words[start - 1].startswith(half):
            first = spans[start - 1][0] + len(half)
    ending = ""
    if after and (read := _words(after, block)):
        found = _place(words, read, whole=True)[0]
        if found >= start:
            end, last = found, spans[found][0] if found < size else len(block.text)
            if found < size and words[found] != read[0] and words[found].endswith(read[0]):
                last, ending = spans[found][1] - len(read[0]), "-"
    text = block.text[first : max(first, last)].strip()
    return block.model_copy(update={"text": text + ending if text else ""}), (start, end)


def _words(page: PageInfo, block: Block) -> list[str]:
    lines = [line for item in page.placed or [] for line in lines_of(item)]
    return [word for line in lines if line.block == block.id for word in line.text.split()]


def _rows(page: PageInfo, block: Block) -> list[str]:
    rows: list[str] = []
    for item in page.placed or []:
        if item.kind == "table" and any(line.block == block.id for line in lines_of(item)):
            cells = sorted(item.cells, key=lambda cell: (cell.row, cell.col))
            for row in sorted({cell.row for cell in cells}):
                rows.append(
                    _row_key([x.text for cell in cells if cell.row == row for x in cell.lines])
                )
    return rows


def _row_key(cells: list[str]) -> str:
    return "".join("".join(cells).split()).casefold()


def _place(whole_of: list[str], part: list[str], whole: bool = False) -> tuple[int, int]:
    """Where a part stands, from its first to after its last; (-1, 0) when it isn't there. With
    `whole`, what is unlike at its ends is still its own."""
    same = SequenceMatcher(None, whole_of, part, autojunk=False)
    runs = [m for m in same.get_matching_blocks() if m.size]
    if not runs:
        return -1, 0
    longest = max(runs, key=lambda m: m.size)
    near = [m for m in runs if abs((m.a - m.b) - (longest.a - longest.b)) <= OFF]
    start, end = near[0].a, near[-1].a + near[-1].size
    if whole:
        start -= near[0].b
        end += len(part) - near[-1].b - near[-1].size
    return max(0, start), min(len(whole_of), end)
