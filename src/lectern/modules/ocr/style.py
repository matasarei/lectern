"""How a scanned page is set, measured on its image: each line's font, size, weight, slant and
colour, and each table's column and row edges, ruled lines and shading. No model: the OCR
model gives a line's words and place, and this looks at its ink.

A line is written again in each candidate font at the size that gives the width it has on the
page, and laid over the scan: the font whose letters cover it best is the line's. One line says
little about a font (a short number fits several), so the family is the page's, by the votes of
its lines. A page in some other font matches none of them well; there the weight is told by how
thick the strokes are. The candidates are Arial and Times New Roman, which every Word has, or
Liberation's, which are the same widths. A computer with neither gives the size from the line's
height.

A smudge is measured with the letters it lies on: it thickens them to bold, greys them, or hides
the end of a line, which then looks smaller. Such a line, or one whose words were read wrong,
matches the page's font much worse than the page's other lines do. Its look is then taken from
the lines around it.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING

from lectern.documents.document import Rule, Style
from lectern.documents.fonts import InstalledFonts, installed
from lectern.documents.standard import FACES, Face, Family
from lectern.modules.ocr import leftovers
from lectern.modules.ocr.layout import Box

if TYPE_CHECKING:
    import numpy as np

    from lectern.modules.ocr.spotting import PageLayout, PagePart, SpottedLine, TableCell

log = logging.getLogger(__name__)

DRAWN = 100  # the size, in pixels, a font's widths are taken at
# With no font to draw a line in: its ink's height as a share of its size, from a capital's top
# to the baseline, and what these letters hang under it.
TALL = 0.72
HANGING = 0.21
HANGS = re.compile(r"[gjpqyQцщруфЦЩ,;()\[\]{}|$/]")
SAME_SIZE = 0.06  # sizes this near each other are one size, read off two ways
# Measured on pages whose bold lines are known (an invoice in Arial, one in another sans, a lease
# without any): in a font we have, a bold line's match is this much better in bold...
BOLDER = 0.055
KNOWN_FONT = 0.7  # ...which a page is in when its lines match this well (their median)
# ...and its strokes are at least this far from the regular font's towards the bold one's.
THICKER = 0.3
SLANTED = 0.1  # italic has to match this much better
# On a page in a font we have, a line that matches it this much worse than the page's lines do
# (their median) holds something besides its letters: a smudge, or words read wrong. On the lease
# of #228 its clean lines read right matched 0.73 to 0.96 (median 0.87), its smudged ones 0.29
# to 0.58 (one with a small smudge 0.86), and a clean amount read without its comma 0.53.
ODD_MATCH = 0.25
SAME_HEIGHT = 0.25  # line boxes this near in height hold letters of about one size
SOLID = 0.1  # in a font we don't have, a bold line's ink is this far towards the bold font's too
BLANK = re.compile(r"_{2,}")  # a blank to fill in, which OCR reads at any length
SHORT = 3  # letters: too few to tell a weight or a size by the width
# Pixels of a line's height too faint to be seen as ink on a scan: the round top and foot of an
# "O", which stand out a little from the other letters. Drawn large, a font shows them.
THIN_EDGE = 0.5
MOST_SPACING = 3.0  # points between letters; more is another font, not spacing
SIZES = (4.0, 144.0)
TINT = 8  # a background this far from the page's (of 255) is a fill
EDGE = 3  # pixels: a block of text's fill is seen along its edges, its letters fill the rest
RULE_DARKER = 25  # a ruled line is this much darker than what is on both its sides
THIN_RULE = 2.0  # points: a grey or black line thinner than this is plain; blur widens it
COLOURED = 20  # a colour's channels differ by this much, a grey's don't
DARK = 60  # ink with every channel under this is black


@dataclass
class _Ink:
    """A line's letters cut out of the page: how dark each pixel is, from 0 to 1."""

    dark: np.ndarray
    top: int  # on the page
    left: int
    colour: str | None
    amount: float  # of ink, in black pixels: blur spreads it but doesn't change it


def measured(page: Path, layout: dict, dpi: float) -> dict:
    """`layout` (a PageLayout as it is saved) with how its lines and tables look. A page that
    can't be measured keeps its places: the sizes are then told from its lines' heights."""
    from lectern.modules.ocr.spotting import PageLayout

    places = PageLayout.model_validate(layout)
    try:
        measure(page, places, dpi)
    except (OSError, ValueError) as exc:
        log.warning("A page's fonts couldn't be measured: %s", exc)
        return layout
    return places.model_dump(mode="json")


def measure(
    page: Path, layout: PageLayout, dpi: float, fonts: InstalledFonts | None = None
) -> None:
    """Fill in what `layout` says of how its lines and tables look."""
    import numpy as np
    from PIL import Image

    with Image.open(page) as image:
        pixels = np.asarray(image.convert("RGB"))
    paths = _font_files(fonts or installed())
    try:
        _measure(pixels, layout, dpi, paths)
    finally:
        _drawn.cache_clear()  # pictures of this page's words: megabytes, and of no use to others


