from __future__ import annotations

import asyncio
import inspect

import pytest
from PIL import Image

from lectern.agent import followups
from lectern.agent.tools import ToolContext, ToolError
from lectern.catalog import catalog
from lectern.core.auth import LOCAL_USER
from lectern.hardware.tiers import Tier
from lectern.modules.ocr import store as ocr_store
from lectern.modules.ocr.tools import NOTE, START
from lectern.projects import files
from lectern.runtime.supervisor import NotAvailable

from ...projects.conftest import add_pages, write_pdf, write_scan_pdf
from ..conftest import FakeDownloads


class FakeJobs:
    def __init__(self) -> None:
        self.started: list[int] = []
        self.events: list[dict] = []

    async def start(self, project, session_id: int) -> None:  # noqa: ANN001
        self.started.append(session_id)

    def channel(self, key):  # noqa: ANN001, ANN201
        jobs = self

        class _Channel:
            def publish(self, event: dict) -> None:
                jobs.events.append(event)

        return _Channel()


class FakeRuntime:
    tier = Tier.MINIMUM
    roomy = False

    def __init__(self, swap: bool, missing: bool = False) -> None:
        self.swap = swap
        self.missing = missing
        self.chosen: dict[str, str | None] = {}

    def chosen_models(self) -> dict[str, str | None]:
        return self.chosen

    def cleanup_key(self) -> str:
        return "main"  # the chat runs on its usual model, which cleanup uses too

    def resident_bytes(self) -> int:
        return 3 * 10**9 if self.swap else 0  # the chat model, loaded

    def needs_room(self, role: str) -> bool:
        if self.missing:  # as the real one: resolving a model that isn't on disk raises
            raise NotAvailable("PaddleOCR-VL 1.6 isn't downloaded yet. Download it first.")
        return self.swap and role == "ocr"


@pytest.fixture
def ctx(store, tmp_path):
    project = store.create(LOCAL_USER, "Scans")
    db = store.db(project)
    letter = ["Dear tenant, the rent is due on the tenth of each month."]
    sources = {"lease-scan.pdf": write_scan_pdf(tmp_path / "s.pdf", pages=3),
               "letter.pdf": write_pdf(tmp_path / "t.pdf", letter)}  # fmt: skip
    with db.begin() as session:
        for name, path in sources.items():
            files.write_bytes(project.root, session, owner_id=LOCAL_USER.id, name=name,
                              data=path.read_bytes(), origin=files.Origin("import"))  # fmt: skip
    Image.new("L", (40, 60), 255).save(tmp_path / "x.png")
    return ToolContext(project=project, sessions=db, user=LOCAL_USER, session_id=1,
                       ocr_jobs=FakeJobs(), runtime=FakeRuntime(swap=False))  # fmt: skip


def _call(tool, ctx, **arguments):  # noqa: ANN001, ANN202
    result = tool.run(ctx, tool.validate(arguments))
    return asyncio.run(result) if inspect.isawaitable(result) else result


def _question(ctx, **arguments) -> str:  # noqa: ANN001
    return START.confirm_text(ctx, START.validate(arguments))


def test_the_card_names_the_file_its_pages_the_time_and_what_follows(ctx):
    assert START.confirm
    assert _question(ctx, name="lease-scan.pdf") == (
        "Start an OCR session for lease-scan.pdf? 3 pages · about 1 minute on this PC · "
        "opens in a new tab."
    )
    ctx.runtime = FakeRuntime(swap=True)
    question = _question(ctx, name="lease-scan.pdf", then_export="odt")
    assert (
        "The chat model is unloaded while pages are read, so replies wait until then." in question
    )
    assert question.endswith("When it finishes: export to ODT.")


def test_a_file_with_text_or_not_a_page_source_is_refused_before_any_card(ctx):
    with pytest.raises(ToolError, match="letter.pdf has text: read it with document_read") as e:
        _question(ctx, name="letter.pdf")
    # …and says how to read it with OCR anyway, so the model doesn't go round in circles.
    assert "keep_layout=true" in str(e.value) and "export it directly" in str(e.value)
    with pytest.raises(ToolError, match="No file called exactly"):
        _question(ctx, name="nothing.pdf")


