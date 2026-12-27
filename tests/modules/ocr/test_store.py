from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from lectern.core.auth import LOCAL_USER
from lectern.modules.ocr import store as ocr_store
from lectern.modules.ocr.pages import rasterise
from lectern.modules.ocr.recognise import PageText
from lectern.projects import files
from lectern.projects.tables import OcrSessionRow, SessionRow


def _import(store, project, name: str, data: bytes) -> int:  # noqa: ANN001
    with store.db(project).begin() as session:
        return files.write_bytes(
            project.root, session, owner_id=LOCAL_USER.id, name=name, data=data,
            origin=files.Origin("import"),
        ).id  # fmt: skip


def _png(tmp_path: Path) -> bytes:
    Image.new("L", (40, 60), 255).save(tmp_path / "x.png")
    return (tmp_path / "x.png").read_bytes()


def _reading(text: str) -> PageText:
    return PageText(text, [("О", -0.1)], 900, 20, 1.5, cut_off=False)


def test_a_session_gets_a_folder_named_after_its_source_and_never_a_taken_one(store, tmp_path):
    project = store.create(LOCAL_USER, "Scans")
    (project.root / "lease-scan").mkdir()  # already taken
    source = _import(store, project, "lease-scan.png", _png(tmp_path))

    row, ocr = ocr_store.create_session(
        project.root, store.db(project), owner_id=LOCAL_USER.id, artifact_id=source
    )

    assert (row.kind, row.title) == ("ocr", "lease-scan.png")
    assert ocr.folder == "lease-scan (2)" and ocr.status == "queued"
    assert (project.root / "lease-scan (2)" / "pages").is_dir()
    with store.db(project)() as session:
        assert session.get(OcrSessionRow, row.id).source_artifact_id == source


@pytest.mark.parametrize(
    ("name", "trashed", "owner", "message"),
    [
        ("notes.txt", False, None, "isn't a PDF or an image"),
        ("scan.png", True, None, "isn't in the project any more"),
        ("scan.png", False, 999, "isn't in the project any more"),
    ],
)
def test_only_a_live_pdf_or_image_of_yours_becomes_a_session(
    store, tmp_path, name, trashed, owner, message
):  # noqa: ANN001
    project = store.create(LOCAL_USER, "Scans")
    source = _import(store, project, name, _png(tmp_path))
    if trashed:
        with store.db(project).begin() as session:
            files.trash(project.root, session, source)

    with pytest.raises(ocr_store.CannotOpen, match=message):
        ocr_store.create_session(
            project.root, store.db(project), owner_id=owner or LOCAL_USER.id, artifact_id=source
        )
    with store.db(project)() as session:  # nothing half-made
        assert not session.query(SessionRow).filter_by(kind="ocr").count()


def test_pages_are_recorded_and_each_models_reading_is_kept(store, tmp_path):
    project = store.create(LOCAL_USER, "Scans")
    source = _import(store, project, "invoice.png", _png(tmp_path))
    row, ocr = ocr_store.create_session(
        project.root, store.db(project), owner_id=LOCAL_USER.id, artifact_id=source
    )
    db = store.db(project)
    images = rasterise(
        ocr_store.source_path(project.root, db, ocr), ocr_store.pages_dir(project.root, ocr)
    )
    ocr_store.add_pages(db, row.id, images)
    (page,) = ocr_store.pages(db, row.id)
    assert (page.key, page.status, page.width, page.height) == ("p001", "pending", 40, 60)
    assert ocr_store.page_text(project.root, ocr, page) is None

    ocr_store.save_reading(project.root, db, ocr, page.id, model_id="paddleocr-vl-1.6",
                           reading=_reading("Рахунок"))  # fmt: skip
    page = ocr_store.save_reading(project.root, db, ocr, page.id, model_id="qwen3-vl-8b",
                                  reading=_reading("Рахунок № 1"))  # fmt: skip

    folder = project.root / "invoice" / "pages"
    assert ocr_store.page_text(project.root, ocr, page) == "Рахунок № 1"  # the latest reading
    assert (folder / "p001.paddleocr-vl-1.6.ocr.md").read_text(encoding="utf-8") == "Рахунок\n"
    assert json.loads((folder / "p001.qwen3-vl-8b.json").read_text(encoding="utf-8"))["tokens"] == [
        ["О", -0.1]
    ]
    assert (page.status, page.model_id, page.seconds, page.looped) == (
        "done",
        "qwen3-vl-8b",
        1.5,
        False,
    )
    assert ocr_store.page_image(project.root, ocr, page) == folder / "p001.png"
    with db() as session:
        assert session.get(OcrSessionRow, row.id).pages_total == 1


