"""Builds what one model call sees, within the model's context size.

In order, most stable first so the runner can reuse its cache: the system prompt and tools,
the pinned part (in M1a: the files attached in this chat), then the turns, newest last.
Source data is never summarised: an attached file goes in whole, or as a one-line stub
telling the model to read it with document_read.

When it doesn't fit, in this order:
1. tool results in earlier turns are released (replaced by a stub; calling the tool again
   brings the exact text back);
2. the oldest turns are left out (the transcript keeps them; the chat shows a marker);
3. tool results earlier in the current turn are released.
M1b replaces step 2 with summaries.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import httpx2

if TYPE_CHECKING:
    from lectern.runtime.supervisor import Lease, ModelRuntime

ANSWER_RESERVE = 1536
PINNED_SHARE = 0.5  # of what's left after the prompt, tools and answer
PINS_SHARE = 0.25  # the most pins may take of what's left after the prompt and tools
TOOL_OVERHEAD_TOKENS = 4  # per message, for the chat template's markers


class ContextTooSmall(Exception):
    """Even the system prompt, tools and the current message don't fit."""


@dataclass(frozen=True)
class Attachment:
    artifact_id: int
    name: str
    text: str  # the whole file text ("" when it has none)
    note: str | None = None  # why there's no text


@dataclass
class Built:
    messages: list[dict]
    left_out: int = 0  # older messages not sent this time
    released: int = 0  # tool results replaced by stubs
    stubbed_files: list[str] = field(default_factory=list)
    pins_left_out: int = 0  # the oldest pins, when they don't all fit this model's context
    parts: dict[str, int] = field(default_factory=dict)  # tokens per part
    budget: int = 0


def runner_tokenizer(client: httpx2.AsyncClient) -> Callable[[str], Awaitable[int]]:
    """The runner's /tokenize (llama-server); an estimate when it has none."""
    state = {"works": True}

    async def tokenize(text: str) -> int:
        if state["works"]:
            try:
                response = await client.post("/tokenize", json={"content": text})
                if response.status_code == 200:
                    return len(response.json()["tokens"])
            except (httpx2.HTTPError, ValueError, KeyError):
                pass
            state["works"] = False  # estimate from here on
        return len(text) // 3 + 1

    return tokenize


class Counter:
    """Counts tokens with the runner's own tokenizer when there is one, remembering answers
    by text, and estimates (a character count divided by 3) when there isn't.

    `cache`: the answers to remember them in. One kept per chat and model outlives the
    counter, so a call doesn't send every message to the tokenizer again."""

    def __init__(
        self,
        tokenize: Callable[[str], Awaitable[int]] | None = None,
        cache: dict[str, int] | None = None,
    ) -> None:
        self._tokenize = tokenize
        self._cache: dict[str, int] = {} if cache is None else cache

    async def count(self, text: str) -> int:
        if not text:
            return 0
        if self._tokenize is None:
            return len(text) // 3 + 1
        key = hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()
        if key not in self._cache:
            if len(self._cache) > 4096:
                self._cache.clear()
            self._cache[key] = await self._tokenize(text)
        return self._cache[key]

    async def message(self, message: dict) -> int:
        body = message.get("content") or ""
        if message.get("tool_calls"):
            body += json.dumps(message["tool_calls"], ensure_ascii=False)
        return await self.count(body) + TOOL_OVERHEAD_TOKENS


class TooLong(Exception):
    """A request whose prompt fills the model's whole context: llama-server would refuse it,
    and nothing of what the person gave may be cut to make it fit."""

    def __init__(self, prompt: int, ctx: int) -> None:
        super().__init__(f"it is about {prompt:,} tokens, and the model's context holds {ctx:,}")
        self.prompt, self.ctx = prompt, ctx