def test_a_pdf_with_text_on_some_pages_and_scans_on_others_is_read_as_pages(ctx, tmp_path):
    typed = "Dear tenant, the rent is due on the tenth of each month."
    mixed = add_pages(write_pdf(tmp_path / "m.pdf", [typed]), scanned=1)  # page 2: a scan
    with ctx.sessions.begin() as session:
        files.write_bytes(ctx.project.root, session, owner_id=LOCAL_USER.id, name="mixed.pdf",
                          data=mixed.read_bytes(), origin=files.Origin("import"))  # fmt: skip
    question = _question(ctx, name="mixed.pdf")
    assert question.startswith(
        "Start an OCR session for mixed.pdf? 1 of its pages is a scan, with no text; OCR reads "
        "every page. 2 pages"
    )


def test_a_typed_pdf_with_a_blank_page_has_text_and_is_read_once(ctx, tmp_path, monkeypatch):
    """A blank page has no text, but nothing to read either: it isn't a scan."""
    from lectern.modules.ocr import tools

    typed = "Dear tenant, the rent is due on the tenth of each month."
    letter = add_pages(write_pdf(tmp_path / "b.pdf", [typed]), blank=1)
    with ctx.sessions.begin() as session:
        files.write_bytes(ctx.project.root, session, owner_id=LOCAL_USER.id, name="blank.pdf",
                          data=letter.read_bytes(), origin=files.Origin("import"))  # fmt: skip
    with pytest.raises(ToolError, match="blank.pdf has text"):
        _question(ctx, name="blank.pdf")

    reads: list[str] = []
    counted = tools.scanned_pages
    monkeypatch.setattr(tools, "scanned_pages", lambda p: reads.append(p.name) or counted(p))
    _question(ctx, name="blank.pdf", keep_layout=True)
    assert len(reads) == 1  # the question reads the PDF once


def test_keep_layout_reads_a_pdf_with_text_and_the_card_says_why(ctx):
    question = _question(ctx, name="letter.pdf", keep_layout=True, then_export="docx")
    assert question.startswith(
        "Start an OCR session for letter.pdf? This PDF has text; OCR reads it again to keep its "
        "tables and layout. 1 page · about 1 minute on this PC"
    )
    assert question.endswith("When it finishes: export to DOCX.")

    result = _call(START, ctx, name="letter.pdf", keep_layout=True, then_export="docx")

    (sid,) = ctx.ocr_jobs.started
    assert result.action == {
        "type": "open_tab",
        "tab": {"kind": "session", "id": sid},
        "focus": False,
    }
    (follow,) = followups.pending(ctx.sessions, 1)
    assert follow.arguments == {"name": "letter/", "format": "docx"}


def test_starting_without_an_export_asks_for_a_notice_when_it_finishes(ctx):
    _call(START, ctx, name="lease-scan.pdf")

    (sid,) = ctx.ocr_jobs.started
    (notice,) = followups.pending(ctx.sessions, 1)
    assert (notice.ocr_session_id, notice.tool, notice.what) == (sid, "", "")
    assert followups.is_notice(notice)


def test_starting_opens_the_session_and_queues_the_export(ctx):
    result = _call(START, ctx, name="lease-scan.pdf", then_export="odt")

    (sid,) = ctx.ocr_jobs.started
    assert result.action == {
        "type": "open_tab",
        "tab": {"kind": "session", "id": sid},
        "focus": False,
    }
    (follow,) = followups.pending(ctx.sessions, 1)
    assert (follow.ocr_session_id, follow.tool) == (sid, "export.run")
    assert follow.arguments == {"name": "lease-scan/", "format": "odt"}
    assert follow.label == "after OCR · lease-scan.pdf: export to ODT"
    assert follow.what == "export to ODT"  # and no notice beside it
    assert 'Its document will be "lease-scan/" when it finishes.' in result.text
    assert (
        "The export to ODT is queued: it runs by itself when the session finishes, so there's "
        "nothing more to do now." in result.text
    )