def test_a_reading_that_repeats_itself_is_flagged_and_a_failure_is_recorded(store, tmp_path):
    project = store.create(LOCAL_USER, "Scans")
    source = _import(store, project, "invoice.png", _png(tmp_path))
    row, ocr = ocr_store.create_session(
        project.root, store.db(project), owner_id=LOCAL_USER.id, artifact_id=source
    )
    db = store.db(project)
    ocr_store.add_pages(db, row.id, rasterise(ocr_store.source_path(project.root, db, ocr),
                                             ocr_store.pages_dir(project.root, ocr)))  # fmt: skip
    (page,) = ocr_store.pages(db, row.id)
    text = " ".join(f"word{i}" for i in range(15))

    assert ocr_store.save_reading(project.root, db, ocr, page.id, model_id="m",
                                  reading=_reading(f"{text}\n{text}")).looped  # fmt: skip
    failed = ocr_store.page_failed(db, page.id, "The OCR model answered 500: boom")
    assert (failed.status, failed.error) == ("failed", "The OCR model answered 500: boom")


def test_a_session_whose_source_was_trashed_says_so(store, tmp_path):
    project = store.create(LOCAL_USER, "Scans")
    source = _import(store, project, "invoice.png", _png(tmp_path))
    _, ocr = ocr_store.create_session(
        project.root, store.db(project), owner_id=LOCAL_USER.id, artifact_id=source
    )
    with store.db(project).begin() as session:
        files.trash(project.root, session, source)

    with pytest.raises(ocr_store.CannotOpen, match="moved to the trash"):
        ocr_store.source_path(project.root, store.db(project), ocr)


def _cleaned_session(store, tmp_path: Path):  # noqa: ANN001, ANN202
    """A one-page session whose page is read and cleaned, with one doubt: "1?" in b1.1."""
    from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage

    project = store.create(LOCAL_USER, "Review")
    source = _import(store, project, "lease.png", _png(tmp_path))
    row, ocr = ocr_store.create_session(
        project.root, store.db(project), owner_id=LOCAL_USER.id, artifact_id=source
    )
    db = store.db(project)
    images = rasterise(
        ocr_store.source_path(project.root, db, ocr), ocr_store.pages_dir(project.root, ocr)
    )
    ocr_store.add_pages(db, row.id, images)
    (page,) = ocr_store.pages(db, row.id)
    ocr_store.save_reading(project.root, db, ocr, page.id, model_id="m",
                           reading=_reading("Оплата до 1? числа."))  # fmt: skip
    cleaned = CleanedPage(
        blocks=[CleanBlock(type="paragraph", text="Оплата до 1? числа.")],
        doubts=[CleanDoubt(block=0, raw="1?", candidates=["1?", "15"])],
    )
    ocr_store.save_cleanup(project.root, db, ocr, page.id, cleaned)
    return project, db, row.id


def test_a_decision_makes_a_new_version_and_reopening_another(store, tmp_path):
    project, db, sid = _cleaned_session(store, tmp_path)
    ocr, _ = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    assert ocr.document_version == 1

    ocr, unplaced = ocr_store.decide(project.root, db, sid, "d1.1", value="15", action="accept",
                                     user_id=LOCAL_USER.id)  # fmt: skip
    doc = ocr_store.load_document(project.root, ocr)
    assert (ocr.document_version, unplaced) == (2, [])
    assert [b.id for b in doc.blocks] == ["b1.1"]  # block ids stay
    assert doc.blocks[0].doubts[0].value == "15" and doc.open_doubts() == []
    md = (project.root / ocr.folder / ocr_store.DOCUMENT_MD).read_text(encoding="utf-8")
    assert "Оплата до 15 числа." in md and "open_questions: 0" in md

    ocr, _ = ocr_store.decide(project.root, db, sid, "d1.1", value="18", action="edit",
                              user_id=LOCAL_USER.id)  # fmt: skip
    assert [d.value for d in ocr_store.decisions(db, sid)] == ["18"]  # replaced, not added

    ocr = ocr_store.reopen(project.root, db, sid, "d1.1")
    doc = ocr_store.load_document(project.root, ocr)
    assert ocr.document_version == 4 and [d.id for d in doc.open_doubts()] == ["d1.1"]
    assert ocr_store.decisions(db, sid) == []


