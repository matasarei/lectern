"""A page read with its places: the spotting and table replies, and the page put together."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from PIL import Image

from lectern.catalog.catalog import OcrSettings
from lectern.modules.ocr.clean import CleanBlock, CleanedPage, restore_missing_lines
from lectern.modules.ocr.layout import Region
from lectern.modules.ocr.spotting import (
    PageLayout,
    SpottedLine,
    TableCell,
    arrange,
    page_markdown,
    parse_lines,
    parse_table,
    read_page,
    table_html,
)


def _recorded(name: str) -> str:
    """What the real model answered (PaddleOCR-VL 1.6 on llama.cpp b11236)."""
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


INVOICE = _recorded("invoice-spotting.txt")
SIZE = (1500, 2122)
SETTINGS = OcrSettings(
    prompt="OCR:", max_side=2048, spotting="Spotting:", table="Table Recognition:"
)
TABLE = (
    "<fcel>Item<fcel>Sum<nl><fcel>Rent<fcel>250,00<nl><fcel>Water<fcel>250,00<nl>"
    "<fcel>Total<lcel><nl></s>"
)


def _spot(text: str, x0: int, y0: int, x1: int, y1: int) -> str:
    return text + "".join(f"<|LOC_{n}|>" for n in (x0, y0, x1, y0, x1, y1, x0, y1))


def _line(text: str, x0: float, y0: float, x1: float, y1: float) -> SpottedLine:
    return SpottedLine(text=text, box=(x0, y0, x1, y1))


# --- the replies ---------------------------------------------------------------------------------


def test_the_invoices_recorded_reply_gives_every_line_its_place():
    lines = parse_lines(INVOICE, SIZE)
    assert len(lines) == 46
    texts = [line.text for line in lines]
    assert "AMOUNT" in texts and "$154.06" in texts  # the column a plain reading lost
    assert not any("LOC" in text or "</s>" in text for text in texts)
    for line in lines:
        x0, y0, x1, y1 = line.box
        assert 0 <= x0 < x1 <= SIZE[0] and 0 <= y0 < y1 <= SIZE[1]


def test_a_place_is_in_thousandths_of_the_page():
    (line,) = parse_lines(_spot("ДОГОВІР", 100, 50, 500, 75) + "</s>", (2000, 4000))
    assert line == _line("ДОГОВІР", 200, 200, 1000, 300)


@pytest.mark.parametrize(
    "reply", ["Just the text", _spot("One", 1, 2, 3, 4) + "\nTwo", "One<|LOC_1|><|LOC_2|>"]
)
def test_a_reply_with_a_line_that_has_no_place_is_not_used(reply):
    assert parse_lines(reply, SIZE) is None


def test_an_empty_page_has_no_lines():
    assert parse_lines("</s>", SIZE) == []


def test_a_tables_cells_and_spans():
    cells = parse_table(
        "<fcel>A<fcel>B<lcel><nl><ucel><fcel>C<ecel><nl><fcel>D<fcel>E<lcel><nl>"
        "<fcel>F<ucel><xcel><nl></s>"
    )
    assert [(c.row, c.col, c.row_span, c.col_span, c.text) for c in cells] == [
        (0, 0, 2, 1, "A"), (0, 1, 1, 2, "B"), (1, 1, 1, 1, "C"), (1, 2, 1, 1, ""),
        (2, 0, 1, 1, "D"), (2, 1, 2, 2, "E"), (3, 0, 1, 1, "F"),
    ]  # fmt: skip


@pytest.mark.parametrize("reply", ["", "No table here.", "<ecel><ecel><nl>", "<nl><nl>"])
def test_a_reply_that_is_no_table_has_no_cells(reply):
    assert parse_table(reply) == []


def test_marks_that_point_at_nothing_are_cells_of_their_own():
    cells = parse_table("<lcel>A<ucel>B<nl>")
    assert [(c.row, c.col, c.text) for c in cells] == [(0, 0, "A"), (0, 1, "B")]


def test_table_html_escapes_the_text_and_gives_the_spans():
    cells = [
        TableCell(row=0, col=0, col_span=2, text="R&D <b>"),
        TableCell(row=1, col=0, text="1"),
        TableCell(row=1, col=1),
    ]
    assert table_html(cells) == (
        '<table>\n<tr><td colspan="2">R&amp;D &lt;b&gt;</td></tr>\n'
        "<tr><td>1</td><td></td></tr>\n</table>"
    )


# --- the page put together -----------------------------------------------------------------------


def _markdown(lines, regions=(), tables=None) -> str:  # noqa: ANN001
    return page_markdown(arrange((1000, 1400), lines, list(regions), tables or {}))


def _texts(layout: PageLayout) -> list[list[str]]:
    return [[layout.lines[n].text for n in part.lines] for part in layout.parts]


def test_lines_side_by_side_are_one_row():
    region = Region("text", 0.9, (90, 90, 910, 200))
    lines = [
        _line("11/02/2019", 700, 101, 900, 121),
        _line("Invoice Date", 100, 100, 300, 120),
        _line("Due Date", 100, 140, 300, 160),
        _line("26/02/2019", 700, 142, 900, 162),
    ]
    assert _markdown(lines, [region]) == "Invoice Date 11/02/2019\nDue Date 26/02/2019"


def test_columns_of_text_are_read_one_after_the_other_under_their_title():
    left = [_line(f"L{i}", 100, 200 + 30 * i, 450, 220 + 30 * i) for i in range(10)]
    right = [_line(f"R{i}", 550, 200 + 30 * i, 900, 220 + 30 * i) for i in range(10)]
    title = _line("TITLE", 100, 100, 900, 130)
    regions = [
        Region("text", 0.9, (550, 195, 900, 500)),
        Region("text", 0.9, (100, 195, 450, 500)),
        Region("doc_title", 0.9, (100, 95, 900, 135)),
    ]
    text = _markdown([title, *right, *left], regions)
    assert text.split() == ["TITLE", *[f"L{i}" for i in range(10)], *[f"R{i}" for i in range(10)]]


def test_no_line_is_left_out_when_no_region_holds_it():
    lines = [
        _line("In a region", 100, 100, 500, 120),
        _line("Outside, line 1", 100, 700, 500, 720),
        _line("line 2", 100, 725, 300, 745),
        _line("Far below", 100, 1300, 300, 1320),
    ]
    layout = arrange((1000, 1400), lines, [Region("text", 0.9, (90, 90, 510, 130))], {})
    assert _texts(layout) == [["In a region"], ["Outside, line 1", "line 2"], ["Far below"]]
    assert [part.label for part in layout.parts] == ["text", "", ""]


REGION = Region("table", 0.9, (100, 100, 900, 300))


def _table_page(*extra: SpottedLine) -> PageLayout:
    lines = [
        _line("Item", 110, 110, 200, 130), _line("Sum", 700, 110, 800, 130),
        _line("Rent", 110, 160, 200, 180), _line("250,00", 700, 160, 800, 180),
        _line("Water", 110, 210, 200, 230), _line("250,00", 700, 210, 800, 230),
        _line("Totol", 110, 260, 200, 280),
    ]  # fmt: skip
    cells = {0: parse_table(TABLE)}
    return arrange((1000, 1400), [*lines, *extra], [REGION], cells)


def test_each_cell_has_its_own_line_equal_ones_by_their_place():
    (table,) = _table_page().parts
    assert [(c.text, c.lines) for c in table.cells] == [
        ("Item", [0]), ("Sum", [1]), ("Rent", [2]), ("250,00", [3]), ("Water", [4]),
        ("250,00", [5]), ("Total", [6]),
    ]  # fmt: skip


def test_a_line_the_tables_reading_missed_is_kept_as_text():
    layout = _table_page(
        _line("Paid in cash on 3 May", 400, 285, 890, 299),
        _line("250,00", 700, 235, 800, 250),  # a third one: the table has two
    )
    text = page_markdown(layout)
    assert "Paid in cash on 3 May" in text and text.count("250,00") == 3
    assert text.count("Rent") == 1  # and what it has isn't said twice


def test_a_value_the_tables_reading_missed_does_not_take_a_value_like_it():
    lines = [_line("Fee", 110, 110, 200, 130), _line("200.00", 700, 110, 800, 130),
             _line("100.00", 700, 210, 800, 230), _line("5.00", 700, 260, 800, 280)]  # fmt: skip
    cells = {0: parse_table("<fcel>Fee<fcel>100.00<nl><fcel>Tax<fcel>15.00<nl>")}
    layout = arrange((1000, 1400), lines, [REGION], cells)
    text = page_markdown(layout)
    assert text.count("200.00") == 1 and text.count("100.00") == 1 and text.endswith("5.00")
    assert [c.lines for p in layout.parts for c in p.cells] == [[0], [2], [], []]


@pytest.mark.parametrize(
    ("read", "cell"),
    [("1880.00", "1,880.00"), ("1,880.00", "1880.00"), ("1880,00", "1.880,00"),
     ("1880,00", "1 880,00"), ("1880", "1,880")],
)  # fmt: skip
def test_an_amount_read_without_its_thousands_mark_is_its_cells(read, cell):
    # #227: the cell "1,880.00" was also a paragraph "1880.00" under the table.
    lines = [_line("Deposit", 110, 110, 200, 130), _line(read, 700, 110, 800, 130)]
    cells = {0: parse_table(f"<fcel>Deposit<fcel>{cell}<nl>")}
    layout = arrange((1000, 1400), lines, [REGION], cells)
    assert [p.kind for p in layout.parts] == ["table"]
    assert [c.lines for c in layout.parts[0].cells] == [[0], [1]]


@pytest.mark.parametrize(("read", "cell"), [("18.80", "1,880"), ("1,880", "18.80"),
                                            ("188.00", "1,880.00")])  # fmt: skip
def test_an_amount_with_its_point_elsewhere_is_another_amount(read, cell):
    lines = [_line("Deposit", 110, 110, 200, 130), _line(read, 700, 110, 800, 130)]
    cells = {0: parse_table(f"<fcel>Deposit<fcel>{cell}<nl>")}
    layout = arrange((1000, 1400), lines, [REGION], cells)
    assert [c.lines for p in layout.parts for c in p.cells] == [[0], []]
    assert page_markdown(layout).endswith(f"</table>\n\n{read}")


def test_only_a_line_inside_the_table_is_taken_for_its_cell():
    lines = [
        _line("Deposit", 110, 110, 200, 130), _line("1880.00", 700, 110, 800, 130),
        _line("1880.00", 700, 400, 800, 420),  # under the table: the page says it again
    ]  # fmt: skip
    cells = {0: parse_table("<fcel>Deposit<fcel>1,880.00<nl>")}
    layout = arrange((1000, 1400), lines, [REGION], cells)
    assert [c.lines for p in layout.parts for c in p.cells] == [[0], [1]]
    assert [p.kind for p in layout.parts] == ["table", "text"]
    assert _texts(layout)[1] == ["1880.00"]


def test_a_cell_of_several_lines_with_numbers_has_them_all():
    parts = ["Оплата до 05.01.2026", "100 грн за", "кожен місяць оренди"]
    lines = [_line(t, 110, 110 + 40 * i, 400, 130 + 40 * i) for i, t in enumerate(parts)]
    cells = {0: parse_table(f"<fcel>{' '.join(parts)}<fcel>Так<nl>")}
    (table,) = arrange((1000, 1400), lines, [REGION], cells).parts
    assert sorted(table.cells[0].lines) == [0, 1, 2]


def test_a_text_block_found_inside_a_table_leaves_the_table_its_lines():
    inner = Region("text", 0.95, (105, 105, 300, 135))
    lines = [_line("Item", 110, 110, 200, 130), _line("Sum", 700, 110, 800, 130)]
    layout = arrange((1000, 1400), lines, [inner, REGION], {1: parse_table(TABLE)})
    assert [p.kind for p in layout.parts] == ["table"]


def test_a_row_given_as_one_line_is_the_rows_cells():
    lines = [_line("Item Sum", 110, 110, 800, 130), _line("Rent 250,00", 110, 160, 800, 180)]
    layout = arrange((1000, 1400), lines, [REGION], {0: parse_table(TABLE)})
    assert [p.kind for p in layout.parts] == ["table"]


def test_a_table_that_could_not_be_read_is_its_lines():
    lines = [_line("Rent", 110, 160, 200, 180), _line("250,00", 700, 160, 800, 180)]
    layout = arrange((1000, 1400), lines, [REGION], {})
    assert layout.parts[0].kind == "text" and page_markdown(layout) == "Rent 250,00"


def test_a_picture_stays_a_part_with_nothing_to_read():
    layout = arrange((1000, 1400), [], [Region("seal", 0.9, (700, 1100, 900, 1300))], {})
    assert [p.kind for p in layout.parts] == ["picture"] and page_markdown(layout) == ""


@pytest.mark.parametrize(
    ("name", "size", "region", "words"),
    [
        ("invoice", SIZE, (105, 747, 1398, 1233), ["AMOUNT", "$154.06", "Terms & Conditions"]),
        ("lease", (2482, 3509), (217, 922, 1872, 1202), ["березень 1998", "ДОГОВІР", "Приклад"]),
    ],
)
def test_a_recorded_page_goes_through_cleanups_checks_whole(name, size, region, words):
    """Its table's lines are all its cells', and a cleanup that copies the page is told of
    nothing missing: no tags, no row twice."""
    lines = parse_lines(_recorded(f"{name}-spotting.txt"), size)
    cells = parse_table(_recorded(f"{name}-table.txt"))
    layout = arrange(size, lines, [Region("table", 0.9, region)], {0: cells})
    (table,) = [p for p in layout.parts if p.kind == "table"]
    assert all(c.lines for c in table.cells if c.text)
    assert sorted(n for p in layout.parts for n in p.lines) == list(range(len(lines)))
    raw = page_markdown(layout)
    assert all(raw.count(w) == 1 for w in words)

    rows = [[c.text for c in table.cells if c.row == r] for r in range(table.cells[-1].row + 1)]
    texts = [b for b in raw.split("\n\n") if not b.startswith("<table>")]
    copied = [CleanBlock(type="paragraph", text=t) for t in texts]
    page = CleanedPage(blocks=[*copied, CleanBlock(type="table", rows=rows)])
    assert restore_missing_lines(page, raw) == page


# --- reading a page ------------------------------------------------------------------------------


def _reply(text: str, *, finish: str = "stop", tokens: list[tuple[str, float]] | None = None):  # noqa: ANN202
    choice = {"message": {"content": text}, "finish_reason": finish}
    if tokens is not None:
        content = [{"token": t, "logprob": p} for t, p in tokens]
        choice["logprobs"] = {"content": content}
    usage = {"prompt_tokens": 100, "completion_tokens": 10}
    return httpx2.Response(200, json={"choices": [choice], "usage": usage})


def _read(tmp_path: Path, replies: dict, regions, settings=SETTINGS):  # noqa: ANN001, ANN202
    """Read one page; `replies` by prompt. Returns the reading and the prompts asked, in turn."""
    page = tmp_path / "p001.png"
    Image.new("L", (1000, 1400), 255).save(page)
    asked: list[str] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(0)
        prompt = json.loads(request.content)["messages"][0]["content"][1]["text"]
        asked.append(prompt)
        return replies[prompt]

    async def go():  # noqa: ANN202
        transport = httpx2.MockTransport(handler)
        async with httpx2.AsyncClient(base_url="http://ocr", transport=transport) as client:
            return await read_page(client, page, settings, regions)

    return asyncio.run(go()), asked


SPOTTED = "\n".join(
    [_spot("LEASE", 100, 20, 500, 40), _spot("Item", 110, 80, 200, 90),
     _spot("Sum", 700, 80, 800, 90), _spot("Rent", 110, 110, 200, 125),
     _spot("250,00", 700, 110, 800, 125)]
)  # fmt: skip


def test_a_page_with_a_table_is_read_with_its_places(tmp_path):
    replies = {
        "Spotting:": _reply(SPOTTED + "</s>", tokens=[("LEASE", -4.0), ("<|LOC_100|>", -0.1),
                                                      ("Item", -0.2), ("</s>", 0.0)]),
        "Table Recognition:": _reply(TABLE, tokens=[("<fcel>", 0.0), ("Item", -0.3)]),
    }  # fmt: skip
    page, asked = _read(tmp_path, replies, [REGION])

    assert asked == ["Spotting:", "Table Recognition:"]
    assert page.text.startswith("LEASE\n\n<table>\n<tr><td>Item</td><td>Sum</td></tr>")
    layout = PageLayout.model_validate(page.layout)
    assert layout.size == (1000, 1400) and [p.kind for p in layout.parts] == ["text", "table"]
    assert (page.prompt_tokens, page.completion_tokens, page.cut_off) == (200, 20, False)
    # Words end where a place or a cell's mark was, and no mark is a word.
    assert [t for t, _ in page.tokens] == ["LEASE", "\n", "Item", "\n", "Item", "\n"]


@pytest.mark.parametrize(
    "spotted",
    [
        _reply(SPOTTED, finish="length"),
        _reply("LEASE\nItem Sum"),
        _reply("</s>"),
        httpx2.Response(400, json={"error": {"message": "too big"}}),
    ],
    ids=["cut-off", "no-places", "empty", "refused"],
)
def test_a_page_whose_places_cannot_be_used_is_read_the_plain_way(tmp_path, spotted):
    replies = {"Spotting:": spotted, "OCR:": _reply("# LEASE</s>")}
    page, asked = _read(tmp_path, replies, [REGION])
    assert asked == ["Spotting:", "OCR:"]
    assert (page.text, page.layout) == ("# LEASE", None)


@pytest.mark.parametrize(
    ("regions", "settings"),
    [(None, SETTINGS), ([REGION], OcrSettings(prompt="OCR:", max_side=2048))],
)
def test_without_the_layout_model_or_the_prompts_a_page_is_read_as_before(
    tmp_path, regions, settings
):
    page, asked = _read(tmp_path, {"OCR:": _reply("# LEASE")}, regions, settings)
    assert asked == ["OCR:"] and page.layout is None


@pytest.mark.parametrize("table", [_reply(TABLE, finish="length"), httpx2.Response(500)])
def test_a_table_that_was_not_read_keeps_its_lines(tmp_path, table):
    replies = {"Spotting:": _reply(SPOTTED), "Table Recognition:": table}
    page, _ = _read(tmp_path, replies, [REGION])
    assert page.text == "LEASE\n\nItem Sum\nRent 250,00"
