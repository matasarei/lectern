"""The exact Word copy: the page's size, and frames, tables and pictures where they stood, read
back from the file's XML. How LibreOffice lays it out is a check of its own (sandbox)."""

from __future__ import annotations

import io
import os
import shutil
import statistics
from pathlib import Path

import docx
import pytest
from docx.oxml.ns import qn
from PIL import Image

from lectern.dev import layout_check
from lectern.documents.document import (
    Block,
    Document,
    Doubt,
    PageInfo,
    Placed,
    PlacedCell,
    PlacedLine,
    Rule,
    Source,
    Style,
)
from lectern.documents.export import (
    DOCUMENT_JSON,
    DOCUMENT_MD,
    ExportOptions,
    load_for_export,
    lost,
    resolved_options,
)
from lectern.modules.export_docx import DocxExporter
from lectern.modules.export_docx.exact import alignment

A4 = (2480, 3508)  # at 300 dpi
TWIPS = 1440 / 300  # of a pixel


def _line(
    text: str, x0: float, y0: float, x1: float, block: str | None = None, **style
) -> PlacedLine:  # noqa: ANN003
    size = style.setdefault("size", 10.0)
    height = size * 300 / 72
    return PlacedLine(text=text, bbox=(x0, y0, x1, y0 + height), style=Style(**style), block=block)


def _text(*lines: PlacedLine, **kw) -> Placed:  # noqa: ANN003
    boxes = [line.bbox for line in lines]
    box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
           max(b[2] for b in boxes), max(b[3] for b in boxes))  # fmt: skip
    return Placed(kind="text", bbox=box, lines=list(lines), **kw)


def _table() -> Placed:
    cells = [
        PlacedCell(row=0, col=0, lines=[_line("Item", 320, 1010, 390, "b1.4", bold=True)],
                   fill="F3F3F3", borders="tlbr"),
        PlacedCell(row=0, col=1, lines=[_line("Sum", 1830, 1010, 1900, "b1.4", bold=True)],
                   fill="F3F3F3", borders="tlbr"),
        PlacedCell(row=1, col=0, col_span=2, lines=[_line("Total 100", 1700, 1110, 1890, "b1.4")]),
    ]  # fmt: skip
    return Placed(kind="table", bbox=(300, 1000, 1900, 1200), cells=cells,
                  columns=[300, 1200, 1900], rows=[1000, 1100, 1200])  # fmt: skip


def _invoice(tmp_path: Path) -> Document:
    (tmp_path / "images").mkdir(exist_ok=True)
    Image.new("RGB", (300, 150), "navy").save(tmp_path / "images" / "p001-1.png")
    doubt = Doubt(id="d1.1", raw="1?", candidates=["10", "15"], reason="smudged")
    gone = Doubt(id="d1.2", raw="xx", status="resolved", value="")
    placed = [
        _text(_line("Page header", 300, 100, 560)),
        _text(_line("INVOICE", 1900, 250, 2204, "b1.1", size=16, bold=True, color="1F4E79")),
        _text(
            _line("Pay before the {d1.1}", 300, 500, 700, "b1.2"),
            _line("of this month.", 300, 560, 590, "b1.2"),
        ),
        _text(_line("{d1.2}", 300, 800, 350, "b1.3")),
        _table(),
        Placed(kind="picture", bbox=(1700, 2000, 2000, 2150), image="images/p001-1.png",
               alt="Signature"),
    ]  # fmt: skip
    return Document(
        title="Invoice",
        source=Source(artifact="invoice.png", pages=1),
        pages=[PageInfo(n=1, image="pages/p001.png", size=A4, dpi=300, placed=placed,
                        blocks=["b1.1", "b1.2", "b1.3", "b1.4"])],
        blocks=[
            Block(id="b1.1", type="heading", page=1, text="INVOICE"),
            Block(id="b1.2", type="paragraph", page=1, doubts=[doubt],
                  text="Pay before the {d1.1} of this month."),
            Block(id="b1.3", type="paragraph", page=1, text="{d1.2}", doubts=[gone]),
            Block(id="b1.4", type="table", page=1, rows=[["Item", "Sum"], ["Total 100", ""]]),
        ],
        root=tmp_path,
    )  # fmt: skip