def test_an_ordinary_answer_keeps_applying_when_a_word_beside_it_changes(store, tmp_path):
    """As before p0013: cleaned again, "до 1?" became "по 1?", and the answer to cleanup's
    question on "1?" still applies. Only answers to shaky and symbol questions keep their
    page."""
    from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage

    project, db, sid = _cleaned_session(store, tmp_path)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    ocr_store.decide(project.root, db, sid, "d1.1", value="15", action="accept",
                     user_id=LOCAL_USER.id)  # fmt: skip
    assert [d.page_fingerprint for d in ocr_store.decisions(db, sid)] == [None]
    (page,) = ocr_store.pages(db, sid)
    cleaned = CleanedPage(
        blocks=[CleanBlock(type="paragraph", text="Оплата по 1? числа.")],
        doubts=[CleanDoubt(block=0, raw="1?", candidates=["1?", "15"])],
    )
    ocr_store.save_cleanup(project.root, db, ocr_store._ocr(db, sid), page.id, cleaned)
    ocr, unplaced = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    assert unplaced == [] and _values(project, ocr) == {"d1.1": "15"}


def test_an_answer_to_a_shaky_question_keeps_its_pages_fingerprint(store, tmp_path):
    """So that, assembled again, it applies only to that page unchanged (review.match_decisions)."""
    from lectern.modules.ocr.clean import CleanBlock, CleanedPage

    project, db, sid = _cleaned_session(store, tmp_path)
    (page,) = ocr_store.pages(db, sid)
    ocr = ocr_store._ocr(db, sid)
    tokens = [("Оплата", -0.01), (" до", -1.2), (" числа.", -0.01)]
    reading = replace(_reading("Оплата до числа."), tokens=tokens)
    ocr_store.save_reading(project.root, db, ocr, page.id, model_id="m", reading=reading)
    cleaned = CleanedPage(blocks=[CleanBlock(type="paragraph", text="Оплата до числа.")])
    ocr_store.save_cleanup(project.root, db, ocr, page.id, cleaned)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    ocr_store.decide(project.root, db, sid, "d1.1", value="по", action="edit",
                     user_id=LOCAL_USER.id)  # fmt: skip
    from lectern.modules.ocr.review import page_fingerprint

    ocr = ocr_store._ocr(db, sid)
    fingerprint = page_fingerprint(ocr_store.load_document(project.root, ocr), 1)
    assert [d.page_fingerprint for d in ocr_store.decisions(db, sid)] == [fingerprint]


def _three_question_session(store, tmp_path, word: str = "до"):  # noqa: ANN001, ANN202
    """A page with two picture symbols and a shaky word: d1.1, d1.2 and d1.3."""

    project, db, sid = _cleaned_session(store, tmp_path)
    _clean_again(project, db, sid, word)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    return project, db, sid


def _clean_again(project, db, sid, word: str) -> None:  # noqa: ANN001
    from lectern.modules.ocr.clean import CleanBlock, CleanedPage

    (page,) = ocr_store.pages(db, sid)
    ocr = ocr_store._ocr(db, sid)
    text = f"Оплата {word} 🚗 числа, 🚗 днів."
    tokens = [(("" if i == 0 else " ") + w, -1.2 if w == word else -0.01)
              for i, w in enumerate(text.split(" "))]  # fmt: skip
    reading = replace(_reading(text), tokens=tokens)
    ocr_store.save_reading(project.root, db, ocr, page.id, model_id="m", reading=reading)
    cleaned = CleanedPage(blocks=[CleanBlock(type="paragraph", text=text)])
    ocr_store.save_cleanup(project.root, db, ocr, page.id, cleaned)


