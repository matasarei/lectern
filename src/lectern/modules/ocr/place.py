"""Where the Document's words stand on their pages: what an exact Word copy is made from.

The OCR model's lines have places but the words as first read; the Document's blocks have the
words as they were put right, with their questions, but no places. The two are laid side by side
word by word: a line takes the block's words, and a question's mark ({d3.1}) stands on the line
its word was read on. A word only the page has (a running header, dropped from the blocks) stays
as it was read; one only the blocks have is nowhere on the page, and is left out of it.

The blocks are finished when this runs, and nothing here changes them. A question that finds no
line is still in its block, and the exact copy says it at the page's top.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median

from lectern.documents.document import (
    DOUBT_MARK,
    Block,
    Document,
    PageInfo,
    Placed,
    PlacedCell,
    PlacedLine,
    Style,
)
from lectern.modules.ocr.doubts import EDGE
from lectern.modules.ocr.layout import Box
from lectern.modules.ocr.leftovers import inside, is_background
from lectern.modules.ocr.repaint import without
from lectern.modules.ocr.spotting import (
    PageLayout,
    PagePart,
    TableCell,
    rows_of,
)
from lectern.modules.ocr.style import BLANK, plain_style

IMAGES_DIR = "images"
SIMILAR = 0.6  # two words this alike are one, read two ways
FLANKED = 0.3  # and this alike is enough between two words that are the same in both
JOINED = 0.8  # "пло- щею" and "площею": the same letters, divided otherwise
ENOUGH = 0.5  # of a block's words found together, for the block to be there
NOT_PRINT = 0.2  # lines matching a font worse than this are drawn, not printed
SIGNED = 0.45  # and worse than this, when cleanup called the words a signature or a stamp
TALL = 1.5  # times the page's usual line: a signature is larger than the print around it
UPRIGHT = 1.5  # a line of words this many times taller than wide is written up the page
AROUND = 0.05  # of its height, around a signature that is cut out
MARGIN = 0.15  # of a picture's side: as much of it is given up where print stands on its edge
HYPHENS = ("-", "\u00ad")
FEW = 3  # words: a gap no larger is told by what is on both sides of it
SMALLEST = 5.0  # points: words with no place of their own are made no smaller to fit
CELL_PAD = 0.15  # of a line's height, between a cell's edge and words with no place of their own


@dataclass
class _Word:
    """One word of a line, as it was read and as it will be printed."""

    read: str
    line: PlacedLine
    printed: str | None = None  # None: as read
    block: str | None = None  # the block it was found in

    @property
    def key(self) -> str:
        return _key(self.read)


@dataclass
class _Token:
    """One word of a block. A question's mark is one or more: its reading's words, of which the
    first prints the mark and the others nothing."""

    key: str
    printed: str
    block: Block
    marks: list[str] = field(default_factory=list)
    word: _Word | None = None
    first: _Token | None = None  # for a later word of a question's reading: the one with its mark


def place_pages(document: Document, layouts: dict[int, PageLayout]) -> None:
    """Fill in `placed` on every page that was read with its layout."""
    blocks = {block.id: block for block in document.blocks}
    printed: set[str] = set()  # the marks that have their line: a joined block is on two pages
    for page in document.pages:
        layout = layouts.get(page.n)
        if layout is None:
            continue
        here = [blocks[i] for i in page.blocks if i in blocks]
        # A block that began on an earlier page goes on at the top of this one.
        here.sort(key=lambda block: block.page == page.n)
        page.placed = _place_page(page, layout, here, printed)


def cut_pictures(folder: Path, document: Document) -> None:
    """Cut each placed picture out of its page's image. Pictures cut for an earlier version
    that this one doesn't have are removed. Scripts can write in this folder too, so a link
    standing where a picture goes is replaced, never written through."""
    from PIL import Image

    out = folder / IMAGES_DIR
    if out.is_symlink():
        out.unlink()
    wanted = set()
    for page in document.pages:
        pictures = [item for item in page.placed or [] if item.image]
        if not pictures:
            continue
        out.mkdir(exist_ok=True)
        with Image.open(folder / page.image) as image:
            dpi = page.dpi or 300
            for item in pictures:
                x0, y0, x1, y1 = (round(v) for v in item.bbox)
                box = (x0, y0, max(x1, x0 + 1), max(y1, y0 + 1))
                target = out / Path(item.image).name
                target.unlink(missing_ok=True)
                cut = without(image, box, _written(page)) if item.behind else image.crop(box)
                cut.save(target, dpi=(dpi, dpi))
                wanted.add(target.name)
    for old in out.glob("p[0-9][0-9][0-9]*-[0-9]*.png"):
        if old.name not in wanted:
            old.unlink()


def _written(page: PageInfo) -> list[Box]:
    """Where the page's words are written as text, and would be seen twice on a picture of them."""
    return [
        box
        for item in page.placed or []
        for box in ([item.bbox] if item.kind == "table" else [line.bbox for line in item.lines])
    ]