def _measure(
    pixels: np.ndarray, layout: PageLayout, dpi: float, paths: dict[Face, tuple[str, int]]
) -> None:
    paper = _median_colour(pixels[:: max(1, len(pixels) // 200), ::7])
    _measure_lines(pixels, layout, dpi, paths)
    for part in layout.parts:
        if part.kind == "table":
            _measure_table(pixels, layout, part, paper, dpi)
        elif part.kind == "text":
            part.fill = _fill(pixels, part.box, paper, edge=EDGE)
    layout.leftovers = leftovers.find(pixels, layout, dpi, paper)


def _font_files(fonts: InstalledFonts) -> dict[Face, tuple[str, int]]:
    found = {}
    for face, names in FACES.items():
        hit = next((f for name in names if (f := fonts.find(name)) is not None), None)
        if hit is not None:
            found[face] = (str(hit.path), hit.index)
    return found


@lru_cache(maxsize=256)
def _font(path: str, index: int, size: float):  # noqa: ANN202
    from PIL import ImageFont

    return ImageFont.truetype(path, size, index=index)


# --- lines -----------------------------------------------------------------------------------


@dataclass
class _Fit:
    """A line written in one font at the width it has on the page."""

    match: float  # how much of the line's ink the letters cover, from 0 to 1
    by_width: float  # the size, in points, that gives its width
    by_height: float  # and the one that gives its height
    strokes: float  # how thick the font's strokes are, as a share of its letters' height
    scanned: float  # and the scan's
    amount: float  # the font's ink, in black pixels, at the line's size
    inked: float  # and the scan's


def _measure_lines(
    pixels: np.ndarray, layout: PageLayout, dpi: float, paths: dict[Face, tuple[str, int]]
) -> None:
    inks: dict[int, _Ink] = {}
    fits: dict[int, dict[Face, _Fit]] = {}
    for n, line in enumerate(layout.lines):
        ink = _ink(pixels, line.box)
        if ink is None:
            line.style = plain_style(line, dpi)
            continue
        inks[n] = ink
        line.text = _with_blanks(line.text, ink, paths)
        fits[n] = {
            face: fit
            for face, path in paths.items()
            if (fit := _fit(ink, line.text, *path, dpi)) is not None
        }
        if fits[n]:
            line.match = round(max(fit.match for fit in fits[n].values()), 3)
    family = _family(layout, fits)
    odd = _odd(layout)
    faces = _faces(layout, fits, family, odd)
    sizes = {n: _size(inks[n], fits[n].get(faces[n]), layout.lines[n], dpi) for n in inks}
    common = _common_sizes({n: size for n, size in sizes.items() if n not in odd}, layout)
    for n, ink in inks.items():
        line = layout.lines[n]
        size = _page_size(n, sizes[n], line.text, common)
        _, bold, italic = faces[n]
        line.style = Style(font=family, size=size, bold=bold, italic=italic, color=ink.colour)

    def place(n: int, spaced: bool = True) -> None:
        line, ink = layout.lines[n], inks[n]
        line.baseline = float(ink.top + ink.dark.shape[0])
        face = (family, line.style.bold, line.style.italic)
        if face in fits[n]:
            _set_width(line, ink, paths[face], dpi, spaced)

    for n in inks.keys() - odd:
        place(n)
    # The odd lines last: they may take their spacing from the lines around them.
    restyled = _like_the_lines_around(layout, odd)
    for n in inks.keys() & odd:
        place(n, spaced=n not in restyled)


def _ink(pixels: np.ndarray, box: Box) -> _Ink | None:
    """The letters inside a box: what stands out from the colour most of it has, light on dark
    as well as dark on light."""
    import numpy as np

    height, width = pixels.shape[:2]
    x0, y0 = max(0, int(box[0]) - 4), max(0, int(box[1]) - 3)
    x1, y1 = min(width, int(box[2]) + 5), min(height, int(box[3]) + 4)
    part = pixels[y0:y1, x0:x1]
    if part.size == 0:
        return None
    ground = np.median(part.reshape(-1, 3), axis=0)
    away = np.abs(part.astype(np.float32) - ground).max(axis=2)
    strongest = float(away.max())
    if strongest < 40:
        return None
    dark = np.where(away > 0.25 * strongest, away / strongest, 0)
    # A ruled line the box takes in (an underline, a table's border) isn't its letters.
    rows, columns = (dark > 0.4).mean(axis=1), (dark > 0.4).mean(axis=0)
    dark[rows > 0.9, :] = 0
    if part.shape[1] > 2 * part.shape[0]:
        dark[:, columns > 0.95] = 0
    seen = dark > 0.4
    rows, columns = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
    if len(rows) < 2 or len(columns) < 2:
        return None
    letters = part[away > 0.8 * strongest]
    colour = [int(c) for c in np.median(letters, axis=0)]
    black = max(colour) < DARK or (max(colour) - min(colour) < COLOURED and max(colour) < 2 * DARK)
    return _Ink(
        dark[rows[0] : rows[-1] + 1, columns[0] : columns[-1] + 1],
        y0 + int(rows[0]),
        x0 + int(columns[0]),
        None if black else "".join(f"{c:02X}" for c in colour),
        float(np.where(away > 0.1 * strongest, away / strongest, 0).sum()),
    )


@lru_cache(maxsize=4096)
def _drawn(text: str, path: str, index: int, size: float) -> np.ndarray | None:
    """The text as this font draws it, cut to its ink."""
    import numpy as np
    from PIL import Image, ImageDraw

    font = _font(path, index, size)
    left, top, right, bottom = font.getbbox(text)
    if right <= left or bottom <= top:
        return None
    image = Image.new("L", (int(right - left) + 4, int(bottom - top) + 4))
    ImageDraw.Draw(image).text((2 - left, 2 - top), text, font=font, fill=255)
    ink = np.asarray(image, dtype=np.float32) / 255
    rows, columns = np.flatnonzero(ink.max(axis=1) > 0.4), np.flatnonzero(ink.max(axis=0) > 0.4)
    if not len(rows) or not len(columns):
        return None
    return ink[rows[0] : rows[-1] + 1, columns[0] : columns[-1] + 1]


def _spaced(text: str, path: str, index: int, size: float, width: int) -> np.ndarray | None:
    """The text with as much space between its letters as makes it this wide, cut to its ink."""
    import numpy as np
    from PIL import Image, ImageDraw

    font = _font(path, index, size)
    left, top, right, bottom = font.getbbox(text)
    if right <= left or bottom <= top:
        return None
    # As they stand in the word, so that a "Y" keeps its place against an "A".
    starts = [font.getlength(text[: n + 1]) - font.getlength(text[n]) for n in range(len(text))]
    gap = (width - (right - left)) / (len(text) - 1)
    image = Image.new("L", (width + 8, int(bottom - top) + 4))
    draw = ImageDraw.Draw(image)
    for n, letter in enumerate(text):
        draw.text((2 - left + starts[n] + n * gap, 2 - top), letter, font=font, fill=255)
    ink = np.asarray(image, dtype=np.float32) / 255
    rows, columns = np.flatnonzero(ink.max(axis=1) > 0.4), np.flatnonzero(ink.max(axis=0) > 0.4)
    if not len(rows) or not len(columns):
        return None
    return ink[rows[0] : rows[-1] + 1, columns[0] : columns[-1] + 1]


def _fit(ink: _Ink, text: str, path: str, index: int, dpi: float) -> _Fit | None:
    import numpy as np
    from PIL import Image

    height, width = ink.dark.shape
    plain = _drawn(text, path, index, DRAWN)
    if plain is None:
        return None
    pixels = width / plain.shape[1] * DRAWN
    tall = (height + THIN_EDGE) / plain.shape[0] * DRAWN
    if len(text) >= SHORT and tall < pixels * (1 - SAME_SIZE):  # its letters are spaced out
        drawn = _spaced(text, path, index, round(max(tall, 4.0), 1), width)
    else:
        drawn = _drawn(text, path, index, round(min(max(pixels, 4.0), 600.0), 1))
    if drawn is None:
        return None
    strokes = _strokes(drawn)
    level = Image.fromarray(drawn).resize((width, drawn.shape[0]), Image.Resampling.BILINEAR)
    rows = max(height, drawn.shape[0])
    a, b = np.zeros((rows, width)), np.zeros((rows, width))
    a[:height], b[: drawn.shape[0]] = ink.dark, np.asarray(level)
    return _Fit(
        match=float((a * b).sum() / max(1e-6, np.sqrt((a * a).sum() * (b * b).sum()))),
        by_width=pixels * 72 / dpi,
        by_height=tall * 72 / dpi,
        strokes=strokes,
        scanned=_strokes(ink.dark),
        amount=float(plain.sum()) * (min(pixels, tall) / DRAWN) ** 2,
        inked=ink.amount,
    )


def _with_blanks(text: str, ink: _Ink, paths: dict[Face, tuple[str, int]]) -> str:
    """The line's text with its blanks to fill in as long as they are on the page. One that is
    signed or filled in isn't found, and the text is left as it was read."""
    import numpy as np

    blanks = list(BLANK.finditer(text))
    path = paths.get(("sans", False, False))
    if not blanks or path is None:
        return text
    seen = ink.dark > 0.4
    height = seen.shape[0]
    first, last = seen.argmax(axis=0), height - 1 - seen[::-1].argmax(axis=0)
    thin = seen.any(axis=0) & (last - first < 0.15 * height) & (first > 0.5 * height)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], thin, [0]))))
    runs = [(a, b) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a >= height]
    if len(runs) != len(blanks):
        return text
    font = _font(*path, DRAWN)
    before, after = text[: blanks[0].start()], text[blanks[-1].end() :]
    if before.strip():
        em = runs[0][0] / (font.getlength(before) - font.getbbox(before)[0])
    elif after.strip():
        em = (seen.shape[1] - runs[-1][1]) / font.getbbox(after)[2]
    else:
        return text
    lengths = iter(max(2, round((b - a) / em / font.getlength("_"))) for a, b in runs)
    return BLANK.sub(lambda _: "_" * next(lengths), text)