@pytest.mark.parametrize("order", [("d1.1", "d1.2", "d1.3"), ("d1.3", "d1.1", "d1.2"),
                                   ("d1.2", "d1.3", "d1.1")])  # fmt: skip
def test_answering_a_pages_new_questions_in_any_order_unplaces_none(store, tmp_path, order):
    project, db, sid = _three_question_session(store, tmp_path)
    for n, doubt_id in enumerate(order, 1):
        ocr, unplaced = ocr_store.decide(project.root, db, sid, doubt_id, value=f"x{doubt_id}",
                                         action="edit", user_id=LOCAL_USER.id)  # fmt: skip
        values = _values(project, ocr)
        assert unplaced == [] and [values[d] for d in order[:n]] == [f"x{d}" for d in order[:n]]


def test_changing_or_taking_back_one_answer_leaves_the_others(store, tmp_path):
    project, db, sid = _three_question_session(store, tmp_path)
    for doubt_id in ("d1.1", "d1.2", "d1.3"):
        ocr_store.decide(project.root, db, sid, doubt_id, value="a", action="edit",
                         user_id=LOCAL_USER.id)  # fmt: skip
    ocr, unplaced = ocr_store.decide(project.root, db, sid, "d1.2", value="b", action="edit",
                                     user_id=LOCAL_USER.id)  # fmt: skip
    assert unplaced == [] and _values(project, ocr) == {"d1.1": "a", "d1.2": "b", "d1.3": "a"}
    ocr = ocr_store.reopen(project.root, db, sid, "d1.1")
    assert _values(project, ocr) == {"d1.1": None, "d1.2": "b", "d1.3": "a"}


def test_the_pages_answers_hold_assembled_again_and_are_asked_again_once_it_changed(
    store, tmp_path
):
    project, db, sid = _three_question_session(store, tmp_path)
    for doubt_id in ("d1.1", "d1.2", "d1.3"):
        ocr_store.decide(project.root, db, sid, doubt_id, value="a", action="edit",
                         user_id=LOCAL_USER.id)  # fmt: skip
    ocr, unplaced = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    assert unplaced == [] and _values(project, ocr) == {"d1.1": "a", "d1.2": "a", "d1.3": "a"}
    _clean_again(project, db, sid, "по")
    ocr, unplaced = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    assert len(unplaced) == 3 and set(_values(project, ocr).values()) == {None}


def test_deciding_a_doubt_the_document_doesnt_have_is_refused(store, tmp_path):
    project, db, sid = _cleaned_session(store, tmp_path)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    with pytest.raises(ocr_store.NoSuchDoubt):
        ocr_store.decide(project.root, db, sid, "d1.9", value="x", action="edit",
                         user_id=LOCAL_USER.id)  # fmt: skip
    with pytest.raises(ocr_store.NoSuchDoubt):
        ocr_store.reopen(project.root, db, sid, "d1.1")  # open already: nothing to reopen


def test_answering_a_renumbered_page_keeps_the_answer_that_moved(store, tmp_path):
    """Page 1 is cleaned again and its "1?" becomes d1.2; answering the new d1.1 must not
    take away the answer to "1?" that was given while it was d1.1."""
    from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage

    project, db, sid = _cleaned_session(store, tmp_path)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    ocr_store.decide(project.root, db, sid, "d1.1", value="15", action="accept",
                     user_id=LOCAL_USER.id)  # fmt: skip
    (page,) = ocr_store.pages(db, sid)
    cleaned_again = CleanedPage(
        blocks=[CleanBlock(type="paragraph", text="вул. Хр?щатик, оплата до 1? числа.")],
        doubts=[CleanDoubt(block=0, raw="Хр?щатик"), CleanDoubt(block=0, raw="1?")],
    )
    ocr_store.save_cleanup(project.root, db, ocr_store._ocr(db, sid), page.id, cleaned_again)
    ocr, _ = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)

    ocr, _ = ocr_store.decide(project.root, db, sid, "d1.1", value="Хрещатик", action="edit",
                              user_id=LOCAL_USER.id)  # fmt: skip
    doc = ocr_store.load_document(project.root, ocr)
    assert {d.id: d.value for d in doc.blocks[0].doubts} == {"d1.1": "Хрещатик", "d1.2": "15"}


