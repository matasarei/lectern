from __future__ import annotations

import pytest

from lectern.documents.document import render_markdown
from lectern.modules.ocr.assemble import PageInput, assemble
from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage
from lectern.modules.ocr.doubts import ASK_CONFIDENCE, ASK_PER_PAGE, shaky_words
from lectern.modules.ocr.review import Decision, apply_decisions


def _page(n: int, *blocks: CleanBlock, doubts=(), note: str = "", unsure=(), shaky=()) -> PageInput:  # noqa: ANN001, E501
    return PageInput(
        n=n,
        image=f"pages/p{n:03d}.png",
        size=(2480, 3508),
        note=note,
        unsure=list(unsure),
        shaky=list(shaky),
        cleaned=CleanedPage(blocks=list(blocks), doubts=list(doubts)),
    )


def para(text: str) -> CleanBlock:
    return CleanBlock(type="paragraph", text=text)


def heading(text: str) -> CleanBlock:
    return CleanBlock(type="heading", level=2, text=text)


def table(*rows: list[str]) -> CleanBlock:
    return CleanBlock(type="table", rows=[list(r) for r in rows])


HEADER = para("Договір оренди № 7 від 1998 р.")


def test_blocks_get_page_ids_and_cleanups_doubts_take_their_place():
    doc = assemble(
        "Lease",
        "lease.pdf",
        [
            _page(
                3,
                CleanBlock(type="heading", level=2, text="3. Орендна плата"),
                para("Оплата не пізніше 1? числа."),
                doubts=[CleanDoubt(block=1, raw="1?", candidates=["10", "15"], reason="smudged")],
            ),
        ],
    )

    heading, paragraph = doc.blocks
    assert (heading.id, heading.level, paragraph.id) == ("b3.1", 2, "b3.2")
    assert paragraph.text == "Оплата не пізніше {d3.1} числа."
    assert paragraph.doubts[0].candidates == ["10", "15"] and paragraph.bbox is None
    assert "⟦1? | open | 10 · 15⟧" in render_markdown(doc)


def test_running_headers_and_page_numbers_are_dropped():
    pages = [
        _page(n, HEADER, para(f"Текст сторінки {n}."), para(f"стор. {n} з 3")) for n in (1, 2, 3)
    ]
    doc = assemble("Lease", "lease.pdf", pages)
    assert [b.text for b in doc.blocks] == [
        "Текст сторінки 1.",
        "Текст сторінки 2.",
        "Текст сторінки 3.",
    ]
    assert doc.pages[1].blocks == ["b2.2"]  # ids kept from cleanup's order


def test_a_running_header_merged_into_a_heading_is_taken_off_it():
    """M4 pages 4, 7 and 10: cleanup put the header and the section's heading in one block."""
    header = para("Договір оренди № 17/2026")
    pages = [_page(n, header, para(f"Текст сторінки {n}.")) for n in (1, 2, 3)]
    pages.append(_page(4, para("Договір оренди № 17/2026\n4. Розділ 4"), para("Текст сторінки 4.")))
    # The header's words as a page's last line: a header, not a footer, so they stay there.
    pages.append(_page(5, para("Підписи сторін\nДоговір оренди № 17/2026")))
    doc = assemble("Lease", "lease.pdf", pages)
    texts = [b.text for b in doc.blocks]
    assert "4. Розділ 4" in texts and "Підписи сторін\nДоговір оренди № 17/2026" in texts
    assert not any(t.startswith("Договір оренди") for t in texts)


def test_sections_numbered_in_turn_at_the_top_of_pages_stay():
    """On main since before the M4 re-run: "4. Розділ 4", "5. Розділ 5" and "6. Розділ 6" are
    alike once digits are set aside, and went as a running header."""
    pages = [_page(n, heading(f"{n}. Розділ {n}"), para(f"Текст {n}.")) for n in (4, 5, 6, 7)]
    texts = [b.text for b in assemble("Lease", "lease.pdf", pages).blocks]
    assert [t for t in texts if "Розділ" in t] == [f"{n}. Розділ {n}" for n in (4, 5, 6, 7)]


def test_a_numbered_heading_with_more_lines_keeps_its_first():
    pages = [_page(n, heading(f"{n}. Розділ {n}"), para(f"Текст {n}.")) for n in (1, 2, 3)]
    pages.append(_page(4, heading("4. Розділ 4\nОплата"), para("Текст 4.")))
    texts = [b.text for b in assemble("Lease", "lease.pdf", pages).blocks]
    assert "4. Розділ 4\nОплата" in texts


def test_a_header_merged_into_numbered_headings_goes_and_the_headings_stay():
    """Both at once, as the lease's pages have them: the header's line is a running line, and
    the numbered line under it isn't."""
    header = para("Договір оренди № 17/2026")
    pages = [_page(n, header, heading(f"{n}. Розділ {n}"), para(f"Текст {n}.")) for n in (1, 2, 3)]
    pages += [
        _page(n, heading(f"Договір оренди № 17/2026\n{n}. Розділ {n}"), para(f"Текст {n}."))
        for n in (4, 5, 6)
    ]
    texts = [b.text for b in assemble("Lease", "lease.pdf", pages).blocks]
    assert [t for t in texts if "Розділ" in t] == [f"{n}. Розділ {n}" for n in range(1, 7)]
    assert not any("Договір оренди" in t for t in texts)


def test_a_numbered_heading_typed_as_a_paragraph_on_some_pages_stays():
    """Cleanup doesn't type a page's heading the same way every time (the M4 re-run did both).
    A leftover line can be removed in the review; a lost one can't be noticed."""
    pages = [_page(n, heading(f"{n}. Розділ {n}"), para(f"Текст {n}.")) for n in (1, 2)]
    pages += [_page(n, para(f"{n}. Розділ {n}"), para(f"Текст {n}.")) for n in (3, 4)]
    texts = [b.text for b in assemble("Lease", "lease.pdf", pages).blocks]
    assert [t for t in texts if "Розділ" in t] == [f"{n}. Розділ {n}" for n in (1, 2, 3, 4)]


