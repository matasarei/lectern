"""An OCR session's files and rows.

The output folder sits in the project, named after the source file, as docs/ocr.md lays
it out: `<Title>/pages/p001.png`, `p001.ocr.md` (the page's current text) and one
`p001.<model_id>.ocr.md` per model that read it, so readings can be compared. The token
log-probabilities go beside them in `p001.<model_id>.json`, for M3's doubt spans. These files
belong to the session: they aren't listed as project files.
"""

from __future__ import annotations

import functools
import hashlib
import json
import threading
import weakref
from dataclasses import asdict
from pathlib import Path
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lectern.documents.document import Document, covers_block, render_markdown
from lectern.modules.ocr.assemble import PageInput, assemble
from lectern.modules.ocr.clean import CleanedPage
from lectern.modules.ocr.doubts import shaky_words, unsure_words
from lectern.modules.ocr.pages import IMAGE_SUFFIXES, PageImage, page_dpi, page_file
from lectern.modules.ocr.place import cut_pictures
from lectern.modules.ocr.recognise import PageText
from lectern.modules.ocr.review import (
    Decision,
    answer_page,
    apply_decisions,
    doubt_page,
    match_decisions,
)
from lectern.modules.ocr.spotting import PageLayout
from lectern.modules.ocr.text import looped
from lectern.projects import files, search
from lectern.projects.tables import (
    ArtifactRow,
    OcrDecisionRow,
    OcrPageRow,
    OcrSessionRow,
    SessionRow,
    now,
)
from lectern.projects.text import extract

DOCUMENT_JSON = "document.json"
DOCUMENT_MD = "document.md"

PAGES_DIR = "pages"


class CannotOpen(Exception):
    """This file can't become an OCR session. The message says why, for the person."""


def check_source(db: sessionmaker[Session], *, owner_id: int, artifact_id: int) -> None:
    """CannotOpen unless the file is the owner's PDF or image, still in the project: before
    anything else is asked of a new session (create_session checks it again)."""
    with db() as session:
        _page_source(session.get(ArtifactRow, artifact_id), owner_id)


def _page_source(source: ArtifactRow | None, owner_id: int) -> str:
    """The file's name, when it's one an OCR session can read."""
    if source is None or source.owner_id != owner_id or source.trashed_at is not None:
        raise CannotOpen("That file isn't in the project any more.")
    name = source.path.rsplit("/", 1)[-1]
    suffix = Path(name).suffix.lower()
    if suffix != ".pdf" and suffix not in IMAGE_SUFFIXES:
        raise CannotOpen(f"{name} isn't a PDF or an image, so it can't be read as pages.")
    return name


def create_session(
    root: Path,
    db: sessionmaker[Session],
    *,
    owner_id: int,
    artifact_id: int,
    chat_id: int | None = None,
) -> tuple[SessionRow, OcrSessionRow]:
    """A new OCR session for a PDF or image in the project, with its output folder reserved.
    The job fills it. `chat_id`: the chat that started it, if one did (ocr.start)."""
    with db.begin() as session:
        source = session.get(ArtifactRow, artifact_id)
        name = _page_source(source, owner_id)
        folder = files.free_name(root, Path(name).stem or "OCR")
        (root / folder / PAGES_DIR).mkdir(parents=True)
        row = SessionRow(owner_id=owner_id, kind="ocr", title=name, titled=True)
        session.add(row)
        session.flush()
        ocr = OcrSessionRow(
            session_id=row.id, source_artifact_id=source.id, folder=folder, chat_id=chat_id
        )
        session.add(ocr)
    return row, ocr


def pages_dir(root: Path, ocr: OcrSessionRow) -> Path:
    return files.inside(root, f"{ocr.folder}/{PAGES_DIR}")


def source_path(root: Path, db: sessionmaker[Session], ocr: OcrSessionRow) -> Path:
    with db() as session:
        source = session.get(ArtifactRow, ocr.source_artifact_id)
    if source is None or source.trashed_at is not None:
        raise CannotOpen("The file this session reads was moved to the trash.")
    return files.inside(root, source.path)