def test_answering_while_a_page_is_cleaned_again_keeps_that_page_in_the_document(store, tmp_path):
    project, db, sid = _cleaned_session(store, tmp_path)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    (page,) = ocr_store.pages(db, sid)
    ocr_store.mark_cleaning(db, page.id, "cleaning")  # "Clean this page again" is running

    ocr, _ = ocr_store.decide(project.root, db, sid, "d1.1", value="15", action="accept",
                              user_id=LOCAL_USER.id)  # fmt: skip
    doc = ocr_store.load_document(project.root, ocr)
    assert ocr.document_version == 2 and doc.pages[0].failed is None
    assert doc.blocks[0].doubts[0].value == "15"
    ocr = ocr_store.reopen(project.root, db, sid, "d1.1")
    assert ocr_store.load_document(project.root, ocr).pages[0].failed is None


def test_keeping_a_reading_resolves_it_as_it_was_read(store, tmp_path):
    project, db, sid = _cleaned_session(store, tmp_path)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)

    ocr, _ = ocr_store.decide(project.root, db, sid, "d1.1", value=None, action="keep",
                              user_id=LOCAL_USER.id)  # fmt: skip
    doc = ocr_store.load_document(project.root, ocr)
    assert doc.blocks[0].doubts[0].value == "1?" and doc.open_doubts() == []
    assert [(d.value, d.action) for d in ocr_store.decisions(db, sid)] == [("1?", "keep")]


def _repeated_session(store, tmp_path: Path):  # noqa: ANN001, ANN202
    """A one-page session asking about "Розділі" three times (d1.1, d1.3, d1.4, the last with
    other candidates), about "1?" once (d1.2), and about the fragment "луги." twice (d1.5, d1.6:
    each all of its block)."""
    from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage

    project, db, sid = _cleaned_session(store, tmp_path)
    (page,) = ocr_store.pages(db, sid)
    texts = [
        "1. Розділі 1",
        "Оплата до 1? числа.",
        "2. Розділі 2",
        "3. Розділі 3",
        "луги.",
        "луги.",
    ]
    cleaned = CleanedPage(
        blocks=[CleanBlock(type="paragraph", text=t) for t in texts],
        doubts=[
            CleanDoubt(block=0, raw="Розділі", candidates=["Розділ"]),
            CleanDoubt(block=1, raw="1?", candidates=["15"]),
            CleanDoubt(block=2, raw="Розділі", candidates=["Розділ"]),
            CleanDoubt(block=3, raw="Розділі", candidates=["Розділу", "Розділ"]),
            CleanDoubt(block=4, raw="луги."),
            CleanDoubt(block=5, raw="луги."),
        ],
    )
    ocr_store.save_cleanup(project.root, db, ocr_store._ocr(db, sid), page.id, cleaned)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    return project, db, sid, cleaned


def _values(project, ocr) -> dict[str, str | None]:  # noqa: ANN001
    doc = ocr_store.load_document(project.root, ocr)
    return {d.id: d.value for b in doc.blocks for d in b.doubts}


def test_the_others_on_the_same_text_get_the_answer_in_one_new_version(store, tmp_path):
    """Whatever their candidates: the person gave the answer, so the model's guesses don't
    matter any more (#167)."""
    project, db, sid, _ = _repeated_session(store, tmp_path)
    ocr, _ = ocr_store.decide(project.root, db, sid, "d1.1", value="Розділ", action="accept",
                              user_id=LOCAL_USER.id)  # fmt: skip
    assert ocr.document_version == 2

    ocr, answered = ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)

    assert ocr.document_version == 3 and answered == ["d1.3", "d1.4"]
    values = _values(project, ocr)
    assert (values["d1.3"], values["d1.4"], values["d1.2"]) == ("Розділ", "Розділ", None)
    rows = {d.doubt_id: d for d in ocr_store.decisions(db, sid)}
    assert {(d.raw, d.value, d.action, d.page) for d in rows.values()} == {
        ("Розділі", "Розділ", "accept", 1)
    }