@contextlib.asynccontextmanager
async def hold_request(
    runtime: ModelRuntime,
    lease: Lease,
    messages: list[dict],
    max_tokens: int,
    *,
    counter: Counter | None = None,
    picture_tokens: int = 0,
) -> AsyncIterator[None]:
    """Hold one request's share of the leased model's context while it runs, as each chat call
    does (`hold_context`): the requests on one server share its context, and when those running
    outgrow it every one of them fails. Its share is its prompt, as the model's tokenizer counts
    it (each picture in it as `picture_tokens`), and the most it may answer, no more than the
    context leaves: llama-server stops a reply there. A prompt that fills the context raises
    TooLong before anything is sent."""
    counter = counter or Counter(runner_tokenizer(lease.client))
    prompt = 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, list):  # text and pictures
            text = "".join(p.get("text", "") for p in content if p.get("type") == "text")
            pictures = sum(p.get("type") == "image_url" for p in content)
            prompt += await counter.message({"content": text}) + pictures * picture_tokens
        else:
            prompt += await counter.message(message)
    ctx = lease.plan.ctx
    if prompt >= ctx:
        raise TooLong(prompt, ctx)
    async with runtime.hold_context(lease, prompt + min(max_tokens, ctx - prompt)):
        yield


def answer_reserve(ctx: int) -> int:
    return min(ANSWER_RESERVE, ctx // 4)


def released_stub(message: dict) -> dict:
    name = message.get("name") or "the tool"
    return {
        **message,
        "content": f"[This {name} result was released to save space. Call it again to see it.]",
    }


def split_turns(history: list[dict]) -> list[list[dict]]:
    """Group messages into turns, each starting at a user message, so an assistant's tool
    calls are never separated from their results."""
    turns: list[list[dict]] = []
    for message in history:
        if message["role"] == "user" or not turns:
            turns.append([message])
        else:
            turns[-1].append(message)
    return turns


async def build(
    *,
    system: str,
    tools: list[dict],
    attachments: list[Attachment],
    history: list[dict],
    ctx: int,
    counter: Counter,
    pins: list[tuple[str, str]] = (),  # (kind, text), in the order they were pinned
    summary: str = "",
    followups: list[str] = (),  # what's waiting for an OCR session, in words
    closing: str = "",  # rules that end the system message, after all of the above
) -> Built:
    """`history` is the transcript in OpenAI message form, oldest first, ending with the
    current turn (its user message, and any tool calls made so far in it). When the chat has
    a summary, `history` holds only the turns after it. `closing` (a child's account's
    rules) comes after the pins, files and summary, so nothing the account wrote follows it
    in the system message; it counts as system prompt."""
    budget = ctx - answer_reserve(ctx)
    tools_tokens = await counter.count(json.dumps(tools, ensure_ascii=False)) if tools else 0
    system_tokens = await counter.count(system + closing) + TOOL_OVERHEAD_TOKENS
    # Pins go in whole, as many as fit a share of the context (newest first: on a small model
    # 20 of them would crowd out the chat). The summary is written to a fixed size
    # (see compaction.py).
    pins, pins_left_out = await _fitting_pins(
        list(pins), int((budget - tools_tokens - system_tokens) * PINS_SHARE), counter
    )
    pinned = _pins_section(pins, pins_left_out) + _followups_section(followups)
    summarised = (
        f"\n\n# Earlier in this chat (summary)\n{summary.strip()}" if summary.strip() else ""
    )
    pins_tokens = await counter.count(pinned)
    summary_tokens = await counter.count(summarised)
    room = budget - tools_tokens - system_tokens - pins_tokens - summary_tokens
    if room <= 0:
        raise ContextTooSmall("The system prompt and tools don't fit this model's context.")

    files, stubbed, files_tokens = await _pinned(attachments, int(room * PINNED_SHARE), counter)
    # Most stable first, so the runner can reuse its cache: rules, pins, files, summary (and a
    # child's rules, which must come last).
    system_message = {
        "role": "system",
        "content": system + pinned + files + summarised + closing,
    }
    room -= files_tokens

    turns = split_turns(history)
    sizes = [[await counter.message(m) for m in turn] for turn in turns]
    released = 0

    def total() -> int:
        return sum(sum(s) for s in sizes)

    # 1. Release tool results in earlier turns, oldest first.
    for t in range(len(turns) - 1):
        for i, message in enumerate(turns[t]):
            if total() <= room:
                break
            if message["role"] == "tool":
                turns[t][i] = released_stub(message)
                sizes[t][i] = await counter.message(turns[t][i])
                released += 1
    # 2. Leave out the oldest turns.
    left_out = 0
    while total() > room and len(turns) > 1:
        left_out += len(turns.pop(0))
        sizes.pop(0)
    # 3. Release earlier tool results in the current turn (never the newest one).
    current = turns[-1]
    tool_indexes = [i for i, m in enumerate(current) if m["role"] == "tool"][:-1]
    for i in tool_indexes:
        if total() <= room:
            break
        current[i] = released_stub(current[i])
        sizes[-1][i] = await counter.message(current[i])
        released += 1
    if total() > room:
        raise ContextTooSmall(
            "The current message and its tool results don't fit this model's context."
        )

    # "name" (which tool a result came from) and "id" (the stored message) are Lectern's
    # own notes; the model gets the plain OpenAI fields.
    messages = [system_message] + [
        {k: v for k, v in m.items() if k not in ("name", "id")} for turn in turns for m in turn
    ]
    return Built(
        messages=messages,
        left_out=left_out,
        released=released,
        stubbed_files=stubbed,
        pins_left_out=pins_left_out,
        parts={
            "system": system_tokens,
            "tools": tools_tokens,
            "pinned": pins_tokens,
            "files": files_tokens,
            "summary": summary_tokens,
            "turns": total(),
        },
        budget=budget,
    )


def _followups_section(followups: list[str]) -> str:
    if not followups:
        return ""
    lines = "\n".join(f"- {f}" for f in followups)
    return f"\n\n# Pending follow-ups (they run when their session finishes)\n{lines}"


async def _fitting_pins(
    pins: list[tuple[str, str]], share: int, counter: Counter
) -> tuple[list[tuple[str, str]], int]:
    """The newest pins that fit `share` tokens, in the order they were pinned, and how many
    older ones are left out."""
    kept: list[tuple[str, str]] = []
    used = 0
    for kind, text in reversed(pins):
        used += await counter.count(f"- ({kind}) {text}\n")
        if used > share:
            break
        kept.append((kind, text))
    return kept[::-1], len(pins) - len(kept)


def _pins_section(pins: list[tuple[str, str]], left_out: int = 0) -> str:
    if not pins:
        return ""
    lines = "\n".join(f"- ({kind}) {text}" for kind, text in pins)
    more = (
        f"\n({left_out} older pinned item{'s' if left_out != 1 else ''} left out: this "
        "model's context is too small for all of them.)"
        if left_out
        else ""
    )
    return f"\n\n# Pinned by the person (these hold; follow them)\n{lines}{more}"


async def _pinned(
    attachments: list[Attachment], share: int, counter: Counter
) -> tuple[str, list[str], int]:
    """The attached files' text, whole, while it fits the pinned share; a stub for the rest."""
    if not attachments:
        return "", [], 0
    parts = ["\n\n# Files attached in this chat"]
    stubbed: list[str] = []
    used = await counter.count(parts[0])
    for attachment in attachments:
        if not attachment.text:
            section = (
                f"\n\n## {attachment.name}\n"
                f"[No text to read: {attachment.note or 'this kind of file has none'}.]"
            )
        else:
            section = f"\n\n## {attachment.name}\n{attachment.text}"
            if used + await counter.count(section) > share:
                stubbed.append(attachment.name)
                section = (
                    f"\n\n## {attachment.name}\n[Too long to include here. Read it with "
                    f"document_outline and document_read.]"
                )
        used += await counter.count(section)
        parts.append(section)
    return "".join(parts), stubbed, used