def retext(
    line: SpottedLine, text: str, sizes: list[float], fonts: InstalledFonts | None = None
) -> None:
    """Give a measured line another text over the same width, in the page's size (one of `sizes`)
    that suits it."""
    style, old, line.text = line.style, line.text, text
    path = None
    if style is not None:
        path = _font_files(fonts or installed()).get((style.font, style.bold, style.italic))
    if style is None or path is None:
        return
    was, now = _drawn(old, *path, DRAWN), _drawn(text, *path, DRAWN)
    if was is None or now is None:
        return
    width = was.shape[1] / DRAWN * style.size + style.spacing * (len(old) - 1)
    size = width / now.shape[1] * DRAWN
    near = min(sizes, key=lambda s: abs(s - size), default=size)
    style.size = near if abs(near / size - 1) <= 2 * SAME_SIZE else round(size * 2) / 2
    spare = (width - now.shape[1] / DRAWN * style.size) / (len(text) - 1)
    style.spacing = round(min(max(spare, -MOST_SPACING), MOST_SPACING), 2)


def _strokes(ink: np.ndarray) -> float:
    """How thick a line's strokes are, as a share of its height: twice its ink over the length
    of its outline."""
    import numpy as np

    outline = np.abs(np.diff(ink, axis=0)).sum() + np.abs(np.diff(ink, axis=1)).sum()
    return float(2 * ink.sum() / max(outline, 1.0) / ink.shape[0])