def test_the_others_answers_to_ordinary_questions_keep_no_place(store, tmp_path):
    project, db, sid, _ = _repeated_session(store, tmp_path)
    ocr_store.decide(project.root, db, sid, "d1.1", value="Розділ", action="accept",
                     user_id=LOCAL_USER.id)  # fmt: skip
    ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)
    rows = {d.doubt_id: d.page_fingerprint for d in ocr_store.decisions(db, sid)}
    assert rows == {"d1.1": None, "d1.3": None, "d1.4": None}


def test_the_others_dont_take_an_answer_already_given_to_one_of_them(store, tmp_path):
    project, db, sid, _ = _repeated_session(store, tmp_path)
    ocr_store.decide(project.root, db, sid, "d1.3", value="Розділу", action="edit",
                     user_id=LOCAL_USER.id)  # fmt: skip
    ocr_store.decide(project.root, db, sid, "d1.1", value="Розділ", action="accept",
                     user_id=LOCAL_USER.id)  # fmt: skip

    ocr, answered = ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)

    assert answered == ["d1.4"]
    assert (_values(project, ocr)["d1.3"], _values(project, ocr)["d1.4"]) == ("Розділу", "Розділ")


def test_a_reading_kept_is_kept_in_the_others_too(store, tmp_path):
    project, db, sid, _ = _repeated_session(store, tmp_path)
    ocr_store.decide(project.root, db, sid, "d1.1", value=None, action="keep",
                     user_id=LOCAL_USER.id)  # fmt: skip
    ocr, _ = ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)
    assert {d.action for d in ocr_store.decisions(db, sid)} == {"keep"}
    assert _values(project, ocr)["d1.4"] == "Розділі"


def test_with_no_others_left_nothing_is_written_or_published(store, tmp_path):
    project, db, sid, _ = _repeated_session(store, tmp_path)
    ocr_store.decide(project.root, db, sid, "d1.1", value="Розділ", action="accept",
                     user_id=LOCAL_USER.id)  # fmt: skip
    ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)
    before = ocr_store.decisions(db, sid)

    ocr, answered = ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)

    assert (answered, ocr.document_version) == ([], 3)
    assert ocr_store.decisions(db, sid) == before


def test_the_others_are_answered_only_from_an_answer_that_isnt_a_removal(store, tmp_path):
    project, db, sid, _ = _repeated_session(store, tmp_path)
    with pytest.raises(ocr_store.NoSuchDoubt):  # no such question
        ocr_store.answer_others(project.root, db, sid, "d1.9", user_id=LOCAL_USER.id)
    with pytest.raises(ocr_store.NoSuchDoubt):  # still open: no answer to give the others
        ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)
    ocr_store.decide(project.root, db, sid, "d1.5", value=None, action="remove",
                     user_id=LOCAL_USER.id)  # fmt: skip
    with pytest.raises(ocr_store.NotRepeatable):  # about one block, not a reading
        ocr_store.answer_others(project.root, db, sid, "d1.5", user_id=LOCAL_USER.id)
    assert len(ocr_store.decisions(db, sid)) == 1


def test_each_of_the_others_is_reopened_on_its_own(store, tmp_path):
    project, db, sid, _ = _repeated_session(store, tmp_path)
    ocr_store.decide(project.root, db, sid, "d1.1", value="Розділ", action="accept",
                     user_id=LOCAL_USER.id)  # fmt: skip
    ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)

    ocr = ocr_store.reopen(project.root, db, sid, "d1.3")

    values = _values(project, ocr)
    assert (values["d1.1"], values["d1.3"], values["d1.4"]) == ("Розділ", None, "Розділ")


def test_the_others_answers_survive_cleaning_the_page_again(store, tmp_path):
    project, db, sid, cleaned = _repeated_session(store, tmp_path)
    ocr_store.decide(project.root, db, sid, "d1.1", value="Розділ", action="accept",
                     user_id=LOCAL_USER.id)  # fmt: skip
    ocr_store.answer_others(project.root, db, sid, "d1.1", user_id=LOCAL_USER.id)
    (page,) = ocr_store.pages(db, sid)

    ocr_store.save_cleanup(project.root, db, ocr_store._ocr(db, sid), page.id, cleaned)
    ocr, unplaced = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)

    values = _values(project, ocr)
    assert unplaced == [] and [values[i] for i in ("d1.1", "d1.3", "d1.4")] == ["Розділ"] * 3


