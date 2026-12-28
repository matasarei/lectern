"""How a page is set, measured on pages drawn here: the fonts, sizes and rules are known."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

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
    def __init__(
        self,
        fonts: dict[style.Face, tuple[str, int]],
        paper: str = "white",
        size: tuple[int, int] = PAGE,
    ) -> None:
        self.fonts = fonts
        self.size = size
        self.image = Image.new("RGB", size, paper)
        self.draw = ImageDraw.Draw(self.image)
        self.lines: list[SpottedLine] = []
        self.drawn: dict[int, float] = {}  # the size each line was written at, by its number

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
        self.drawn[len(self.lines) - 1] = size
        return len(self.lines) - 1

    def measured(self, tmp_path: Path, *parts: PagePart, fonts: InstalledFonts | None = None):  # noqa: ANN201
        path = tmp_path / "page.png"
        self.image.save(path)
        layout = PageLayout(size=self.size, lines=self.lines, parts=list(parts))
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


# --- smudges ---------------------------------------------------------------------------------


SERIF, SERIF_BOLD = ("serif", False, False), ("serif", True, False)
BLUR = 1.1  # a scan's softness, which thickens strokes as the lease's scan does


class Lease:
    """A page of a lease in Times, as #228 found it: a smudge over a name in each line of the
    first paragraph, one over the end of a date, and one over a table's label. The OCR model's
    text is as it read the smudged page."""

    def __init__(self, fonts: dict[style.Face, tuple[str, int]], smudged: bool = True) -> None:
        page = self.page = Page(fonts, size=(1300, 1500))
        self.parts: list[PagePart] = []
        self.smudges: list[tuple[int, int, int, int]] = []
        title = page.write("LEASE AGREEMENT", (420, 110), 18, SERIF_BOLD)
        self._text("doc_title", title)
        self.agreement = [
            self._smudged(
                "This agreement is made between Harbour Lettings Ltd. (the Landlord) and",
                (80, 210),
                "Harbour",
                ("Harbour Lettings", "Letters") if smudged else None,
            ),
            self._smudged(
                "Eleanor Whitfield (the Tenant) for the flat at 27 Oak Street, second floor.",
                (80, 260),
                "Whitfield (t",
                ("Whitfield (t", "White for t") if smudged else None,
            ),
        ]
        self._text("text", *self.agreement)
        self.heading = page.write("1. Term", (80, 350), 13, SERIF_BOLD)
        self._text("paragraph_title", self.heading)
        self.term = self._smudged(
            "1.1. The lease runs for 12 months, from 1 April 2026 to 31 March 2027.",
            (80, 420),
            "arch 2027.",
            None,
        )
        self._text("text", self.term)
        self.notice = page.write(
            "1.2. Either side may end it with 60 days' written notice.", (80, 470), 11, SERIF
        )
        self._text("text", self.notice)
        rent = [
            page.write("2.1. The rent is paid monthly, no later than the tenth day of the",
                       (80, 540), 11, SERIF),
            page.write("month, to the Landlord's account. The amounts are:", (80, 590), 11, SERIF),
        ]  # fmt: skip
        self._text("text", *rent)
        self.rows = self._table(
            [("Payment", "When", "Amount, EUR"), ("Rent", "monthly", "940.00"),
             ("Water and heating", "monthly", "115.50"), ("Parking space", "monthly", "60.00")],
            top=640,
        )  # fmt: skip
        self.small = page.write("page 1 of 2", (590, 1400), 9.5, SERIF)
        self._text("number", self.small)

    def _text(self, label: str, *lines: int) -> None:
        boxes = [self.page.lines[n].box for n in lines]
        box = (min(b[0] for b in boxes) - 5, min(b[1] for b in boxes) - 5,
               max(b[2] for b in boxes) + 5, max(b[3] for b in boxes) + 5)  # fmt: skip
        self.parts.append(PagePart(kind="text", label=label, box=box, lines=list(lines)))

    def _smudged(
        self, text: str, at: tuple[int, int], words: str, read: tuple[str, str] | None
    ) -> int:
        n = self.page.write(text, at, 11, SERIF)
        path, index = self.page.fonts[SERIF]
        font = ImageFont.truetype(path, 11 * DPI / 72, index=index)
        start = at[0] + font.getlength(text[: text.index(words)])
        end = start + font.getlength(words)
        self.smudges.append((int(start), at[1] - 30, int(end), at[1] + 10))
        if read is not None:
            self.page.lines[n].text = text.replace(*read)
        return n

    def _table(self, rows: list[tuple[str, str, str]], top: int) -> list[list[int]]:
        page, height, edges = self.page, 60, (80, 620, 920, 1220)
        cells, numbers = [], []
        page.draw.rectangle((edges[0], top, edges[-1], top + height), fill=(222, 230, 238))
        for r, row in enumerate(rows):
            y = top + r * height + 40
            numbers.append([])
            for c, text in enumerate(row):
                face = SERIF_BOLD if r == 0 else SERIF
                if c == 2:
                    path, index = page.fonts[face]
                    width = ImageFont.truetype(path, 11 * DPI / 72, index=index).getlength(text)
                    n = page.write(text, (int(edges[3] - 16 - width), y), 11, face)
                else:
                    n = page.write(text, (edges[c] + 16, y), 11, face)
                cells.append(TableCell(row=r, col=c, text=text, lines=[n]))
                numbers[-1].append(n)
            page.draw.line(
                (edges[0], top + r * height, edges[-1], top + r * height), fill="black", width=3
            )
        bottom = top + len(rows) * height
        page.draw.line((edges[0], bottom, edges[-1], bottom), fill="black", width=3)
        for x in edges:
            page.draw.line((x, top, x, bottom), fill="black", width=3)
        label = page.lines[numbers[2][0]].box
        self.smudges.append(
            (int(label[0]) - 4, int(label[1]) - 6, int(label[2]) + 4, int(label[3]) + 6)
        )
        box = (edges[0], top, edges[-1], bottom)
        self.parts.append(PagePart(kind="table", label="table", box=box, cells=cells))
        return numbers

    def measured(self, tmp_path: Path, smudge: float = 5.0) -> PageLayout:
        image = self.page.image.filter(ImageFilter.GaussianBlur(BLUR))
        for box in self.smudges if smudge else []:
            image.paste(image.crop(box).filter(ImageFilter.GaussianBlur(smudge)), box[:2])
        self.page.image = image
        return self.page.measured(tmp_path, *self.parts)


def _look(line: SpottedLine) -> tuple:
    return line.style.size, line.style.bold, line.style.italic, line.style.color


def test_a_paragraph_with_two_smudged_words_looks_like_the_body_text(tmp_path, fonts):
    lease = Lease(fonts)
    lines = lease.measured(tmp_path).lines
    body = _look(lines[lease.notice])
    assert body[1:] == (False, False, None)
    assert [_look(lines[n]) for n in lease.agreement] == [body, body]


def test_a_line_with_a_smudged_date_is_as_large_as_its_neighbours(tmp_path, fonts):
    lease = Lease(fonts)
    lines = lease.measured(tmp_path).lines
    assert _look(lines[lease.term]) == _look(lines[lease.notice])


def test_a_smudged_table_label_looks_like_the_rest_of_its_row(tmp_path, fonts):
    lease = Lease(fonts)
    lines = lease.measured(tmp_path).lines
    label, *others = (_look(lines[n]) for n in lease.rows[2])
    assert others[0][1:] == (False, False, None)
    assert [label, *others] == [others[0]] * 3


def _as_near_as_clean(drawn: float, clean: float, smudged: float) -> bool:
    """A smudge elsewhere leaves a line's size as near to what was drawn as the clean page reads
    it, or within half a point, one step in Word: the two pages are two readings, and either may
    snap to a size of its own page."""
    return abs(smudged - drawn) <= max(abs(clean - drawn), 0.5)


class _Readings:
    """The sizes measuring saw before it rounded them, and the page's common sizes with their
    lines, of the page measured last."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.sizes: dict[int, float] = {}
        self.common: dict[float, list[int]] = {}
        page_size = style._page_size

        def recorded(n: int, size: float, text: str, common: dict[float, set[int]]) -> float:
            self.sizes[n] = round(size, 2)
            self.common = {usual: sorted(held) for usual, held in common.items()}
            return page_size(n, size, text, common)

        monkeypatch.setattr(style, "_page_size", recorded)

    def taken(self) -> str:
        seen, self.sizes, self.common = f"raw {self.sizes}; common {self.common}", {}, {}
        return seen