def _export(doc: Document, **opts: str):  # noqa: ANN202
    exporter = DocxExporter()
    data = exporter.export(doc, resolved_options(ExportOptions(**opts), exporter))
    return docx.Document(io.BytesIO(data))


def _frames(out) -> dict[str, dict[str, int]]:  # noqa: ANN001
    """Each framed paragraph's text, and where its frame is, in twips."""
    found = {}
    for paragraph in out.paragraphs:
        frame = paragraph._p.find(f"{qn('w:pPr')}/{qn('w:framePr')}")
        if frame is not None:
            found[paragraph.text] = {k: int(frame.get(qn(f"w:{k}"))) for k in ("x", "y", "w")} | {
                "anchor": frame.get(qn("w:vAnchor"))
            }
    return found


def test_a_page_has_its_scans_size_and_no_margins(tmp_path):
    (section,) = _export(_invoice(tmp_path)).sections
    assert (round(section.page_width.pt), round(section.page_height.pt)) == (595, 842)
    assert section.left_margin == section.top_margin == 0


def test_text_stands_in_frames_measured_from_the_pages_corner(tmp_path):
    frames = _frames(_export(_invoice(tmp_path)))
    title = frames["INVOICE"]
    assert title["anchor"] == "page"
    assert title["x"] == pytest.approx(1900 * TWIPS, abs=5)
    assert title["y"] == pytest.approx(250 * TWIPS, abs=80)  # a line's height above its letters
    assert frames["Page header"]["x"] == pytest.approx(300 * TWIPS, abs=5)
    assert "Pay before the 1?\nof this month." in frames  # two lines, broken where they were


def test_lines_keep_their_font_size_weight_and_colour(tmp_path):
    out = _export(_invoice(tmp_path))
    (run,) = [r for p in out.paragraphs for r in p.runs if r.text == "INVOICE"]
    assert (run.font.name, run.font.size.pt, run.bold) == ("Arial", 16, True)
    assert str(run.font.color.rgb) == "1F4E79"


def test_a_table_floats_at_its_place_with_its_columns_spans_and_shading(tmp_path):
    (table,) = _export(_invoice(tmp_path)).tables
    place = table._tbl.tblPr.find(qn("w:tblpPr"))
    assert int(place.get(qn("w:tblpX"))) == round(300 * TWIPS)
    assert int(place.get(qn("w:tblpY"))) == round(1000 * TWIPS)
    assert [round(c.width.pt) for c in table.columns] == [216, 168]
    assert table.cell(1, 0)._tc is table.cell(1, 1)._tc and table.cell(1, 0).text == "Total 100"
    first = table.cell(0, 0)._tc.tcPr
    assert first.find(qn("w:shd")).get(qn("w:fill")) == "F3F3F3"
    borders = first.find(qn("w:tcBorders"))
    assert [b.get(qn("w:val")) for b in borders] == ["single"] * 4
    last = table.cell(1, 0)._tc.tcPr.find(qn("w:tcBorders"))
    assert [b.get(qn("w:val")) for b in last] == ["nil"] * 4


def test_a_picture_is_there_at_its_size_with_what_it_is(tmp_path):
    (shape,) = _export(_invoice(tmp_path)).inline_shapes
    assert (round(shape.width.pt), round(shape.height.pt)) == (72, 36)
    assert shape._inline.docPr.get("descr") == "Signature"
    assert [shape._inline.get(f"dist{side}") for side in "TBLR"] == ["0"] * 4


def _on_a_band(tmp_path: Path) -> Document:
    """The invoice with a lilac band behind its first text."""
    doc = _invoice(tmp_path)
    Image.new("RGB", (100, 100), "#DFC3E4").save(tmp_path / "band.png")
    band = Placed(kind="picture", bbox=(0, 0, 2480, 900), image="band.png", behind=True)
    doc.pages[0].placed.insert(0, band)
    return doc


