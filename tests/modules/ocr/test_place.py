"""The Document's words put on the page's lines. The blocks themselves must not change."""

from __future__ import annotations

import pytest
from PIL import Image

from lectern.core.auth import LOCAL_USER
from lectern.documents.document import Placed, PlacedLine, removed
from lectern.modules.ocr import store as ocr_store
from lectern.modules.ocr.assemble import PageInput, assemble
from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage
from lectern.modules.ocr.place import cut_pictures
from lectern.modules.ocr.recognise import PageText
from lectern.modules.ocr.review import Decision, apply_decisions
from lectern.modules.ocr.spotting import PageLayout, PagePart, SpottedLine, TableCell

from .test_store import _cleaned_session

SIZE = (2480, 3508)
HEADER = "Договір оренди № 7"


class Scan:
    """One page's layout, built a part at a time from the top down."""

    def __init__(self) -> None:
        self.layout = PageLayout(size=SIZE)
        self.y = 100.0

    def _line(self, text: str, x: float = 200, y: float | None = None, **kw) -> int:  # noqa: ANN003
        if y is None:
            y, self.y = self.y, self.y + 60
        box = kw.pop("box", (x, y, x + 20 * len(text), y + 42))
        self.layout.lines.append(SpottedLine(text=text, box=box, **kw))
        return len(self.layout.lines) - 1

    def text(self, *lines: str, **kw) -> Scan:  # noqa: ANN003
        numbers = [self._line(line, **kw) for line in lines]
        self.y += 60
        return self.part("text", numbers)

    def part(self, kind: str, numbers: list[int], box: tuple | None = None, **kw) -> Scan:  # noqa: ANN003
        boxes = [self.layout.lines[n].box for n in numbers]
        box = box or (min(b[0] for b in boxes), min(b[1] for b in boxes),
                      max(b[2] for b in boxes), max(b[3] for b in boxes))  # fmt: skip
        self.layout.parts.append(PagePart(kind=kind, box=box, lines=numbers, **kw))
        return self

    def table(self, *rows: list[str], unread: tuple[str, ...] = ()) -> Scan:
        """A table 1000 pixels wide; the cells in `unread` have no line on the page."""
        top, cells = self.y, []
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                lines = []
                if text and text not in unread:
                    lines = [self._line(text, 220 + c * 1000 / len(row), top + 80 * r + 20)]
                cells.append(TableCell(row=r, col=c, text=text, lines=lines))
        bottom = top + 80 * len(rows)
        self.y = bottom + 60
        width = len(rows[0])
        return self.part(
            "table", [n for c in cells for n in c.lines], (200, top, 1200, bottom), cells=cells,
            columns=[200 + 1000 * c / width for c in range(width + 1)],
            rows=[top + 80 * r for r in range(len(rows) + 1)],
        )  # fmt: skip


def _page(n: int, scan: Scan | None, *blocks: CleanBlock | str, doubts=(), unsure=()) -> PageInput:  # noqa: ANN001
    blocks = [CleanBlock(type="paragraph", text=b) if isinstance(b, str) else b for b in blocks]
    return PageInput(
        n=n, image=f"pages/p{n:03d}.png", size=SIZE, unsure=list(unsure), dpi=300,
        cleaned=CleanedPage(blocks=blocks, doubts=list(doubts)),
        layout=scan.layout if scan else None,
    )  # fmt: skip


def _table(*rows: list[str]) -> CleanBlock:
    return CleanBlock(type="table", rows=[list(r) for r in rows])


def _lines(items: list[Placed]) -> list[PlacedLine]:
    return [x for i in items for x in i.lines + [y for c in i.cells for y in c.lines]]


def _texts(items: list[Placed]) -> list[str]:
    return [line.text for line in _lines(items)]


def _one(scan: Scan, *blocks: CleanBlock | str, **kw):  # noqa: ANN003, ANN202
    doc = assemble("t", "t.pdf", [_page(1, scan, *blocks, **kw)])
    return doc, doc.pages[0].placed


