from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from lectern.modules.ocr import pages
from lectern.modules.ocr.pages import NotAPageSource, rasterise

from ...projects.conftest import write_pdf, write_scan_pdf


def _about(page, width: int, height: int) -> bool:
    """PDFium rounds the rendered size, so a pixel either way is still 300 dpi."""
    return abs(page.width - width) <= 1 and abs(page.height - height) <= 1


def test_a_pdf_becomes_300_dpi_pages_with_its_text_layer_as_a_hint(tmp_path: Path):
    source = write_pdf(tmp_path / "lease.pdf", ["Lease agreement of 1998, page one", "Page two"])

    result = rasterise(source, tmp_path / "pages")

    assert [p.path.name for p in result] == ["p001.png", "p002.png"]
    assert _about(result[0], 2550, 3300)  # US Letter at 300 dpi
    assert result[0].text_hint == "Lease agreement of 1998, page one"
    assert result[1].text_hint is None  # too short to count as a text layer
    with Image.open(result[0].path) as image:
        assert image.size == (result[0].width, result[0].height)
        assert round(image.info["dpi"][0]) == 300


def test_a_scan_pdf_has_no_hint(tmp_path: Path):
    result = rasterise(write_scan_pdf(tmp_path / "scan.pdf", pages=1), tmp_path / "pages")

    assert len(result) == 1 and result[0].text_hint is None
    assert _about(result[0], 2480, 3508)  # A4


def test_a_photo_is_turned_upright_and_kept_at_its_size(tmp_path: Path):
    photo = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation: rotate 90° clockwise to view
    Image.new("RGB", (400, 200), "white").save(photo, exif=exif)

    (page,) = rasterise(photo, tmp_path / "pages")

    assert (page.width, page.height) == (200, 400) and page.path.suffix == ".png"


def test_each_frame_of_a_tiff_is_a_page(tmp_path: Path):
    tiff = tmp_path / "scan.tiff"
    frames = [Image.new("L", (100, 140), shade) for shade in (0, 128, 255)]
    frames[0].save(tiff, save_all=True, append_images=frames[1:])

    result = rasterise(tiff, tmp_path / "pages")

    assert [p.number for p in result] == [1, 2, 3]
    with Image.open(result[1].path) as image:
        assert image.getpixel((0, 0)) == 128


def test_transparency_becomes_white_not_black(tmp_path: Path):
    png = tmp_path / "clip.png"
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(png)

    (page,) = rasterise(png, tmp_path / "pages")

    with Image.open(page.path) as image:
        assert image.convert("RGB").getpixel((5, 5)) == (255, 255, 255)


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("notes.txt", b"hello", "isn't a PDF or an image"),
        ("fake.png", b"not an image", "couldn't be read as an image"),
        ("broken.pdf", b"%PDF-1.4 nonsense", "couldn't be opened as a PDF"),
    ],
)
def test_what_cant_be_paged_says_why(tmp_path: Path, name: str, content: bytes, message: str):
    source = tmp_path / name
    source.write_bytes(content)

    with pytest.raises(NotAPageSource, match=message):
        rasterise(source, tmp_path / "pages")