def test_smudges_leave_the_title_heading_header_row_and_small_print_as_they_are(
    tmp_path, fonts, monkeypatch
):
    readings = _Readings(monkeypatch)
    clean = Lease(fonts, smudged=False).measured(tmp_path, smudge=0).lines
    clean_seen = readings.taken()
    smudged_lease = Lease(fonts)
    smudged = smudged_lease.measured(tmp_path).lines
    seen = f"clean: {clean_seen}\nsmudged: {readings.taken()}"
    kept = [0, smudged_lease.heading, *smudged_lease.rows[0], smudged_lease.small]
    drawn = smudged_lease.page.drawn
    sizes = [(n, drawn[n], clean[n].style.size, smudged[n].style.size) for n in kept]
    assert all(_as_near_as_clean(*size) for _, *size in sizes), f"{sizes}\n{seen}"
    assert [_look(smudged[n])[1:] for n in kept] == [_look(clean[n])[1:] for n in kept]
    title, heading, *header, small = (_look(smudged[n]) for n in kept)
    body = _look(smudged[smudged_lease.notice])
    assert title[:2] == (18, True) and heading[1] and heading[0] > body[0]
    assert all(cell[1] for cell in header) and small[0] < body[0]


# "When", "Amount, EUR" and "page 1 of 2" on GitHub's Windows runner at 4604d10: drawn, clean,
# smudged. The clean page is the one further off.
WINDOWS = [(11, 11.5, 10.5), (11, 10.0, 10.5), (9.5, 10.0, 9.5)]


