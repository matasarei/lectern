"""An exact copy of the scanned pages in Word: one section per page, everything where it was.

Text stands in frames (`w:framePr`), not text boxes: a frame's paragraphs belong to the
document's body, so they can be selected, searched and commented on like any others. Tables
float at their place (`w:tblpPr`) and pictures are inline in a frame of their own, but for what
the text is printed on, which is anchored to the page behind it (`wp:anchor`).
python-docx has no words for any of these, so the elements are written here.

Positions on the page are pixels of its image; Word's are twips (1/20 pt) from the page's edge.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from docx.document import Document as DocxDocument
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.image.exceptions import UnrecognizedImageError
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shape import InlineShape
from docx.shared import Emu, Pt, RGBColor
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from lectern.documents.document import Placed, PlacedCell, PlacedLine, Rule, Style
from lectern.documents.standard import FONT_NAMES, USUAL, sheet_of_size
from lectern.projects import files

# How far below the baseline a line of these fonts reaches, as a share of the font's size.
DESCENT = 0.215
LINE = 1.15  # a single line's height, as a share of the font's size
MOST_TWIPS = 31680  # Word's largest page side, 22 inches
SAME_PAPER = 0.02  # how far off A4 or Letter a page's sides may be
SLACK = 6.0  # points a frame is wider than its text, so a line never wraps
LEAST_LINE = 0.95  # of the font's size: in a line set lower than this OnlyOffice cuts letters' tops
SAME_EDGE = 3.0  # points two lines' edges may differ and still be aligned
AFTER_FRAME_PR = (
    "w:widowControl", "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs",
    "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct", "w:topLinePunct",
    "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing",
    "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
    "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId",
    "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
)  # fmt: skip

# Writes a line's text (with its {d1} marks) as runs into a paragraph; returns the runs.
WriteText = Callable[[Paragraph, str], list[Run]]


@dataclass(frozen=True)
class Scale:
    """Pixels to points, for one page."""

    per_px: float
    shrink: float = 1.0  # how much smaller than the paper, when Word has no page that large

    def pt(self, px: float) -> float:
        return px * self.per_px


@dataclass
class _Group:
    """Consecutive lines set alike: one paragraph, its lines kept apart by line breaks."""

    lines: list[PlacedLine]
    pitch: float  # points from baseline to baseline
    before: float = 0.0  # points above it, beyond the pitch


def add_page(
    out: DocxDocument, placed: list[Placed], size_px: tuple[int, int], dpi: float,
    folder: Path | None, write: WriteText, *, first: bool,
) -> Paragraph:  # fmt: skip
    """One scanned page as one Word page of the same size. Returns its last paragraph."""
    scale = add_section(out, size_px, dpi, margin=0, first=first)
    height = scale.pt(size_px[1])
    if scale.shrink < 1:
        placed = [_smaller(item, scale.shrink) for item in placed]
    # Each frame and table is anchored to an ordinary paragraph right after it: LibreOffice
    # drops a frame followed by another, and Word joins two tables with nothing between them.
    line = min(1.0, height / 2 / (len(placed) + 1))
    anchor = None
    for item in placed:
        if item.behind:
            anchor = out.add_paragraph()
            _tight(anchor, line)
            _behind(anchor, item, scale, folder)
            continue
        if item.kind == "table" and item.cells:
            _table(out, item, scale, write)
        elif item.kind == "picture":
            _picture(out, item, scale, folder, write)
        elif item.lines:
            _text(out, item, scale, write)
        else:
            continue
        anchor = out.add_paragraph()
        _tight(anchor, line)
    if anchor is None:  # a blank page is a page too
        anchor = out.add_paragraph()
        _tight(anchor, line)
    return anchor


def _smaller(item: Placed, shrink: float) -> Placed:
    """The item with its letters as much smaller as its page is than the paper."""
    item = item.model_copy(deep=True)
    for line in item.lines + [line for cell in item.cells for line in cell.lines]:
        line.style.size = max(1.0, line.style.size * shrink)
        line.style.spacing *= shrink
    for cell in item.cells:
        for rule in cell.rules.values():
            rule.width *= shrink
    return item


def add_section(
    out: DocxDocument, size_px: tuple[int, int], dpi: float, *, margin: float, first: bool
) -> Scale:
    """A new page of the scan's own size, with `margin` points around it."""
    width, height = (px * 72 / dpi for px in size_px)
    shrink = min(1.0, MOST_TWIPS / 20 / max(width, height))
    section = out.sections[-1] if first else out.add_section(WD_SECTION.NEW_PAGE)
    section.page_width, section.page_height = map(Pt, _paper(width * shrink, height * shrink))
    for side in ("left", "right", "top", "bottom"):
        setattr(section, f"{side}_margin", Pt(margin))
    section.header_distance = section.footer_distance = Pt(0)
    return Scale(72 / dpi * shrink, shrink)