def _family(layout: PageLayout, fits: dict[int, dict[Face, _Fit]]) -> Family:
    """The page's family: its lines' votes, each by how many letters it has."""
    sans = 0.0
    for n, by_face in fits.items():
        best = {"sans": 0.0, "serif": 0.0}
        for (family, _, _), fit in by_face.items():
            best[family] = max(best[family], fit.match)
        sans += min(60, len(layout.lines[n].text)) * (best["sans"] - best["serif"])
    return "sans" if sans >= 0 else "serif"


def _faces(
    layout: PageLayout, fits: dict[int, dict[Face, _Fit]], family: Family, odd: set[int]
) -> dict[int, Face]:
    """Each line's weight and slant in the page's family. A line too short to tell, or as near bold
    as not, is as the rest of its paragraph, or of its table's row (its column, in a table set by
    columns). An `odd` line's weight was measured with a smudge: it isn't a vote."""
    regular, bold, italic = (family, False, False), (family, True, False), (family, False, True)
    matches = [line.match for line in layout.lines if line.match is not None]
    known = bool(matches) and median(matches) >= KNOWN_FONT
    faces: dict[int, Face] = {}
    short: set[int] = set()
    unsure: set[int] = set()
    for n, fit in fits.items():
        faces[n] = regular
        if regular not in fit or len(layout.lines[n].text) < SHORT:
            short.add(n)
            continue
        weight = _boldness(fit[regular], fit[bold], known) if bold in fit else -1.0
        if known and abs(weight) < BOLDER:
            unsure.add(n)
        if weight > 0:
            faces[n] = bold
        elif known and italic in fit and fit[italic].match > fit[regular].match + SLANTED:
            faces[n] = italic
    texts = [part.lines for part in layout.parts if part.kind != "table"]
    columns = [column for lines in texts for column in _edge_columns(layout, lines)]
    for groups, untold in (
        (texts, short),
        (columns, unsure),
        (_table_groups(layout, faces, short | unsure | odd), short | unsure),
    ):
        for group in groups:
            here = [n for n in group if n in faces]
            told = [faces[n] for n in here if n not in untold | odd]
            if not told and len(here) > 2:
                told = [faces[n] for n in here]  # none is sure: what most of them look like
            for n in here:
                if told and n in untold:
                    faces[n] = Counter(told).most_common(1)[0][0]
    return faces