def test_lines_take_the_words_as_they_were_put_right_and_the_block_they_are_of():
    scan = Scan().text("3. Орендна плата").text("Приміщення площєю 42 кв. м", "за адресою: м. Київ")
    doc, placed = _one(scan, "3. Орендна плата", "Приміщення площею 42 кв. м за адресою: м. Київ")
    assert _texts(placed) == ["3. Орендна плата", "Приміщення площею 42 кв. м",
                              "за адресою: м. Київ"]  # fmt: skip
    assert [line.block for line in _lines(placed)] == ["b1.1", "b1.2", "b1.2"]
    assert len(placed) == 2 and doc.pages[0].dpi == 300


def test_a_question_stands_on_the_line_its_word_was_read_on():
    scan = Scan().text("Оплата не пізніше", "ніж до 1? числа.")
    doc, placed = _one(scan, "Оплата не пізніше ніж до 1? числа.",
                       doubts=[CleanDoubt(block=0, raw="1?", candidates=["10", "15"])])  # fmt: skip
    assert _texts(placed) == ["Оплата не пізніше", "ніж до {d1.1} числа."]
    assert doc.blocks[0].text == "Оплата не пізніше ніж до {d1.1} числа."


def test_a_question_on_several_words_is_printed_once():
    scan = Scan().text("paid by John Smyth today")
    _, placed = _one(scan, "paid by John Smyth today",
                     doubts=[CleanDoubt(block=0, raw="John Smyth")])  # fmt: skip
    assert _texts(placed) == ["paid by {d1.1} today"]


def test_words_divided_otherwise_are_the_blocks_on_one_line_and_as_read_over_two():
    scan = Scan().text("При міщення здано").text("сума заборго-", "ваності за рік")
    _, placed = _one(scan, "Приміщення здано", "сума заборгованості за рік")
    assert _texts(placed) == ["Приміщення здано", "сума заборго-", "ваності за рік"]


def test_a_word_hyphenated_over_two_lines_is_asked_about_on_the_first():
    scan = Scan().text("сума заборго-", "ванасті за рік")
    _, placed = _one(scan, "сума заборгованасті за рік",
                     doubts=[CleanDoubt(block=0, raw="заборгованасті")])  # fmt: skip
    assert _texts(placed) == ["сума {d1.1}", "за рік"]


def test_a_block_put_elsewhere_by_cleanup_is_still_found():
    scan = Scan().text("Total to pay now").text("The first paragraph of the page is long")
    _, placed = _one(scan, "The first paragraph of the page is long", "Total to pay now")
    assert [(x.text, x.block) for x in _lines(placed)] == [
        ("Total to pay now", "b1.2"),
        ("The first paragraph of the page is long", "b1.1"),
    ]


def test_running_headers_are_on_the_page_and_not_in_the_blocks():
    bodies = ["Alpha text here.", "Bravo words there.", "Charlie line now."]
    pages = [
        _page(n, Scan().text(HEADER).text(body).text(f"стор. {n}"), HEADER, body, f"стор. {n}")
        for n, body in enumerate(bodies, start=1)
    ]
    doc = assemble("t", "t.pdf", pages)
    assert [b.text for b in doc.blocks] == bodies
    for page, body in zip(doc.pages, bodies, strict=True):
        lines = _lines(page.placed)
        assert [x.text for x in lines] == [HEADER, body, f"стор. {page.n}"]
        assert [x.block for x in lines] == [None, f"b{page.n}.2", None]


def test_a_paragraph_over_two_pages_is_whole_in_the_blocks_and_apart_on_the_pages():
    first = _page(1, Scan().text("Орендар сплачує пеню від суми заборго-"),
                  "Орендар сплачує пеню від суми заборго-")  # fmt: skip
    scan = Scan().text("ваності за 1? день").text("Next.")
    second = _page(2, scan, "ваності за 1? день", "Next.",
                   doubts=[CleanDoubt(block=0, raw="1?", candidates=["1", "7"])])  # fmt: skip
    doc = assemble("t", "t.pdf", [first, second])
    assert doc.blocks[0].text == "Орендар сплачує пеню від суми заборгованості за {d2.1} день"
    assert _texts(doc.pages[0].placed) == ["Орендар сплачує пеню від суми заборго-"]
    assert _texts(doc.pages[1].placed) == ["ваності за {d2.1} день", "Next."]