def _paper(width: float, height: float) -> tuple[float, float]:
    """A4 or Letter exactly for a page that is it but for a few millimetres, as a scan often is:
    what is on it stays where it is."""
    sheet = sheet_of_size((width / 72, height / 72), USUAL, SAME_PAPER)
    if sheet is None:
        return width, height
    short, long = sheet[0] * 72, sheet[1] * 72
    return (short, long) if width < height else (long, short)


def _tight(paragraph: Paragraph, line: float) -> None:
    form = paragraph.paragraph_format
    form.space_before = form.space_after = Pt(0)
    form.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    form.line_spacing = Pt(round(line, 1))
    form.widow_control = False


def _frame(paragraph: Paragraph, x: float, y: float, w: float, h: float | None = None) -> None:
    frame = OxmlElement("w:framePr")
    values = {"w": _twips(w), "hSpace": 0, "wrap": "around", "vAnchor": "page", "hAnchor": "page",
              "x": max(1, _twips(x)), "y": max(1, _twips(y))}  # fmt: skip
    if h is not None:
        values |= {"h": _twips(h), "hRule": "atLeast"}
    for name, value in values.items():
        frame.set(qn(f"w:{name}"), str(value))
    paragraph._p.get_or_add_pPr().insert_element_before(frame, *AFTER_FRAME_PR)


def _shade(paragraph: Paragraph, fill: str) -> None:
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:fill"), fill)
    after = AFTER_FRAME_PR[AFTER_FRAME_PR.index("w:shd") + 1 :]
    paragraph._p.get_or_add_pPr().insert_element_before(shade, *after)


def _twips(points: float) -> int:
    return round(points * 20)


def _baseline(line: PlacedLine, scale: Scale) -> float:
    if line.baseline is not None:
        return scale.pt(line.baseline)
    return scale.pt(line.bbox[3]) - line.style.size * DESCENT * 0.5


def _groups(lines: list[PlacedLine], scale: Scale) -> list[_Group]:
    """Lines split into paragraphs wherever the distance between them, or their left edge,
    changes, so that each paragraph has one line height and one indent."""
    bases = [_baseline(line, scale) for line in lines]
    gaps = [b - a for a, b in zip(bases, bases[1:], strict=False)]
    groups: list[_Group] = []
    for i, line in enumerate(lines):
        natural = line.style.size * LINE
        gap = gaps[i - 1] if i else None
        last = groups[-1] if groups else None
        if last is not None and gap is not None:
            alike = abs(scale.pt(line.bbox[0] - last.lines[-1].bbox[0])) <= SAME_EDGE or (
                abs(scale.pt(line.bbox[2] - last.lines[-1].bbox[2])) <= SAME_EDGE
            )
            fits = abs(gap - last.pitch) <= 1.0 if len(last.lines) > 1 else gap <= natural * 1.6
            tallest = max(line.style.size, last.lines[-1].style.size)
            if alike and fits and gap >= tallest * LEAST_LINE:
                last.lines.append(line)
                n = len(last.lines)
                last.pitch = (last.pitch * (n - 2) + gap) / (n - 1) if n > 2 else gap
                continue
        groups.append(_Group([line], natural))
    # A paragraph's first line stands at its own height: what is left over goes above it.
    end = None
    for group in groups:
        base = _baseline(group.lines[0], scale)
        if end is not None:
            group.before = max(0.0, base - end - group.pitch)
        end = base + group.pitch * (len(group.lines) - 1)
    return groups