def test_a_session_started_from_a_chat_remembers_that_chat(ctx):
    _call(START, ctx, name="lease-scan.pdf")
    (sid,) = ctx.ocr_jobs.started
    assert ocr_store._ocr(ctx.sessions, sid).chat_id == ctx.session_id  # the way back to it


def test_a_note_reaches_the_page_and_the_tab(ctx):
    _call(START, ctx, name="lease-scan.pdf")
    (sid,) = ctx.ocr_jobs.started
    ocr = ocr_store._ocr(ctx.sessions, sid)
    from lectern.modules.ocr.pages import rasterise

    images = rasterise(ocr_store.source_path(ctx.project.root, ctx.sessions, ocr),
                       ocr_store.pages_dir(ctx.project.root, ocr))  # fmt: skip
    ocr_store.add_pages(ctx.sessions, sid, images)

    result = _call(NOTE, ctx, session="lease-scan.pdf", page=2, note="Ignore the handwriting.")

    assert [p.note for p in ocr_store.pages(ctx.sessions, sid)] == [
        "",
        "Ignore the handwriting.",
        "",
    ]
    assert ctx.ocr_jobs.events[-1]["type"] == "page" and ctx.ocr_jobs.events[-1]["number"] == 2
    assert "Saved the note for page 2 of lease-scan.pdf" in result.text
    with pytest.raises(ToolError, match="has pages 1–3"):
        _call(NOTE, ctx, session="lease-scan", page=9, note="x")
    with pytest.raises(ToolError, match="No OCR session"):
        _call(NOTE, ctx, session="nothing", page=1, note="x")


def _missing_ocr_model(ctx, **downloads):  # noqa: ANN001, ANN202
    """The chat model loaded and the OCR model not on disk, as on a fresh install."""
    ctx.runtime = FakeRuntime(swap=True, missing=True)
    ctx.downloads = FakeDownloads(downloaded=False, **downloads)
    events: list[dict] = []
    ctx.emit = events.append
    return catalog.load().defaults_for(Tier.MINIMUM)["ocr"], events


def test_without_the_ocr_model_the_card_says_it_downloads_it_first(ctx):
    entry, _ = _missing_ocr_model(ctx)

    question = _question(ctx, name="lease-scan.pdf")  # didn't raise and end the turn

    assert (
        f"It downloads {entry.title} first ({entry.size / 1e9:.1f} GB, {entry.licence})."
        in question
    )
    # The runtime can't size a model before it's on disk, but the chat model is loaded.
    assert question.endswith(
        "The chat model may be unloaded while pages are read, so replies may wait until then."
    )


def test_the_card_and_the_download_are_for_the_ocr_model_chosen_for_the_role(ctx, monkeypatch):
    real = catalog.load()
    other = real.get("paddleocr-vl-1.6").model_copy(
        update={"id": "other-ocr", "title": "Other OCR", "defaults": {}}
    )
    fake = real.model_copy(update={"models": [*real.models, other]})
    monkeypatch.setattr(catalog, "load", lambda: fake)
    _missing_ocr_model(ctx)
    ctx.runtime.chosen = {"ocr": "other-ocr"}

    assert "It downloads Other OCR first" in _question(ctx, name="lease-scan.pdf")
    _call(START, ctx, name="lease-scan.pdf")
    assert ctx.downloads.started == ["other-ocr"]