# --- one page ----------------------------------------------------------------------------------


def _place_page(
    page: PageInfo, layout: PageLayout, blocks: list[Block], printed: set[str]
) -> list[Placed]:
    dpi = page.dpi or 300
    lines = [
        PlacedLine(text=line.text, bbox=line.box, baseline=line.baseline,
                   style=line.style or plain_style(line, dpi))
        for line in layout.lines
    ]  # fmt: skip
    items: list[tuple[PagePart, list[PlacedLine], list[PlacedCell]]] = []
    words: list[_Word] = []
    for part in layout.parts:
        cells: list[PlacedCell] = []
        if part.kind == "table" and part.columns and part.rows:
            size = _usual_size([lines[n] for cell in part.cells for n in cell.lines])
            cells = [_cell(cell, part, layout, lines, size, dpi) for cell in part.cells]
            of_part = [line for cell in cells for line in cell.lines]
        else:
            numbers = part.lines or [n for cell in part.cells for n in cell.lines]
            of_part = [lines[n] for row in rows_of(numbers, layout.lines) for n in row]
        items.append((part, of_part, cells))
        words += [_Word(w, line) for line in of_part for w in line.text.split()]
    _align(words, [t for block in blocks for t in _tokens(block)], printed)

    kinds = {block.id: block.type for block in blocks}
    drawn = _drawn(layout, lines, kinds)
    placed: list[Placed] = []
    for part, of_part, cells in items:
        if cells:
            placed.append(Placed(kind="table", bbox=part.box, cells=cells, columns=part.columns,
                                 rows=part.rows))  # fmt: skip
        elif part.kind == "picture" and not is_background(part, len(of_part), layout.size):
            placed.append(_picture(part.box, of_part, layout.size, part.label))
        else:
            written = [line for line in of_part if id(line) not in drawn]
            for column in _columns(written):
                box = _around_all([line.bbox for line in column])
                placed.append(Placed(kind="text", bbox=box, lines=column, fill=part.fill))
            for line in of_part:
                if id(line) in drawn:
                    pad = AROUND * (line.bbox[3] - line.bbox[1])
                    x0, y0, x1, y1 = line.bbox
                    box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
                    label = kinds.get(line.block or "", "signature")
                    placed.append(_picture(box, [line], layout.size, label))
    pictures = [item for item in placed if item.kind == "picture"]
    print_boxes = [line.bbox for item in placed if item.kind == "text" for line in item.lines]
    for item in pictures:
        item.bbox = _off_the_print(item.bbox, print_boxes)
    left = [_picture(box, [], layout.size, "") for box in layout.leftovers]
    print_boxes += [item.bbox for item in placed if item.kind != "text"]
    for item in left:
        item.behind = any(_overlap(item.bbox, box) for box in print_boxes)
    # What is behind the text comes first, as it was printed first; its colour is in its picture.
    behind = [item for item in left if item.behind]
    for item in placed:
        if any(inside(item.bbox, picture.bbox) for picture in behind):
            item.fill = None
    placed = behind + placed + [item for item in left if not item.behind]
    pictures = [item for item in placed if item.kind == "picture"]
    for k, item in enumerate(pictures, start=1):
        item.image = f"{IMAGES_DIR}/p{page.n:03d}-{k}.png"
    for item in pictures:  # what a picture says isn't printed: its questions are still to place
        printed -= set(DOUBT_MARK.findall(item.alt))
        item.alt = DOUBT_MARK.sub(lambda m: _raw(blocks, m.group(1)), item.alt)
    return placed


def _raw(blocks: list[Block], doubt_id: str) -> str:
    return next((d.raw for b in blocks for d in b.doubts if d.id == doubt_id), "")


def _picture(box: Box, lines: list[PlacedLine], size: tuple[int, int], label: str) -> Placed:
    inside = (max(0.0, box[0]), max(0.0, box[1]), min(float(size[0]), box[2]),
              min(float(size[1]), box[3]))  # fmt: skip
    alt = " ".join(line.text for line in lines) or label or "picture"
    # The name is given once the page's pictures are known.
    return Placed(kind="picture", bbox=inside, alt=alt)