def alignment(boxes: list[tuple[float, float]], left: float, right: float, near: float) -> str:
    """How lines (their left and right edges) stand between two edges."""
    lefts, rights = [b[0] - left for b in boxes], [right - b[1] for b in boxes]
    if all(v <= near for v in lefts):
        return "left"
    if all(v <= near for v in rights):
        return "right"
    if all(abs(a - b) <= 2 * near for a, b in zip(lefts, rights, strict=True)):
        return "center"
    return "left"


ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "right": WD_ALIGN_PARAGRAPH.RIGHT,
         "center": WD_ALIGN_PARAGRAPH.CENTER}  # fmt: skip


def _text(out: DocxDocument, item: Placed, scale: Scale, write: WriteText) -> None:
    lines = sorted(item.lines, key=lambda line: line.bbox[1])
    left = min(line.bbox[0] for line in lines)
    right = max(line.bbox[2] for line in lines)
    how = alignment([(b.bbox[0], b.bbox[2]) for b in lines], left, right, SAME_EDGE / scale.per_px)
    slack = {"left": (0, 2), "right": (2, 0), "center": (1, 1)}[how]
    x = scale.pt(left) - slack[0] * SLACK
    width = scale.pt(right - left) + 2 * SLACK
    groups = _groups(lines, scale)
    top = _baseline(lines[0], scale) + lines[0].style.size * DESCENT - groups[0].pitch
    for group in groups:
        paragraph = out.add_paragraph()
        _tight(paragraph, group.pitch)
        paragraph.paragraph_format.space_before = Pt(round(group.before, 1))
        paragraph.alignment = ALIGN[how]
        if how == "left":
            indent = scale.pt(min(line.bbox[0] for line in group.lines) - left)
            if indent > 0.5:
                paragraph.paragraph_format.left_indent = Pt(round(indent, 1))
        if item.fill:
            _shade(paragraph, item.fill)
        _frame(paragraph, x, top, width)
        _lines(paragraph, group.lines, write)


def _lines(paragraph: Paragraph, lines: list[PlacedLine], write: WriteText) -> None:
    for i, line in enumerate(lines):
        if i:
            paragraph.add_run().add_break()
        for run in write(paragraph, line.text):
            _set(run, line.style)


def _set(run: Run, style: Style) -> None:
    font = run.font
    font.name = FONT_NAMES[style.font]
    fonts = run._r.get_or_add_rPr().find(qn("w:rFonts"))
    fonts.set(qn("w:cs"), FONT_NAMES[style.font])  # Word's font for scripts it calls complex
    font.size = Pt(round(style.size * 2) / 2)  # Word's sizes are half points
    font.bold, font.italic = style.bold or None, style.italic or None
    if style.color:
        font.color.rgb = RGBColor.from_string(style.color)
    if abs(style.spacing) >= 0.05:
        spacing = OxmlElement("w:spacing")
        spacing.set(qn("w:val"), str(_twips(style.spacing)))
        run._r.get_or_add_rPr().insert_element_before(
            spacing, "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u",
            "w:effect", "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em",
            "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath",
        )  # fmt: skip


def _picture(
    out: DocxDocument, item: Placed, scale: Scale, folder: Path | None, write: WriteText
) -> None:
    x0, y0, x1, y1 = (scale.pt(v) for v in item.bbox)
    paragraph = out.add_paragraph()
    form = paragraph.paragraph_format
    form.space_before = form.space_after = Pt(0)
    form.line_spacing = 1.0
    # LibreOffice cuts a picture off at the edge of a frame that is only just as wide.
    _frame(paragraph, x0, y0, x1 - x0 + 2 * SLACK, y1 - y0)
    shape = _shape(paragraph, item, scale, folder)
    if shape is None:  # said where it stood
        write(paragraph, f"[Image: {item.alt or 'picture'}]")