def _odd(layout: PageLayout) -> set[int]:
    """The lines that match the page's font much worse than its lines do. On a page in some other
    font every line matches loosely, and that says nothing: there are none."""
    matches = [line.match for line in layout.lines if line.match is not None]
    if not matches or median(matches) < KNOWN_FONT:
        return set()
    usual = median(matches)
    return {
        n
        for n, line in enumerate(layout.lines)
        if line.match is not None and line.match < usual - ODD_MATCH
    }


def _like_the_lines_around(layout: PageLayout, odd: set[int]) -> set[int]:
    """Give each odd line the look of the well-matched lines around it. In a table, what its own
    cell's clean lines agree on, and for the rest what the clean cells of its row and of its
    column agree on, one by one: a bold label beside a plain value keeps what was measured.
    Elsewhere, the look most of the lines at its edge of its
    paragraph have; a line of body text with none takes the look of the page's body text, if it
    is about as tall. Any other keeps its own: a title, a heading or a signature on its own isn't
    flattened. With its size, the spacing between letters is theirs too, as the smudge hides
    where the line ends. Returns the lines given their neighbours' size."""
    restyled: set[int] = set()
    lines = layout.lines
    cells = {n: (part, cell) for part in layout.parts for cell in part.cells for n in cell.lines}
    texts = [part for part in layout.parts if part.kind != "table"]
    groups = [column for part in texts for column in _edge_columns(layout, part.lines)]
    body = [n for part in texts if part.label == "text" for n in part.lines]
    well = [n for n in body if n not in odd and lines[n].match is not None]
    heights = [lines[n].box[3] - lines[n].box[1] for n in well]
    for n in odd:
        style = lines[n].style
        if style is None:
            continue
        if n in cells:
            look, around = _agreed_in_table(layout, *cells[n], odd)
        else:
            group = next((group for group in groups if n in group), [])
            around = [m for m in group if m not in odd and lines[m].match is not None]
            if not around and n in body and _about_as_tall(lines[n], heights):
                around = well
            look = _usual_look(layout, around)
        for key, value in look.items():
            setattr(style, key, value)
        if "size" in look:
            style.spacing = median(lines[m].style.spacing for m in around if lines[m].style)
            restyled.add(n)
    return restyled


def _agreed_in_table(
    layout: PageLayout, part: PagePart, cell: TableCell, odd: set[int]
) -> tuple[dict[str, object], list[int]]:
    """What a line of a cell takes, property by property, and the lines its size (and spacing)
    is taken from: what the cell's own clean lines agree on; for the rest, what the other cells
    of its row and of its column agree on, by their clean lines. That isn't asked for a cell over
    more than one row or column, and says nothing when the row or the column has no clean cell."""

    def clean(numbers: list[int]) -> list[int]:
        return [n for n in numbers if n not in odd and layout.lines[n].match is not None]

    own = clean(cell.lines)
    agreed = _most_cells(layout, [own] if own else [])
    if cell.row_span > 1 or cell.col_span > 1:
        return agreed, own

    def others(cells: list[TableCell]) -> list[list[int]]:
        found = [clean(other.lines) for other in cells if other is not cell]
        return [numbers for numbers in found if numbers]

    row = others([c for c in part.cells if c.row == cell.row])
    column = others([c for c in part.cells if c.col == cell.col and c.col_span == 1])
    by_row, by_column = _most_cells(layout, row), _most_cells(layout, column)
    around = [n for numbers in row + column for n in numbers]
    sized_by = own if "size" in agreed else around
    for key, value in by_row.items():
        if key not in agreed and key in by_column and by_column[key] == value:
            agreed[key] = value
    return agreed, sized_by


def _most_cells(layout: PageLayout, cells: list[list[int]]) -> dict[str, object]:
    """Each of size, weight, slant and colour that most of these cells have, a cell a vote: each
    cell's lines as numbers, which vote only for what they all have. A tie, or no votes, says
    nothing."""
    found: dict[str, object] = {}
    for key in ("size", "bold", "italic", "color"):
        votes: Counter[object] = Counter()
        for numbers in cells:
            values = {getattr(layout.lines[n].style, key) for n in numbers if layout.lines[n].style}
            if len(values) == 1:
                votes[values.pop()] += 1
        top = votes.most_common(2)
        if top and (len(top) == 1 or top[0][1] > top[1][1]):
            found[key] = top[0][0]
    return found


def _about_as_tall(line: SpottedLine, heights: list[float]) -> bool:
    return bool(heights) and abs((line.box[3] - line.box[1]) / median(heights) - 1) <= SAME_HEIGHT


def _usual_look(layout: PageLayout, numbers: list[int]) -> dict[str, object]:
    """The size, weight, slant and colour most of these lines' letters have together."""
    looks: Counter[tuple] = Counter()
    for n in numbers:
        style = layout.lines[n].style
        if style is not None:
            looks[(style.size, style.bold, style.italic, style.color)] += len(layout.lines[n].text)
    if not looks:
        return {}
    return dict(zip(("size", "bold", "italic", "color"), looks.most_common(1)[0][0], strict=True))