def _with_a_fragment(store, tmp_path: Path):  # noqa: ANN001, ANN202
    """The session, cleaned again with an invented block after the paragraph: "луги.", all
    of it a doubt (d1.2)."""
    from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage

    project, db, sid = _cleaned_session(store, tmp_path)
    (page,) = ocr_store.pages(db, sid)
    cleaned = CleanedPage(
        blocks=[CleanBlock(type="paragraph", text="Оплата до 1? числа."),
                CleanBlock(type="paragraph", text="луги.")],
        doubts=[CleanDoubt(block=0, raw="1?"), CleanDoubt(block=1, raw="луги.")],
    )  # fmt: skip
    ocr_store.save_cleanup(project.root, db, ocr_store._ocr(db, sid), page.id, cleaned)
    ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)
    return project, db, sid


def test_removing_a_fragment_leaves_it_out_of_document_md_until_its_taken_back(store, tmp_path):
    project, db, sid = _with_a_fragment(store, tmp_path)

    ocr, _ = ocr_store.decide(project.root, db, sid, "d1.2", value=None, action="remove",
                              user_id=LOCAL_USER.id)  # fmt: skip
    md = (project.root / ocr.folder / ocr_store.DOCUMENT_MD).read_text(encoding="utf-8")
    assert "луги" not in md and "Оплата до" in md and "open_questions: 1" in md
    assert [(d.value, d.action) for d in ocr_store.decisions(db, sid)] == [("", "remove")]

    ocr = ocr_store.reopen(project.root, db, sid, "d1.2")
    md = (project.root / ocr.folder / ocr_store.DOCUMENT_MD).read_text(encoding="utf-8")
    assert "⟦луги. | open⟧" in md


def test_a_removal_cleaned_again_into_real_text_doesnt_delete_the_word(store, tmp_path):
    from lectern.modules.ocr.clean import CleanBlock, CleanDoubt, CleanedPage

    project, db, sid = _with_a_fragment(store, tmp_path)
    ocr_store.decide(project.root, db, sid, "d1.2", value=None, action="remove",
                     user_id=LOCAL_USER.id)  # fmt: skip
    (page,) = ocr_store.pages(db, sid)
    merged = CleanedPage(
        blocks=[CleanBlock(type="paragraph", text="Оплата до 1? числа, комунальні пос луги.")],
        doubts=[CleanDoubt(block=0, raw="1?"), CleanDoubt(block=0, raw="луги.")],
    )
    ocr_store.save_cleanup(project.root, db, ocr_store._ocr(db, sid), page.id, merged)
    ocr, unplaced = ocr_store.redo_document(project.root, db, sid, owner_id=LOCAL_USER.id)

    md = (project.root / ocr.folder / ocr_store.DOCUMENT_MD).read_text(encoding="utf-8")
    assert "⟦луги. | open⟧" in md  # still asked, never silently deleted
    assert [(d.raw, d.action) for d in unplaced] == [("луги.", "remove")]


def test_removing_a_doubt_with_words_around_it_is_refused(store, tmp_path):
    project, db, sid = _with_a_fragment(store, tmp_path)
    with pytest.raises(ocr_store.NotWholeBlock):
        ocr_store.decide(project.root, db, sid, "d1.1", value=None, action="remove",
                         user_id=LOCAL_USER.id)  # fmt: skip
    assert ocr_store.decisions(db, sid) == []


def test_a_sessions_document_lock_is_shared_while_held_and_not_kept_after(tmp_path):
    import gc

    held = ocr_store.document_lock(tmp_path, 7)
    assert ocr_store.document_lock(tmp_path, 7) is held  # a second writer waits on the same
    assert ocr_store.document_lock(tmp_path, 8) is not held
    del held
    gc.collect()
    assert (str(tmp_path), 7) not in ocr_store._locks  # nobody holds it: nothing kept