def test_a_table_over_two_pages_is_one_block_and_a_table_on_each_page():
    head = ["Період", "Сума"]
    one, two = [head, ["березень", "250"]], [head, ["травень", "7?0"]]
    doc = assemble("t", "t.pdf", [
        _page(1, Scan().table(*one), _table(*one)),
        _page(2, Scan().table(*two), _table(*two),
              doubts=[CleanDoubt(block=0, raw="7?0", candidates=["750"])]),
    ])  # fmt: skip
    (block,) = doc.blocks
    assert [row[0] for row in block.rows] == ["Період", "березень", "травень"]
    assert [[i.kind for i in p.placed] for p in doc.pages] == [["table"], ["table"]]
    assert _texts(doc.pages[0].placed) == ["Період", "Сума", "березень", "250"]
    assert _texts(doc.pages[1].placed) == ["Період", "Сума", "травень", "{d2.1}"]


def test_a_cell_whose_words_have_no_line_gets_them_inside_the_cell():
    rows = [["Item", "Sum"], ["Rent for a very long and tedious description of the thing", "1998"]]
    _, placed = _one(Scan().table(*rows, unread=("1998", rows[1][0])), _table(*rows))
    cells = {(c.row, c.col): c for c in placed[0].cells}
    assert [x.text for x in cells[1, 1].lines] == ["1998"]
    long = cells[1, 0].lines
    assert " ".join(x.text for x in long) == rows[1][0] and len(long) > 1
    assert all(x.bbox[0] >= 200 and x.bbox[2] <= 700 for x in long)


def test_lines_side_by_side_are_blocks_of_their_own():
    scan = Scan()
    left = [scan._line(t, 200, 100 + 60 * i) for i, t in enumerate(["Bill to", "John Smith"])]
    right = [scan._line(t, 1500, 100 + 60 * i) for i, t in enumerate(["Ship to", "Mary Major"])]
    scan.part("text", left + right)
    _, placed = _one(scan, "Bill to Ship to\nJohn Smith Mary Major")
    assert [_texts([item]) for item in placed] == [["Bill to", "John Smith"],
                                                   ["Ship to", "Mary Major"]]  # fmt: skip


def test_pictures_are_cut_out_and_what_they_say_is_their_description(tmp_path):
    scan = Scan().text("Some printed text on the page", match=0.9)
    logo = scan._line("ACME", 1500, 300, match=0.9)
    scan.part("picture", [logo], (1400, 200, 1800, 600))
    scan.text("J. Smith", box=(300, 900, 900, 1200), match=0.1)
    scan.text("ISSUED IN MAY", box=(50, 1500, 90, 1900), match=0.05)
    doc, placed = _one(scan, "Some printed text on the page", "ACME", "J. Smith", "ISSUED IN MAY")
    assert [(i.kind, i.alt, i.image) for i in placed] == [
        ("text", "", None), ("picture", "ACME", "images/p001-1.png"),
        ("picture", "J. Smith", "images/p001-2.png"),
        ("picture", "ISSUED IN MAY", "images/p001-3.png")]  # fmt: skip

    (tmp_path / "pages").mkdir()
    Image.new("RGB", SIZE, "white").save(tmp_path / "pages" / "p001.png")
    (tmp_path / "images").mkdir()
    for name in ("p001-9.png", "p002-1.png", "mine.png"):
        (tmp_path / "images" / name).write_bytes(b"x")
    cut_pictures(tmp_path, doc)
    kept = {p.name for p in (tmp_path / "images").iterdir()}
    assert kept == {"p001-1.png", "p001-2.png", "p001-3.png", "mine.png"}
    with Image.open(tmp_path / "images" / "p001-1.png") as image:
        assert image.size == (400, 400)


@pytest.mark.parametrize(("match", "kind"), [(0.3, "picture"), (0.8, "text"), (None, "text")])
def test_what_cleanup_calls_a_signature_is_cut_out_unless_it_is_print(match, kind):
    scan = Scan().text("Signed by the tenant").text("Maxwell", match=match)
    _, placed = _one(scan, "Signed by the tenant", CleanBlock(type="signature", text="Maxwell"))
    assert [i.kind for i in placed] == ["text", kind]


