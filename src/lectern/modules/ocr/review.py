"""Reviewing a Document: the person's decisions on its doubts (docs/ocr.md, "Review").

A decision is kept apart from document.json (in `ocr_decisions`), because the Document is
assembled again from the page cleanups each time a page is cleaned again. Every assembly
applies the decisions, so a version never loses one. A decision names its doubt by page, id
and the text it was about. When cleaning the page again renumbered the doubts, it follows its
text; when that text is gone from the page, it applies nowhere and is reported as unplaced,
never moved to some other doubt.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from lectern.documents.document import Document, Doubt, covers_block, doubt_page
from lectern.modules.ocr.doubts import NEWER_REASONS

RESOLVED_BY = "person"


@dataclass(frozen=True)
class Decision:
    page: int
    doubt_id: str  # "d3.1", as it was when decided
    raw: str  # the text the doubt was about
    value: str  # the reading chosen; "" when the block was removed
    action: str  # "accept" | "edit" | "keep" | "remove"
    id: int | None = None  # its row in ocr_decisions
    # Its page's fingerprint when it was given (answer_page), for an answer to a shaky or
    # symbol question; None for any other, and for answers given before p0013.
    page_fingerprint: str | None = None


def page_fingerprint(document: Document, page: int) -> str:
    """What the page's assembly gave, as a hash of JSON: every block on it or running onto it
    (id, type, page, pages, level, text with its marks, rows, label) and each of its doubts'
    id, text, source, reason and candidates. Not the answers (status, value, resolved_by):
    answering, changing or taking one back leaves it as it was."""
    blocks = [
        {
            "id": b.id,
            "type": b.type,
            "page": b.page,
            "pages": b.pages,
            "level": b.level,
            "text": b.text,
            "rows": b.rows,
            "label": b.label,
            "doubts": [[d.id, d.raw, d.source, d.reason, d.candidates] for d in b.doubts],
        }
        for b in document.blocks
        if b.page == page or page in (b.pages or [])
    ]
    data = json.dumps(blocks, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def answer_page(document: Document, doubt: Doubt) -> str | None:
    """The page an answer to this doubt keeps, only for a shaky or symbol question: its
    fingerprint, so that the answer applies only while the page is the same."""
    page = doubt_page(doubt)
    if doubt.reason not in NEWER_REASONS or page is None:
        return None
    return page_fingerprint(document, page)


def match_decisions(
    document: Document, decisions: list[Decision]
) -> tuple[dict[str, Decision], list[Decision]]:
    """Which decision each doubt takes (by doubt id), and the decisions that match none.
    First by page, id and text; what's left by page and text, taking the first doubt on that
    text that no decision has taken yet. An answer to a shaky or symbol question keeps its
    page (`answer_page`) and matches only by id and text on that page unchanged: a page can
    have several such questions on "the", and its text alone doesn't say which was answered.
    Any other answer keeps none, as before pages were kept, and matches as it always did, but
    never a shaky or symbol question. A removal matches only a doubt that is still all of its
    block: cleaned again into a longer one, its "" would delete a word from real text."""
    covering = {d.id for b in document.blocks for d in b.doubts if covers_block(b, d.id)}
    doubts = [d for b in document.blocks for d in b.doubts]
    pages: dict[int, str] = {}

    def same_page(decision: Decision, doubt: Doubt) -> bool:
        page = doubt_page(doubt)
        if page is not None and page not in pages:
            pages[page] = page_fingerprint(document, page)
        return page is not None and pages[page] == decision.page_fingerprint

    def fits(decision: Decision, doubt: Doubt, *, by_id: bool) -> bool:
        if decision.page_fingerprint is not None:
            in_place = by_id and same_page(decision, doubt)
        else:
            in_place = doubt.reason not in NEWER_REASONS
        return in_place and (decision.action != "remove" or doubt.id in covering)

    matched: dict[str, Decision] = {}
    left: list[Decision] = []
    for decision in decisions:
        same = next(
            (
                d
                for d in doubts
                if d.id == decision.doubt_id
                and d.raw == decision.raw
                and d.id not in matched
                and fits(decision, d, by_id=True)
            ),
            None,
        )
        if same is not None:
            matched[same.id] = decision
        else:
            left.append(decision)
    unplaced: list[Decision] = []
    for decision in left:
        moved = next(
            (
                d
                for d in doubts
                if d.id not in matched
                and d.raw == decision.raw
                and doubt_page(d) == decision.page
                and fits(decision, d, by_id=False)
            ),
            None,
        )
        if moved is not None:
            matched[moved.id] = decision
        else:
            unplaced.append(decision)
    return matched, unplaced


def apply_decisions(
    document: Document, decisions: list[Decision]
) -> tuple[Document, list[Decision]]:
    """A copy of the Document with each decided doubt resolved (and every other one open),
    and the decisions that matched no doubt."""
    doc = document.model_copy(deep=True)
    matched, unplaced = match_decisions(doc, decisions)
    for block in doc.blocks:
        for doubt in block.doubts:
            decision = matched.get(doubt.id)
            if decision is None:
                doubt.status, doubt.value, doubt.resolved_by = "open", None, None
            else:
                doubt.status, doubt.value = "resolved", decision.value
                doubt.resolved_by = RESOLVED_BY
    return doc, unplaced
