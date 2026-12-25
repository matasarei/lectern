"""The page's regions from the layout model's rows, and the model being optional."""

from __future__ import annotations

import asyncio
from pathlib import Path

from lectern.catalog import catalog
from lectern.modules.ocr.layout import LABELS, LayoutFinder, Region, regions_from

from ..conftest import FakeDownloads

PAGE = (1000, 1400)


def _row(label: str, score: float, box) -> list[float]:  # noqa: ANN001
    x0, y0, x1, y1 = box
    return [LABELS.index(label), score, x0, y0, x1, y0, x1, y1, x0, y1]


def _regions(*rows) -> list[Region]:  # noqa: ANN002
    return regions_from(list(rows), *PAGE)


def test_a_row_becomes_a_region_of_its_kind():
    found = _regions(
        _row("table", 0.9, (100, 300, 900, 600)),
        _row("seal", 0.8, (700, 1100, 900, 1300)),
        _row("header", 0.7, (100, 50, 400, 90)),
    )
    assert [(r.kind, r.label) for r in found] == [
        ("table", "table"), ("picture", "seal"), ("text", "header"),
    ]  # fmt: skip
    assert found[0].box == (100, 300, 900, 600)


def test_a_slanted_region_is_the_box_around_it_cut_to_the_page():
    row = [LABELS.index("text"), 0.9, -5, 20, 990, 10, 1010, 60, 5, 70]
    assert _regions(row)[0].box == (0, 10, 1000, 70)


def test_unsure_regions_go_and_a_table_must_be_surer_than_text():
    found = _regions(
        _row("text", 0.29, (0, 0, 500, 50)),
        _row("text", 0.31, (0, 100, 500, 150)),
        _row("table", 0.45, (0, 200, 500, 400)),
        _row("text", 0.9, (10, 500, 10, 600)),  # no width
        [99, 0.9, 0, 0, 1, 0, 1, 1, 0, 1],  # a class it doesn't have
    )
    assert [r.box for r in found] == [(0, 100, 500, 150)]


def test_one_place_found_twice_is_one_region_the_surer():
    found = _regions(
        _row("text", 0.5, (100, 100, 500, 200)),
        _row("table", 0.8, (95, 100, 505, 205)),
        _row("text", 0.6, (100, 190, 500, 400)),  # only touches it
    )
    assert [r.label for r in found] == ["table", "text"]


def test_a_small_text_block_or_a_seal_in_a_table_does_not_hide_the_table():
    found = _regions(
        _row("text", 0.85, (60, 310, 300, 340)),
        _row("seal", 0.84, (700, 500, 900, 690)),
        _row("table", 0.8, (50, 300, 950, 700)),
    )
    assert [r.kind for r in found] == ["text", "picture", "table"]


def _finder(downloads, loader) -> LayoutFinder:  # noqa: ANN001
    downloads.file_path = lambda entry, file: Path("/models") / entry.id / file.path
    return LayoutFinder(downloads, loader)


def test_the_model_is_loaded_once_and_again_after_it_was_let_go():
    loaded: list[Path] = []
    region = Region("text", 0.9, (0, 0, 10, 10))

    def loader(path: Path):  # noqa: ANN202
        loaded.append(path)
        return lambda page: [region]

    finder = _finder(FakeDownloads(), loader)

    async def go() -> None:
        assert await finder.find(Path("p001.png")) == [region]
        assert await finder.find(Path("p002.png")) == [region]
        assert len(loaded) == 1
        finder.release()
        await finder.find(Path("p003.png"))

    asyncio.run(go())
    entry = catalog.load().layout_model()
    assert loaded == [Path("/models") / entry.id / "inference.onnx"] * 2


def test_without_the_model_or_when_it_fails_there_are_no_regions(caplog):
    def broken(path: Path):  # noqa: ANN202
        raise RuntimeError("not an ONNX file")

    missing = _finder(FakeDownloads(layout=False), broken)
    assert asyncio.run(missing.find(Path("p001.png"))) is None
    assert not caplog.records  # not asked for a model that isn't there
    assert asyncio.run(_finder(FakeDownloads(), broken).find(Path("p001.png"))) is None
    assert "reading it without positions" in caplog.text