@pytest.mark.parametrize("sizes", WINDOWS)
def test_the_windows_readings_are_as_near_as_the_clean_page(sizes):
    assert _as_near_as_clean(*sizes)


@pytest.mark.parametrize(
    "sizes",
    [
        (11, 11.0, 10.0),  # on the Mac the clean page reads it right
        (11, 10.5, 9.5),
        (11, 11.5, 10.0),  # Windows' "When", a point further off than the clean page
        (11, 10.0, 9.0),  # and its "Amount, EUR"
        (9.5, 10.0, 8.5),  # and "page 1 of 2"
        (9.5, 9.5, 10.5),
    ],
)
def test_a_smudge_that_moves_a_size_a_point_further_than_the_clean_page_is_caught(sizes):
    assert not _as_near_as_clean(*sizes)


def _fit(match: float, strokes: float, scanned: float) -> style._Fit:
    return style._Fit(match, 11.0, 11.0, strokes, scanned, 1000.0, 1000.0)


def test_a_smudged_cell_casts_no_vote_for_the_weight_of_its_row():
    """The lease's row: its label smudged (matching poorly, and bold by its thick strokes), the
    amount beside it as near bold as not. The amount is as the row's well-matched cells are."""
    regular, bold = SERIF, SERIF_BOLD
    rows = [("Payment", 0.95, True), ("Rent", 0.9, False), ("Water and heating", 0.41, True),
            ("monthly", 0.92, False), ("115.50", 0.74, None)]  # fmt: skip
    lines, fits, cells = [], {}, []
    for n, (text, match, heavy) in enumerate(rows):
        lines.append(SpottedLine(text=text, box=(0, 40 * n, 200, 40 * n + 30), match=match))
        if heavy is None:  # bold by 0.05 better, with strokes halfway between: unsure
            fits[n] = {regular: _fit(match - 0.05, 0.06, 0.075), bold: _fit(match, 0.09, 0.075)}
        else:
            scanned = 0.09 if heavy else 0.062
            fits[n] = {regular: _fit(match - 0.1 * heavy, 0.06, scanned),
                       bold: _fit(match - 0.1 * (not heavy), 0.09, scanned)}  # fmt: skip
    for n, (row, col) in enumerate([(0, 0), (1, 0), (2, 0), (2, 1), (2, 2)]):
        cells.append(TableCell(row=row, col=col, text=rows[n][0], lines=[n]))
    table = PagePart(kind="table", label="table", box=(0, 0, 600, 200), cells=cells)
    layout = PageLayout(size=PAGE, lines=lines, parts=[table])
    faces = style._faces(layout, fits, "serif", style._odd(layout))
    assert faces[0] == bold and faces[1] == faces[3] == regular
    assert faces[4] == regular