def test_text_on_a_picture_that_is_the_whole_page_stays_text():
    scan = Scan()
    numbers = [scan._line(f"Line number {i} of the text") for i in range(5)]
    scan.part("picture", numbers, (0, 0, *SIZE))
    _, placed = _one(scan, "\n".join(f"Line number {i} of the text" for i in range(5)))
    assert [i.kind for i in placed] == ["text"] and len(placed[0].lines) == 5


def test_what_is_left_over_is_a_picture_and_behind_what_stands_on_it(tmp_path):
    scan = Scan().text("Some printed text on the band", match=0.9).text("And under it", match=0.9)
    scan.layout.parts[0].fill = scan.layout.parts[1].fill = "DDC5DF"
    scan.layout.leftovers = [(0, 0, 900, 180), (1500, 2000, 1900, 2200)]
    doc, placed = _one(scan, "Some printed text on the band", "And under it")
    assert [(i.kind, i.behind, i.image, i.fill) for i in placed] == [
        ("picture", True, "images/p001-1.png", None), ("text", False, None, None),
        ("text", False, None, "DDC5DF"), ("picture", False, "images/p001-2.png", None),
    ]  # fmt: skip

    (tmp_path / "pages").mkdir()
    page = Image.new("RGB", SIZE, "white")
    page.paste((221, 197, 223), (0, 0, 900, 180))
    x0, y0, x1, y1 = (round(v) for v in placed[1].lines[0].bbox)
    page.paste("black", (x0, y0, x1, y1))
    page.save(tmp_path / "pages" / "p001.png")
    cut_pictures(tmp_path, doc)
    with Image.open(tmp_path / "images" / "p001-1.png") as image:
        assert image.size == (900, 180)
        assert all(low > 190 for low, _ in image.getextrema())  # the words aren't in it


def test_a_question_in_a_picture_is_not_printed_and_the_description_has_its_reading():
    scan = Scan().text("Some printed text")
    scan.part("picture", [scan._line("ACNE Ltd", 1500, 300)], (1400, 200, 1800, 600))
    doc, placed = _one(scan, "Some printed text", "ACNE Ltd",
                       doubts=[CleanDoubt(block=1, raw="ACNE", candidates=["ACME"])])  # fmt: skip
    assert placed[1].alt == "ACNE Ltd" and "{d" not in "".join(_texts(placed))
    assert [d.id for d in doc.open_doubts()] == ["d1.1"]


def test_a_failed_cleanup_leaves_the_page_as_it_was_read():
    page = _page(1, Scan().text("As it was read"))
    page.cleaned, page.failed = None, "cut off"
    doc = assemble("t", "t.pdf", [page])
    assert doc.blocks == [] and _texts(doc.pages[0].placed) == ["As it was read"]


def test_the_blocks_are_the_same_with_places_and_without():
    blocks = [HEADER, "Оплата до 1? числа місяця.", _table(["a", "b"], ["1", "2"])]
    doubts = [CleanDoubt(block=1, raw="1?", candidates=["15"])]
    scan = Scan().text(HEADER).text("Оплата до 1? числа місяця.").table(["a", "b"], ["1", "2"])
    with_places, without = (
        assemble("t", "t.pdf", [_page(1, s, *blocks, doubts=doubts, unsure=["місяця"])])
        for s in (scan, None)
    )
    assert with_places.blocks == without.blocks
    assert with_places.has_layout() and not without.has_layout()
    assert without.pages[0].placed is None


def test_an_answer_is_printed_though_the_word_was_read_as_something_else():
    scan = Scan().text("lS units of stock")
    _, placed = _one(scan, "15 units of stock", doubts=[CleanDoubt(block=0, raw="15")])
    assert _texts(placed) == ["{d1.1} units of stock"]