def _edge_columns(layout: PageLayout, numbers: list[int]) -> list[list[int]]:
    """A paragraph's lines by the edge they stand at, left or right: labels and their values, side
    by side in one, are set differently."""
    columns: list[list[int]] = []
    for n in numbers:
        box = layout.lines[n].box
        near = (box[3] - box[1]) / 2
        for column in columns:
            other = layout.lines[column[0]].box
            if abs(box[0] - other[0]) <= near or abs(box[2] - other[2]) <= near:
                column.append(n)
                break
        else:
            columns.append([n])
    return columns


def _boldness(regular: _Fit, bold: _Fit, known: bool) -> float:
    """Over 0 for a bold line, and the further from 0 the surer."""
    step = bold.strokes - regular.strokes
    thicker = (regular.scanned - regular.strokes) / step if step > 0 else 0.0
    if not known:
        more = bold.amount - regular.amount
        solid = (regular.inked - regular.amount) / more if more > 0 else 0.0
        return min(thicker - THICKER, solid - SOLID)
    if thicker <= THICKER:
        return thicker - THICKER
    # A small scan's strokes are a pixel or two, so their thickness only helps to decide.
    return bold.match - regular.match + (thicker - 0.6) / 10 - BOLDER


def _table_groups(layout: PageLayout, faces: dict[int, Face], untold: set[int]) -> list[list[int]]:
    """Each table's rows, or its columns where more of the cells in a column look alike than in
    a row: bold labels beside plain values, not a bold header or total row. A cell looks as its
    lines that are told (not `untold`) all do; one over more than one row or column isn't asked."""
    groups: list[list[int]] = []
    for part in layout.parts:
        if part.kind != "table":
            continue
        looks: dict[tuple[int, int], Face] = {}
        for cell in part.cells:
            told = {faces[n] for n in cell.lines if n in faces and n not in untold}
            if len(told) == 1 and cell.row_span == cell.col_span == 1:
                looks[cell.row, cell.col] = told.pop()
        axis = 1 if _alike(looks, 1) > _alike(looks, 0) else 0
        for key in sorted({(cell.row, cell.col)[axis] for cell in part.cells}):
            groups.append(
                [n for cell in part.cells if (cell.row, cell.col)[axis] == key for n in cell.lines]
            )
    return groups


def _alike(looks: dict[tuple[int, int], Face], axis: int) -> float:
    """How many of the pairs of cells in one row (axis 0) or one column (1) look alike, as a
    share of them all."""
    lines: dict[int, list[Face]] = {}
    for place, face in looks.items():
        lines.setdefault(place[axis], []).append(face)
    pairs = [a == b for faces in lines.values() for a, b in combinations(faces, 2)]
    return sum(pairs) / len(pairs) if pairs else 0.0


def plain_style(line: SpottedLine, dpi: float) -> Style:
    """What the height of a line alone says."""
    size = _by_height(line.box[3] - line.box[1], line.text, dpi)
    return Style(size=min(max(round(size * 2) / 2, SIZES[0]), SIZES[1]))


def _by_height(height: float, text: str, dpi: float) -> float:
    return height * 72 / dpi / (TALL + (HANGING if HANGS.search(text) else 0.0))


def _size(ink: _Ink, fit: _Fit | None, line: SpottedLine, dpi: float) -> float:
    """Points. By the line's width, which is long and so read off finely. By its height when that
    says smaller: the letters are spaced out. (Taller than its width says is a line that is a
    little askew.)"""
    if fit is None:
        size = _by_height(ink.dark.shape[0] + THIN_EDGE, line.text, dpi)
    elif len(line.text) < SHORT or fit.by_height < fit.by_width * (1 - SAME_SIZE):
        size = fit.by_height
    else:
        size = fit.by_width
    return min(max(size, SIZES[0]), SIZES[1])


def _common_sizes(sizes: dict[int, float], layout: PageLayout) -> dict[float, set[int]]:
    """The sizes the page is set in, to half a point, each with the lines that have it: near ones
    are gathered around the one with the most letters, and their lines with them (one size, read
    off two ways)."""
    weight: Counter[float] = Counter()
    held: dict[float, set[int]] = {}
    for n, size in sizes.items():
        half = round(size * 2) / 2
        weight[half] += len(layout.lines[n].text)
        held.setdefault(half, set()).add(n)
    common: dict[float, set[int]] = {}
    for size, _ in weight.most_common():
        near = next((c for c in common if abs(size / c - 1) <= SAME_SIZE), None)
        if near is None:
            common[size] = set(held[size])
        else:  # the first, which has more letters than any other near it
            common[near] |= held[size]
    return common