def test_a_size_only_one_line_has_is_no_size_for_the_others():
    """The smudged lease measured in Liberation's Times laid out by FreeType: "Eleanor White…"
    (line 2) is smudged but not odd, and alone at 10.5 pt. "When" and "Rent", clean, used to snap
    to it; the title and the small print, alone at their sizes, keep them."""
    common = {11.5: {1, 5, 6, 7, 8}, 10.5: {2}, 18.0: {0}, 9.5: {20}, 13.0: {3}}
    assert style._page_size(9, 10.81, "When", common) == 11.0
    assert style._page_size(11, 10.90, "Rent", common) == 11.5
    assert style._page_size(2, 10.73, "Eleanor White for the Tenant)", common) == 10.5
    assert style._page_size(0, 17.89, "LEASE AGREEMENT", common) == 18.0
    assert style._page_size(20, 9.59, "page 1 of 2", common) == 9.5
    # Two lines at 10.5 make it the page's.
    assert style._page_size(9, 10.81, "When", {**common, 10.5: {2, 4}}) == 10.5


def test_lines_of_one_size_read_off_a_little_apart_are_one_size():
    """Each alone at its half point, but near enough to be one size: they hold it together."""
    texts = ["The rent is paid every month", "Keys: two", "Deposit is"]
    boxes = [(0, 40 * n, 400, 40 * n + 30) for n in range(len(texts))]
    lines = [SpottedLine(text=text, box=box) for text, box in zip(texts, boxes, strict=True)]
    layout = PageLayout(size=PAGE, lines=lines, parts=[])
    sizes = {0: 11.0, 1: 11.3, 2: 10.7}
    common = style._common_sizes(sizes, layout)
    assert [style._page_size(n, size, texts[n], common) for n, size in sizes.items()] == [11.0] * 3
    # With no size of the page near, a line's own is to half a point.
    assert style._page_size(1, 11.3, texts[1], {11.0: {0}}) == 11.5


@pytest.mark.parametrize("family", ["sans", "serif"])
def test_a_short_clean_page_in_one_size_comes_out_in_one_size(tmp_path, fonts, family):
    page = Page(fonts)
    page.write("Rent is due monthly", (50, 80), 11, (family, False, False))
    page.write("Keys: two sets", (50, 140), 11, (family, False, False))
    first, second = page.measured(tmp_path).lines
    assert first.style.size == second.style.size == pytest.approx(11, abs=0.5)


LABEL_COLUMN = [[("Tenant name", True), ("Eleanor Whitfield", False)],
                [("Total amount due", True), ("1,115.50 EUR", False)],
                [("Landlord", None), ("Harbour Lettings", False)]]  # fmt: skip
HEADER_ROW = [[("Payment", True), ("When", True), ("Amount, EUR", None)],
              [("Rent for the month", False), ("monthly", False), ("940.00", False)],
              [("Water and heating", False), ("monthly", False), ("115.50", False)]]  # fmt: skip