def test_a_heading_repeated_word_for_word_is_still_a_running_header():
    pages = [_page(n, heading("Договір оренди № 17/2026"), para(f"Текст {n}.")) for n in (1, 2, 3)]
    texts = [b.text for b in assemble("Lease", "lease.pdf", pages).blocks]
    assert texts == ["Текст 1.", "Текст 2.", "Текст 3."]


def test_a_paragraph_numbered_page_by_page_is_still_a_running_line():
    pages = [_page(n, para(f"Договір, аркуш {n}"), para(f"Текст {n}.")) for n in (1, 2, 3)]
    texts = [b.text for b in assemble("Lease", "lease.pdf", pages).blocks]
    assert texts == ["Текст 1.", "Текст 2.", "Текст 3."]


def test_a_merged_header_and_heading_alike_on_many_pages_loses_only_the_header():
    """The M4 re-run: the header and the section's heading came back as one block on pages 4,
    7, 10 and 11, alike once digits are set aside, so the block itself looked like a running
    line and went whole, heading and all."""
    header = para("Договір оренди № 17/2026")
    pages = [_page(n, header, para(f"Текст сторінки {n}.")) for n in (1, 2, 3)]
    pages += [
        _page(n, para(f"Договір оренди № 17/2026\n{n}. Розділі {n}"), para(f"Текст {n}."))
        for n in (4, 7, 10, 11)
    ]
    texts = [b.text for b in assemble("Lease", "lease.pdf", pages).blocks]
    assert [t for t in texts if "Розділі" in t] == [f"{n}. Розділі {n}" for n in (4, 7, 10, 11)]
    assert not any("Договір оренди" in t for t in texts)


def test_a_word_hyphenated_across_a_page_break_is_joined_and_the_block_spans_both_pages():
    doc = assemble(
        "Lease",
        "lease.pdf",
        [
            _page(3, para("У разі прострочення платежу нараховується пе-")),
            _page(4, para("ня у розмірі 0,5%."), para("4. Строк дії.")),
        ],
    )

    joined = doc.blocks[0]
    assert joined.text == "У разі прострочення платежу нараховується пеня у розмірі 0,5%."
    assert (joined.id, joined.pages) == ("b3.1", [3, 4])
    assert doc.pages[1].blocks == ["b4.2", "b3.1"]
    assert "{#b3.1 p=3→4}" in render_markdown(doc)


def test_a_sentence_ending_on_a_page_isnt_joined_to_the_next():
    doc = assemble("L", "l.pdf", [_page(1, para("Кінець речення.")), _page(2, para("далі текст"))])
    assert len(doc.blocks) == 2


def test_a_table_continued_on_the_next_page_is_merged_unless_a_note_says_not_to():
    first = _page(3, table(["Період", "Сума"], ["березень", "250,00"]))
    second = _page(4, table(["Період", "Сума"], ["квітень", "250,00"]), para("Разом."))

    merged = assemble("L", "l.pdf", [first, second])
    assert merged.blocks[0].rows == [
        ["Період", "Сума"],
        ["березень", "250,00"],
        ["квітень", "250,00"],
    ]
    assert merged.blocks[0].pages == [3, 4]

    kept_apart = assemble(
        "L",
        "l.pdf",
        [first, _page(4, *second.cleaned.blocks, note="Don't merge this table with page 3.")],
    )
    assert [b.type for b in kept_apart.blocks] == ["table", "table", "paragraph"]


def test_an_unsure_ocr_word_left_in_the_text_becomes_a_doubt_after_cleanups_own():
    doc = assemble(
        "L",
        "l.pdf",
        [
            _page(
                2,
                para("Сума 250,00 грн, строк 1? днів."),
                table(["Сума"], ["250,00"]),
                doubts=[CleanDoubt(block=0, raw="1?", candidates=["10"])],
                unsure=["250,00", "Хрещатик"],
            ),
        ],
    )

    text, cells = doc.blocks
    assert text.text == "Сума {d2.2} грн, строк {d2.1} днів."
    assert [(d.id, d.source) for d in text.doubts] == [("d2.1", "clean"), ("d2.2", "ocr")]
    assert cells.rows[1] == ["{d2.3}"]


def test_an_unsure_ocr_word_cleanup_already_doubted_isnt_doubted_twice():
    doc = assemble(
        "L",
        "l.pdf",
        [_page(1, para("UNIT PRICE, UNIT COST"), doubts=[CleanDoubt(block=0, raw="UNIT")],
               unsure=["UNIT"])],
    )  # fmt: skip
    (block,) = doc.blocks
    assert block.text == "{d1.1} PRICE, UNIT COST"
    assert [d.source for d in block.doubts] == ["clean"]


def test_a_page_that_failed_cleanup_is_a_placeholder_and_the_rest_is_assembled():
    failed = PageInput(n=2, image="pages/p002.png", size=(10, 10), failed="the reply wasn't valid")
    doc = assemble("L", "l.pdf", [_page(1, para("Перша.")), failed, _page(3, para("Третя."))])

    assert [b.id for b in doc.blocks] == ["b1.1", "b3.1"]
    assert doc.pages[1].failed == "the reply wasn't valid"
    assert "[Page 2 wasn't cleaned: the reply wasn't valid]" in render_markdown(doc)


def test_another_page_cleaned_again_keeps_this_pages_ids():
    one = _page(1, para("Один {x}."), para("Два."), doubts=[CleanDoubt(block=1, raw="Два")])
    before = assemble("L", "l.pdf", [one, _page(2, para("Три."))])
    after = assemble(
        "L",
        "l.pdf",
        [one, _page(2, para("Нове."), para("Ще."), doubts=[CleanDoubt(block=0, raw="Нове")])],
    )

    assert [b.id for b in before.blocks[:2]] == [b.id for b in after.blocks[:2]] == ["b1.1", "b1.2"]
    assert before.blocks[1].doubts[0].id == after.blocks[1].doubts[0].id == "d1.1"