def test_too_many_pages_are_refused_before_any_is_written(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(pages, "MAX_PAGES", 2)
    tiff = tmp_path / "long.tiff"
    frames = [Image.new("L", (10, 10)) for _ in range(3)]
    frames[0].save(tiff, save_all=True, append_images=frames[1:])

    with pytest.raises(NotAPageSource, match="has 3 pages; an OCR session takes at most 2"):
        rasterise(tiff, tmp_path / "pages")
    assert not list((tmp_path / "pages").glob("*.png"))
    with pytest.raises(NotAPageSource, match="has 3 pages"):
        rasterise(write_scan_pdf(tmp_path / "long.pdf", pages=3), tmp_path / "pages2")


@pytest.mark.parametrize(
    ("mode", "value", "grey"),
    [
        ("I;16", 30000, 116),
        ("I;16B", 65535, 255),
        ("I", 30000, 116),
        ("I", 100, 100),
        ("F", 0.5, 128),
    ],
)
def test_a_16_bit_or_float_grey_scan_keeps_its_greys(tmp_path: Path, mode, value, grey):  # noqa: ANN001
    scan = tmp_path / "grey.tiff"
    Image.new(mode, (20, 20), value).save(scan)

    (page,) = rasterise(scan, tmp_path / "pages")

    with Image.open(page.path) as image:
        assert image.mode == "L" and abs(image.getpixel((5, 5)) - grey) <= 1  # not clipped white


def test_an_oversized_pdf_page_is_rendered_smaller_not_at_any_size(tmp_path: Path, monkeypatch):
    import pypdfium2 as pdfium

    monkeypatch.setattr(pages, "MAX_PIXELS", 1_000_000)
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(14400, 14400)  # 200 × 200 inches, PDF's largest page
    pdf.save(tmp_path / "poster.pdf")
    pdf.close()

    (page,) = rasterise(tmp_path / "poster.pdf", tmp_path / "pages")

    assert page.width * page.height <= 1_000_000 * 1.01
    with Image.open(page.path) as image:
        assert round(image.info["dpi"][0]) == 5  # 1,000 px across 200 inches


@pytest.mark.parametrize(
    ("size", "stored", "dpi"),
    [
        ((2480, 3508), 300, 300),  # what the scan says
        ((1748, 2480), 300, 300),  # an A5
        ((1500, 2122), 300, 181.5),  # a converter's: no sheet is 127 × 180 mm
        ((900, 2000), 200, 200),  # a receipt
        ((1240, 1754), 72, 150),  # 72 is a program's guess: it has A4's shape
        ((1700, 2200), None, 200),  # Letter's
        ((2200, 1700), None, 200),  # and on its side
        ((1000, 1000), None, 300),  # no sheet's
        ((1000, 1000), 96, 300),
    ],
)
def test_an_images_resolution_is_its_own_or_the_sheets_it_has_the_shape_of(
    tmp_path: Path, size: tuple[int, int], stored: int | None, dpi: float
):
    source = tmp_path / "scan.png"
    Image.new("L", size, 255).save(source, **({"dpi": (stored, stored)} if stored else {}))
    (page,) = rasterise(source, tmp_path / "pages")
    assert pages.page_dpi(page.path) == pytest.approx(dpi, abs=0.5)


def test_a_page_saved_before_its_resolution_was_kept_gets_the_same_guess(tmp_path: Path):
    Image.new("L", (1240, 1754), 255).save(tmp_path / "p001.png")
    assert pages.page_dpi(tmp_path / "p001.png") == pytest.approx(150, abs=0.5)


def test_a_fax_with_unlike_resolutions_is_guessed(tmp_path: Path):
    Image.new("L", (1000, 1000), 255).save(tmp_path / "p001.png", dpi=(204, 98))
    assert pages.page_dpi(tmp_path / "p001.png") == 300


@pytest.mark.parametrize(
    ("page", "paper"),
    [
        ((540, 763.9), (210, 297)),  # a picture of an A4 page, 100 pixels to the inch
        ((814.3, 1152), (210, 297)),  # and one with more pixels
        ((432, 559.4), (216, 279)),  # one of a Letter page
        ((763.9, 540), (297, 210)),  # on its side
        ((595, 842), (210, 297)),
        ((420, 595), (148, 210)),  # an A5
        ((842, 1191), (297, 420)),  # an A3 drawing
        ((1684, 2384), (594, 841)),  # an A1 poster
        ((226.8, 850.4), (80, 300)),  # a receipt
        ((720, 540), (254, 190.5)),  # a slide
    ],
)
def test_a_pdfs_page_is_the_paper_it_is_shaped_like_unless_it_is_a_real_size(
    tmp_path: Path, page: tuple[float, float], paper: tuple[float, float]
):
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument.new()
    pdf.new_page(*page)
    pdf.save(tmp_path / "page.pdf")
    pdf.close()
    (made,) = rasterise(tmp_path / "page.pdf", tmp_path / "pages")
    dpi = pages.page_dpi(made.path)
    size = made.width / dpi * 25.4, made.height / dpi * 25.4
    assert size == pytest.approx(paper, rel=0.02)