def add_pages(db: sessionmaker[Session], session_id: int, images: list[PageImage]) -> None:
    """One row per page image `rasterise` wrote into the session's pages folder."""
    with db.begin() as session:
        for image in images:
            session.add(
                OcrPageRow(
                    session_id=session_id,
                    number=image.number,
                    key=Path(page_file(image.number)).stem,
                    width=image.width,
                    height=image.height,
                    has_hint=image.text_hint is not None,
                )
            )
        ocr = session.get(OcrSessionRow, session_id)
        ocr.pages_total = len(images)
        ocr.updated_at = now()


def pages(db: sessionmaker[Session], session_id: int) -> list[OcrPageRow]:
    with db() as session:
        return list(
            session.scalars(
                select(OcrPageRow)
                .where(OcrPageRow.session_id == session_id)
                .order_by(OcrPageRow.number)
            )
        )


def save_reading(
    root: Path,
    db: sessionmaker[Session],
    ocr: OcrSessionRow,
    page_id: int,
    *,
    model_id: str,
    reading: PageText,
) -> OcrPageRow:
    """Write a model's reading of a page, make it the page's current text, and record it."""
    folder = pages_dir(root, ocr)
    with db.begin() as session:
        page = session.get(OcrPageRow, page_id)
        (folder / f"{page.key}.{model_id}.ocr.md").write_text(reading.text + "\n", encoding="utf-8")
        (folder / f"{page.key}.ocr.md").write_text(reading.text + "\n", encoding="utf-8")
        kept_apart = {"text": None, "layout": None}
        detail = json.dumps(asdict(reading) | kept_apart, ensure_ascii=False)
        (folder / f"{page.key}.{model_id}.json").write_text(detail, encoding="utf-8")
        places = folder / f"{page.key}.{model_id}.layout.json"
        if reading.layout is None:
            places.unlink(missing_ok=True)  # an earlier reading's: not this text's places
        else:
            places.write_text(json.dumps(reading.layout, ensure_ascii=False), encoding="utf-8")
        page.status = "done"
        page.reading += 1  # a new reading: its cleanup (M3a) is due again
        page.clean_status = "pending"
        page.model_id = model_id
        page.seconds = reading.seconds
        page.cut_off = reading.cut_off
        page.looped = looped(reading.text)
        page.error = None
        page.updated_at = now()
        return page


def page_failed(db: sessionmaker[Session], page_id: int, error: str) -> OcrPageRow:
    with db.begin() as session:
        page = session.get(OcrPageRow, page_id)
        page.status = "failed"
        page.error = error
        page.updated_at = now()
        return page


def page_image(root: Path, ocr: OcrSessionRow, page: OcrPageRow) -> Path:
    return pages_dir(root, ocr) / page_file(page.number)


def page_text(root: Path, ocr: OcrSessionRow, page: OcrPageRow) -> str | None:
    """The page's current text, or None before it has been read."""
    path = pages_dir(root, ocr) / f"{page.key}.ocr.md"
    return path.read_text(encoding="utf-8").removesuffix("\n") if path.is_file() else None


# --- cleanup and the Document (M3a) ---------------------------------------------------------


def page_tokens(root: Path, ocr: OcrSessionRow, page: OcrPageRow) -> list[tuple[str, float]] | None:
    """The token log-probabilities of the page's current reading, if the runner gave them."""
    path = pages_dir(root, ocr) / f"{page.key}.{page.model_id}.json"
    if not page.model_id or not path.is_file():
        return None
    tokens = json.loads(path.read_text(encoding="utf-8")).get("tokens")
    return [(t, float(p)) for t, p in tokens] if tokens else None


def mark_cleaning(db: sessionmaker[Session], page_id: int, status: str) -> OcrPageRow:
    with db.begin() as session:
        page = session.get(OcrPageRow, page_id)
        page.clean_status = status
        if status == "cleaning":  # the model is the page's: its cleanup's time starts
            page.step_started_at = now()
        return page


def save_cleanup(
    root: Path, db: sessionmaker[Session], ocr: OcrSessionRow, page_id: int, cleaned: CleanedPage
) -> OcrPageRow:
    """Keep the page's cleanup (p001.clean.json) and record the reading it came from."""
    with db.begin() as session:
        page = session.get(OcrPageRow, page_id)
        path = pages_dir(root, ocr) / f"{page.key}.clean.json"
        path.write_text(cleaned.model_dump_json(indent=1), encoding="utf-8")
        page.clean_status, page.clean_error = "done", None
        page.cleaned_reading = page.reading
        page.updated_at = now()
        return page