def test_two_pages_that_start_alike_keep_their_lines():
    doc = assemble("L", "l.pdf", [_page(n, HEADER, para(f"Текст {n}.")) for n in (1, 2)])
    assert [b.text for b in doc.blocks][0] == HEADER.text  # two pages aren't a running header


def test_a_long_repeated_paragraph_is_never_taken_for_a_running_line():
    long = para("Орендар зобов'язаний сплачувати орендну плату вчасно. " * 3)
    ends = {1: "Перший розділ.", 2: "Другий розділ.", 3: "Третій розділ."}
    doc = assemble("L", "l.pdf", [_page(n, long, para(ends[n])) for n in (1, 2, 3)])
    assert len(doc.blocks) == 6


def test_a_page_never_loses_its_only_block_to_a_running_line():
    doc = assemble("L", "l.pdf", [_page(n, para(f"Форма {n} заповнена.")) for n in (1, 2, 3)])
    assert [b.id for b in doc.blocks] == ["b1.1", "b2.1", "b3.1"]


def test_a_table_given_as_text_is_read_into_rows_and_still_merges_across_pages():
    first = _page(
        1, CleanBlock(type="table", text="Період        Сума, грн\nберезень 1998   250,00")
    )
    second = _page(
        2, CleanBlock(type="table", text="| Період | Сума, грн |\n|---|---|\n| Разом | 750,00 |")
    )

    (table,) = assemble("L", "l.pdf", [first, second]).blocks
    assert table.rows == [["Період", "Сума, грн"], ["березень 1998", "250,00"], ["Разом", "750,00"]]
    assert table.pages == [1, 2]


def test_a_page_number_the_model_called_a_signature_is_dropped_and_the_break_joins():
    doc = assemble(
        "L",
        "l.pdf",
        [
            _page(
                2,
                para("пеню у розмірі 0,5% від суми заборго-"),
                CleanBlock(type="signature", text="стор. 2 з 3"),
            ),
            _page(
                3, CleanBlock(type="stamp", text="- 3 -"), para("ваності, включно з днем оплати.")
            ),
        ],
    )
    (block,) = doc.blocks
    assert block.text == "пеню у розмірі 0,5% від суми заборгованості, включно з днем оплати."
    assert block.pages == [2, 3]


def figure(text: str = "", label: str | None = None) -> CleanBlock:
    return CleanBlock(type="figure", text=text, label=label)


@pytest.mark.parametrize(
    "number",
    [
        figure("8"),  # the 4B, on the lease
        figure("12", "page_number"),
        figure("page_number_1"),
        figure(label="Page number"),  # the 9B, on the lease
        figure(label="page_number"),
        figure(label="page no."),
        figure(label="Номер сторінки"),
        CleanBlock(type="stamp", label="page_number"),
    ],
)
@pytest.mark.parametrize("at_top", [True, False])
def test_a_page_number_the_model_called_an_image_is_dropped(number, at_top):
    blocks = (number, para("Текст.")) if at_top else (para("Текст."), number)
    doc = assemble("L", "l.pdf", [_page(8, *blocks)])
    assert [b.text for b in doc.blocks] == ["Текст."]
    assert doc.pages[0].blocks == [doc.blocks[0].id]
    assert "[Image" not in render_markdown(doc)


def test_a_page_number_image_gone_leaves_the_other_blocks_ids():
    doc = assemble("L", "l.pdf", [_page(8, figure("8"), para("Один."), para("Два."))])
    assert [b.id for b in doc.blocks] == ["b8.2", "b8.3"]


@pytest.mark.parametrize(
    "real",
    [
        figure(label="Color Bars"),
        figure("Logo", "Figure"),
        figure(label="12 pt: OCR CHECK"),
        figure(),
        figure(label="Page 3 of the plan: floor"),
    ],
)
def test_a_real_image_at_a_pages_edge_stays(real):
    doc = assemble("L", "l.pdf", [_page(8, para("Текст."), real)])
    assert doc.blocks[-1].type == "figure"
    assert len(doc.blocks) == 2


def test_an_image_labelled_page_number_in_the_middle_of_a_page_stays():
    doc = assemble(
        "L", "l.pdf", [_page(8, para("Один."), figure(label="Page number"), para("Два."))]
    )
    assert [b.type for b in doc.blocks] == ["paragraph", "figure", "paragraph"]


def test_a_page_number_called_an_image_doesnt_stop_a_word_joining_across_the_break():
    doc = assemble(
        "L",
        "l.pdf",
        [
            _page(2, para("пеню у розмірі 0,5% від суми заборго-"), figure(label="Page number")),
            _page(3, figure("3"), para("ваності, включно з днем оплати.")),
        ],
    )
    (block,) = doc.blocks
    assert block.text == "пеню у розмірі 0,5% від суми заборгованості, включно з днем оплати."


MONTHS = (["Місяць", "Сума, грн"], ["Січень", "18 500,00"])


def test_a_pages_own_number_as_a_tables_last_row_goes():
    """Seen on the lease with the 4B: the page's number in the table's text, so a last row."""
    (block,) = assemble("L", "l.pdf", [_page(12, table(*MONTHS, ["12"]))]).blocks
    assert block.rows == [list(row) for row in MONTHS]


def test_a_pages_own_number_goes_from_a_last_row_with_empty_cells_too():
    (block,) = assemble("L", "l.pdf", [_page(12, table(*MONTHS, ["", " 12 "]))]).blocks
    assert block.rows == [list(row) for row in MONTHS]


@pytest.mark.parametrize(
    "blocks",
    [
        pytest.param([table(*MONTHS, ["11"])], id="not this page's number"),
        pytest.param([table(*MONTHS, ["12"]), para("Текст.")], id="not the page's last block"),
        pytest.param([table(["Сума"], ["18"], ["12"])], id="one column"),
        pytest.param([table(*MONTHS, ["12", "18 500,00"])], id="a second filled cell"),
        pytest.param([table(["12", ""])], id="the only row"),
    ],
)
def test_a_tables_last_row_stays_unless_its_only_the_pages_number(blocks):
    doc = assemble("L", "l.pdf", [_page(12, *blocks)])
    assert doc.blocks[0].rows == blocks[0].rows