@pytest.mark.parametrize("rows", [LABEL_COLUMN, HEADER_ROW], ids=["labels", "header"])
def test_a_cell_as_near_bold_as_not_is_as_its_column_or_its_row_by_the_table(rows):
    """Each cell bold, plain, or (None) as near bold as not, as Liberation's Times laid out by
    HarfBuzz measures a clean bold "Landlord", and the Mac the invoice's "UNIT PRICE" in its bold
    header row; here on the plain side, so that it isn't what was measured that makes it bold.
    Where the columns look alike it is as its column, a bold label beside a plain value; where the
    rows do, as its row, a bold header."""
    regular, bold = SERIF, SERIF_BOLD
    lines, fits, cells, unsure = [], {}, [], -1
    for r, row in enumerate(rows):
        for c, (text, heavy) in enumerate(row):
            n = len(lines)
            box = (300 * c, 40 * r, 300 * c + 200, 40 * r + 30)
            lines.append(SpottedLine(text=text, box=box, match=0.9))
            cells.append(TableCell(row=r, col=c, text=text, lines=[n]))
            if heavy is None:  # bold by 0.05 better, with strokes halfway between: unsure
                fits[n] = {regular: _fit(0.85, 0.06, 0.075), bold: _fit(0.9, 0.09, 0.075)}
                unsure = n
            else:
                scanned = 0.09 if heavy else 0.062
                fits[n] = {regular: _fit(0.9 - 0.1 * heavy, 0.06, scanned),
                           bold: _fit(0.9 - 0.1 * (not heavy), 0.09, scanned)}  # fmt: skip
    table = PagePart(kind="table", label="table", box=(0, 0, 900, 120), cells=cells)
    layout = PageLayout(size=PAGE, lines=lines, parts=[table])
    assert style._boldness(fits[unsure][regular], fits[unsure][bold], True) < 0  # measured plain
    faces = style._faces(layout, fits, "serif", style._odd(layout))
    assert [faces[n][1] for n in range(len(lines))] == [
        heavy is not False for row in rows for _, heavy in row
    ]


def _smudge(page: Page, line: SpottedLine) -> None:
    """A smudge over the whole of a line, as `Lease` lays them: on the lease of #228 it measures
    bold, grey and odd."""
    x0, y0, x1, y1 = map(int, line.box)
    box = (x0 - 4, y0 - 6, x1 + 4, y1 + 6)
    page.image.paste(page.image.crop(box).filter(ImageFilter.GaussianBlur(5)), box)