def test_a_background_is_anchored_to_the_page_behind_the_text(tmp_path):
    out = _export(_on_a_band(tmp_path))
    (anchor,) = out.element.body.iter(qn("wp:anchor"))
    assert anchor.get("behindDoc") == "1"
    assert [e.tag.split("}")[1] for e in anchor] == [
        "simplePos", "positionH", "positionV", "extent", "wrapNone", "docPr",
        "cNvGraphicFramePr", "graphic"]  # fmt: skip
    assert [e.text for e in anchor.iter(qn("wp:posOffset"))] == ["0", "0"]
    assert int(anchor.find(qn("wp:extent")).get("cx")) == pytest.approx(210 * 36000, rel=0.001)
    assert next(out.element.body.iter(qn("w:p"))) in list(anchor.iterancestors())
    assert (
        len(out.inline_shapes) == 1
        and _frames(out).keys() == _frames(_export(_invoice(tmp_path))).keys()
    )


def test_a_background_that_is_gone_is_left_out(tmp_path):
    doc = _on_a_band(tmp_path)
    (tmp_path / "band.png").unlink()
    out = _export(doc)
    assert not list(out.element.body.iter(qn("wp:anchor")))
    assert not any("[Image" in p.text for p in out.paragraphs)


def test_a_coloured_line_of_a_table_keeps_its_colour_and_width(tmp_path):
    doc = _invoice(tmp_path)
    table = next(item for item in doc.pages[0].placed if item.kind == "table")
    table.cells[0].rules = {"b": Rule(width=5.75, color="DFC3E4")}
    borders = _export(doc).tables[0].cell(0, 0)._tc.tcPr.find(qn("w:tcBorders"))
    looks = [(b.get(qn("w:sz")), b.get(qn("w:color"))) for b in borders]
    assert looks == [("4", "808080")] * 2 + [("46", "DFC3E4")] + [("4", "808080")]


@pytest.mark.parametrize("image", ["../secret.png", "/etc/hosts", "images/none.png", None])
def test_a_picture_outside_the_documents_folder_is_only_named(tmp_path, image):
    inside = tmp_path / "doc"
    inside.mkdir()
    Image.new("RGB", (10, 10)).save(tmp_path / "secret.png")
    doc = _invoice(inside)
    doc.pages[0].placed[-1].image = image
    out = _export(doc)
    assert not out.inline_shapes and "[Image: Signature]" in _frames(out)


def test_open_questions_are_comments_answers_are_text_and_removed_blocks_are_gone(tmp_path):
    doc = _invoice(tmp_path)
    out = _export(doc)
    assert ["10 · 15" in c.text for c in out.comments] == [True]
    assert not any("xx" in p.text or "{d" in p.text for p in out.paragraphs)
    doubt = doc.blocks[1].doubts[0]
    doubt.status, doubt.value = "resolved", "15"
    answered = _export(doc)
    assert "Pay before the 15\nof this month." in _frames(answered)
    assert list(answered.comments) == []


def test_a_question_whose_words_found_no_line_and_the_note_are_said_at_the_pages_top(tmp_path):
    doc = _invoice(tmp_path)
    doc.blocks[1].doubts.append(Doubt(id="d1.3", raw="lost", candidates=["last"]))
    doc.pages[0].note = "Paid."
    comments = [c.text for c in _export(doc, notes="comment").comments]
    assert len(comments) == 3
    assert any(c.startswith("«lost»") and "last" in c for c in comments)
    assert "Note for page 1: Paid." in comments


def test_every_page_is_a_page_and_one_without_places_is_running_text(tmp_path):
    doc = _invoice(tmp_path)
    doc.pages.append(PageInfo(n=2, image="pages/p002.png", size=(3508, 2480), dpi=300,
                              blocks=["b2.1"]))  # fmt: skip
    doc.pages.append(PageInfo(n=3, image="pages/p003.png", size=A4, dpi=300, placed=[]))
    doc.blocks.append(Block(id="b2.1", type="paragraph", page=2, text="Written by hand."))
    out = _export(doc)
    assert [round(s.page_width.pt) for s in out.sections] == [595, 842, 595]
    assert out.sections[1].left_margin.pt == 56
    assert "Written by hand." in [p.text for p in out.paragraphs]


def test_flow_and_a_document_without_places_are_running_text(tmp_path):
    doc = _invoice(tmp_path)
    flow = _export(doc, layout="flow")
    assert _frames(flow) == {} and flow.paragraphs[0].style.name == "Heading 2"
    doc.pages[0].placed = None
    assert _frames(_export(doc)) == {}
    exact = ExportOptions(layout="exact")
    assert "read without them" in " ".join(lost(doc, exact, DocxExporter()))
    assert lost(_invoice(tmp_path), exact, DocxExporter()) == []