def test_a_table_continuing_on_the_next_page_merges_without_the_number_row():
    doc = assemble(
        "L",
        "l.pdf",
        [
            _page(12, table(*MONTHS, ["12"])),
            _page(13, table(["Лютий", "18 500,00"], ["13"])),
        ],
    )
    (block,) = doc.blocks
    assert block.rows == [*[list(row) for row in MONTHS], ["Лютий", "18 500,00"]]


def test_a_question_in_a_table_given_as_text_and_rows_is_marked_in_its_cell():
    """Seen on a real invoice: cleanup gave the table both as text and as rows. The table is
    shown from its rows, so a question marked only in its text would vanish."""
    both = CleanBlock(type="table", text="Rate\n100.00", rows=[["Rate"], ["100.00"]])
    doc = assemble("L", "l.pdf", [_page(5, both, doubts=[CleanDoubt(block=0, raw="100.00")])])

    (block,) = doc.blocks
    assert block.rows == [["Rate"], ["{d5.1}"]]
    assert "| ⟦100.00 \\| open⟧ |" in render_markdown(doc)  # in its cell, | escaped


def _amid(n: int, *blocks: CleanBlock, **kw) -> PageInput:  # noqa: ANN003
    """A page's blocks between text of its own: not at an edge, where a repeat is a header."""
    return _page(n, para(f"Початок {'а' * n}."), *blocks, para(f"Кінець {'б' * n}."), **kw)


def _lines(*texts: str) -> list[PageInput]:
    return [_amid(n, para(text)) for n, text in enumerate(texts, start=1)]


def _asked(doc) -> list[str]:  # noqa: ANN001
    return [d.raw for b in doc.blocks for d in b.doubts]


MISREAD_ON = {3, 4, 7, 10, 11}


def _lease() -> list[PageInput]:
    """The M4 lease's headings: "Розділ" on the scan, "Розділі" as read on five pages (#158)."""
    words = {n: "Розділі" if n in MISREAD_ON else "Розділ" for n in range(1, 13)}
    return [_amid(n, heading(f"{n}. {word} {n}")) for n, word in words.items()]


def test_a_repeated_line_one_letter_off_the_commoner_ones_is_questioned():
    doc = assemble("L", "l.pdf", _lease())

    doubted = {b.page: b for b in doc.blocks if b.doubts}
    assert set(doubted) == MISREAD_ON
    block = doubted[3]
    assert block.text == "3. {d3.1} 3"
    doubt = block.doubts[0]
    assert (doubt.raw, doubt.candidates, doubt.source) == ("Розділі", ["Розділ"], "repeat")
    assert "Розділ" in doubt.reason


def test_accepting_a_repeated_lines_question_changes_that_line_only():
    doc = assemble("L", "l.pdf", _lease())
    answer = Decision(page=3, doubt_id="d3.1", raw="Розділі", value="Розділ", action="accept")

    answered, unplaced = apply_decisions(doc, [answer])

    assert unplaced == []
    assert {d.id: d.status for b in answered.blocks for d in b.doubts} == {
        "d3.1": "resolved", "d4.1": "open", "d7.1": "open", "d10.1": "open", "d11.1": "open",
    }  # fmt: skip
    text = render_markdown(answered)
    assert "3. Розділ 3" in text
    assert "3. Розділі 3" not in text
    assert "⟦Розділі | open | Розділ⟧ 4" in text


def test_an_answer_stays_when_the_pages_other_questions_move():
    """Cleaned again with a question of its own, d3.1 is that one: the answer follows the text."""
    answer = Decision(page=3, doubt_id="d3.1", raw="Розділі", value="Розділ", action="accept")
    pages = _lease()
    pages[2] = _amid(3, para("Сума 1? грн."), heading("3. Розділі 3"),
                     doubts=[CleanDoubt(block=1, raw="1?", candidates=["10"])])  # fmt: skip

    answered, unplaced = apply_decisions(assemble("L", "l.pdf", pages), [answer])

    assert unplaced == []
    by_raw = {d.raw: d for b in answered.blocks for d in b.doubts if b.page == 3}
    assert (by_raw["Розділі"].id, by_raw["Розділі"].status) == ("d3.2", "resolved")
    assert by_raw["1?"].status == "open"


@pytest.mark.parametrize(
    "pages",
    [
        pytest.param(_lines("1. Розділі 1", "2. Розділ 2", "3. Розділ 3"), id="commoner-under-3"),
        pytest.param(
            _lines("1. Розділі 1", "2. Розділі 2", "3. Розділ 3", "4. Розділ 4"), id="a-tie"
        ),
        pytest.param(
            _lines("1. розділ 1", "2. Розділ 2", "3. Розділ 3", "4. Розділ 4"), id="case-only"
        ),
        pytest.param(_lines("1. Том 1", "2. Тім 2", "3. Тім 3", "4. Тім 4"), id="short-word"),
        pytest.param(
            _lines("Розділі один", "Розділ два", "Розділ два", "Розділ два"), id="no-digit"
        ),
        pytest.param(
            _lines(
                "1. Глава Розділі 1",
                "2. Частина Розділ 2",
                "3. Частина Розділ 3",
                "4. Частина Розділ 4",
            ),  # fmt: skip
            id="two-words-differ",
        ),
        pytest.param(
            _lines("1. Розділили 1", "2. Розділ 2", "3. Розділ 3", "4. Розділ 4"), id="two-letters"
        ),
        pytest.param(
            _lines("1. Розділі1", "2. Розділ2", "3. Розділ3", "4. Розділ4"), id="digits-on-the-word"
        ),
        pytest.param(
            [
                _amid(n, para(f"{n}. Розділ {n} " + "і довгий текст далі " * 3 + word))
                for n, word in enumerate(["а", "а", "а", "а"], start=1)
            ]
            + [_amid(5, para("5. Розділі 5 " + "і довгий текст далі " * 3 + "а"))],
            id="a-long-line",
        ),  # fmt: skip
        pytest.param(
            [
                _amid(1, table(["1", "Розділі"])),
                _amid(2, table(["2", "Розділ"])),
                _amid(3, table(["3", "Розділ"])),
                _amid(4, table(["4", "Розділ"])),
            ],
            id="a-table",
        ),  # fmt: skip
    ],
)
def test_lines_that_arent_a_one_letter_repeat_ask_nothing(pages: list[PageInput]):
    assert _asked(assemble("L", "l.pdf", pages)) == []