def test_a_question_never_takes_a_word_that_is_another_ones_reading():
    scan = Scan().text("lS units were sent", "to the room 15")
    _, placed = _one(scan, "15 units were sent to the room 15",
                     doubts=[CleanDoubt(block=0, raw="15")])  # fmt: skip
    assert _texts(placed) == ["{d1.1} units were sent", "to the room 15"]


def test_a_word_cleanup_put_back_goes_between_its_neighbours():
    scan = Scan().text("Payment is due within days")
    _, placed = _one(scan, "Payment is due within 30 days")
    assert _texts(placed) == ["Payment is due within 30 days"]


def test_a_word_cleanup_moved_is_printed_once_where_it_stands():
    scan = Scan().text("alpha gamma delta beta")
    _, placed = _one(scan, "alpha beta gamma delta")
    assert _texts(placed) == ["alpha gamma delta beta"]


def test_a_reading_of_several_words_that_isnt_printed_stays_as_read():
    # The same two words twice: the question is about the first.
    scan = Scan().text("John Smyth met", "with John Smyth")
    _, placed = _one(scan, "John Smyth met with John Smyth",
                     doubts=[CleanDoubt(block=0, raw="John Smyth")])  # fmt: skip
    assert _texts(placed) == ["{d1.1} met", "with John Smyth"]


def test_a_line_two_blocks_share_is_neithers():
    scan = Scan().text("xqz Contract number 55").text("Other line here")
    _, placed = _one(scan, "xqz", "Contract number 55", "Other line here")
    assert [x.block for x in _lines(placed)] == [None, "b1.3"]


def test_words_side_by_side_in_a_cell_are_one_line():
    scan = Scan()
    label, value = scan._line("Total:", 220, 120), scan._line("100.00", 500, 122)
    cell = TableCell(row=0, col=0, text="Total: 100.00", lines=[label, value])
    scan.part("table", [label, value], (200, 100, 1200, 180), cells=[cell],
              columns=[200, 1200], rows=[100, 180])  # fmt: skip
    _, placed = _one(scan, _table(["Total: 100.00"]))
    (line,) = _lines(placed)
    assert line.text == "Total: 100.00" and line.bbox == (220, 120, 620, 164)


def test_made_up_lines_are_small_enough_for_their_cell():
    long = "Delivery and installation of equipment including configuration and training of staff"
    _, placed = _one(Scan().table(["Item", "Qty"], [long, "1"], unread=(long,)),
                     _table(["Item", "Qty"], [long, "1"]))  # fmt: skip
    lines = next(c for c in placed[0].cells if (c.row, c.col) == (1, 0)).lines
    top, bottom = placed[0].rows[1], placed[0].rows[2]
    assert top <= lines[0].bbox[1] and lines[-1].bbox[3] <= bottom


def test_a_blank_to_fill_in_keeps_the_length_it_has_on_the_page():
    scan = Scan().text("Tenant ____________ Owner ____________")
    _, placed = _one(scan, "Tenant _____ Owner _____")
    assert _texts(placed) == ["Tenant ____________ Owner ____________"]


def test_a_picture_gives_up_the_margin_a_line_of_text_stands_on():
    scan = Scan().text("A title over a picture")  # 100 to 142 down the page
    scan.part("picture", [], (200, 130, 900, 630))
    _, placed = _one(scan, "A title over a picture")
    assert next(i.bbox for i in placed if i.kind == "picture") == (200, 142, 900, 630)


def test_a_picture_with_text_well_inside_it_stays_whole():
    scan = Scan().text("Printed on it")
    scan.part("picture", [], (100, 20, 900, 320))
    _, placed = _one(scan, "Printed on it")
    assert next(i.bbox for i in placed if i.kind == "picture") == (100, 20, 900, 320)


def test_a_cut_out_never_goes_through_a_link(tmp_path):
    scan = Scan().text("Some printed text")
    scan.part("picture", [], (100, 100, 200, 200))
    doc, _ = _one(scan, "Some printed text")
    folder, outside = tmp_path / "doc", tmp_path / "outside"
    (folder / "pages").mkdir(parents=True)
    Image.new("RGB", SIZE, "white").save(folder / "pages" / "p001.png")
    outside.mkdir()
    (outside / "p009-1.png").write_text("theirs")
    (folder / "images").symlink_to(outside)
    cut_pictures(folder, doc)
    assert [p.name for p in outside.iterdir()] == ["p009-1.png"]
    assert not (folder / "images").is_symlink()

    target = folder / "images" / "p001-1.png"
    target.unlink()
    target.symlink_to(outside / "p009-1.png")
    cut_pictures(folder, doc)
    assert (outside / "p009-1.png").read_text() == "theirs" and not target.is_symlink()