def _remove(doc: Document, block: int) -> None:
    doubt = doc.blocks[block].doubts[0]
    doubt.status, doubt.value = "resolved", ""


def test_a_first_page_whose_only_text_was_removed_is_blank_with_its_note(tmp_path):
    line = _line("{d1.1}", 300, 500, 400, "b1.1")
    doc = Document(
        title="x",
        source=Source(artifact="x", pages=1),
        pages=[PageInfo(n=1, image="i", size=A4, dpi=300, placed=[_text(line)], note="Blank.",
                        blocks=["b1.1"])],
        blocks=[Block(id="b1.1", type="paragraph", page=1, text="{d1.1}",
                      doubts=[Doubt(id="d1.1", raw="zz")])],
    )  # fmt: skip
    _remove(doc, 0)
    out = _export(doc, notes="comment")
    assert "".join(p.text for p in out.paragraphs) == ""
    assert [c.text for c in out.comments] == ["Note for page 1: Blank."]


def test_removing_a_block_leaves_the_rest_of_a_line_it_shares(tmp_path):
    doc = _invoice(tmp_path)
    doc.pages[0].placed = [_text(_line("{d1.2} Contract number 55", 300, 500, 900))]
    assert "Contract number 55" in _frames(_export(doc))


@pytest.mark.parametrize("value", ["18", "lS", ""])
def test_an_answer_whose_word_found_no_line_is_said(tmp_path, value):
    # Kept as cleanup had it, or removed, too: the page still prints the word as OCR read it.
    doc = _invoice(tmp_path)
    lost = Doubt(id="d1.3", raw="lS")
    lost.status, lost.value = "resolved", value
    doc.blocks[1].doubts.append(lost)
    said = [c.text for c in _export(doc).comments if "Open question" not in c.text]
    assert len(said) == 1 and "lS" in said[0] and (value or "removed") in said[0]


@pytest.mark.parametrize("found", [True, False])
def test_a_removed_block_is_said_only_when_its_lines_were_not_found(found):
    line = _line("1S OOO", 300, 500, 400, "b1.1" if found else None)
    doc = Document(
        title="x",
        source=Source(artifact="x", pages=1),
        pages=[PageInfo(n=1, image="i", size=A4, dpi=300, placed=[_text(line)], blocks=["b1.1"])],
        blocks=[Block(id="b1.1", type="paragraph", page=1, text="{d1.1}",
                      doubts=[Doubt(id="d1.1", raw="15 000")])],
    )  # fmt: skip
    _remove(doc, 0)
    assert len(list(_export(doc).comments)) == (0 if found else 1)


def test_a_question_that_isnt_in_its_blocks_text_is_kept_on_an_unprinted_page():
    doubt = Doubt(id="d1.1", raw="seal")
    block = Block(id="b1.1", type="figure", page=1, label="image", text="{d1.1}", doubts=[doubt])
    printed = PageInfo(n=2, image="i", size=A4, dpi=300, placed=[], blocks=[])
    doc = Document(
        title="x",
        source=Source(artifact="x", pages=2),
        pages=[PageInfo(n=1, image="i", size=A4, dpi=300, blocks=["b1.1"]), printed],
        blocks=[block],
    )
    out = _export(doc)
    assert "seal" in " ".join(_body(out)) and len(list(out.comments)) == 1


def test_a_printed_pages_note_is_said_once():
    block = Block(id="b1.1", type="paragraph", page=1, text="The tenant pays every month.")
    first = [_text(_line("The tenant", 300, 300, 1500, "b1.1"))]
    doc = _over_two_pages(block, first, None)
    doc.pages[0].note = "Faint."
    assert [c.text for c in _export(doc, notes="comment").comments] == ["Note for page 1: Faint."]


TENANT = "The tenant shall pay the rent every month before the {d1.1} day."


def _over_two_pages(block: Block, first: list[Placed] | None, second: list[Placed] | None):  # noqa: ANN202
    block.pages = [1, 2]
    return Document(
        title="x",
        source=Source(artifact="x", pages=2),
        pages=[PageInfo(n=n, image="i", size=A4, dpi=300, placed=placed, blocks=[block.id])
               for n, placed in ((1, first), (2, second))],
        blocks=[block],
    )  # fmt: skip