def cleanup_failed(db: sessionmaker[Session], page_id: int, error: str) -> OcrPageRow:
    with db.begin() as session:
        page = session.get(OcrPageRow, page_id)
        page.clean_status, page.clean_error = "failed", error
        page.cleaned_reading = page.reading
        page.updated_at = now()
        return page


def assembly_inputs(root: Path, db: sessionmaker[Session], ocr: OcrSessionRow) -> list[PageInput]:
    """Every page as assembly needs it: its cleanup, or why there's none."""
    folder = pages_dir(root, ocr)
    inputs = []
    for page in pages(db, ocr.session_id):
        cleaned, failed = None, None
        clean_file = folder / f"{page.key}.clean.json"
        if page.status != "done":
            failed = page.error or "the page wasn't read"
        elif page.clean_status == "done" and clean_file.is_file():
            cleaned = CleanedPage.model_validate_json(clean_file.read_text(encoding="utf-8"))
        else:
            failed = page.clean_error or "the page wasn't cleaned"
        places = folder / f"{page.key}.{page.model_id}.layout.json"
        layout = None
        if page.status == "done" and places.is_file():
            layout = PageLayout.model_validate_json(places.read_text(encoding="utf-8"))
        tokens = page_tokens(root, ocr, page)
        inputs.append(
            PageInput(
                n=page.number,
                image=f"{PAGES_DIR}/{page_file(page.number)}",
                size=(page.width, page.height),
                note=page.note,
                cleaned=cleaned,
                failed=failed,
                unsure=unsure_words(tokens),
                shaky=shaky_words(tokens),
                layout=layout,
                dpi=page_dpi(folder / page_file(page.number)) if layout else None,
            )
        )
    return inputs


def publish_document(
    root: Path, db: sessionmaker[Session], session_id: int, owner_id: int, document: Document
) -> OcrSessionRow:
    """Write document.json and document.md into the session's folder. document.md is a project
    file from the session (Overview and the chat's search find it): created the first time,
    and its contents replaced and indexed again for each new version."""
    with db.begin() as session:
        ocr = session.get(OcrSessionRow, session_id)
        folder = files.inside(root, ocr.folder)
        markdown = render_markdown(document)
        (folder / DOCUMENT_JSON).write_text(document.to_json(), encoding="utf-8")
        row = (
            session.get(ArtifactRow, ocr.document_artifact_id) if ocr.document_artifact_id else None
        )
        if row is None or row.trashed_at is not None:
            row = files.write_text(
                root, session, owner_id=owner_id, name=DOCUMENT_MD, text=markdown,
                origin=files.Origin("session", session_id), folder=ocr.folder,
            )  # fmt: skip
        else:
            path = files.inside(root, row.path)
            data = markdown.encode("utf-8")
            path.write_bytes(data)
            row.size, row.sha256 = len(data), hashlib.sha256(data).hexdigest()
            row.modified_at = now()
            extracted = extract(path)
            row.text_status = "indexed" if extracted.has_text else "none"
            search.index(session, row.id, extracted.chunks)
        ocr.document_version = document.version
        ocr.document_artifact_id = row.id
        ocr.updated_at = now()
        return ocr


def load_document(root: Path, ocr: OcrSessionRow) -> Document | None:
    path = files.inside(root, ocr.folder) / DOCUMENT_JSON
    return Document.from_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def open_doubt_count(root: Path, ocr: OcrSessionRow) -> int:
    """How many of the Document's questions are open."""
    return document_counts(root, ocr).open_doubts


class DocumentCounts(NamedTuple):
    open_doubts: int = 0
    figures: int = 0  # its image regions
    has_layout: bool = False  # Word can have an exact copy of its pages


def document_counts(root: Path, ocr: OcrSessionRow) -> DocumentCounts:
    """What is shown of the Document without reading it whole. The session is read on
    every event the tab gets, and Overview on every visit, so the counts are kept until
    document.json changes."""
    path = files.inside(root, ocr.folder) / DOCUMENT_JSON
    try:
        stat = path.stat()
    except FileNotFoundError:
        return DocumentCounts()
    return _document_counts(str(path), stat.st_mtime_ns, stat.st_size)


