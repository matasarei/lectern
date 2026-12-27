"""Words the OCR model wasn't sure of, from the log-probabilities of its tokens, and readings
that can't be what a page says.

A word counts as unsure when any token in it is less likely than LOW_CONFIDENCE (a natural
log: -3.0 is about a 5% chance). Unsure words are marked in the text cleanup reads, so the
model weighs them; a marked word still in a block afterwards becomes a doubt of its own
(source "ocr"). A reading with no log-probabilities (a runner that doesn't give them) has no
unsure words: its doubts come from cleanup alone.

A shaky word is less sure than that of a clean page's words, but not unsure: below
ASK_CONFIDENCE. It isn't marked for cleanup (a mark makes a small model echo right words as
doubts); left as read, it becomes a doubt too, at most ASK_PER_PAGE on a page, the least sure
first. A picture symbol (🚗 for "10th") always does: no page prints one in a sentence.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from lectern.documents.document import Doubt

# Tuned in M3a's acceptance run (12 pages, 1017 words, 3 misread): PaddleOCR-VL's misreads sat
# between -1.0 and -0.5, among many words it read right, and cleanup doubted all three on its
# own. A mark there only made it echo correct words as doubts; only a far less likely word
# (a bad scan, handwriting) is worth one.
LOW_CONFIDENCE = -3.0
WORD = re.compile(r"\S+")
EDGE = re.compile(r"^[\W_]+|[\W_]+$")  # punctuation around a word, kept out of it
OCR_REASON = "The OCR model wasn't sure of this word."
# Tuned on the smudged lease of #226: its misreads and the word after a lost one ran from -0.91
# to -2.4, and on clean pages a word this unsure was rare (docs/acceptance/smudged-words.md).
ASK_CONFIDENCE = -0.8
ASK_PER_PAGE = 3  # shaky words asked about on a page, so a poor scan doesn't bury the rest
SHAKY_REASON = (
    "The OCR model wasn't sure here: check this word, and what stands beside it, on the scan."
)
MARK = re.compile(r"\{(d\d+\.\d+)\}")  # a doubt's place in a block: {d3.1}
TAG = re.compile(r"<[^>]*>")  # an HTML table's markup in a reading: no word, and no neighbour
# Emoji and other pictographs (U+1F000 to U+1FAFF). Not the symbols a form prints, ☐ ✓ ★.
# From a word's start only, and without giving letters back: else each letter of a long run
# starts a scan of the rest of it.
PICTURE = re.compile(r"(?<!\w)\w*+(?:[\U0001F000-\U0001FAFF][\u200d\ufe0f]*)+\w*")
SYMBOL_REASON = "This can't be what the page says: the OCR model read a picture symbol here."
NEWER_REASONS = (SHAKY_REASON, SYMBOL_REASON)  # questions asked only since answers kept their page


@dataclass(frozen=True)
class Shaky:
    """A word the OCR model was less sure of than a clean page's, with the words read either side
    of it ("" at an end), which say where it is when the block holds the word more than once."""

    word: str
    logprob: float
    before: str
    after: str
    times: int = 1  # how often the reading has the word


def _words(tokens: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """The reading's words, punctuation around each kept out, with its least likely token."""
    text, spans, at = "", [], 0
    for token, logprob in tokens:
        if token.strip():
            spans.append((at, at + len(token), logprob))
        text += token
        at += len(token)
    text = TAG.sub(lambda tag: " " * len(tag.group(0)), text)
    words = []
    for match in WORD.finditer(text):
        start, end = match.span()
        word = EDGE.sub("", match.group(0))
        if word:
            words.append((word, min(lp for s, e, lp in spans if s < end and e > start)))
    return words


def shaky_words(tokens: list[tuple[str, float]] | None) -> list[Shaky]:
    """The words below ASK_CONFIDENCE and not below LOW_CONFIDENCE (those are unsure words), the
    least sure first."""
    words = _words(tokens or [])
    shaky = [
        Shaky(
            word=word,
            logprob=logprob,
            before=words[i - 1][0] if i > 0 else "",
            after=words[i + 1][0] if i + 1 < len(words) else "",
            times=sum(w == word for w, _ in words),
        )
        for i, (word, logprob) in enumerate(words)
        if LOW_CONFIDENCE <= logprob < ASK_CONFIDENCE
    ]
    return sorted(shaky, key=lambda s: s.logprob)


