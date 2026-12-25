"""What is on a page and in nothing found on it, on pages drawn here."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from lectern.modules.ocr import leftovers
from lectern.modules.ocr.repaint import without
from lectern.modules.ocr.spotting import PageLayout, PagePart, SpottedLine

DPI = 200
SIZE = (1000, 1400)
LILAC = (223, 195, 228)


class Page:
    def __init__(self, paper: tuple[int, int, int] = (255, 255, 255)) -> None:
        self.paper = paper
        self.image = Image.new("RGB", SIZE, paper)
        self.draw = ImageDraw.Draw(self.image)
        self.layout = PageLayout(size=SIZE)

    def line(self, box: tuple, ink: str = "black") -> None:
        """A line of text, as solid as a drawing of one needs to be."""
        self.draw.rectangle(box, fill=ink)
        self.layout.lines.append(SpottedLine(text="Some words", box=box))

    def part(self, box: tuple, kind: str = "picture", lines: int = 0) -> None:
        self.layout.parts.append(PagePart(kind=kind, box=box, lines=list(range(lines))))

    def left(self) -> list[tuple]:
        return leftovers.find(np.asarray(self.image), self.layout, DPI, self.paper)

    def squiggle(self, x: int = 600, y: int = 1100, fill: str = "black") -> tuple:
        points = [(x, y + 80), (x + 60, y), (x + 80, y + 70), (x + 150, y + 20), (x + 240, y + 50)]
        self.draw.line(points, fill=fill, width=4)
        return (x, y, x + 240, y + 80)


def test_a_signature_nobody_found_is_left_over():
    page = Page()
    page.line((100, 100, 500, 130))
    box = page.squiggle()
    assert page.left() == [pytest.approx(box, abs=4)]


def test_what_was_found_is_not_left_over():
    page = Page()
    page.line((100, 100, 500, 130))
    page.draw.rectangle((100, 134, 500, 138), fill="black")  # the letters' tails
    page.squiggle()
    page.part((590, 1090, 850, 1190))
    page.draw.rectangle((100, 300, 700, 600), outline="black", width=3)
    page.part((102, 302, 698, 598), kind="table")  # its outer line stands just outside
    assert page.left() == []


@pytest.mark.parametrize(
    "box",
    [(400, 700, 412, 712), (0, 0, 999, 20), (985, 200, 999, 1399), (0, 1385, 700, 1399),
     (0, 0, 10, 1399)],
)  # fmt: skip
def test_specks_and_the_scans_edges_are_nothing(box):
    page = Page()
    page.draw.rectangle(box, fill="black")
    assert page.left() == []


def test_the_papers_tint_and_its_noise_are_nothing():
    noise = np.random.default_rng(7).normal(0, 5, (SIZE[1], SIZE[0], 1))
    pixels = np.clip(237 + noise, 0, 255).astype(np.uint8).repeat(3, axis=2)
    assert leftovers.find(pixels, PageLayout(size=SIZE), DPI, (237, 237, 237)) == []


@pytest.mark.parametrize(
    ("box", "colour"),
    [((100, 300, 900, 316), LILAC), ((100, 300, 900, 301), "black"),
     ((500, 100, 501, 900), "black")],
)  # fmt: skip
def test_a_line_on_its_own_is_left_over_however_thin(box, colour):
    page = Page()
    page.draw.rectangle(box, fill=colour)
    x0, y0, x1, y1 = box
    assert page.left() == [pytest.approx((x0, y0, x1 + 1, y1 + 1), abs=1)]


def test_a_pale_gradient_is_one_thing_with_what_lies_on_it():
    page = Page()
    for x in range(300):  # from lilac to nearly white
        shade = tuple(round(c + (243 - c) * x / 300) for c in LILAC)
        page.draw.line((x, 0, x, SIZE[1]), fill=shade)
    page.line((60, 400, 260, 440))
    page.squiggle(20, 1000)
    (band,) = page.left()
    assert band == pytest.approx((0, 0, 300, SIZE[1]), abs=12)


def test_a_picture_that_is_the_whole_page_counts_by_what_is_on_it():
    page = Page()
    for y in range(100, 600, 100):
        page.line((100, y, 700, y + 30))
    page.part((0, 0, *SIZE), lines=5)
    assert page.left() == []
    box = page.squiggle()
    assert page.left() == [pytest.approx(box, abs=4)]


def test_an_empty_page_has_nothing():
    assert Page().left() == []


def test_words_are_painted_out_in_the_colours_around_them():
    page = Page()
    for y in range(SIZE[1]):  # darker down the page
        page.draw.line((0, y, 400, y), fill=(230 - y // 14, 150, 200))
    plain = np.asarray(page.image).astype(int)
    page.line((50, 700, 350, 740))
    page.line((50, 750, 350, 790))
    cut = without(page.image, (0, 600, 401, 900), [line.box for line in page.layout.lines])
    assert cut.size == (401, 300)
    assert np.abs(np.asarray(cut).astype(int) - plain[600:900, :401]).max() <= 6


def test_a_picture_of_nothing_but_words_is_blank_and_tinted_paper_is_white():
    page = Page((237, 237, 237))
    page.line((100, 100, 500, 130))
    blank = without(page.image, (110, 105, 490, 125), [(100, 100, 500, 130)])
    assert np.asarray(blank).min() == 255
    assert np.asarray(without(page.image, (0, 600, 300, 900), [])).min() >= 254