@functools.lru_cache(maxsize=64)
def _document_counts(path: str, _mtime_ns: int, _size: int) -> DocumentCounts:
    document = Document.from_json(Path(path).read_text(encoding="utf-8"))
    return DocumentCounts(
        len(document.open_doubts()),
        sum(b.type == "figure" for b in document.blocks),
        document.has_layout(),
    )


# --- review: the person's decisions on the Document's doubts (M3b) --------------------------


class NoSuchDoubt(LookupError):
    """The Document has no such doubt (or, to reopen, none resolved by that id)."""


class NotWholeBlock(ValueError):
    """Removing was asked for a doubt that isn't all of its block: there'd be words left."""


class NotRepeatable(ValueError):
    """The doubt's answer is a removal: it's about one block, not a reading to give others."""


# Held weakly: a session's lock lives while someone holds it (two writers at once get the
# same one), and goes with the last, rather than one per session for as long as the app runs.
_locks: weakref.WeakValueDictionary[tuple[str, int], threading.RLock] = (
    weakref.WeakValueDictionary()
)
_locks_guard = threading.Lock()


def document_lock(root: Path, session_id: int) -> threading.RLock:
    """One session's Document is published by the job (assembly) and by the person (a
    decision); this keeps one from writing over the other. The server is one process."""
    with _locks_guard:
        return _locks.setdefault((str(root), session_id), threading.RLock())


def decisions(db: sessionmaker[Session], session_id: int) -> list[Decision]:
    """The session's decisions, newest first."""
    with db() as session:
        rows = session.scalars(
            select(OcrDecisionRow)
            .where(OcrDecisionRow.session_id == session_id)
            .order_by(OcrDecisionRow.decided_at.desc(), OcrDecisionRow.id.desc())
        ).all()
    return [
        Decision(page=r.page, doubt_id=r.doubt_id, raw=r.raw, value=r.value, action=r.action,
                 id=r.id, page_fingerprint=r.page_fingerprint)
        for r in rows
    ]  # fmt: skip


def redo_document(
    root: Path, db: sessionmaker[Session], session_id: int, *, owner_id: int
) -> tuple[OcrSessionRow, list[Decision]]:
    """Assemble the Document again from the page cleanups, apply every decision, and publish
    it as the next version. Returns the session and the decisions that matched no doubt."""
    with document_lock(root, session_id):
        with db() as session:
            ocr = session.get(OcrSessionRow, session_id)
            source = session.get(ArtifactRow, ocr.source_artifact_id)
            session.expunge(ocr)
        document = assemble(
            ocr.folder,
            source.path.rsplit("/", 1)[-1] if source else ocr.folder,
            assembly_inputs(root, db, ocr),
            version=ocr.document_version + 1,
        )
        cut_pictures(files.inside(root, ocr.folder), document)
        document, unplaced = apply_decisions(document, decisions(db, session_id))
        return publish_document(root, db, session_id, owner_id, document), unplaced


def _republish(
    root: Path, db: sessionmaker[Session], session_id: int
) -> tuple[OcrSessionRow, list[Decision]]:
    """The current Document with the decisions applied again, as the next version. A decision
    changes no page's text, so nothing is assembled: a page being cleaned again meanwhile
    keeps its blocks until the job assembles. Applying resets every doubt, so it can repeat."""
    ocr = _ocr(db, session_id)
    document = load_document(root, ocr)
    document, unplaced = apply_decisions(document, decisions(db, session_id))
    document.version = ocr.document_version + 1
    return publish_document(root, db, session_id, _owner(db, session_id), document), unplaced


def _owner(db: sessionmaker[Session], session_id: int) -> int:
    with db() as session:
        return session.get(SessionRow, session_id).owner_id


