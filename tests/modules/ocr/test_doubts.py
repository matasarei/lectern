from __future__ import annotations

from lectern.modules.ocr.doubts import (
    Shaky,
    mark_unsure,
    ocr_doubts,
    shaky_doubt,
    shaky_words,
    symbol_doubts,
    unsure_words,
)


def test_unsure_tokens_are_grouped_into_the_words_they_belong_to():
    tokens = [
        ("Оп", -0.01), ("лата", -0.02), (" до", -0.1), (" 1", -0.05), ("5", -4.4),
        (" числа", -0.01), (",", -0.01), (" Хр", -0.01), ("е", -3.7), ("щатик", -0.02), (".", -0.3),
    ]  # fmt: skip
    assert unsure_words(tokens) == ["15", "Хрещатик"]  # the punctuation stays out
    assert unsure_words(tokens, threshold=-5.0) == []


def test_a_reading_without_logprobs_has_no_unsure_words():
    assert unsure_words(None) == [] and unsure_words([]) == []


def test_unsure_words_are_marked_for_cleanup_once_each():
    marked = mark_unsure("Оплата до 15 числа, вул. Хрещатик, 26.", ["15", "Хрещатик"])
    assert marked == "Оплата до ⟨15?⟩ числа, вул. ⟨Хрещатик?⟩, 26."


def test_an_unsure_word_still_in_the_text_becomes_a_doubt_and_a_changed_one_doesnt():
    ids = iter(["d3.2", "d3.3", "d3.4"])
    text, doubts = ocr_doubts(
        "Оплата до 15 числа {d3.1}, вул. Хрещатик.", ["15", "Хрещатик", "2?0"], lambda: next(ids)
    )
    assert text == "Оплата до {d3.2} числа {d3.1}, вул. {d3.3}."
    assert [(d.id, d.raw, d.source) for d in doubts] == [
        ("d3.2", "15", "ocr"),
        ("d3.3", "Хрещатик", "ocr"),
    ]
    assert "wasn't sure" in doubts[0].reason
    whole = ocr_doubts("не 150, а 15", ["15"], lambda: "d1.1")[0]
    assert whole == "не 150, а {d1.1}"  # whole words only
    assert ocr_doubts("{d3.15} та 15", ["15"], lambda: "d3.16")[0] == "{d3.15} та {d3.16}"


def _read(text: str, low: dict[int, float]) -> list[tuple[str, float]]:
    """A reading's tokens, a word each: the words numbered in `low` with that log-probability,
    every other one sure."""
    words = text.split(" ")
    return [(("" if i == 0 else " ") + w, low.get(i, -0.01)) for i, w in enumerate(words)]


def test_shaky_words_are_the_less_sure_ones_above_the_unsure_with_their_neighbours():
    tokens = _read(
        "between Hohoe, Lettings Ltd. and Eleanor Whitefield the", {1: -2.38, 6: -0.94, 7: -3.5}
    )
    shaky = shaky_words(tokens)
    # The least sure first; "the" is below LOW_CONFIDENCE, so an unsure word, not a shaky one.
    assert [(s.word, s.before, s.after) for s in shaky] == [
        ("Hohoe", "between", "Lettings"),
        ("Whitefield", "Eleanor", "the"),
    ]
    assert shaky[0].logprob == -2.38
    assert unsure_words(tokens) == ["the"]


def test_a_clean_reading_has_no_shaky_words():
    assert shaky_words(_read("The rent is paid monthly", {0: -0.74, 3: -0.6})) == []
    assert shaky_words(None) == [] and shaky_words([]) == []


def test_a_tag_in_the_reading_is_no_word_and_no_neighbour():
    tokens = [("<td>", -0.01), ("Rent", -0.01), ("</td><td>", -0.01), ("94", -1.5), ("0.00", -0.01),
              ("</td>", -0.01)]  # fmt: skip
    (shaky,) = shaky_words(tokens)
    assert (shaky.word, shaky.before, shaky.after) == ("940.00", "Rent", "")


def test_a_shaky_word_is_asked_about_beside_its_neighbours_and_only_there():
    the = Shaky(word="the", logprob=-1.31, before="for", after="more")
    page = ["Eleanor (the Tenant) for the flat.", "3.1. The Tenant uses the flat, for the more."]
    i, text, doubt = shaky_doubt(page, the, lambda: "d3.2")
    assert (i, text) == (1, "3.1. The Tenant uses the flat, for {d3.2} more.")
    assert (doubt.id, doubt.raw, doubt.source) == ("d3.2", "the", "ocr")
    assert "beside it" in doubt.reason
    # "for the flat" has one neighbour right and one wrong: the unsure "the" may be corrected.
    assert shaky_doubt(page[:1], the, lambda: "d1.1") is None
    # A neighbour past the edge of a cell or a block doesn't count against it.
    assert shaky_doubt(["Rent", "the"], the, lambda: "d1.1")[1] == "{d1.1}"
    assert shaky_doubt(["the", "the"], the, lambda: "d1.1") is None  # nothing tells which


def test_a_shaky_word_without_its_neighbours_is_asked_about_only_where_its_the_only_one():
    once = Shaky(word="days", logprob=-0.91, before="", after="")
    assert shaky_doubt(["with days' written notice."], once, lambda: "d1.1")[1] == (
        "with {d1.1}' written notice."
    )
    twice = Shaky(word="the", logprob=-1.31, before="", after="")
    assert shaky_doubt(["the flat,", "the rooms"], twice, lambda: "d1.1") is None
    moved = Shaky(word="days", logprob=-0.91, before="sixty", after="notice")
    assert shaky_doubt(["with days' written notice."], moved, lambda: "d1.1") is None
    changed = Shaky(word="Whitefield", logprob=-0.94, before="Eleanor", after="the")
    assert shaky_doubt(["Eleanor Whitfield (the Tenant)"], changed, lambda: "d1.1") is None
    alone = Shaky(word="days", logprob=-0.91, before="", after="")
    assert shaky_doubt(["{d1.1} days"], alone, lambda: "d1.2")[1] == "{d1.1} {d1.2}"
    # A neighbour that is already a question is read as its text.
    beside = Shaky(word="days", logprob=-0.91, before="60", after="written")
    found = shaky_doubt(["with {d1.1} days written"], beside, lambda: "d1.2", {"d1.1": "60"})
    assert found[1] == "with {d1.1} {d1.2} written"


def test_a_picture_symbol_is_asked_about_and_a_box_or_a_tick_isnt():
    ids = iter(["d1.1", "d1.2"])
    text, doubts = symbol_doubts("no later than the 🚗 day; ☐ yes ✓", lambda: next(ids))
    assert text == "no later than the {d1.1} day; ☐ yes ✓"
    assert [(d.raw, d.source, d.candidates) for d in doubts] == [("🚗", "ocr", [])]
    assert "can't be" in doubts[0].reason
    assert symbol_doubts("{d1.1} day", lambda: "d1.2") == ("{d1.1} day", [])


def test_a_long_run_of_letters_with_no_symbol_is_looked_through_once():
    """Each start used to scan the whole run again: 20,000 letters took 2 s, 200,000 minutes."""
    text = "a" * 200_000
    assert symbol_doubts(text, lambda: "d1.1") == (text, [])
    assert symbol_doubts("x🚗y and 🚗🚗, z", iter(["d1.1", "d1.2"]).__next__)[0] == (
        "{d1.1} and {d1.2}, z"
    )