def test_a_removed_blocks_lines_say_whose_they_are():
    scan = Scan().text("Real text here").text("xx??")
    doc, _ = _one(scan, "Real text here", "xx??", doubts=[CleanDoubt(block=1, raw="xx??")])
    doc, _ = apply_decisions(doc, [Decision(page=1, doubt_id="d1.1", raw="xx??", value="",
                                            action="remove")])  # fmt: skip
    gone = [b.id for b in doc.blocks if removed(b)]
    assert [x.text for x in _lines(doc.pages[0].placed) if x.block in gone] == ["{d1.1}"]


# --- in a session ------------------------------------------------------------------------------


def test_a_session_keeps_its_places_and_an_answer_doesnt_move_them(store, tmp_path):
    project, db, sid = _cleaned_session(store, tmp_path)
    ocr, _ = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    assert ocr_store.load_document(project.root, ocr).pages[0].placed is None  # read without

    layout = PageLayout(size=(40, 60), lines=[SpottedLine(text="Оплата до 1? числа.",
                                                          box=(2, 2, 38, 8))])  # fmt: skip
    layout.parts = [PagePart(kind="text", box=(2, 2, 38, 8), lines=[0]),
                    PagePart(kind="picture", box=(5, 20, 25, 40))]  # fmt: skip
    (page,) = ocr_store.pages(db, sid)
    reading = PageText("Оплата до 1? числа.", None, 1, 1, 1.0, cut_off=False,
                       layout=layout.model_dump(mode="json"))  # fmt: skip
    ocr_store.save_reading(project.root, db, ocr, page.id, model_id="m", reading=reading)
    (page,) = ocr_store.pages(db, sid)
    cleaned = CleanedPage(blocks=[CleanBlock(type="paragraph", text="Оплата до 1? числа.")],
                          doubts=[CleanDoubt(block=0, raw="1?", candidates=["15"])])  # fmt: skip
    ocr_store.save_cleanup(project.root, db, ocr, page.id, cleaned)
    ocr, _ = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)

    before = ocr_store.load_document(project.root, ocr).pages[0]
    assert _texts(before.placed) == ["Оплата до {d1.1} числа."] and before.dpi == 300
    assert (project.root / ocr.folder / "images" / "p001-1.png").is_file()
    ocr, _ = ocr_store.decide(project.root, db, sid, "d1.1", value="15", action="accept",
                              user_id=LOCAL_USER.id)  # fmt: skip
    doc = ocr_store.load_document(project.root, ocr)
    assert doc.pages[0] == before and doc.blocks[0].doubts[0].value == "15"


def _numbered(*footers: str) -> list[PageInput]:
    texts = ("The first page says this", "Another thing on the next", "And the last one ends")
    return [
        _page(n, Scan().text(texts[n - 1]).text(footer), texts[n - 1], footer)
        for n, footer in enumerate(footers, start=1)
    ]


def test_page_n_of_total_read_as_one_number_is_put_right():
    doc = assemble("t", "s", _numbered("стор. 133", "стор. 233", "стор. 333"))
    last = [page.placed[-1].lines[0].text for page in doc.pages]
    assert last == ["стор. 1 з 3", "стор. 2 з 3", "стор. 3 з 3"]


@pytest.mark.parametrize(
    "footers",
    [("стор. 133", "стор. 134", "стор. 135"), ("page 133", "page 233", "page 333"),
     ("стор. 132", "стор. 133")],
)  # fmt: skip
def test_real_page_numbers_stay(footers):
    doc = assemble("t", "s", _numbered(*footers))
    assert [page.placed[-1].lines[0].text for page in doc.pages] == list(footers)