def _body(out) -> list[str]:  # noqa: ANN001
    return [p.text for p in out.paragraphs if p.text]


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [("The tenant shall pay the rent", None, "every month before the fifth day."),
     (None, "every month before the {d1.1} day.", "The tenant shall pay the rent"),
     ("The tenant shall pay the rent every mo-", None, "nth before the fifth day."),
     (None, "nth before the {d1.1} day.", "The tenant shall pay the rent every mo-")],
)  # fmt: skip
def test_a_paragraph_on_a_printed_and_an_unprinted_page_is_written_once(first, second, expected):
    block = Block(id="b1.1", type="paragraph", page=1, text=TENANT,
                  doubts=[Doubt(id="d1.1", raw="fifth")])  # fmt: skip
    pages = [t and [_text(_line(t, 300, 300, 1500, "b1.1"))] for t in (first, second)]
    out = _export(_over_two_pages(block, *pages))
    printed = (first or second).replace("{d1.1}", "fifth")
    assert _body(out) == ([printed, expected] if first else [expected, printed])
    assert len(list(out.comments)) == 1


def test_a_table_on_a_printed_and_an_unprinted_page_is_written_once():
    rows = [["Item", "Sum"], ["Rent", "100"], ["Water", "20"], ["Total", "120"]]

    def printed(part: list[list[str]]) -> list[Placed]:
        cells = [
            PlacedCell(row=r, col=c, lines=[_line(t, 310 + 800 * c, 310 + 90 * r, 500, "b1.1")])
            for r, row in enumerate(part)
            for c, t in enumerate(row)
        ]
        return [Placed(kind="table", bbox=(300, 300, 1900, 300 + 90 * len(part)), cells=cells,
                       columns=[300, 1100, 1900],
                       rows=[300 + 90 * r for r in range(len(part) + 1)])]  # fmt: skip

    for pages in ((printed(rows[:2]), None), (None, printed([rows[0], *rows[2:]]))):
        block = Block(id="b1.1", type="table", page=1, rows=[list(r) for r in rows])
        tables = _export(_over_two_pages(block, *pages)).tables
        read = [[[c.text for c in row.cells] for row in t.rows] for t in tables]
        flowed, exact = (read[1], read[0]) if pages[0] else (read[0], read[1])
        assert flowed == (rows[2:] if pages[0] else rows[:2])
        assert exact == (rows[:2] if pages[0] else [rows[0], *rows[2:]])


def test_a_page_larger_than_words_largest_is_smaller_letters_and_all(tmp_path):
    doc = _invoice(tmp_path)
    doc.pages[0].dpi = 100  # 24.8 × 35.1 inches
    out = _export(doc)
    assert out.sections[0].page_height.inches == pytest.approx(22, abs=0.01)
    (run,) = [r for p in out.paragraphs for r in p.runs if r.text == "INVOICE"]
    assert run.font.size.pt == pytest.approx(16 * 22 / 35.08, abs=0.5)


def test_a_cell_down_two_rows_has_its_borders_in_both(tmp_path):
    doc = _invoice(tmp_path)
    table = doc.pages[0].placed[4]
    table.cells = [PlacedCell(row=0, col=0, row_span=2, borders="lr"),
                   PlacedCell(row=0, col=1), PlacedCell(row=1, col=1)]  # fmt: skip
    (written,) = _export(doc).tables
    sides = [row._tr.tc_at_grid_offset(0).tcPr.find(qn("w:tcBorders")) for row in written.rows]
    assert [s.find(qn("w:left")).get(qn("w:val")) for s in sides] == ["single", "single"]


@pytest.mark.parametrize(
    ("edges", "expected"),
    [([(0, 80), (0, 60)], "left"), ([(20, 100), (40, 100)], "right"),
     ([(0, 100), (20, 80)], "center"), ([(0, 100)], "left"), ([(0, 60), (30, 100)], "left")],
)  # fmt: skip
def test_how_lines_stand_between_two_edges(edges, expected):
    assert alignment(edges, 0, 100, 3) == expected


# --- the document's file ---------------------------------------------------------------------


