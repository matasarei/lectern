"""What is on a page and in none of the lines, tables and pictures found there: a signature that
nothing recognised, a coloured line, a band down the page's side. It is found by its ink, and
copied as a picture.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from lectern.modules.ocr.layout import Box

if TYPE_CHECKING:
    import numpy as np

    from lectern.modules.ocr.spotting import PageLayout, PagePart

BACKGROUND = 0.4  # a picture over this much of the page is what the page is printed on...
BACKGROUND_LINES = 4  # ...when at least this many lines of text are on it
STRONG = 40  # ink this far from the paper (of 255) is something
FAINT = 10  # and this far is part of it, where it touches it
TONED = 0.5  # of a square's pixels, for faint ink to be a tone and not the scanner's noise
FEWEST = 4  # strong pixels in a square, for the same reason
# In millimetres:
SQUARE = 1.5  # what is no farther apart than about this is one thing
SMALLEST = 3.0  # shorter both ways is a speck
AROUND = 0.7  # a found box, where its own ink still shows
EDGE = 5.0  # what the page's edge leaves is no deeper than this...
AT_EDGE = 1.0  # ...and starts within this of it
AROUND_LINE = 0.35  # of its height, around a line: what hangs out of its box is its own


def is_background(part: PagePart, lines: int, size: tuple[int, int]) -> bool:
    """A "picture" that is most of the page, with its text on it, is no picture of its own."""
    x0, y0, x1, y1 = part.box
    share = (x1 - x0) * (y1 - y0) / (size[0] * size[1])
    return part.kind == "picture" and share > BACKGROUND and lines >= BACKGROUND_LINES


def find(
    pixels: np.ndarray, layout: PageLayout, dpi: float, paper: tuple[int, int, int]
) -> list[Box]:
    """The boxes of what is left, the largest first."""
    import numpy as np

    mm = dpi / 25.4
    away = np.zeros(pixels.shape[:2], np.uint8)
    for channel, level in enumerate(paper):
        off = np.abs(pixels[:, :, channel].astype(np.int16) - level).astype(np.uint8)
        np.maximum(away, off, out=away)
    for box in _found(layout, mm):
        x0, y0, x1, y1 = (max(0, int(v)) for v in box)
        away[y0:y1, x0:x1] = 0

    square = max(2, round(SQUARE * mm))
    strong = _in_squares(away > STRONG, square) >= FEWEST
    toned = _in_squares(away > FAINT, square) >= TONED * square * square
    boxes = []
    for squares in _joined(strong | toned):
        if not strong[squares[:, 0], squares[:, 1]].any():
            continue
        box = _tight(away, squares, square)
        if box is not None and _is_something(box, layout.size, mm):
            boxes.append(box)
    boxes.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    # What lies inside another's box is in its picture already.
    return [box for i, box in enumerate(boxes) if not any(inside(box, b) for b in boxes[:i])]


def _found(layout: PageLayout, mm: float) -> list[Box]:
    boxes = []
    for line in layout.lines:
        x0, y0, x1, y1 = line.box
        # A line up the page is as high as its letters across.
        pad = AROUND_LINE * min(x1 - x0, y1 - y0)
        boxes.append((x0 - pad, y0 - pad, x1 + pad, y1 + pad))
    for part in layout.parts:
        if part.kind == "text" or is_background(part, len(part.lines), layout.size):
            continue
        x0, y0, x1, y1 = part.box
        if part.columns and part.rows:  # its outer lines may stand just outside its box
            x0, x1 = min(x0, part.columns[0]), max(x1, part.columns[-1])
            y0, y1 = min(y0, part.rows[0]), max(y1, part.rows[-1])
        pad = AROUND * mm
        boxes.append((x0 - pad, y0 - pad, x1 + pad, y1 + pad))
    return boxes


def _in_squares(mask: np.ndarray, square: int) -> np.ndarray:
    """How many pixels of the mask are in each square of the page."""
    import numpy as np

    down = np.add.reduceat(mask, np.arange(0, mask.shape[0], square), axis=0, dtype=np.int32)
    return np.add.reduceat(down, np.arange(0, mask.shape[1], square), axis=1)


def _joined(squares: np.ndarray) -> list[np.ndarray]:
    """The squares that touch, corners too, together: (row, column) of each."""
    import numpy as np

    left = {(int(r), int(c)) for r, c in np.argwhere(squares)}
    groups = []
    while left:
        todo = [left.pop()]
        group = []
        while todo:
            r, c = todo.pop()
            group.append((r, c))
            near = {(r + i, c + j) for i in (-1, 0, 1) for j in (-1, 0, 1)} & left
            left -= near
            todo += near
        groups.append(np.array(group))
    return groups


def _tight(away: np.ndarray, squares: np.ndarray, square: int) -> Box | None:
    """The box around the ink in these squares."""
    import numpy as np

    top, left = squares.min(axis=0) * square
    bottom, right = (squares.max(axis=0) + 1) * square
    part = away[top:bottom, left:right]
    strong, faint = part > STRONG, part > FAINT
    # Noise doesn't move the edge: faint ink counts from a few pixels on.
    rows = np.flatnonzero(strong.any(axis=1) | (faint.sum(axis=1) >= FEWEST))
    columns = np.flatnonzero(strong.any(axis=0) | (faint.sum(axis=0) >= FEWEST))
    if not len(rows) or not len(columns):
        return None
    return (float(left + columns[0]), float(top + rows[0]),
            float(left + columns[-1] + 1), float(top + rows[-1] + 1))  # fmt: skip


def _is_something(box: Box, size: tuple[int, int], mm: float) -> bool:
    x0, y0, x1, y1 = box
    if max(x1 - x0, y1 - y0) < SMALLEST * mm:
        return False
    at_edge = (
        (x0 < AT_EDGE * mm and x1 < EDGE * mm)
        or (y0 < AT_EDGE * mm and y1 < EDGE * mm)
        or (x1 > size[0] - AT_EDGE * mm and x0 > size[0] - EDGE * mm)
        or (y1 > size[1] - AT_EDGE * mm and y0 > size[1] - EDGE * mm)
    )
    return not at_edge


def inside(box: Box, other: Box) -> bool:
    return (box[0] >= other[0] and box[1] >= other[1]
            and box[2] <= other[2] and box[3] <= other[3])  # fmt: skip