def decide(
    root: Path,
    db: sessionmaker[Session],
    session_id: int,
    doubt_id: str,
    *,
    value: str | None,
    action: str,
    user_id: int,
) -> tuple[OcrSessionRow, list[Decision]]:
    """The person's reading for one of the current Document's doubts, replacing the decision
    that resolves it now, if any; the Document is published again. "keep" takes the reading
    as it is and "remove" takes nothing, which removes the block it is all of. A decision
    that only shares its page and id (made before the page was cleaned again, now about
    another doubt) is left alone."""
    with document_lock(root, session_id):
        ocr = _ocr(db, session_id)
        document = load_document(root, ocr)
        block, doubt = next(
            (
                (b, d)
                for b in (document.blocks if document else [])
                for d in b.doubts
                if d.id == doubt_id
            ),
            (None, None),
        )
        if doubt is None:
            raise NoSuchDoubt(doubt_id)
        if action == "keep":
            value = doubt.raw
        elif action == "remove":
            if not covers_block(block, doubt_id):
                raise NotWholeBlock(doubt_id)
            value = ""
        earlier, _ = match_decisions(document, decisions(db, session_id))
        page = doubt_page(doubt) or 0
        with db.begin() as session:
            if doubt_id in earlier:
                session.delete(session.get(OcrDecisionRow, earlier[doubt_id].id))
            session.add(
                OcrDecisionRow(session_id=session_id, page=page, doubt_id=doubt_id,
                               raw=doubt.raw, value=value, action=action, decided_by=user_id,
                               page_fingerprint=answer_page(document, doubt))
            )  # fmt: skip
        return _republish(root, db, session_id)


def answer_others(
    root: Path, db: sessionmaker[Session], session_id: int, doubt_id: str, *, user_id: int
) -> tuple[OcrSessionRow, list[str]]:
    """Give the answer this doubt has to every open doubt on the same text, whatever their
    candidates: a misread repeated through a document is one question asked in many places
    (#167). Each gets a decision of its own, so each is reopened on its own; the Document is
    published once. Returns the session and the doubts answered; with none left, nothing is
    written or published, so asking twice is safe."""
    with document_lock(root, session_id):
        ocr = _ocr(db, session_id)
        document = load_document(root, ocr)
        matched, _ = match_decisions(document, decisions(db, session_id)) if document else ({}, [])
        if doubt_id not in matched:
            raise NoSuchDoubt(doubt_id)
        answer = matched[doubt_id]
        if answer.action == "remove":
            raise NotRepeatable(doubt_id)
        others = [
            d
            for b in document.blocks
            for d in b.doubts
            if d.raw == answer.raw and d.id not in matched
        ]
        if not others:
            return ocr, []
        with db.begin() as session:
            session.add_all(
                OcrDecisionRow(session_id=session_id, page=doubt_page(d) or 0, doubt_id=d.id,
                               raw=d.raw, value=answer.value, action=answer.action,
                               decided_by=user_id,
                               page_fingerprint=answer_page(document, d))
                for d in others
            )  # fmt: skip
        ocr, _ = _republish(root, db, session_id)
        return ocr, [d.id for d in others]


def reopen(root: Path, db: sessionmaker[Session], session_id: int, doubt_id: str) -> OcrSessionRow:
    """Take back the decision that resolved this doubt; the Document is published again with
    the doubt open."""
    with document_lock(root, session_id):
        ocr = _ocr(db, session_id)
        document = load_document(root, ocr)
        matched, _ = match_decisions(document, decisions(db, session_id)) if document else ({}, [])
        if doubt_id not in matched:
            raise NoSuchDoubt(doubt_id)
        with db.begin() as session:
            session.delete(session.get(OcrDecisionRow, matched[doubt_id].id))
        ocr, _ = _republish(root, db, session_id)
        return ocr


def _ocr(db: sessionmaker[Session], session_id: int) -> OcrSessionRow:
    with db() as session:
        ocr = session.get(OcrSessionRow, session_id)
        session.expunge(ocr)
        return ocr


def set_note(
    db: sessionmaker[Session], session_id: int, number: int, note: str
) -> OcrPageRow | None:
    """The page's note (cleanup follows it); None when the session has no such page."""
    with db.begin() as session:
        page = session.scalars(
            select(OcrPageRow).where(
                OcrPageRow.session_id == session_id, OcrPageRow.number == number
            )
        ).first()
        if page is None:
            return None
        page.note = note
        page.updated_at = now()
        return page