def _overlap(a: Box, b: Box) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _off_the_print(picture: Box, lines: list[Box]) -> Box:
    """The picture without the margin of it that a line of text stands on, which it would cover:
    the layout model draws its boxes a little wide."""
    for line in lines:
        x0, y0, x1, y1 = picture
        if min(x1, line[2]) <= max(x0, line[0]) or min(y1, line[3]) <= max(y0, line[1]):
            continue
        width, height = x1 - x0, y1 - y0
        cut, trimmed = min(
            ((line[3] - y0) / height, (x0, line[3], x1, y1)),
            ((y1 - line[1]) / height, (x0, y0, x1, line[1])),
            ((line[2] - x0) / width, (line[2], y0, x1, y1)),
            ((x1 - line[0]) / width, (x0, y0, line[0], y1)),
        )
        if cut <= MARGIN:
            picture = trimmed
    return picture


def _drawn(layout: PageLayout, lines: list[PlacedLine], kinds: dict[str, str]) -> set[int]:
    """The lines to cut out of the scan rather than write: a signature or a stamp, which looks
    like no print, and words written up the page. By identity: lines have no number of their
    own once placed."""
    heights = [line.box[3] - line.box[1] for line in layout.lines]
    usual = median(heights) if heights else 0.0
    found = set()
    for spotted, line in zip(layout.lines, lines, strict=True):
        width, height = _sides(spotted.box)
        match = 1.0 if spotted.match is None else spotted.match
        signed = kinds.get(line.block or "") in ("signature", "stamp") and match < SIGNED
        scribble = match < NOT_PRINT and height > TALL * usual
        upright = len(spotted.text) > 3 and height > UPRIGHT * width
        if signed or scribble or upright:
            found.add(id(line))
    return found


def _sides(box: Box) -> tuple[float, float]:
    return box[2] - box[0], box[3] - box[1]


def _around_all(boxes: list[Box]) -> Box:
    return (
        min(b[0] for b in boxes), min(b[1] for b in boxes),
        max(b[2] for b in boxes), max(b[3] for b in boxes),
    )  # fmt: skip


def _columns(lines: list[PlacedLine]) -> list[list[PlacedLine]]:
    """A block's lines, those that stand side by side in blocks of their own: Word puts the
    lines of one block one under another."""
    columns: list[list[PlacedLine]] = []
    for line in sorted(lines, key=lambda line: line.bbox[1]):
        x0, y0, x1, y1 = line.bbox
        fitting = [c for c in columns if _under(line.bbox, c)]
        if fitting:
            # The nearest one above: a full-width line goes on under one of the columns.
            max(fitting, key=lambda c: c[-1].bbox[3]).append(line)
        else:
            columns.append([line])
    return columns


def _under(box: Box, column: list[PlacedLine]) -> bool:
    last = column[-1].bbox
    middle = (last[1] + last[3]) / 2
    overlap = min(box[2], last[2]) - max(box[0], last[0])
    return overlap > 0 and box[1] >= middle


# --- tables --------------------------------------------------------------------------------------


def _usual_size(lines: list[PlacedLine]) -> float:
    return median(line.style.size for line in lines) if lines else 10.0


def _cell(
    cell: TableCell, part: PagePart, layout: PageLayout, lines: list[PlacedLine],
    size: float, dpi: float,
) -> PlacedCell:  # fmt: skip
    own = [_one_line([lines[n] for n in row]) for row in rows_of(cell.lines, layout.lines)]
    if not own and cell.text:
        x0, x1 = part.columns[cell.col], part.columns[cell.col + cell.col_span]
        y0, y1 = part.rows[cell.row], part.rows[cell.row + cell.row_span]
        own = _made_up(cell.text, (x0, y0, x1, y1), size, dpi)
    return PlacedCell(row=cell.row, col=cell.col, row_span=cell.row_span, col_span=cell.col_span,
                      lines=own, fill=cell.fill, borders=cell.borders,
                      rules=cell.rules)  # fmt: skip


def _one_line(row: list[PlacedLine]) -> PlacedLine:
    """What stands side by side in a cell is one line of it."""
    if len(row) == 1:
        return row[0]
    box = _around_all([line.bbox for line in row])
    return row[0].model_copy(update={"text": " ".join(x.text for x in row), "bbox": box})