def test_a_word_on_an_already_questioned_line_isnt_asked_again():
    pages = _lease()
    asked = CleanDoubt(block=1, raw="Розділі", candidates=["Розділ"])
    pages[2] = _amid(3, heading("3. Розділі 3"), doubts=[asked])

    doc = assemble("L", "l.pdf", pages)

    on_page_3 = [d for b in doc.blocks if b.page == 3 for d in b.doubts]
    assert [(d.id, d.source) for d in on_page_3] == [("d3.1", "clean")]


def test_the_question_goes_on_that_line_though_the_block_has_the_word_earlier():
    pages = _lease()
    pages[2] = _amid(3, para("Розділі цього договору діють.\n3. Розділі 3"))

    doc = assemble("L", "l.pdf", pages)

    block = next(b for b in doc.blocks if b.page == 3 and b.doubts)
    assert block.text == "Розділі цього договору діють.\n3. {d3.1} 3"


def test_earlier_doubts_on_the_page_keep_their_ids():
    pages = _lease()
    pages[2] = _amid(3, para("Сума 1? грн, Хрещатик."), heading("3. Розділі 3"),
                     doubts=[CleanDoubt(block=1, raw="1?", candidates=["10"])],
                     unsure=["Хрещатик"])  # fmt: skip

    doc = assemble("L", "l.pdf", pages)

    on_page_3 = {d.id: d.source for b in doc.blocks if b.page == 3 for d in b.doubts}
    assert on_page_3 == {"d3.1": "clean", "d3.2": "ocr", "d3.3": "repeat"}


# --- #226: smudged words, as PaddleOCR-VL read the smudged lease page -----------------------


def _read(text: str, **low: float) -> list[tuple[str, float]]:
    """The OCR model's tokens for `text`, a word each: every word sure but those in `low`."""
    words = text.split(" ")
    return [(("" if i == 0 else " ") + w, low.get(w, -0.01)) for i, w in enumerate(words)]


def _questions(reading: list[tuple[str, float]], *blocks: CleanBlock, doubts=()) -> list:  # noqa: ANN001
    doc = assemble(
        "Lease", "lease.pdf", [_page(1, *blocks, doubts=doubts, shaky=shaky_words(reading))]
    )
    return [(d.raw, d.source) for b in doc.blocks for d in b.doubts], doc


NO_MORE = "3.1. The Tenant uses the flat as a home, for the more than 3 people."


def test_a_smudged_no_read_as_the_is_asked_about_where_it_was_read():
    reading = _read(NO_MORE)
    reading[10] = (" the", -1.31)  # "for the more": the second "the"; "uses the flat" was sure
    asked, doc = _questions(reading, para(NO_MORE))
    assert asked == [("the", "ocr")]
    assert (
        doc.blocks[0].text
        == "3.1. The Tenant uses the flat as a home, for {d1.1} more than 3 people."
    )


def test_a_word_beside_a_lost_one_is_asked_about():
    """ "60 days' written notice" read as "days' written notice": the 60 left no word to ask
    about, but the word after it was less sure, and its question says to look beside it."""
    line = "1.2. Either side may end it with days' written notice."
    asked, doc = _questions(_read(line, **{"days'": -0.91}), para(line))
    assert asked == [("days", "ocr")]
    assert "beside it" in doc.blocks[0].doubts[0].reason


def test_a_picture_symbol_read_for_a_word_is_asked_about_however_sure_the_model_was():
    line = "2.1. The rent is paid monthly, no later than the 🚗 day of the month,"
    for sureness in (-1.12, -0.01):
        asked, doc = _questions(_read(line, **{"🚗": sureness}), para(line))
        assert asked == [("🚗", "ocr")]
        assert doc.blocks[0].doubts[0].candidates == []
    no_logprobs = assemble("L", "l.pdf", [_page(1, para(line))])  # a runner without them
    assert [d.raw for d in no_logprobs.blocks[0].doubts] == ["🚗"]


def test_a_smudged_name_misread_is_asked_about():
    line = "This agreement is made between Hohoe, Lettings Ltd. (the Landlord) and"
    asked, _ = _questions(_read(line, **{"Hohoe,": -2.38}), para(line))
    assert asked == [("Hohoe", "ocr")]
    line = "Eleanor Whitefield (the Tenant) for the flat at 27 Oak Street, second floor."
    asked, _ = _questions(_read(line, Whitefield=-0.94), para(line))
    assert asked == [("Whitefield", "ocr")]


def test_a_page_gets_at_most_a_few_shaky_questions_the_least_sure_first():
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
    line = " ".join(words)
    sureness = dict(zip(words, (-0.85, -2.0, -1.0, -1.5, -0.9, -2.5), strict=True))
    asked, _ = _questions(_read(line, **sureness), para(line))
    assert len(asked) == ASK_PER_PAGE
    assert [w for w, _ in asked] == ["foxtrot", "bravo", "delta", "charlie", "echo"][:ASK_PER_PAGE]