def _shape(
    paragraph: Paragraph, item: Placed, scale: Scale, folder: Path | None
) -> InlineShape | None:
    """The item's picture in the paragraph, or None: not in the document's folder, gone, or no
    picture."""
    x0, y0, x1, y1 = (scale.pt(v) for v in item.bbox)
    try:
        if folder is None or item.image is None:
            raise files.BadName("no picture kept")
        shape = paragraph.add_run().add_picture(
            str(files.inside(folder, item.image)), Emu(Pt(x1 - x0)), Emu(Pt(y1 - y0))
        )
    except (files.BadName, OSError, UnrecognizedImageError):
        return None
    shape._inline.docPr.set("descr", item.alt)
    for side in ("distT", "distB", "distL", "distR"):
        # Unsaid, it is 9 pt at the sides in LibreOffice, and the picture stands that much off.
        shape._inline.set(side, "0")
    return shape


def _behind(paragraph: Paragraph, item: Placed, scale: Scale, folder: Path | None) -> None:
    """The picture at its place on the page, under everything else on it. One that isn't there
    is left out: the text it was behind is all written."""
    shape = _shape(paragraph, item, scale, folder)
    if shape is None:
        return
    inline = shape._inline
    anchor = OxmlElement("wp:anchor")
    for name, value in {"distT": 0, "distB": 0, "distL": 0, "distR": 0, "simplePos": 0,
                        "relativeHeight": 0, "behindDoc": 1, "locked": 0, "layoutInCell": 1,
                        "allowOverlap": 1}.items():  # fmt: skip
        anchor.set(name, str(value))
    simple = OxmlElement("wp:simplePos")
    simple.set("x", "0")
    simple.set("y", "0")
    anchor.append(simple)
    for name, at in (("wp:positionH", item.bbox[0]), ("wp:positionV", item.bbox[1])):
        position, offset = OxmlElement(name), OxmlElement("wp:posOffset")
        position.set("relativeFrom", "page")
        offset.text = str(int(Pt(scale.pt(at))))
        position.append(offset)
        anchor.append(position)
    inline.addprevious(anchor)
    extent, *rest = list(inline)
    anchor.append(extent)
    anchor.append(OxmlElement("wp:wrapNone"))
    for element in rest:  # its name, and the picture itself
        anchor.append(element)
    inline.getparent().remove(inline)


def _table(out: DocxDocument, item: Placed, scale: Scale, write: WriteText) -> None:
    columns, rows = item.columns, item.rows  # edges: one more than there are columns, rows
    table = out.add_table(rows=len(rows) - 1, cols=len(columns) - 1)
    table.autofit = False
    _table_place(table._tbl.tblPr, scale.pt(columns[0]), scale.pt(rows[0]),
                 scale.pt(columns[-1] - columns[0]))  # fmt: skip
    for c, column in enumerate(table.columns):
        column.width = Pt(scale.pt(columns[c + 1] - columns[c]))
    for r, row in enumerate(table.rows):
        height = OxmlElement("w:trHeight")
        height.set(qn("w:val"), str(_twips(scale.pt(rows[r + 1] - rows[r]))))
        # "exact" would cut off what doesn't fit; a row may rather grow a little.
        height.set(qn("w:hRule"), "atLeast")
        row._tr.get_or_add_trPr().append(height)
    for cell in item.cells:
        box = table.cell(cell.row, cell.col)
        if cell.row_span > 1 or cell.col_span > 1:
            box = box.merge(table.cell(cell.row + cell.row_span - 1, cell.col + cell.col_span - 1))
        for row in range(cell.row, cell.row + cell.row_span):
            # Down a merged cell every row has its own part, with borders of its own.
            _sides(table.rows[row]._tr.tc_at_grid_offset(cell.col).get_or_add_tcPr(), cell)
        _cell(box, cell, item, scale, write)
    _cell_widths(
        table, [_twips(scale.pt(b - a)) for a, b in zip(columns, columns[1:], strict=False)]
    )