def test_the_folder_is_given_when_read_and_never_written(tmp_path):
    doc = _invoice(tmp_path)
    folder = tmp_path / "invoice"
    folder.mkdir()
    (folder / DOCUMENT_MD).write_text("x", encoding="utf-8")
    text = doc.to_json()
    assert str(tmp_path) not in text and '"root"' not in text
    (folder / DOCUMENT_JSON).write_text(
        text.replace('"title"', '"root": "/etc",\n "title"', 1), encoding="utf-8"
    )
    loaded = load_for_export(tmp_path, f"invoice/{DOCUMENT_MD}")
    assert loaded.root == folder and loaded.pages[0].placed == doc.pages[0].placed
    assert Document.from_json(text.replace('"title"', '"root": "/etc",\n "title"', 1)).root is None


# --- the check through LibreOffice --------------------------------------------------------------


def test_the_check_finds_a_line_that_moved_and_one_that_is_missing():
    line = layout_check.Line

    def printed(text: str, x: float, y: float) -> list[layout_check.Line]:
        return [line(letter, x + 10 * i, x + 10 * i + 10, y) for i, letter in enumerate(text)]

    got = printed("Paynow", 100, 100) + printed("Total", 100, 300)
    wanted = [line("Pay now", 100, 160, 100), line("Total", 100, 150, 272), line("Gone", 1, 9, 1)]
    page = layout_check.score(1, wanted, got)
    assert page.near == 1
    assert page.off[0] == (999.0, "Gone") and page.off[2] == (0.0, "Pay now")
    assert page.off[1] == (pytest.approx(9.88, abs=0.01), "Total")


@pytest.mark.sandbox
@pytest.mark.skipif(
    not os.environ.get("LECTERN_TEST_LAYOUT_CHECK") or shutil.which("docker") is None,
    reason="set LECTERN_TEST_LAYOUT_CHECK=1 (Docker runs LibreOffice)",
)
@pytest.mark.parametrize("background", [False, True])
def test_libreoffice_prints_every_line_where_it_was(tmp_path, background):
    folder = tmp_path / "invoice"
    folder.mkdir()
    doc = _on_a_band(folder) if background else _invoice(folder)
    (folder / DOCUMENT_MD).write_text("x", encoding="utf-8")
    (folder / DOCUMENT_JSON).write_text(doc.to_json(), encoding="utf-8")
    _, (page,), printed = layout_check.check(folder, tmp_path)
    assert printed == 1 and page.near == len(page.off) == 7
    assert statistics.median(d for d, _ in page.off) < 1.5


def test_every_cell_has_its_columns_width(tmp_path):
    # OnlyOffice lays a table out by its cells' widths; LibreOffice, by its columns'.
    (table,) = _export(_invoice(tmp_path)).tables
    wide, narrow = round(900 * TWIPS), round(700 * TWIPS)
    widths = [
        [int(cell.tcPr.find(qn("w:tcW")).get(qn("w:w"))) for cell in row._tr.tc_lst]
        for row in table.rows
    ]
    assert widths == [[wide, narrow], [wide + narrow]]


def test_a_title_over_small_print_has_a_line_of_its_own_height(tmp_path):
    # At one height for both, OnlyOffice cuts off the top of the title.
    doc = _invoice(tmp_path)
    title = _line("Custom Color Checker", 300, 500, 900, size=14)
    small = _line("color fidelity checks", 300, 563, 800, size=8)
    doc.pages[0].placed = [_text(title, small)]
    paragraphs = [p for p in _export(doc).paragraphs if p.text]
    assert [p.text for p in paragraphs] == ["Custom Color Checker", "color fidelity checks"]
    assert paragraphs[0].paragraph_format.line_spacing.pt >= 14


@pytest.mark.parametrize(
    ("size", "paper"),
    [
        ((2446, 3508), (210, 297)),  # a scan 3 mm narrower than A4
        ((3300, 2542), (279.4, 215.9)),  # Letter, on its side
        ((1748, 2480), (148, 210)),  # an A5
        ((945, 3543), (80, 300)),  # a receipt
    ],
)
def test_a_page_a_little_off_its_paper_is_the_papers_size(tmp_path, size, paper):
    doc = _invoice(tmp_path)
    doc.pages[0].size = size
    section = _export(doc).sections[0]
    made = section.page_width.mm, section.page_height.mm
    assert made == pytest.approx(paper, abs=0.3)