def test_a_clean_page_and_a_word_cleanup_changed_or_asked_about_get_no_shaky_question():
    line = "The rent is paid monthly, no later than the 10th day of the month."
    sure = _read(line, The=ASK_CONFIDENCE + 0.05, month=-0.6)
    assert _questions(sure, para(line))[0] == []
    smudged = _read("Eleanor Whitefield (the Tenant)", Whitefield=-0.94)
    assert (
        _questions(smudged, para("Eleanor Whitfield (the Tenant)"))[0] == []
    )  # cleanup changed it
    asked, _ = _questions(
        smudged, para("Eleanor Whitefield (the Tenant)"),
        doubts=[CleanDoubt(block=0, raw="Whitefield", candidates=["Whitfield"])],
    )  # fmt: skip
    assert asked == [("Whitefield", "clean")]


def test_shaky_and_symbol_questions_come_after_the_others_so_their_ids_dont_move():
    line = "Сума 250,00 грн за 🚗 місяць, строк 1? днів."
    page = _page(
        2, para(line), doubts=[CleanDoubt(block=0, raw="1?", candidates=["10"])],
        unsure=["250,00"], shaky=shaky_words(_read(line, **{"місяць,": -1.2})),
    )  # fmt: skip
    (block,) = assemble("L", "l.pdf", [page]).blocks
    assert [(d.id, d.raw) for d in block.doubts] == [
        ("d2.1", "1?"), ("d2.2", "250,00"), ("d2.3", "🚗"), ("d2.4", "місяць"),
    ]  # fmt: skip


def test_a_shaky_word_goes_where_both_its_neighbours_are_on_the_page_not_where_one_is():
    """The real page: "for the flat" in the first paragraph has "for" before "the" too."""
    first = "Eleanor Whitfield (the Tenant) for the flat at 27 Oak Street, second floor."
    reading = _read(first + " " + NO_MORE)
    at = [w for w, _ in reading].index(" the", len(first.split(" ")) + 9)  # in "for the more"
    reading[at] = (" the", -1.31)
    asked, doc = _questions(reading, para(first), para(NO_MORE))
    assert asked == [("the", "ocr")]
    assert doc.blocks[0].text == first
    assert "for {d1.1} more" in doc.blocks[1].text


# The saved lease-w6.2 page, as its cleanup wrote it, and the shaky "the" read in "for the more".
AGREEMENT = (
    "This agreement is made between Hohoe, Lettings Ltd. (the Landlord) and Eleanor "
    "Whitefield, the Tenant) for the flat at 27 Oak Street, second floor."
)


def _w62(*, third: str, more: float = -1.31, flat: float | None = None) -> PageInput:
    """Page 1 of lease-w6.2, cleanup having written `third` for "3.1. … for the more …"; the
    "the" in "for the more" read at `more`, and the one in "for the flat" at `flat` if given."""
    reading = _read(AGREEMENT + " " + NO_MORE)
    words = [w for w, _ in reading]
    in_flat = words.index(" the", words.index(" for"))
    in_more = words.index(" the", len(AGREEMENT.split(" ")) + 9)
    reading[in_more] = (" the", more)
    if flat is not None:
        reading[in_flat] = (" the", flat)
    return _page(1, para(AGREEMENT), para(third), shaky=shaky_words(reading))


def test_a_shaky_word_cleanup_corrected_gets_no_question_anywhere_on_the_page():
    """Cleanup put "no" back: the "the" left in "for the flat" has "for" before it as well, but
    it isn't the word that was read unsure."""
    corrected = NO_MORE.replace("for the more", "for no more")
    doc = assemble("Lease", "lease.pdf", [_w62(third=corrected)])
    assert [d.raw for b in doc.blocks for d in b.doubts] == []
    assert [b.text for b in doc.blocks] == [AGREEMENT, corrected]


def test_an_answer_to_a_shaky_question_never_lands_on_another_place_when_the_page_changes(
    monkeypatch,
):
    """Answered "the" -> "no"; then cleanup wrote "no" itself, and with the limit at one a
    page another "the" takes the question's place, id, page and text alike. The answer
    belonged to the place, so it stays unplaced and "for the flat" stays as it is."""
    from lectern.modules.ocr import assemble as assembly

    monkeypatch.setattr(assembly, "ASK_PER_PAGE", 1)
    first = assemble("Lease", "lease.pdf", [_w62(third=NO_MORE, flat=-0.9)])
    (doubt,) = [d for b in first.blocks for d in b.doubts]
    assert (doubt.id, doubt.raw) == ("d1.1", "the") and "for {d1.1} more" in first.blocks[1].text
    answer = _answer(first, "d1.1", "no")

    corrected = NO_MORE.replace("for the more", "for no more")
    again = assemble("Lease", "lease.pdf", [_w62(third=corrected, flat=-0.9)])
    (moved,) = [d for b in again.blocks for d in b.doubts]
    assert (moved.id, moved.raw) == ("d1.1", "the")  # the same id, page and text, elsewhere
    applied, unplaced = apply_decisions(again, [answer])
    assert unplaced == [answer]
    assert render_markdown(applied).count("for no flat") == 0
    assert applied.blocks[0].doubts[0].status == "open"


def test_an_answer_saved_before_p0013_still_applies_but_not_to_a_newer_kind_of_question():
    """Answers in sessions from before carry no page: they match as they always did, by
    id and text, then by page and text, but that fallback skips shaky and symbol questions,
    which didn't exist when the answer was given."""
    old = Decision(page=1, doubt_id="d1.1", raw="the", value="no", action="edit")
    page = _page(1, para("for the more"), doubts=[CleanDoubt(block=0, raw="the")])
    applied, unplaced = apply_decisions(assemble("L", "l.pdf", [page]), [old])
    assert unplaced == [] and applied.blocks[0].doubts[0].value == "no"

    gone = Decision(page=1, doubt_id="d1.7", raw="the", value="no", action="edit")
    shaky_only = assemble("Lease", "lease.pdf", [_w62(third=NO_MORE)])
    applied, unplaced = apply_decisions(shaky_only, [gone])
    assert unplaced == [gone]
    assert all(d.status == "open" for b in applied.blocks for d in b.doubts)


