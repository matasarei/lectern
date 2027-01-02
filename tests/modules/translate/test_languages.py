"""Which models a language is offered: measured, fitting this computer, and better than the
chat model."""

from __future__ import annotations

import textwrap

import pytest

from lectern.catalog import catalog
from lectern.catalog.languages import LANGUAGE_NAMES
from lectern.hardware.tiers import Tier
from lectern.modules.translate import languages
from lectern.modules.translate.languages import chat_score, options

SALAMANDRA = "salamandrata-2b"


@pytest.fixture(autouse=True)
def measured():
    """The real scores loader here: each test sets its own table, or reads the file."""


@pytest.fixture
def chat():
    return catalog.load().get("qwen3.5-4b")


def scored(monkeypatch, table: dict[str, dict[str, float]]) -> None:
    monkeypatch.setattr(languages, "scores", lambda: table)


def test_a_model_a_point_better_than_the_chat_model_is_offered(monkeypatch, chat):
    scored(monkeypatch, {SALAMANDRA: {"uk": 52.0}, "qwen3.5-4b": {"uk": 51.0}})
    assert [o.entry.id for o in options("uk", Tier.MINIMUM, chat)] == [SALAMANDRA]


def test_a_model_measured_better_than_the_chat_model_is_offered(monkeypatch, chat):
    scored(monkeypatch, {SALAMANDRA: {"uk": 58.0}, "qwen3.5-4b": {"uk": 51.0}})
    [option] = options("uk", Tier.MINIMUM, chat)
    assert (option.entry.id, option.score, option.best, option.open_licence) == (
        SALAMANDRA,
        58.0,
        True,
        True,
    )
    assert chat_score("uk", chat) == 51.0


@pytest.mark.parametrize("translator", [51.0, 49.5, 51.9])
def test_a_model_no_better_than_the_chat_model_by_a_point_is_not(monkeypatch, chat, translator):
    scored(monkeypatch, {SALAMANDRA: {"uk": translator}, "qwen3.5-4b": {"uk": 51.0}})
    assert options("uk", Tier.MINIMUM, chat) == []


def test_a_model_nobody_measured_is_not_offered(monkeypatch, chat):
    scored(monkeypatch, {SALAMANDRA: {"de": 60.0}, "qwen3.5-4b": {"uk": 40.0}})
    assert options("uk", Tier.MINIMUM, chat) == []


def test_against_a_chat_model_nobody_measured_nothing_is_offered(monkeypatch):
    scored(monkeypatch, {SALAMANDRA: {"uk": 60.0}, "qwen3.5-4b": {"uk": 40.0}})
    big = catalog.load().get("qwen3.5-35b-a3b")
    assert options("uk", Tier.MINIMUM, big) == []
    assert chat_score("uk", big) is None
    assert options("uk", Tier.MINIMUM, None) == []  # no chat model at all


def test_the_shipped_scores_file_reads_as_means_and_its_models_are_in_the_catalog():
    languages.scores.cache_clear()
    table = languages.scores()
    known = {m.id for m in catalog.load().models}
    assert set(table) <= known
    for model_scores in table.values():
        assert all(0 <= score <= 100 for score in model_scores.values())


def test_the_scores_file_is_the_mean_into_and_out_of_english(monkeypatch, tmp_path):
    text = textwrap.dedent(
        """\
        measured: 2026-11-08
        scores:
          salamandrata-2b:
            uk: {into: 50.0, from: 60.0}
        """
    )

    class Files:
        def joinpath(self, name):  # noqa: ANN001, ANN202
            path = tmp_path / name
            path.write_text(text, encoding="utf-8")
            return path

    monkeypatch.setattr(languages.resources, "files", lambda package: Files())
    languages.scores.cache_clear()
    try:
        assert languages.scores() == {SALAMANDRA: {"uk": 55.0}}
    finally:
        languages.scores.cache_clear()


def test_no_scores_file_means_nothing_is_offered(monkeypatch, tmp_path):
    class Files:
        def joinpath(self, name):  # noqa: ANN001, ANN202
            return tmp_path / name  # not there

    monkeypatch.setattr(languages.resources, "files", lambda package: Files())
    languages.scores.cache_clear()
    try:
        assert languages.scores() == {}
    finally:
        languages.scores.cache_clear()


def test_a_model_with_a_newer_version_is_not_offered_the_newer_one_is(monkeypatch, chat):
    scored(
        monkeypatch,
        {"hy-mt2-1.8b": {"uk": 58.0}, "hy-mt3-1.8b": {"uk": 61.0}, "qwen3.5-4b": {"uk": 51.0}},
    )
    assert catalog.load().get("hy-mt2-1.8b").translate.superseded_by == "hy-mt3-1.8b"
    assert [o.entry.id for o in options("uk", Tier.MINIMUM, chat)] == ["hy-mt3-1.8b"]


def test_a_language_that_has_the_older_version_on_disk_goes_on_translating_with_it():
    """Someone who added Ukrainian on Hy-MT2 before Hy-MT3 came keeps translating with what
    is on disk: the older version stays in the catalog, only no longer offered."""
    on_disk = {"hy-mt2-1.8b"}
    added = (("uk", "hy-mt2-1.8b", None),)

    def downloaded(entry: catalog.CatalogEntry) -> bool:
        return entry.id in on_disk

    assert languages.language_model(added[0], downloaded).id == "hy-mt2-1.8b"
    choice = languages.choose("en", "uk", added, downloaded)
    assert (choice.entry.id, choice.why, choice.waiting) == ("hy-mt2-1.8b", None, False)


class _Comfortable:
    """A comfortable computer's runtime, roomy or not, with no chat model chosen."""

    tier = Tier.COMFORTABLE

    def __init__(self, roomy: bool) -> None:
        self.roomy = roomy

    def chosen_models(self) -> dict:
        return {}


def _offered(runtime) -> list[str]:  # noqa: ANN001
    """The languages offered a translation model, from the shipped scores file."""
    chat = languages.chat_model(runtime)
    return [code for code in sorted(LANGUAGE_NAMES) if options(code, runtime.tier, chat)]


def test_a_comfortable_computer_that_isnt_roomy_is_offered_translation_models():
    """It chats with the 9B, which was measured: the models better than it are offered."""
    runtime = _Comfortable(roomy=False)
    assert languages.chat_model(runtime).id == "qwen3.5-9b"
    offered = _offered(runtime)
    assert offered == ["cs", "de", "es", "fr", "it", "ja", "pl", "ru", "uk", "zh"]


def test_a_roomy_computer_is_offered_none():
    """It chats with the 35B, which nobody measured: nothing shows a model would help."""
    runtime = _Comfortable(roomy=True)
    assert languages.chat_model(runtime).id == "qwen3.5-35b-a3b"
    assert _offered(runtime) == []