def _made_up(text: str, box: Box, size: float, dpi: float) -> list[PlacedLine]:
    """Lines for a cell whose words the page's reading found no place for: at its left edge,
    in the middle of its height, and smaller than the rest when they wouldn't fit."""
    while True:
        height = size * dpi / 72
        pad = CELL_PAD * height
        letters = max(1, int((box[2] - box[0] - 2 * pad) / (height / 2)))
        rows = textwrap.wrap(text, letters) or [text]
        if size <= SMALLEST or 1.2 * height * len(rows) <= box[3] - box[1]:
            break
        size = max(SMALLEST, size - 0.5)
    top = (box[1] + box[3]) / 2 - height * len(rows) / 2
    return [
        PlacedLine(text=row, style=Style(size=size),
                   bbox=(box[0] + pad, top + height * i,
                         min(box[2] - pad, box[0] + pad + len(row) * height / 2),
                         top + height * (i + 1)))
        for i, row in enumerate(rows)
    ]  # fmt: skip


# --- words ---------------------------------------------------------------------------------------


def _even(text: str) -> str:
    """The text with every blank to fill in ("____") as long as any other."""
    return BLANK.sub("__", text)


def _key(word: str) -> str:
    word = _even(word)
    return EDGE.sub("", word).casefold() or word


def _tokens(block: Block) -> list[_Token]:
    """A block's words in order, a table's row by row."""
    if block.type == "table" and block.rows:
        texts = [cell for row in block.rows for cell in row]
    else:
        texts = [block.text]
    raws = {doubt.id: doubt.raw for doubt in block.doubts}
    return [token for text in texts for word in text.split() for token in _word(word, block, raws)]


def _word(word: str, block: Block, raws: dict[str, str]) -> list[_Token]:
    marks = DOUBT_MARK.findall(word)
    read = DOUBT_MARK.sub(lambda m: raws.get(m.group(1), ""), word).split() if marks else [word]
    if not read:
        return []
    first = _Token(_key(read[0]), word, block, marks)
    return [first, *(_Token(_key(w), "", block, first=first) for w in read[1:])]


def _align(words: list[_Word], tokens: list[_Token], printed: set[str]) -> None:
    """Match the page's words with the blocks', first in the order both are in, then what is
    left of each block wherever it stands, then by what is on both sides."""
    _match(words, tokens, printed)
    for block in {id(t.block): t.block for t in tokens}.values():
        left = [t for t in tokens if t.block is block and t.word is None]
        free = [w for w in words if w.block is None]
        if not left or not free or len(left) < ENOUGH * sum(t.block is block for t in tokens):
            continue
        same = SequenceMatcher(None, [w.key for w in free], [t.key for t in left], autojunk=False)
        found = same.find_longest_match(0, len(free), 0, len(left))
        # A block somewhere else on the page is there whole, not a word here and one there.
        if found.size >= ENOUGH * len(left):
            start, end = max(0, found.a - found.b), found.a + len(left) - found.b
            _match(free[start:end], left, printed)
    _fill_gaps(words, tokens, printed)
    for token in tokens:
        first = token.first
        if token.word is None or first is None:
            continue
        # The mark says the whole reading; where it isn't printed, each word is as read.
        said = first.word is not None and first.word.printed == first.printed
        token.word.printed = "" if said and token.word is not first.word else token.word.printed
    _write(words)


def _match(words: list[_Word], tokens: list[_Token], printed: set[str]) -> None:
    pairs = SequenceMatcher(None, [w.key for w in words], [t.key for t in tokens], autojunk=False)
    for tag, a0, a1, b0, b1 in pairs.get_opcodes():
        if tag == "equal":
            for word, token in zip(words[a0:a1], tokens[b0:b1], strict=True):
                _take(word, token, printed)
        elif tag == "replace":
            flanked = a0 > 0 and a1 < len(words) and b0 > 0 and b1 < len(tokens)
            _match_changed(words[a0:a1], tokens[b0:b1], flanked, printed)


def _match_changed(
    words: list[_Word], tokens: list[_Token], flanked: bool, printed: set[str]
) -> None:
    """Words cleanup changed, between ones it didn't."""
    read, meant = "".join(w.key for w in words), "".join(t.key for t in tokens)
    if len(words) != len(tokens) and _ratio(read, meant) >= JOINED:
        _take_divided(words, tokens, printed)
        return
    start = 0
    enough = FLANKED if flanked and len(words) == len(tokens) == 1 else SIMILAR
    for token in tokens:
        best = max(
            range(start, len(words)), key=lambda i: _ratio(words[i].key, token.key), default=None
        )
        if best is not None and _ratio(words[best].key, token.key) >= enough:
            word = words[best]
            _take(word, token, printed)
            if not token.marks and _is_half(word, token):
                word.printed = None  # the other half is on the next page, or the one before
            start = best + 1