def test_a_question_in_a_table_is_on_the_cell_people_see_and_its_answer_reaches_the_markdown():
    """lease-w7: cleanup gave the table's text as well as its rows, and "Year" is in both."""
    rows = [["Payment", "When"], ["Rent", "Year"]]
    block = CleanBlock(type="table", text="Payment When\nRent Year", rows=rows)
    page = _page(1, block, shaky=shaky_words(_read("Payment When Rent Year", Year=-1.12)))
    doc = assemble("L", "l.pdf", [page])
    (table_block,) = doc.blocks
    assert table_block.rows[1] == ["Rent", "{d1.1}"]
    assert "{d1." not in table_block.text
    applied, _ = apply_decisions(doc, [_answer(doc, "d1.1", "monthly")])
    assert "monthly" in render_markdown(applied)

    symbol = CleanBlock(type="table", text="Rent 🚗", rows=[["Rent", "🚗"]])
    (with_symbol,) = assemble("L", "l.pdf", [_page(1, symbol)]).blocks
    assert with_symbol.rows == [["Rent", "{d1.1}"]] and "{d1." not in with_symbol.text


def test_an_answer_saved_before_p0013_never_lands_on_a_shaky_question_by_its_id_either():
    """Its id and text can be a shaky question's when cleanup no longer asks about the word."""
    line = "on the roof for the more"
    reading = _read(line)
    reading[4] = (" the", -1.31)  # "for the more"
    old = Decision(page=1, doubt_id="d1.1", raw="the", value="this", action="edit")
    doc = assemble("L", "l.pdf", [_page(1, para(line), shaky=shaky_words(reading))])
    assert [(d.id, d.raw) for d in doc.blocks[0].doubts] == [("d1.1", "the")]
    applied, unplaced = apply_decisions(doc, [old])
    assert unplaced == [old]
    assert "for this more" not in render_markdown(applied)


def test_an_answer_to_a_shaky_question_never_moves_to_an_ordinary_one_on_a_changed_page():
    reading = _read("for the more", the=-1.3)
    shaky = assemble("L", "l.pdf", [_page(1, para("for the more"), shaky=shaky_words(reading))])
    strict = _answer(shaky, "d1.1", "no")
    page = _page(1, para("uses the flat"), doubts=[CleanDoubt(block=0, raw="the")])
    applied, unplaced = apply_decisions(assemble("L", "l.pdf", [page]), [strict])
    assert unplaced == [strict] and applied.blocks[0].doubts[0].status == "open"


# --- an answer to a shaky or symbol question applies only while its page is unchanged --------


def _answer(doc, doubt_id: str, value: str) -> Decision:  # noqa: ANN001
    """The answer decide() keeps: with the page fingerprint answer_page gives."""
    from lectern.modules.ocr.review import answer_page

    doubt = next(d for b in doc.blocks for d in b.doubts if d.id == doubt_id)
    return Decision(page=1, doubt_id=doubt_id, raw=doubt.raw, value=value, action="edit",
                    page_fingerprint=answer_page(doc, doubt))  # fmt: skip


def _tab(*rows: list[str]) -> CleanBlock:
    return CleanBlock(type="table", text="", rows=[list(r) for r in rows])


def test_an_answer_in_a_table_cell_follows_its_row_not_a_lone_symbol_elsewhere():
    first = assemble("L", "l.pdf", [_page(1, _tab(["Rent due", "🚗"], ["Deposit due", "🚗"]))])
    answer = _answer(first, "d1.1", "10th")
    again = assemble("L", "l.pdf", [_page(1, _tab(["Rent due", "10th"], ["Deposit due", "🚗"]))])
    applied, unplaced = apply_decisions(again, [answer])
    assert unplaced == [answer] and "Deposit due | 10th" not in render_markdown(applied)
    unchanged = assemble("L", "l.pdf", [_page(1, _tab(["Rent due", "🚗"], ["Deposit due", "🚗"]))])
    applied, unplaced = apply_decisions(unchanged, [answer])
    assert unplaced == [] and "Rent due | 10th" in render_markdown(applied)


def test_an_answer_to_a_shaky_word_in_a_cell_doesnt_move_to_another_row():
    reading = [("Service", -0.01), (" Year", -1.5), (" Paid", -0.01), ("\nTerm", -0.01),
               (" Year", -0.01), (" Fixed", -0.01)]  # fmt: skip
    shaky = shaky_words(reading)
    first = assemble("L", "l.pdf", [_page(1, _tab(["Service", "Year"], ["Term", "1 Year"]),
                                          shaky=shaky)])  # fmt: skip
    answer = _answer(first, "d1.1", "Water")
    again = assemble("L", "l.pdf", [_page(1, _tab(["Service", "Water"], ["Term", "Year"]),
                                          shaky=shaky)])  # fmt: skip
    applied, unplaced = apply_decisions(again, [answer])
    assert unplaced == [answer] and "Term | Water" not in render_markdown(applied)


@pytest.mark.parametrize(
    "texts",
    [
        ["the 🚗 day", "the 🚗 day"],  # the same words either side
        ["🚗", "🚗"],  # a block holding only the symbol
        ["🚗 day", "🚗 day"],  # at the start of a block
        ["the 🚗", "the 🚗"],  # at the end
    ],
    ids=["same-words", "alone", "start", "end"],
)
def test_an_answer_to_one_of_two_places_alike_holds_on_that_one_while_the_page_is_unchanged(texts):
    first = assemble("L", "l.pdf", [_page(1, *map(para, texts))])
    answer = _answer(first, "d1.1", "10th")
    unchanged = assemble("L", "l.pdf", [_page(1, *map(para, texts))])
    applied, unplaced = apply_decisions(unchanged, [answer])
    assert unplaced == [] and [d.value for b in applied.blocks for d in b.doubts] == ["10th", None]
    # Cleanup read the first right: the one left is the other place, though it now looks unique.
    fixed = [texts[0].replace("🚗", "10th"), texts[1]]
    applied, unplaced = apply_decisions(assemble("L", "l.pdf", [_page(1, *map(para, fixed))]),
                                        [answer])  # fmt: skip
    assert unplaced == [answer]
    assert [d.status for b in applied.blocks for d in b.doubts] == ["open"]