def _page_size(n: int, size: float, text: str, common: dict[float, set[int]]) -> float:
    """Line `n`'s size: the page's size nearest to the one measured, if that is near, else the one
    measured to half a point. A size only one line has is that line's alone: a smudged line that
    isn't odd has one of its own, which lines that aren't smudged mustn't take."""
    mine = [usual for usual, held in common.items() if len(held) > 1 or n in held]
    usual = min(mine, key=lambda s: abs(s - size), default=None)
    # A letter or two is measured by the pixel: less has to agree for it to be a usual size.
    near = SAME_SIZE * (2 if len(text) < SHORT else 1)
    if usual is not None and abs(usual / size - 1) <= near:
        return usual
    return round(size * 2) / 2


def _set_width(
    line: SpottedLine, ink: _Ink, path: tuple[str, int], dpi: float, spaced: bool = True
) -> None:
    """The space between letters that makes the line, at its size, as wide as it is printed
    (only when `spaced`: otherwise its spacing is left as it is); and its baseline, the ink's
    foot less what hangs under it (a "p", a comma)."""
    style = line.style
    drawn = _drawn(line.text, *path, DRAWN)
    if style is None or drawn is None:
        return
    if spaced and len(line.text) >= SHORT:
        natural = drawn.shape[1] / DRAWN * style.size
        spare = (ink.dark.shape[1] * 72 / dpi - natural) / (len(line.text) - 1)
        style.spacing = round(min(max(spare, -MOST_SPACING), MOST_SPACING), 2)
    hanging = max(0.0, _font(*path, DRAWN).getbbox(line.text, anchor="ls")[3]) / DRAWN
    line.baseline = ink.top + ink.dark.shape[0] - hanging * style.size * dpi / 72


# --- colours and tables --------------------------------------------------------------------------


def _median_colour(pixels: np.ndarray) -> tuple[int, int, int]:
    import numpy as np

    red, green, blue = np.median(pixels.reshape(-1, 3), axis=0)
    return int(red), int(green), int(blue)


def _fill(
    pixels: np.ndarray, box: Box, paper: tuple[int, int, int], edge: int | None = None
) -> str | None:
    """The colour behind a box's text, or None when it's the page's."""
    import numpy as np

    x0, y0, x1, y1 = (int(v) for v in box)
    part = pixels[max(0, y0) : y1, max(0, x0) : x1]
    if part.size == 0:
        return None
    if edge is not None and min(part.shape[:2]) > 2 * edge:
        sides = part[:edge], part[-edge:], part[:, :edge], part[:, -edge:]
        part = np.concatenate([side.reshape(-1, 3) for side in sides])
    colour = _median_colour(part)
    if max(abs(a - b) for a, b in zip(colour, paper, strict=True)) <= TINT:
        return None
    return "".join(f"{c:02X}" for c in colour)


def _measure_table(
    pixels: np.ndarray, layout: PageLayout, part: PagePart, paper: tuple[int, int, int], dpi: float
) -> None:
    grey = pixels.mean(axis=2)
    part.columns = _edges(grey, layout, part, axis=0)
    part.rows = _edges(grey, layout, part, axis=1)
    reach = max(4.0, (part.rows[-1] - part.rows[0]) / (len(part.rows) - 1) * 0.12)
    for cell in part.cells:
        x0, x1 = part.columns[cell.col], part.columns[cell.col + cell.col_span]
        y0, y1 = part.rows[cell.row], part.rows[cell.row + cell.row_span]
        inset = min(reach, (x1 - x0) / 4, (y1 - y0) / 4)
        cell.fill = _fill(pixels, (x0 + inset, y0 + inset, x1 - inset, y1 - inset), paper)
        across, down = (x0 + inset, x1 - inset), (y0 + inset, y1 - inset)
        cell.borders, cell.rules = "", {}
        for side, near, along, axis in (
            ("t", y0, across, 1), ("l", x0, down, 0), ("b", y1, across, 1), ("r", x1, down, 0),
        ):  # fmt: skip
            ruled = _rule(grey, near, reach, along, axis)
            if ruled is None:
                continue
            cell.borders += side
            look = _look(pixels, ruled, along, axis, dpi)
            if look is not None:
                cell.rules[side] = look