def _form_table(
    fonts: dict[style.Face, tuple[str, int]],
    rows: list[tuple[tuple[str, bool], ...]],
    smudged: tuple[int, int],
    misread: str | None = None,
    tmp_path: Path | None = None,
) -> tuple[PageLayout, list[list[int]]]:
    """A paragraph of body text, then a table of `rows`, each cell its text and whether it is
    bold, all in Times; the cell at `smudged` (row, column) blurred, or read as `misread`."""
    page = Page(fonts, size=(1300, 1500))
    body = [
        page.write(text, (80, 100 + 50 * i), 11, SERIF)
        for i, text in enumerate([
            "The rent is paid monthly, no later than the tenth day of",
            "the month, to the account of the Landlord named above here.",
            "Either side may end it with sixty days of written notice.",
        ])
    ]  # fmt: skip
    cells, numbers = [], []
    for r, row in enumerate(rows):
        numbers.append([])
        for c, (text, heavy) in enumerate(row):
            n = page.write(text, (80 + 400 * c, 400 + 60 * r), 11, SERIF_BOLD if heavy else SERIF)
            cells.append(TableCell(row=r, col=c, text=text, lines=[n]))
            numbers[-1].append(n)
    odd = page.lines[numbers[smudged[0]][smudged[1]]]
    if misread is not None:
        odd.text = misread
    page.image = page.image.filter(ImageFilter.GaussianBlur(BLUR))
    if misread is None:
        _smudge(page, odd)
    bottom = 400 + 60 * len(rows)
    table = PagePart(kind="table", label="table", box=(60, 350, 1220, bottom), cells=cells)
    layout = page.measured(tmp_path, _part(*body), table)
    matches = [line.match for line in layout.lines if line.match is not None]
    assert odd.match < sorted(matches)[len(matches) // 2] - style.ODD_MATCH  # it is odd
    return layout, numbers


LABELS = [(("Tenant name", True), ("Eleanor Whitfield of Oak Street", False)),
          (("Total amount due", True), ("1,115.50 EUR in twelve payments", False)),
          (("Landlord", True), ("Harbour Lettings Limited", False))]  # fmt: skip


@pytest.mark.parametrize("misread", [None, "Tctel annt duc"])
def test_a_smudged_bold_label_beside_a_plain_value_stays_bold(tmp_path, fonts, misread):
    layout, numbers = _form_table(fonts, LABELS, (1, 0), misread, tmp_path)
    looks = [[_look(layout.lines[n]) for n in row] for row in numbers]
    assert [row[0][1] for row in looks] == [True] * 3
    assert looks[1][0][3] is None and looks[1][1][1] is False


TOTALS = [(("Subtotal", False), ("145.00", False)),
          (("Sales tax", False), ("9.06", False)),
          (("Total to pay", True), ("$154.06", True))]  # fmt: skip


@pytest.mark.parametrize("smudged", [(2, 0), (2, 1)])
def test_a_smudged_cell_of_a_bold_total_row_stays_bold(tmp_path, fonts, smudged):
    layout, numbers = _form_table(fonts, TOTALS, smudged, tmp_path=tmp_path)
    assert [layout.lines[n].style.bold for n in numbers[2]] == [True, True]
    assert [layout.lines[n].style.bold for row in numbers[:2] for n in row] == [False] * 4


def test_a_smudged_header_cell_stays_bold_and_black(tmp_path, fonts):
    rows = [(("Payment", True), ("Amount, EUR", True)),
            (("Rent for the month", False), ("940.00", False)),
            (("Water and heating", False), ("115.50", False))]  # fmt: skip
    layout, numbers = _form_table(fonts, rows, (0, 1), tmp_path=tmp_path)
    header = [_look(layout.lines[n]) for n in numbers[0]]
    assert [look[1] for look in header] == [True, True] and header[1][3] is None


def test_a_cell_over_two_lines_is_one_vote(tmp_path, fonts):
    """Labels: one bold, the smudged one bold, one plain over two lines. By cells the column is
    tied, says nothing, and the smudged label keeps its bold."""
    page = Page(fonts, size=(1300, 1500))
    body = [
        page.write(text, (80, 100 + 50 * i), 11, SERIF)
        for i, text in enumerate([
            "The rent is paid monthly, no later than the tenth day of",
            "the month, to the account of the Landlord named above here.",
            "Either side may end it with sixty days of written notice.",
        ])
    ]  # fmt: skip
    rows = [(["Tenant name"], True, "Eleanor Whitfield of Oak Street"),
            (["Total amount due"], True, "1,115.50 EUR in twelve payments"),
            (["Water and heating", "for the whole year"], False, "Harbour Lettings")]  # fmt: skip
    cells = []
    for r, (label, heavy, value) in enumerate(rows):
        face = SERIF_BOLD if heavy else SERIF
        numbers = [
            page.write(t, (80, 400 + 60 * r + 45 * i), 11, face) for i, t in enumerate(label)
        ]
        cells.append(TableCell(row=r, col=0, text=" ".join(label), lines=numbers))
        n = page.write(value, (480, 400 + 60 * r), 11, SERIF)
        cells.append(TableCell(row=r, col=1, text=value, lines=[n]))
    smudged = page.lines[cells[2].lines[0]]
    page.image = page.image.filter(ImageFilter.GaussianBlur(BLUR))
    _smudge(page, smudged)
    table = PagePart(kind="table", label="table", box=(60, 350, 1220, 640), cells=cells)
    layout = page.measured(tmp_path, _part(*body), table)
    assert smudged.match < 0.6 and smudged.style.bold
    assert [layout.lines[n].style.bold for n in cells[4].lines] == [False, False]


def _wrapped_table(
    fonts: dict[style.Face, tuple[str, int]],
    rows: list[list[tuple[list[str], bool]]],
    smudged: tuple[int, int, int],
    tmp_path: Path,
    whole: bool = False,
) -> tuple[PageLayout, list[list[TableCell]]]:
    """A paragraph of body text, then a table of `rows` in Times: each cell its lines and whether
    they are bold. The line at `smudged` (row, column, line of the cell) is blurred: most of it,
    or the `whole` of it, as the lease's "Water and heating", which then measures bold and grey."""
    page = Page(fonts, size=(1300, 1500))
    body = [
        page.write(text, (80, 100 + 50 * i), 11, SERIF)
        for i, text in enumerate([
            "The rent is paid monthly, no later than the tenth day of",
            "the month, to the account of the Landlord named above here.",
            "Either side may end it with sixty days of written notice.",
        ])
    ]  # fmt: skip
    table: list[list[TableCell]] = []
    for r, row in enumerate(rows):
        table.append([])
        for c, (texts, heavy) in enumerate(row):
            face = SERIF_BOLD if heavy else SERIF
            at = [(80 + 400 * c, 400 + 100 * r + 45 * i) for i in range(len(texts))]
            numbers = [page.write(t, xy, 11, face) for t, xy in zip(texts, at, strict=True)]
            table[-1].append(TableCell(row=r, col=c, text=" ".join(texts), lines=numbers))
    r, c, i = smudged
    line = page.lines[table[r][c].lines[i]]
    if whole:
        page.image = page.image.filter(ImageFilter.GaussianBlur(BLUR))
        _smudge(page, line)
    else:
        x0, y0, x1, y1 = map(int, line.box)
        box = (x0 + (x1 - x0) // 4, y0 - 4, x1 - (x1 - x0) // 10, y1 + 4)
        page.image.paste(page.image.crop(box).filter(ImageFilter.GaussianBlur(6)), box)
        page.image = page.image.filter(ImageFilter.GaussianBlur(BLUR))
    cells = [cell for row in table for cell in row]
    part = PagePart(kind="table", label="table", box=(60, 350, 1220, 400 + 100 * len(rows)),
                    cells=cells)  # fmt: skip
    return page.measured(tmp_path, _part(*body), part), table


def _bold(layout: PageLayout, cell: TableCell) -> list[bool]:
    return [layout.lines[n].style.bold for n in cell.lines]


def test_a_smudged_line_of_a_bold_label_over_two_lines_stays_bold_among_plain_labels(
    tmp_path, fonts
):
    rows = [[(["Subtotal here"], False), (["Eleanor Whitfield"], False)],
            [(["Total amount due", "for the whole year"], True), (["1,115.50 EUR"], False)],
            [(["Sales tax due"], False), (["Harbour Lettings"], False)]]  # fmt: skip
    layout, table = _wrapped_table(fonts, rows, (1, 0, 0), tmp_path)
    assert layout.lines[table[1][0].lines[0]].match < 0.6
    assert _bold(layout, table[1][0]) == [True, True]


def test_a_smudged_line_of_a_plain_label_over_two_lines_is_plain_among_bold_labels(tmp_path, fonts):
    rows = [[(["Tenant name"], True), (["Eleanor Whitfield"], False)],
            [(["Water and heating", "for the whole year"], False), (["115.50 EUR"], False)],
            [(["Landlord name"], True), (["Harbour Lettings"], False)]]  # fmt: skip
    layout, table = _wrapped_table(fonts, rows, (1, 0, 0), tmp_path, whole=True)
    smudged = layout.lines[table[1][0].lines[0]]
    assert smudged.match < 0.6
    assert _bold(layout, table[1][0]) == [False, False] and smudged.style.color is None


def test_a_smudged_line_of_a_cell_over_two_lines_in_a_one_row_table(tmp_path, fonts):
    rows = [[(["Payment"], True), (["Water and heating", "for the whole year"], False),
             (["115.50"], False)]]  # fmt: skip
    layout, table = _wrapped_table(fonts, rows, (0, 1, 0), tmp_path, whole=True)
    smudged = layout.lines[table[0][1].lines[0]]
    assert smudged.match < 0.6
    assert _bold(layout, table[0][1]) == [False, False] and smudged.style.color is None