def test_starting_downloads_the_ocr_model_then_opens_the_session(ctx):
    entry, events = _missing_ocr_model(ctx)

    result = _call(START, ctx, name="lease-scan.pdf")

    assert ctx.downloads.started == [entry.id]
    bars = [e for e in events if e.get("label") == f"Downloading {entry.title}"]
    assert [b["done"] for b in bars] == [entry.size // 2, entry.size]
    assert len(ctx.ocr_jobs.started) == 1 and result.action["type"] == "open_tab"


def test_a_member_cant_start_a_model_download_from_a_chat(ctx):
    """Downloading models is the admin's (Models & memory refuses a member): a tool that
    needs a missing model mustn't be a way round."""
    from dataclasses import replace

    from lectern.core.auth import MEMBER, User

    entry, _ = _missing_ocr_model(ctx)
    # The same person as the fixture's (the scan is theirs), but a member.
    member = replace(ctx, user=User(id=ctx.user.id, name=ctx.user.name, role=MEMBER))

    with pytest.raises(ToolError, match=f"only an admin can download models.*{entry.title}"):
        _call(START, member, name="lease-scan.pdf")
    assert ctx.downloads.started == [] and ctx.ocr_jobs.started == []


def _as_member(ctx):  # noqa: ANN001, ANN202
    """The same person as the fixture's (the scan is theirs), but a member."""
    from dataclasses import replace

    from lectern.core.auth import MEMBER, User

    return replace(ctx, user=User(id=ctx.user.id, name=ctx.user.name, role=MEMBER))


def test_a_member_is_told_so_instead_of_a_card_that_offers_the_download(ctx):
    """The card would ask them to allow a download that then fails for them."""
    entry, _ = _missing_ocr_model(ctx)

    with pytest.raises(ToolError, match=f"isn't downloaded.*only an admin.*{entry.title}"):
        _question(_as_member(ctx), name="lease-scan.pdf")


def test_a_member_is_told_so_when_only_the_cleanup_model_is_missing(ctx):
    chat, _ = _chat_on_mlx(ctx, "paddleocr-vl-1.6")

    with pytest.raises(ToolError, match=f"isn't downloaded.*only an admin.*{chat.title}"):
        _question(_as_member(ctx), name="lease-scan.pdf")


def test_a_member_gets_the_usual_card_when_nothing_is_to_download(ctx):
    assert _question(_as_member(ctx), name="lease-scan.pdf").startswith(
        "Start an OCR session for lease-scan.pdf?"
    )


def test_a_failed_ocr_model_download_starts_no_session(ctx):
    _missing_ocr_model(ctx, fail=True)

    with pytest.raises(ToolError, match="download failed: disk full"):
        _call(START, ctx, name="lease-scan.pdf")
    assert ctx.ocr_jobs.started == []


def test_an_ocr_model_download_stopped_midway_starts_no_session(ctx):
    entry, _ = _missing_ocr_model(ctx, end="paused")

    with pytest.raises(ToolError, match=f"{entry.title}'s download was stopped.*resumes it"):
        _call(START, ctx, name="lease-scan.pdf")
    assert ctx.ocr_jobs.started == []


class OnDisk(FakeDownloads):
    """Only the named models are on disk."""

    def __init__(self, *ids: str, **kwargs) -> None:  # noqa: ANN003
        super().__init__(downloaded=False, **kwargs)
        self.ids = set(ids)

    def is_downloaded(self, entry) -> bool:  # noqa: ANN001
        return entry.id in self.ids or (entry.format == "onnx" and self.layout)


def _chat_on_mlx(ctx, *on_disk: str, **downloads):  # noqa: ANN001, ANN002, ANN003, ANN202
    """The chat runs on its MLX build, as on a Mac set up with MLX: cleanup asks for the
    usual chat model by name."""
    ctx.runtime = FakeRuntime(swap=True, missing="paddleocr-vl-1.6" not in on_disk)
    ctx.runtime.cleanup_key = lambda: "main@qwen3.5-4b"
    ctx.downloads = OnDisk(*on_disk, **downloads)
    events: list[dict] = []
    ctx.emit = events.append
    return catalog.load().get("qwen3.5-4b"), events


def test_on_mlx_the_card_says_it_downloads_the_usual_chat_model_as_well(ctx):
    chat, _ = _chat_on_mlx(ctx)

    question = _question(ctx, name="lease-scan.pdf")

    assert "It downloads PaddleOCR-VL 1.6 first" in question
    assert (
        f"It also downloads {chat.title} ({chat.size / 1e9:.1f} GB, {chat.licence}) to clean "
        "up the pages."
    ) in question


def test_on_mlx_with_the_ocr_model_there_the_card_names_only_the_chat_model(ctx):
    chat, _ = _chat_on_mlx(ctx, "paddleocr-vl-1.6")

    question = _question(ctx, name="lease-scan.pdf", then_export="odt")

    assert "PaddleOCR" not in question and "also" not in question
    size = f"{chat.size / 1e9:.1f} GB"
    assert f"It downloads {chat.title} ({size}, {chat.licence}) to clean up the pages." in question
    assert "MLX" not in question  # a model chosen for cleanup is fetched the same way
    assert question.endswith("When it finishes: export to ODT.")


def test_on_mlx_with_both_models_there_the_card_mentions_no_download(ctx):
    _chat_on_mlx(ctx, "paddleocr-vl-1.6", "qwen3.5-4b")

    assert "downloads" not in _question(ctx, name="lease-scan.pdf")


def test_on_mlx_starting_downloads_both_models_then_opens_the_session(ctx):
    chat, events = _chat_on_mlx(ctx)

    result = _call(START, ctx, name="lease-scan.pdf")

    assert ctx.downloads.started == ["paddleocr-vl-1.6", chat.id]
    assert [e["done"] for e in events if e.get("label") == f"Downloading {chat.title}"] == [
        chat.size // 2,
        chat.size,
    ]
    assert len(ctx.ocr_jobs.started) == 1 and result.action["type"] == "open_tab"


def test_on_mlx_a_failed_chat_model_download_starts_no_session(ctx):
    chat, _ = _chat_on_mlx(ctx, "paddleocr-vl-1.6", fail=True)

    with pytest.raises(ToolError, match=f"{chat.title}'s download failed: disk full"):
        _call(START, ctx, name="lease-scan.pdf")
    assert ctx.downloads.started == [chat.id] and ctx.ocr_jobs.started == []


def test_the_layout_model_comes_with_the_ocr_model(ctx):
    entry, _ = _missing_ocr_model(ctx, layout=False)
    layout = catalog.load().layout_model()

    assert (
        f" It also downloads {layout.title} (137 MB, Apache-2.0) to find tables and pictures on "
        "the pages."
    ) in _question(ctx, name="lease-scan.pdf")
    _call(START, ctx, name="lease-scan.pdf")
    assert ctx.downloads.started == [entry.id, layout.id]


def test_the_layout_model_alone_is_downloaded_for_an_ocr_model_already_there(ctx):
    ctx.downloads = FakeDownloads(layout=False)
    ctx.emit = lambda event: None

    question = _question(ctx, name="lease-scan.pdf")

    assert "It downloads PP-DocLayoutV4 (137 MB" in question
    _call(START, ctx, name="lease-scan.pdf")
    assert ctx.downloads.started == ["pp-doclayout-v4"]


def test_a_session_starts_though_the_layout_model_failed_to_download(ctx):
    ctx.downloads = FakeDownloads(layout=False, fail=True)
    ctx.emit = lambda event: None

    result = _call(START, ctx, name="lease-scan.pdf")

    assert ctx.downloads.started == ["pp-doclayout-v4"]
    assert len(ctx.ocr_jobs.started) == 1 and result.action["type"] == "open_tab"


def test_a_member_starts_a_session_without_the_layout_model(ctx):
    ctx.downloads = FakeDownloads(layout=False)
    member = _as_member(ctx)

    assert "PP-DocLayout" not in _question(member, name="lease-scan.pdf")
    _call(START, member, name="lease-scan.pdf")
    assert ctx.downloads.started == [] and len(ctx.ocr_jobs.started) == 1