def test_a_corrected_word_gets_no_question_on_a_lone_copy_in_another_block():
    """Read "for the more" and "the flat"; cleanup wrote "for no more", and a block of "the"
    alone: nothing beside it says it's the unsure one, and the page has fewer than were read."""
    reading = _read("for the more the flat")
    reading[1] = (" the", -1.3)
    page = _page(1, para("for no more"), para("the"), shaky=shaky_words(reading))
    assert [d.raw for b in assemble("L", "l.pdf", [page]).blocks for d in b.doubts] == []
    reading = _read("for Year more Year")
    reading[1] = (" Year", -1.3)
    page = _page(1, para("for Water more"), heading("Year"), shaky=shaky_words(reading))
    assert [d.raw for b in assemble("L", "l.pdf", [page]).blocks for d in b.doubts] == []


@pytest.mark.parametrize(
    "block",
    [_tab(["Invoice #123", "🚗"]), _tab(["Pay #", "Due"], ["Rent", "🚗"]), para("a#b 🚗 day")],
    ids=["cell", "header", "paragraph"],
)
def test_an_answer_beside_a_hash_applies_again_to_the_same_page(block):
    first = assemble("L", "l.pdf", [_page(1, block)])
    answer = _answer(first, "d1.1", "10th")
    applied, unplaced = apply_decisions(assemble("L", "l.pdf", [_page(1, block)]), [answer])
    assert unplaced == [] and [d.value for b in applied.blocks for d in b.doubts] == ["10th"]


def test_an_answer_isnt_taken_by_a_place_that_was_inside_another_question():
    """ "the 🚗" in the second block was cleanup's own question when the first was answered."""
    first = assemble("L", "l.pdf", [_page(1, para("pay the 🚗 day"), para("on the 🚗 day"),
                                          doubts=[CleanDoubt(block=1, raw="the 🚗")])])  # fmt: skip
    (symbol,) = [d for b in first.blocks for d in b.doubts if d.raw == "🚗"]
    answer = _answer(first, symbol.id, "10th")
    again = assemble("L", "l.pdf", [_page(1, para("pay the 10th day"), para("on the 🚗 day"))])
    applied, unplaced = apply_decisions(again, [answer])
    assert unplaced == [answer] and "on the 10th day" not in render_markdown(applied)


def _three_questions(word: str = "до") -> PageInput:
    reading = _read(f"Оплата {word} 🚗 числа, 🚗 днів.", **{word: -1.2})
    return _page(1, para(f"Оплата {word} 🚗 числа, 🚗 днів."), shaky=shaky_words(reading))


def test_answers_on_one_page_hold_whatever_else_is_answered_and_a_changed_page_asks_again():
    first = assemble("L", "l.pdf", [_three_questions()])
    answers = [_answer(first, d.id, f"x{d.id}") for b in first.blocks for d in b.doubts]
    assert len(answers) == 3
    applied, unplaced = apply_decisions(assemble("L", "l.pdf", [_three_questions()]), answers)
    assert unplaced == [] and all(d.status == "resolved" for b in applied.blocks for d in b.doubts)
    changed = assemble("L", "l.pdf", [_three_questions("по")])
    applied, unplaced = apply_decisions(changed, answers)
    assert unplaced == answers and all(d.status == "open" for b in applied.blocks for d in b.doubts)


# --- a block with a question on the same word still gets one at the other place ----------------


def test_a_shaky_word_is_asked_about_beside_cleanups_own_question_on_the_same_word():
    reading = _read(NO_MORE)
    reading[10] = (" the", -1.3)  # "for the more"; cleanup asks about "uses the flat"
    asked, doc = _questions(reading, para(NO_MORE), doubts=[CleanDoubt(block=0, raw="the")])
    assert asked == [("the", "clean"), ("the", "ocr")]
    assert "uses {d1.1} flat" in doc.blocks[0].text and "for {d1.2} more" in doc.blocks[0].text


@pytest.mark.parametrize("split", [False, True], ids=["one-block", "two-blocks"])
def test_two_shaky_copies_of_a_word_are_both_asked_about(split):
    line = "allows the more than 3 people and the more than 2 dogs"
    reading = _read(line)
    reading[1] = (" the", -1.3)
    reading[7] = (" the", -1.2)
    first, second = "allows the more than 3 people", "and the more than 2 dogs"
    blocks = [para(first), para(second)] if split else [para(line)]
    asked, doc = _questions(reading, *blocks)
    assert asked == [("the", "ocr"), ("the", "ocr")]
    text = " ".join(b.text for b in doc.blocks)
    assert text.count("{d1.") == 2 and " the " not in f" {text} "


def test_one_place_never_gets_two_questions_and_the_limit_holds():
    line = "a the b the c the d the e"
    reading = _read(line)
    for i in (1, 3, 5, 7):
        reading[i] = (" the", -1.0 - i / 10)
    asked, doc = _questions(reading, para(line), doubts=[CleanDoubt(block=0, raw="the")])
    assert asked.count(("the", "clean")) == 1 and asked.count(("the", "ocr")) == ASK_PER_PAGE
    assert doc.blocks[0].text.count("{d1.") == 4 and " the " not in doc.blocks[0].text


def test_a_shaky_word_cleanup_already_asks_about_isnt_asked_about_again_elsewhere():
    reading = _read(NO_MORE)
    reading[10] = (" the", -1.3)  # cleanup's own question is on this "the" in "for the more"
    asked, doc = _questions(reading, para(NO_MORE.replace("uses the flat", "uses a flat")),
                            para("the"), doubts=[CleanDoubt(block=0, raw="the")])  # fmt: skip
    assert asked == [("the", "clean")] and doc.blocks[1].text == "the"