def _is_half(word: _Word, token: _Token) -> bool:
    if word.read.endswith(HYPHENS):
        return token.key.startswith(word.key)
    return token.block.pages is not None and token.key != word.key and token.key.endswith(word.key)


def _take_divided(words: list[_Word], tokens: list[_Token], printed: set[str]) -> None:
    """The same letters, divided otherwise. On one line the block's words are printed; a word
    hyphenated over two lines stays as it was read, unless it is asked about."""
    marks = [mark for token in tokens for mark in token.marks]
    one_line = len({id(word.line) for word in words}) == 1
    for word in words:
        word.block = tokens[0].block.id
    for token in tokens:
        token.word = words[0]
    if (one_line or marks) and not any(mark in printed for mark in marks):
        for word in words:
            word.printed = ""
        words[0].printed = " ".join(token.printed for token in tokens if token.printed)
        printed.update(marks)


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _take(word: _Word, token: _Token, printed: set[str]) -> None:
    word.block, token.word = token.block.id, word
    if token.first is not None or any(mark in printed for mark in token.marks):
        return  # asked where the word first stands; here it is as read
    # A blank keeps the length it has on the page.
    word.printed = None if _even(word.read) == _even(token.printed) else token.printed
    printed.update(token.marks)


def _fill_gaps(words: list[_Word], tokens: list[_Token], printed: set[str]) -> None:
    """The block's words that look like nothing on the page, told by their neighbours: "lS" before
    "units of stock" is the "15" that stands there in the block, and "30" that cleanup put into
    "within days" goes between the two."""
    at = {id(word): i for i, word in enumerate(words)}
    i = 0
    while i < len(tokens):
        if tokens[i].word is not None:
            i += 1
            continue
        end = i
        while end < len(tokens) and tokens[end].word is None and _together(tokens[i], tokens[end]):
            end += 1
        gap = tokens[i:end]
        left = tokens[i - 1].word if i and _together(tokens[i - 1], gap[0]) else None
        right = tokens[end].word if end < len(tokens) and _together(tokens[end], gap[0]) else None
        _fill(words, at, gap, left, right, printed)
        i = end


def _together(a: _Token, b: _Token) -> bool:
    return a.block is b.block


def _fill(
    words: list[_Word], at: dict[int, int], gap: list[_Token],
    left: _Word | None, right: _Word | None, printed: set[str],
) -> None:  # fmt: skip
    line = (left or right).line if left or right else None
    if line is None or (left and right and left.line is not right.line and not _marked(gap)):
        return
    if left and right:
        between = words[at[id(left)] + 1 : at[id(right)]]
        if at[id(right)] <= at[id(left)]:
            return
    elif left:
        between = _to_the_end(words[at[id(left)] + 1 :], line)
    else:
        between = _to_the_end(words[: at[id(right)]][::-1], line)[::-1]
    if any(word.block is not None for word in between):
        return
    if len(between) == len(gap) and _marked(gap):
        for word, token in zip(between, gap, strict=True):
            _take(word, token, printed)
    elif between and len(gap) == 1 and _marked(gap) and len(between) <= FEW:
        _take(between[0], gap[0], printed)
        for word in between[1:]:
            word.block, word.printed = gap[0].block.id, ""
    elif not between and left and right and len(gap) <= FEW:
        marks = [mark for token in gap for mark in token.marks]
        spare = {word.key for word in words if word.block is None}
        moved = any(token.key in spare for token in gap)  # it is on the page, somewhere else
        if not moved and not any(mark in printed for mark in marks):
            before = left.read if left.printed is None else left.printed
            left.printed = " ".join([before, *(t.printed for t in gap if t.printed)])
            printed.update(marks)


def _marked(gap: list[_Token]) -> bool:
    return any(token.marks for token in gap)


def _to_the_end(words: list[_Word], line: PlacedLine) -> list[_Word]:
    """The words of `line` that `words` starts with."""
    end = next((i for i, word in enumerate(words) if word.line is not line), len(words))
    return words[:end]


def _write(words: list[_Word]) -> None:
    """Each line's text, and its block when all its words that are in one are in the same."""
    lines = {id(word.line): word.line for word in words}
    texts: dict[int, list[str]] = {key: [] for key in lines}
    blocks: dict[int, set[str]] = {key: set() for key in lines}
    for word in words:
        texts[id(word.line)].append(word.read if word.printed is None else word.printed)
        if word.block is not None:
            blocks[id(word.line)].add(word.block)
    for key, line in lines.items():
        line.text = " ".join(text for text in texts[key] if text)
        line.block = next(iter(blocks[key])) if len(blocks[key]) == 1 else None