def _edges(grey: np.ndarray, layout: PageLayout, part: PagePart, axis: int) -> list[float]:
    """A table's column (axis 0) or row (axis 1) edges, one more than it has. Between two
    columns the edge is a ruled line in the gap their text leaves, else the gap's middle."""
    spans = [
        (c.col, c.col_span, c.lines) if axis == 0 else (c.row, c.row_span, c.lines)
        for c in part.cells
    ]
    count = max(start + span for start, span, _ in spans)
    low: list[list[float]] = [[] for _ in range(count)]  # where each one's text starts
    high: list[list[float]] = [[] for _ in range(count)]
    for start, span, numbers in spans:
        for n in numbers:
            box = layout.lines[n].box
            low[start].append(box[axis])
            high[start + span - 1].append(box[axis + 2])
    along = (part.box[1 - axis], part.box[3 - axis])
    first, last = float(part.box[axis]), float(part.box[axis + 2])
    margin = max(4.0, (last - first) * 0.02)
    edges: list[float | None] = [_ruled_at(grey, first, margin, along, axis)]
    for i in range(1, count):
        before = [v for values in high[:i] for v in values]
        after = [v for values in low[i:] for v in values]
        if not high[i - 1] or not low[i] or not before or not after:
            edges.append(None)  # an empty column: its edge is set by its neighbours'
            continue
        left, right = median(high[i - 1]), median(low[i])
        if max(before) <= min(after):
            left, right = max(before), min(after)
        middle, half = (left + right) / 2, abs(right - left) / 2
        edges.append(_ruled_at(grey, middle, half + 2, along, axis))
    edges.append(_ruled_at(grey, last, margin, along, axis))
    return _increasing(edges)


def _ruled_at(
    grey: np.ndarray, near: float, reach: float, along: tuple[float, float], axis: int
) -> float:
    ruled = _rule(grey, near, reach, along, axis)
    return near if ruled is None else ruled.at


def _increasing(edges: list[float | None]) -> list[float]:
    """The edges in order, those not found or out of order set evenly between their neighbours."""
    known: list[tuple[int, float]] = [(0, float(edges[0] or 0.0))]
    end = float(edges[-1] or 0.0)
    for i, edge in enumerate(edges[1:-1], start=1):
        if edge is not None and known[-1][1] + 1 < edge < end - 1:
            known.append((i, edge))
    known.append((len(edges) - 1, end))
    out = [known[0][1]]
    for (i, a), (j, b) in zip(known, known[1:], strict=False):
        out += [a + (b - a) * k / (j - i) for k in range(1, j - i + 1)]
    return out


@dataclass
class _Ruled:
    at: float  # its middle, on the page
    thick: float  # pixels


def _rule(
    grey: np.ndarray, near: float, reach: float, along: tuple[float, float], axis: int
) -> _Ruled | None:
    """The line ruled along an edge, within `reach` of it: darker than what is on both its
    sides, most of the way. The step from one shade to another isn't a line."""
    # A thick line is seen only against what is farther from its middle than its own edges.
    hair = max(3, round(grey.shape[1] / 300))
    for thick in (hair, 2 * hair, 3 * hair):
        found = _rule_as_thick(grey, near, reach, along, axis, thick)
        if found is not None:
            return found
    return None


def _rule_as_thick(
    grey: np.ndarray, near: float, reach: float, along: tuple[float, float], axis: int, thick: int
) -> _Ruled | None:
    import numpy as np

    size = grey.shape[1 - axis]
    # Room on both sides of the search, to see what the line stands out from.
    a, b = max(0, int(near - reach) - thick), min(size, int(near + reach) + thick + 1)
    lo, hi = max(0, int(along[0])), int(along[1])
    strip = grey[lo:hi, a:b] if axis == 0 else grey[a:b, lo:hi].T
    if strip.shape[0] < 4 or strip.shape[1] < 2 * thick + 1:
        return None
    profile = np.median(strip, axis=0)
    middle = profile[thick:-thick]
    sides = np.minimum(profile[: -2 * thick], profile[2 * thick :])
    drop = sides - middle
    best = int(np.argmax(drop))
    if drop[best] < RULE_DARKER:
        return None
    # The line's own middle, over the pixels as dark as its darkest.
    same = np.flatnonzero(drop >= 0.7 * drop[best])
    same = same[np.abs(same - best) <= thick]
    # Blur spreads a line's ink but doesn't change it: all of it, as dark as its darkest.
    around = profile[best : best + 2 * thick + 1]
    ink = np.clip(sides[best] - around, 0, None).sum() / drop[best]
    return _Ruled(float(a + thick + same.mean()), float(ink))


def _look(
    pixels: np.ndarray, ruled: _Ruled, along: tuple[float, float], axis: int, dpi: float
) -> Rule | None:
    """How a ruled line looks, or None for a plain thin one."""
    half = max(0, int(ruled.thick / 4))
    at = round(ruled.at)
    across = slice(max(0, at - half), at + half + 1)
    lengthwise = slice(max(0, int(along[0])), int(along[1]))
    part = pixels[lengthwise, across] if axis == 0 else pixels[across, lengthwise]
    colour = _median_colour(part)
    width = ruled.thick * 72 / dpi
    if width < THIN_RULE and max(colour) - min(colour) < COLOURED:
        return None
    return Rule(width=round(width * 4) / 4 or 0.25, color="".join(f"{c:02X}" for c in colour))