def unsure_words(
    tokens: list[tuple[str, float]] | None, threshold: float = LOW_CONFIDENCE
) -> list[str]:
    """The words, in reading order and each once, that hold a token below the threshold."""
    if not tokens:
        return []
    text, unsure_spans, at = "", [], 0
    for token, logprob in tokens:
        if logprob < threshold and token.strip():
            unsure_spans.append((at, at + len(token)))
        text += token
        at += len(token)
    words: list[str] = []
    for match in WORD.finditer(text):
        start, end = match.span()
        if not any(s < end and e > start for s, e in unsure_spans):
            continue
        word = EDGE.sub("", match.group(0))
        if word and word not in words:
            words.append(word)
    return words


def mark_unsure(text: str, words: list[str]) -> str:
    """The raw page with unsure words marked ⟨word?⟩ for cleanup to consider."""
    for word in words:
        text = re.sub(rf"(?<![\w⟨]){re.escape(word)}(?!\w)", f"⟨{word}?⟩", text, count=1)
    return text


def ocr_doubts(text: str, words: list[str], new_id: Callable[[], str]) -> tuple[str, list[Doubt]]:
    """Doubts for the unsure words cleanup left as they were: each one's first place in
    `text` becomes {id}. Words cleanup changed, or already inside a doubt, are skipped."""
    doubts: list[Doubt] = []
    for word in words:
        pattern = re.compile(rf"(?<![\w{{.]){re.escape(word)}(?!\w)")
        match = pattern.search(text)
        if match is None:
            continue
        doubt_id = new_id()
        text = text[: match.start()] + f"{{{doubt_id}}}" + text[match.end() :]
        doubts.append(Doubt(id=doubt_id, raw=word, source="ocr", reason=OCR_REASON))
    return text, doubts


def neighbour(text: str, edge: int, raws: dict[str, str] | None = None) -> str:
    """The word at the start (edge 0) or end (-1) of `text`, punctuation aside, a doubt's mark
    read as the text it holds (`raws`, by doubt id), one not there left out."""
    text = MARK.sub(lambda m: f" {(raws or {}).get(m[1], '')} ", text)
    words = [w for w in (EDGE.sub("", w) for w in WORD.findall(text)) if w]
    return words[edge] if words else ""


def shaky_doubt(
    texts: list[str], word: Shaky, new_id: Callable[[], str], raws: dict[str, str] | None = None
) -> tuple[int, str, Doubt] | None:
    """A doubt on a shaky word cleanup left as read, in one of `texts` (a page's blocks and
    cells; `raws` the text of the doubts already marked in them): (which text, that text with
    {id} in it, the doubt). Only where no word beside it differs from the word read there:
    "the" in "for the more", never in "uses the flat" or "for the flat", which may be the word
    read right while the unsure one was corrected. The edge of a block or a cell doesn't tell,
    as the reading runs on across them; where nothing does, only the page's one place, and
    only while the page has the word as often as the reading did (else cleanup changed it).
    None when there's no such place, cleanup changed the word, or it's already in a doubt."""
    pattern = re.compile(rf"(?<![\w{{.]){re.escape(word.word)}(?!\w)")
    places = []  # (how many neighbours agree, which text, where)
    for i, text in enumerate(texts):
        for m in pattern.finditer(text):
            sides = [
                (word.before, neighbour(text[: m.start()], -1, raws)),
                (word.after, neighbour(text[m.end() :], 0, raws)),
            ]
            if all(read == here for read, here in sides if read and here):
                places.append((sum(bool(read) and read == here for read, here in sides), i, m))
    best = max((agree for agree, _, _ in places), default=0)
    found = sum(1 for text in texts for _ in pattern.finditer(text))
    if not places or (best == 0 and (len(places) > 1 or found != word.times)):
        return None  # nothing tells which, or the page has it fewer times than the reading
    _, i, match = next(p for p in places if p[0] == best)
    doubt_id = new_id()
    text = texts[i][: match.start()] + f"{{{doubt_id}}}" + texts[i][match.end() :]
    return i, text, Doubt(id=doubt_id, raw=word.word, source="ocr", reason=SHAKY_REASON)


def symbol_doubts(text: str, new_id: Callable[[], str]) -> tuple[str, list[Doubt]]:
    """A doubt on each word holding a picture symbol, with nothing to offer instead: the symbol
    stands where a smudged word was, and only the scan says which."""
    doubts: list[Doubt] = []

    def ask(match: re.Match[str]) -> str:
        doubt_id = new_id()
        doubts.append(Doubt(id=doubt_id, raw=match.group(0), source="ocr", reason=SYMBOL_REASON))
        return f"{{{doubt_id}}}"

    return PICTURE.sub(ask, text), doubts