def _cell_widths(table: Table, widths: list[int]) -> None:
    """OnlyOffice goes by each cell's own width, LibreOffice by its column's, so both are given, and
    python-docx gives every cell the same one."""
    for row in table._tbl.tr_lst:
        for cell in row.tc_lst:
            at = cell.grid_offset
            size = cell.get_or_add_tcPr().get_or_add_tcW()
            size.set(qn("w:type"), "dxa")
            size.set(qn("w:w"), str(sum(widths[at : at + cell.grid_span])))


def _table_place(properties, x: float, y: float, width: float) -> None:  # noqa: ANN001
    place = OxmlElement("w:tblpPr")
    for name, value in {"leftFromText": 0, "rightFromText": 0, "vertAnchor": "page",
                        "horzAnchor": "page", "tblpX": max(1, _twips(x)),
                        "tblpY": max(1, _twips(y))}.items():  # fmt: skip
        place.set(qn(f"w:{name}"), str(value))
    style = properties.find(qn("w:tblStyle"))
    properties.insert(0 if style is None else 1, place)
    margins = OxmlElement("w:tblCellMar")
    for side in ("left", "right"):
        margin = OxmlElement(f"w:{side}")
        margin.set(qn("w:w"), "0")
        margin.set(qn("w:type"), "dxa")
        margins.append(margin)
    look = properties.find(qn("w:tblLook"))
    (look.addprevious if look is not None else properties.append)(margins)
    size = properties.find(qn("w:tblW"))
    if size is not None:
        size.set(qn("w:type"), "dxa")
        size.set(qn("w:w"), str(_twips(width)))


SIDES = {"t": "top", "l": "left", "b": "bottom", "r": "right"}  # the order the schema wants


def _sides(properties, cell: PlacedCell) -> None:  # noqa: ANN001 — a cell's w:tcPr
    borders = OxmlElement("w:tcBorders")
    for key, side in SIDES.items():
        border = OxmlElement(f"w:{side}")
        border.set(qn("w:val"), "single" if key in cell.borders else "nil")
        if key in cell.borders:
            rule = cell.rules.get(key, Rule())
            # In eighths of a point, of which Word takes from 2 to 96.
            border.set(qn("w:sz"), str(min(96, max(2, round(rule.width * 8)))))
            border.set(qn("w:color"), rule.color)
        borders.append(border)
    properties.append(borders)
    if cell.fill:
        shade = OxmlElement("w:shd")
        shade.set(qn("w:val"), "clear")
        shade.set(qn("w:fill"), cell.fill)
        properties.append(shade)


def _cell(box: _Cell, cell: PlacedCell, item: Placed, scale: Scale, write: WriteText) -> None:
    if not cell.lines:
        _tight(box.paragraphs[0], 1)
        return
    left = item.columns[cell.col]
    right = item.columns[cell.col + cell.col_span]
    top = scale.pt(item.rows[cell.row])
    lines = sorted(cell.lines, key=lambda line: line.bbox[1])
    # Text hugging neither side is centred only when its two gaps are alike.
    gaps = [(line.bbox[0] - left, right - line.bbox[2]) for line in lines]
    a, b = median(g[0] for g in gaps), median(g[1] for g in gaps)
    how = "center" if abs(a - b) * scale.per_px <= 2 * SAME_EDGE else "left" if a < b else "right"
    groups = _groups(lines, scale)
    end = None
    for i, group in enumerate(groups):
        paragraph = box.paragraphs[0] if i == 0 else box.add_paragraph()
        _tight(paragraph, group.pitch)
        form = paragraph.paragraph_format
        base = _baseline(group.lines[0], scale)
        above = base + group.lines[0].style.size * DESCENT - group.pitch
        form.space_before = Pt(round(max(0.0, above - (top if end is None else end)), 1))
        end = above + group.pitch * len(group.lines)
        paragraph.alignment = ALIGN[how]
        if how == "left":
            form.left_indent = Pt(round(max(0.0, scale.pt(a)), 1))
        elif how == "right":
            form.right_indent = Pt(round(max(0.0, scale.pt(b)), 1))
        _lines(paragraph, group.lines, write)
