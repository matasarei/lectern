"""How a page is set, measured on pages drawn here: the fonts, sizes and rules are known."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from lectern.documents.fonts import InstalledFonts, installed
from lectern.modules.ocr import style
from lectern.modules.ocr.spotting import PageLayout, PagePart, SpottedLine, TableCell

DPI = 200
PAGE = (1000, 700)


@pytest.fixture(scope="module")
def fonts() -> dict[style.Face, tuple[str, int]]:
    found = style._font_files(installed())
    if len(found) < len(style.FACES):
        pytest.skip("neither Arial and Times New Roman nor Liberation is installed")
    return found


class Page:
    def __init__(self, fonts: dict[style.Face, tuple[str, int]], paper: str = "white") -> None:
        self.fonts = fonts
        self.image = Image.new("RGB", PAGE, paper)
        self.draw = ImageDraw.Draw(self.image)
        self.lines: list[SpottedLine] = []

    def write(
        self,
        text: str,
        at: tuple[int, int],
        size: float,
        face: style.Face = ("sans", False, False),
        fill: str = "black",
        spacing: float = 0.0,
    ) -> int:
        """One line, its baseline at `at`; its number."""
        path, index = self.fonts[face]
        font = ImageFont.truetype(path, size * DPI / 72, index=index)
        x, y = at
        boxes = []
        for part in list(text) if spacing else [text]:
            self.draw.text((x, y), part, font=font, fill=fill, anchor="ls")
            boxes.append(self.draw.textbbox((x, y), part, font=font, anchor="ls"))
            x += font.getlength(part) + spacing * DPI / 72
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
               max(b[2] for b in boxes), max(b[3] for b in boxes))  # fmt: skip
        self.lines.append(SpottedLine(text=text, box=box))
        return len(self.lines) - 1

    def measured(self, tmp_path: Path, *parts: PagePart, fonts: InstalledFonts | None = None):  # noqa: ANN201
        path = tmp_path / "page.png"
        self.image.save(path)
        layout = PageLayout(size=PAGE, lines=self.lines, parts=list(parts))
        style.measure(path, layout, DPI, fonts)
        return layout


def _part(*lines: int, box: tuple = (0, 0, 1000, 700)) -> PagePart:
    return PagePart(kind="text", label="text", box=box, lines=list(lines))


def test_sizes_weights_and_baselines_are_read_off_the_page(tmp_path, fonts):
    page = Page(fonts)
    page.write("Rent agreement", (50, 80), 16, ("sans", True, False))
    page.write("The rent is paid by the tenant every month", (50, 160), 10)
    page.write("within the first ten days, in advance", (50, 200), 10)
    heading, first, second = page.measured(tmp_path).lines
    assert (heading.style.font, heading.style.size, heading.style.bold) == (
        "sans",
        pytest.approx(16, abs=0.5),
        True,
    )
    assert (first.style.size, first.style.bold, first.style.italic) == (10, False, False)
    assert first.style.spacing == pytest.approx(0, abs=0.15)
    assert first.baseline == pytest.approx(160, abs=2)
    assert second.baseline == pytest.approx(200, abs=2)
    assert first.match > 0.8 and first.style.color is None


def test_a_serif_page_and_its_italic_line(tmp_path, fonts):
    page = Page(fonts)
    page.write("The parties have agreed on the following", (50, 80), 12, ("serif", False, False))
    page.write("Signed in two copies, one for each party", (50, 140), 12, ("serif", False, True))
    plain, slanted = page.measured(tmp_path).lines
    assert (plain.style.font, plain.style.italic) == ("serif", False)
    assert (slanted.style.font, slanted.style.italic, slanted.style.bold) == ("serif", True, False)


def test_ukrainian_is_measured_like_anything_else(tmp_path, fonts):
    page = Page(fonts)
    page.write("Орендна плата сплачується щомісяця", (50, 80), 11)
    (line,) = page.measured(tmp_path).lines
    assert line.style.size == 11 and line.match > 0.8


@pytest.mark.parametrize("size", [10, 11, 12, 14])
def test_spaced_letters_are_spacing_not_a_larger_size(tmp_path, fonts, size):
    page = Page(fonts)
    page.write("INVOICE NUMBER", (50, 80), size, spacing=2)
    (line,) = page.measured(tmp_path).lines
    assert (line.style.font, line.style.size, line.style.bold) == ("sans", size, False)
    assert line.style.spacing == pytest.approx(2, abs=0.3)


def test_colour_is_kept_and_white_on_dark_is_read(tmp_path, fonts):
    page = Page(fonts)
    page.write("Overdue payment", (50, 80), 12, fill="#C00000")
    page.draw.rectangle((40, 150, 600, 230), fill="#1F4E79")
    page.write("Total to pay", (60, 200), 12, fill="white")
    parts = _part(0, box=(50, 50, 500, 90)), _part(1, box=(45, 155, 590, 225))
    layout = page.measured(tmp_path, *parts)
    assert layout.lines[0].style.color == "C00000"
    assert layout.lines[1].style.color == "FFFFFF"
    assert [part.fill for part in layout.parts] == [None, "1F4E79"]


def test_an_underline_is_not_part_of_the_letters(tmp_path, fonts):
    page = Page(fonts)
    page.write("Name of the tenant", (50, 80), 12)
    x0, y0, x1, _ = page.lines[0].box
    page.draw.line((x0 - 6, 90, x1 + 6, 90), fill="black", width=3)
    page.lines[0].box = (x0, y0, x1, 92)
    (line,) = page.measured(tmp_path).lines
    assert line.style.size == pytest.approx(12, abs=0.5)
    assert line.baseline == pytest.approx(80, abs=2)


def test_a_scribble_matches_no_font(tmp_path, fonts):
    page = Page(fonts)
    page.draw.line([(60, 200), (120, 60), (150, 190), (260, 80), (300, 180), (420, 70)],
                   fill="navy", width=5)  # fmt: skip
    page.lines.append(SpottedLine(text="J. Smith", box=(55, 55, 425, 205)))
    (line,) = page.measured(tmp_path).lines
    assert line.match < 0.4


def test_an_empty_box_and_one_off_the_page_only_get_a_size(tmp_path, fonts):
    page = Page(fonts)
    page.lines += [SpottedLine(text="gone", box=(50, 50, 200, 90)),
                   SpottedLine(text="gap", box=(1200, 800, 1300, 840))]  # fmt: skip
    for line in page.measured(tmp_path).lines:
        assert line.style.size == 15.5 and line.baseline is None and line.match is None


def test_without_the_fonts_the_height_gives_the_size(tmp_path, fonts):
    page = Page(fonts)
    page.write("Hanging letters: gypq", (50, 80), 12)
    (line,) = page.measured(tmp_path, fonts=InstalledFonts([tmp_path / "none"])).lines
    assert line.style.size == pytest.approx(12, abs=2.5)
    assert line.style.font == "sans" and line.match is None


# --- tables ----------------------------------------------------------------------------------


def _table(page: Page) -> PagePart:
    """Two columns and three rows; the last row is one cell over both."""
    texts = [("Item", 120, 0, 0), ("Sum", 620, 0, 1), ("Rent", 120, 1, 0), ("250.00", 620, 1, 1)]
    cells = []
    for text, x, row, col in texts:
        face = ("sans", row == 0, False)
        n = page.write(text, (x, 145 + 60 * row), 11, face, "black")
        cells.append(TableCell(row=row, col=col, text=text, lines=[n]))
    n = page.write("Paid in full", (120, 265), 11)
    cells.append(TableCell(row=2, col=0, col_span=2, text="Paid in full", lines=[n]))
    return PagePart(kind="table", label="table", box=(98, 98, 902, 282), cells=cells)


def test_a_ruled_tables_edges_are_its_lines(tmp_path, fonts):
    page = Page(fonts)
    page.draw.rectangle((100, 100, 900, 160), fill="#E0E0E0")
    for y in (100, 160, 220, 280):
        page.draw.line((100, y, 900, y), fill="black", width=3)
    for x in (100, 900):
        page.draw.line((x, 100, x, 280), fill="black", width=3)
    page.draw.line((500, 100, 500, 220), fill="black", width=3)
    (table,) = page.measured(tmp_path, _table(page)).parts
    assert table.columns == pytest.approx([100, 500, 900], abs=2)
    assert table.rows == pytest.approx([100, 160, 220, 280], abs=2)
    assert [cell.fill for cell in table.cells] == ["E0E0E0", "E0E0E0", None, None, None]
    assert {cell.borders for cell in table.cells} == {"tlbr"}


def test_a_tables_thick_and_coloured_lines_keep_their_look(tmp_path, fonts):
    page = Page(fonts)
    page.draw.rectangle((100, 152, 900, 167), fill="#DFC3E4")  # 16 pixels are 5.75 pt
    page.draw.line((100, 220, 900, 220), fill="black", width=3)
    (table,) = page.measured(tmp_path, _table(page)).parts
    head, rent = table.cells[0], table.cells[2]
    assert (head.borders, rent.borders) == ("b", "tb")
    assert head.rules["b"].color == "DFC3E4"
    assert head.rules["b"].width == pytest.approx(5.75, abs=0.5)
    assert set(rent.rules) == {"t"}  # a thin black line is a plain one
    assert table.rows[1] == pytest.approx(160, abs=3)


def test_a_table_without_lines_is_divided_between_its_texts(tmp_path, fonts):
    page = Page(fonts)
    layout = page.measured(tmp_path, _table(page))
    (table,) = layout.parts
    ends = layout.lines[2].box[2], layout.lines[1].box[0]
    assert ends[0] < table.columns[1] < ends[1]
    assert [b > a for a, b in zip(table.rows, table.rows[1:], strict=False)] == [True] * 3
    assert {cell.borders for cell in table.cells} == {""}
    assert [layout.lines[n].style.bold for n in range(4)] == [True, True, False, False]


def test_a_shaded_row_has_no_border_for_its_edge(tmp_path, fonts):
    page = Page(fonts)
    page.draw.rectangle((100, 100, 900, 160), fill="#B0C4DE")
    (table,) = page.measured(tmp_path, _table(page)).parts
    assert table.cells[0].fill == "B0C4DE" and table.cells[0].borders == ""


@pytest.mark.parametrize(
    ("edges", "expected"),
    [([0, 10, 20], [0, 10, 20]), ([0, None, None, 30], [0, 10, 20, 30]),
     ([0, 15, 5, 30], [0, 15, 22.5, 30]), ([0, 40, 30], [0, 15, 30])],
)  # fmt: skip
def test_edges_go_up_and_the_missing_ones_are_spread_evenly(edges, expected):
    assert style._increasing(edges) == expected


def test_a_page_read_before_it_was_measured_still_loads():
    old = '{"size":[10,10],"lines":[{"text":"a","box":[0,0,1,1]}],"parts":[]}'
    line = PageLayout.model_validate_json(old).lines[0]
    assert line.style is None and line.baseline is None


def _form(fonts, signed: bool = False) -> Page:  # noqa: ANN001
    page = Page(fonts)
    page.write("The lease is valid for one year", (50, 80), 14)
    n = page.write("Tenant ____________ Owner ____________", (50, 160), 14)
    if signed:
        x0, _, x1, y1 = page.lines[n].box
        for x in range(int(x0) + 100, int(x1), 18):
            page.draw.line((x, y1 - 45, x + 14, y1), fill="black", width=3)
    page.lines[n].text = "Tenant _____ Owner _____"  # as the OCR model gives any blank
    return page


def test_a_blank_to_fill_in_is_as_long_as_on_the_page_and_looks_like_print(tmp_path, fonts):
    line = _form(fonts).measured(tmp_path).lines[1]
    assert [len(blank) for blank in style.BLANK.findall(line.text)] == [12, 12]
    assert line.style.size == 14 and line.match > 0.6


def test_a_signed_blank_is_left_as_it_was_read(tmp_path, fonts):
    line = _form(fonts, signed=True).measured(tmp_path).lines[1]
    assert line.text == "Tenant _____ Owner _____" and line.match < 0.45


def test_labels_and_their_values_in_one_paragraph_have_their_own_weights(tmp_path, fonts):
    page = Page(fonts)
    rows = [
        ("Invoice number", "US-0012"),
        ("Invoice date", "11/02/2019"),
        ("Due date", "26/02/2019"),
    ]
    for k, (label, value) in enumerate(rows):
        page.write(label, (50, 80 + 50 * k), 10, ("sans", True, False))
        page.write(value, (600, 80 + 50 * k), 10)
    lines = page.measured(tmp_path, _part(*range(6))).lines
    assert [line.style.bold for line in lines] == [True, False] * 3
