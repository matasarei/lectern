"""One chat turn: the model answers or calls tools, the tools run, and it goes round again.

The `main` model is leased only while it's generating. Tools run without it, and a
confirmation card waits without it, so a job (M2) can use the GPU while the person decides.

Everything the page needs arrives as events (see `TurnRun.emit`); everything worth keeping
is stored as messages, so a reload shows the same chat.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date

import httpx2
from pydantic import BaseModel
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from lectern.agent import compaction, state
from lectern.agent.context import (
    Attachment,
    Built,
    ContextTooSmall,
    Counter,
    answer_reserve,
    build,
    runner_tokenizer,
    split_turns,
)
from lectern.agent.numbers import (
    LIST_MARKER,
    asks_to_work_out,
    numbers_in,
    worked_out,
    written_numbers,
)
from lectern.agent.prompts import (
    CALC_ARGUMENTS,
    CALC_OR_NOTHING,
    CALL_CHECK,
    HELD_BLANK,
    HELD_GUARD,
    HELD_NOTE,
    TRANSLATE_ARGUMENTS,
    child_rules,
    system_prompt,
)
from lectern.agent.state import ChatState
from lectern.agent.tools import (
    AgentTool,
    CardValue,
    Decision,
    Registry,
    ToolContext,
    ToolError,
    ToolResult,
)
from lectern.agent.translation import asks_to_translate
from lectern.core.auth import User
from lectern.downloads.fetch import DownloadError
from lectern.projects import search
from lectern.projects.store import Project
from lectern.projects.tables import ArtifactRow, ConfirmationRow, MessageRow, SessionRow, now
from lectern.runners.base import RunnerError
from lectern.runtime.supervisor import ModelRuntime, NotAvailable, Priority

MAX_MODEL_CALLS = 8
TEMPERATURE = 0.6
RESULT_PREVIEW = 600  # characters of a tool result shown in the chat line
ERROR_DETAIL = 200  # characters of an unexpected error said in the chat

log = logging.getLogger(__name__)


@dataclass
class TurnRun:
    """What a turn needs. `decide` waits for the person's answer to a confirmation card."""

    project: Project
    sessions: object  # sessionmaker for the project database
    user: User
    session_id: int
    runtime: ModelRuntime
    registry: Registry
    emit: Callable[[dict], None]
    decide: Callable[[int], asyncio.Future[Decision]]
    turn_state: Callable[[int], str] = lambda _sid: "idle"
    downloads: object = None  # passed on to tools (the coding model's download)
    sandbox: object = None  # passed on to tools (the Sandbox module)
    ocr_jobs: object = None  # passed on to tools (the OCR module)
    images: object = None  # passed on to tools (the image module)
    # A tool the person asked for directly with their message (the Image toggle):
    # {"name": "image.generate", "arguments": {"shape": "square"}}. It runs first, without a
    # card; the model writes the arguments the person didn't give, then the reply.
    force: dict | None = None
    # The async tools at work, by tool call: the person can stop one (its Stop button) and the
    # turn goes on without it.
    running_tools: dict[str, asyncio.Task] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    # The chat's token counts, by model: kept from call to call and turn to turn
    token_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    # Why the turn's task is cancelled, set before it is: the person's Stop ("stopped"), or
    # Lectern shutting down ("shutdown"). A card it cuts off is kept with this.
    stop_reason: str = "stopped"
    # Tokens the model wrote for arguments Lectern asked for (`_write_arguments`): the turn's
    # count includes them.
    argument_tokens: int = 0


class TurnFailed(Exception):
    """Ends the turn with a message for the person."""


# --- the transcript ------------------------------------------------------------------------


@dataclass
class History:
    """What the next model call is built from."""

    messages: list[dict]  # the turns after the summary, oldest first (each with its "id")
    attachments: list[Attachment]
    state: ChatState


def load_history(run: TurnRun) -> History:
    """The transcript after the summary (all of it when there is none), the files attached
    anywhere in this chat, and the chat's state record."""
    chat_state = state.load(run.sessions, run.session_id)  # type: ignore[arg-type]
    with run.sessions() as session:
        rows = session.scalars(
            select(MessageRow)
            .where(MessageRow.session_id == run.session_id)
            .order_by(MessageRow.id)
        ).all()
        attached: list[int] = []
        for row in rows:
            for artifact_id in json.loads(row.attachments or "[]"):
                if artifact_id not in attached:
                    attached.append(artifact_id)
        attachments = []
        for artifact_id in attached:
            artifact = session.get(ArtifactRow, artifact_id)
            if artifact is None or artifact.trashed_at is not None:
                continue
            chunks = search.chunks(session, artifact_id)
            text = "\n\n".join(
                f"### {c.heading}\n{c.body}" if c.heading else c.body for c in chunks
            )
            attachments.append(Attachment(artifact_id, artifact.path, text, artifact.text_note))
    recent = [r for r in rows if r.id > chat_state.summary_upto]
    return History([as_openai(r) for r in recent], attachments, chat_state)


def as_openai(row: MessageRow) -> dict:
    if row.role == "tool":
        return {
            "id": row.id,
            "role": "tool",
            "tool_call_id": row.tool_call_id,
            "content": row.content,
            "name": row.tool_name,
        }
    message: dict = {"id": row.id, "role": row.role, "content": row.content}
    if row.tool_calls:
        message["tool_calls"] = json.loads(row.tool_calls)
    return message


def store_message(run: TurnRun, **fields: object) -> int:
    with run.sessions.begin() as session:
        row = MessageRow(session_id=run.session_id, **fields)
        session.add(row)
        chat = session.get(SessionRow, run.session_id)
        if chat is not None:
            chat.updated_at = now()
        session.flush()
        return row.id


# --- the model call ------------------------------------------------------------------------


@dataclass
class Reply:
    content: str = ""
    calls: list[dict] = field(default_factory=list)  # OpenAI tool_calls
    tokens: int = 0
    first_token_at: float | None = None
    tps: float | None = None


async def call_model(run: TurnRun, history: History) -> Reply:
    async with run.runtime.lease("main", Priority.CHAT) as lease:
        if not run.stats.get("model_sent"):
            run.emit({"type": "model", "model_id": lease.model_id, "ctx": lease.plan.ctx})
            run.stats["model_sent"] = True
        built = await build_context(run, history, lease.plan.ctx, _counter(run, lease))
        if built.left_out or built.released or built.stubbed_files or built.pins_left_out:
            run.emit(
                {
                    "type": "context",
                    "left_out": built.left_out,
                    "released": built.released,
                    "stubbed_files": built.stubbed_files,
                    "pins_left_out": built.pins_left_out,
                }
            )
        run.emit({"type": "usage", "parts": built.parts, "budget": built.budget})
        answer = answer_reserve(lease.plan.ctx)
        body = {
            "messages": built.messages,
            "tools": run.registry.schemas(),
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": answer,
            "temperature": TEMPERATURE,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        async with _room(run, lease, sum(built.parts.values()) + answer):
            return await _stream(run, lease.client, body)


@contextlib.asynccontextmanager
async def _room(run: TurnRun, lease, tokens: int) -> AsyncIterator[None]:  # noqa: ANN001
    """Hold `tokens` of the model's context for one call: the chats at once share it (#222).
    While the other chats' calls leave no room, this chat says it waits for its turn."""
    waited = False

    def on_wait() -> None:
        nonlocal waited
        waited = True
        run.emit({"type": "queue", "waiting": True})

    async with run.runtime.hold_context(lease, tokens, on_wait=on_wait):
        if waited:
            run.emit({"type": "queue", "waiting": False})
        yield


async def build_context(run: TurnRun, history: History, ctx: int, counter: Counter) -> Built:
    try:
        return await build(
            system=system_prompt(
                run.project.name,
                sandbox=run.registry.get("code_run") is not None,
                web=run.registry.get("web_search") is not None,
            ),
            tools=run.registry.schemas(),
            attachments=history.attachments,
            history=history.messages,
            ctx=ctx,
            counter=counter,
            pins=[(p.kind, p.text) for p in history.state.pinned],
            summary=history.state.summary,
            followups=[f.label for f in history.state.followups if f.tool],  # not notices
            closing=child_rules(run.user),
        )
    except ContextTooSmall as exc:
        raise TurnFailed(str(exc)) from None


# --- compaction, after a turn ----------------------------------------------------------------


async def maybe_compact(run: TurnRun) -> None:
    """If the next call would be over COMPACT_AT of the context, fold the oldest turns into
    the summary. Never fails the turn: a problem is reported and the old summary stays."""
    try:
        history = await run_in_threadpool(load_history, run)
        async with run.runtime.lease("main", Priority.CHAT) as lease:
            counter = _counter(run, lease)
            built = await build_context(run, history, lease.plan.ctx, counter)
            used = sum(built.parts.values())
            if used <= compaction.COMPACT_AT * built.budget and not built.left_out:
                return
            turns = split_turns(history.messages)
            sizes = [sum([await counter.message(m) for m in turn]) for turn in turns]
            fixed = used - built.parts["turns"] - built.parts["summary"]
            folded_count = compaction.fold_point(sizes, fixed, built.budget)
            if folded_count == 0:
                return
            folded = [m for turn in turns[:folded_count] for m in turn]
            run.emit({"type": "compacting"})
            async with _room(run, lease, used + compaction.SUMMARY_TOKENS):
                summary = await compaction.write_summary(
                    lease.client, history.state.summary, folded
                )
            summary_tokens = await counter.count(summary)  # while the runner is still ours
        await run_in_threadpool(
            state.save_summary, run.sessions, run.session_id, summary, folded[-1]["id"]
        )
        run.emit(
            {
                "type": "compacted",
                "summarised": len(folded),
                "before": used,
                "after": fixed + summary_tokens + sum(sizes[folded_count:]),
                "budget": built.budget,
            }
        )
    except (
        compaction.SummaryFailed,
        TurnFailed,
        NotAvailable,
        RunnerError,
        httpx2.HTTPError,
    ) as exc:
        run.emit(
            {
                "type": "compaction_failed",
                "detail": str(exc).splitlines()[0] if str(exc) else type(exc).__name__,
            }
        )


def _counter(run: TurnRun, lease) -> Counter:  # noqa: ANN001 — a runtime lease
    """A counter on the leased model's tokenizer, remembering into the chat's counts for that
    model (another model's tokenizer counts differently)."""
    return Counter(runner_tokenizer(lease.client), run.token_counts.setdefault(lease.model_id, {}))


async def _stream(run: TurnRun, client: httpx2.AsyncClient, body: dict) -> Reply:
    reply = Reply()
    calls: dict[int, dict] = {}
    async with client.stream("POST", "/v1/chat/completions", json=body) as response:
        if response.status_code != 200:
            detail = (await response.aread()).decode(errors="replace")[:500]
            raise TurnFailed(f"Model error: {detail}")
        async for line in response.aiter_lines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            try:
                chunk = json.loads(line.removeprefix("data: "))
            except json.JSONDecodeError:
                raise TurnFailed("The model server sent a malformed reply.") from None
            if chunk.get("error"):  # failed after the 200, e.g. a slot out of the shared context
                raise TurnFailed(f"Model error: {_stream_error(chunk['error'])}")
            usage = chunk.get("usage") or {}
            if usage.get("completion_tokens"):
                reply.tokens = int(usage["completion_tokens"])
            timings = chunk.get("timings") or {}
            if timings.get("predicted_per_second"):
                reply.tps = float(timings["predicted_per_second"])
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    if reply.first_token_at is None:
                        reply.first_token_at = time.perf_counter()
                    reply.content += delta["content"]
                    run.emit({"type": "delta", "text": delta["content"]})
                for part in delta.get("tool_calls") or []:
                    slot = calls.setdefault(
                        int(part.get("index", 0)),
                        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    if part.get("id"):
                        slot["id"] = part["id"]
                    function = part.get("function") or {}
                    slot["function"]["name"] += function.get("name") or ""
                    slot["function"]["arguments"] += function.get("arguments") or ""
                    if reply.first_token_at is None:
                        reply.first_token_at = time.perf_counter()
    if reply.tps is None and reply.tokens > 1 and reply.first_token_at is not None:
        # A server that reports no speed of its own: the tokens after the first, over
        # the time since it arrived.
        elapsed = time.perf_counter() - reply.first_token_at
        if elapsed > 0:
            reply.tps = (reply.tokens - 1) / elapsed
    reply.calls = [calls[i] for i in sorted(calls)]
    for i, call in enumerate(reply.calls):
        call["id"] = call["id"] or f"call_{int(time.time() * 1000)}_{i}"
    return reply


def _stream_error(error: object) -> str:
    """What an error chunk says: llama-server sends {"message": …, "code": …, "type": …}; a
    server that sends a plain string, or something else, is said as it came."""
    message = error.get("message") if isinstance(error, dict) else error
    return str(message or error)[:500]


# --- tools ---------------------------------------------------------------------------------


async def run_tool(
    run: TurnRun,
    call: dict,
    failures: dict[str, int],
    failed: dict[tuple[str, str], str] | None = None,
    *,
    forced: bool = False,
    allowed: bool = False,
    fixes: int | None = None,
) -> ToolResult:
    """Validate, confirm when the tool asks first, run. Raises TurnFailed on a second
    invalid call in this turn. `failed` holds this turn's calls that failed, by tool and
    arguments, with why: the same call again isn't run, or asked about on a card, again."""
    function = call["function"]
    tool = run.registry.get(function["name"])
    shown = tool.name if tool else function["name"]
    run.emit(
        {"type": "tool", "call_id": call["id"], "name": shown, "arguments": function["arguments"]}
    )
    if tool is None:
        known = ", ".join(t.wire_name for t in run.registry.all())
        return ToolResult(f"Error: there is no tool {function['name']!r}. Tools: {known}.")
    try:
        params = tool.validate(function["arguments"])
    except ToolError as exc:
        failures[tool.name] = failures.get(tool.name, 0) + 1
        if failures[tool.name] > 1:
            raise TurnFailed(str(exc)) from None
        return ToolResult(f"Error: {exc} Fix the arguments and call it again.")
    # The 4B tries a refused address again and again (2026-10-20: a 403 page four times in
    # one answer): it would fail the same way, after the same card.
    key = (tool.name, params.model_dump_json())
    if failed is not None and key in failed:
        return ToolResult(
            f"Error: {tool.name} already failed with these arguments in this answer: "
            f"{failed[key]} Don't call it with them again: use what you have, or say it "
            "didn't work."
        )

    async def ask(question: str, kind: str = "allow") -> bool:
        return await _confirm(run, call, tool.name, question, function["arguments"], kind)

    context = ToolContext(
        project=run.project,
        sessions=run.sessions,  # type: ignore[arg-type]
        user=run.user,
        session_id=run.session_id,
        turn_state=run.turn_state,
        confirm=ask,
        emit=lambda event: run.emit({**event, "call_id": call["id"]}),
        runtime=run.runtime,
        downloads=run.downloads,
        sandbox=run.sandbox,
        ocr_jobs=run.ocr_jobs,
        images=run.images,
        registry=run.registry,
        allowed=allowed,
        fixes=fixes,
    )
    arguments = function["arguments"]
    if tool.prepare is not None:
        # Before anything is asked: the card shows, and the tool runs with, what it returns
        try:
            params = await tool.prepare(context, params)
        except ToolError as exc:
            return _failure(failed, key, exc)
        arguments = params.model_dump_json()
    card = tool.confirm and (not forced or tool.card_when_forced)
    if forced and not card and tool.forced_question is not None:
        # The person asked for it themselves: a card only for what they couldn't have known
        try:
            question = await run_in_threadpool(tool.forced_question, context, params)
        except ToolError as exc:
            return _failure(failed, key, exc)
        if question is not None and not await _confirm(run, call, tool.name, question, arguments):
            return ToolResult(f"The person declined: {tool.name} was not run. Don't retry it.")
    elif card:
        try:
            question = (
                await run_in_threadpool(tool.confirm_text, context, params)
                if tool.confirm_text
                else f"Run {tool.name}?"
            )
            fields = (
                await run_in_threadpool(tool.confirm_fields, context, params)
                if tool.confirm_fields
                else None
            )
        except ToolError as exc:
            return _failure(failed, key, exc)
        decision = await _ask(run, call, tool.name, question, arguments, fields=fields)
        if not decision.approved:
            return ToolResult(f"The person declined: {tool.name} was not run. Don't retry it.")
        if fields and decision.values:
            try:
                params = _with_card_values(tool, params, fields, decision.values)
            except ToolError as exc:
                return ToolResult(f"Error: {exc}")
    try:
        if inspect.iscoroutinefunction(tool.run):
            # Lifted inside the stoppable task: a call the person stopped didn't work.
            work = _then_lift(tool.run(context, params), failed, tool)
            return await _run_stoppable(run, call["id"], tool, work)
        result = await run_in_threadpool(tool.run, context, params)
    except ToolError as exc:
        return _failure(failed, key, exc)
    _lift(failed, tool, result)
    return result


async def _then_lift(
    work: Awaitable[ToolResult], failed: dict[tuple[str, str], str] | None, tool: AgentTool
) -> ToolResult:
    result = await work
    _lift(failed, tool, result)
    return result


def _lift(failed: dict[tuple[str, str], str] | None, tool: AgentTool, result: ToolResult) -> None:
    """Forget this turn's failed calls that the call which just worked makes worth trying
    again (`AgentTool.retries`): a script written after a run found none can be run."""
    if failed and tool.retries is not None:
        for key in [k for k in failed if tool.retries(result, *k)]:
            del failed[key]


def _with_card_values(
    tool: AgentTool, params: BaseModel, fields: list[dict], values: dict[str, CardValue]
) -> BaseModel:
    """The tool's parameters with what the person left on the card: only the card's fields,
    validated as the model's arguments are. An "images" field can only lose pictures: what
    comes back is some of those it showed, never another path."""
    by_name = {f["name"]: f for f in fields}
    changed = {name: value for name, value in values.items() if name in by_name}
    for name, value in changed.items():
        if by_name[name]["kind"] == "images":
            if not isinstance(value, list) or not set(value) <= set(by_name[name]["value"]):
                raise ToolError(f"{name} can only keep pictures the card showed.")
        elif not isinstance(value, str):
            raise ToolError(f"{name} takes a text.")
    return tool.validate({**params.model_dump(), **changed})


async def _run_stoppable(
    run: TurnRun, call_id: str, tool: AgentTool, work: Awaitable[ToolResult]
) -> ToolResult:
    """Run an async tool as a task the person can stop on its own (`TurnManager.stop_tool`):
    stopped, it ends with a result saying so and the turn goes on. Stopping the whole turn
    still stops the turn."""
    task = asyncio.ensure_future(work)
    run.running_tools[call_id] = task
    try:
        return await task
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if task.cancelled() and not (current is not None and current.cancelling()):
            return ToolResult(
                f"The person stopped {tool.name} before it finished: nothing was made. Don't "
                "run it again unless they ask.",
                failed=True,
            )
        raise
    finally:
        run.running_tools.pop(call_id, None)


def _failure(
    failed: dict[tuple[str, str], str] | None, key: tuple[str, str], exc: ToolError
) -> ToolResult:
    if failed is not None:
        failed[key] = str(exc)
    return ToolResult(f"Error: {exc}")


async def _confirm(
    run: TurnRun, call: dict, name: str, text: str, arguments: str, kind: str = "allow"
) -> bool:
    return (await _ask(run, call, name, text, arguments, kind)).approved


async def _ask(
    run: TurnRun,
    call: dict,
    name: str,
    text: str,
    arguments: str,
    kind: str = "allow",
    *,
    fields: list[dict] | None = None,
) -> Decision:
    def create() -> int:
        with run.sessions.begin() as session:
            row = ConfirmationRow(
                session_id=run.session_id,
                tool_call_id=call["id"],
                tool=name,
                arguments=arguments,
                text=text,
                kind=kind,
            )
            session.add(row)
            session.flush()
            return row.id

    confirmation_id = await run_in_threadpool(create)
    future = run.decide(confirmation_id)
    run.emit(
        {
            "type": "confirm",
            "confirmation_id": confirmation_id,
            "call_id": call["id"],
            "name": name,
            "text": text,
            "kind": kind,  # which buttons the page shows
            **({"fields": fields} if fields else {}),  # what the person can change on it
        }
    )
    try:
        # The model is idle while the person reads the card: a job held for the chat may go
        async with run.runtime.waiting_for_person():
            decision = await future
    except asyncio.CancelledError:
        # Shielded, as a partial reply is: what the chat and the model are told must land
        await asyncio.shield(_cut_off(run, call, confirmation_id))
        raise
    await run_in_threadpool(_record_decision, run, confirmation_id, decision.approved)
    run.emit(
        {"type": "confirmed", "confirmation_id": confirmation_id, "approved": decision.approved}
    )
    return decision


def _record_decision(
    run: TurnRun, confirmation_id: int, approved: bool, cut_off: str | None = None
) -> None:
    """The person's answer; or, with `cut_off`, why the card ended unanswered."""
    with run.sessions.begin() as session:
        row = session.get(ConfirmationRow, confirmation_id)
        if row is not None and row.status == "pending":
            row.status = "cancelled" if cut_off else "approved" if approved else "declined"
            row.reason = cut_off
            row.decided_at = now()


# What the model reads for a call whose card the turn ended on, by TurnRun.stop_reason
CUT_OFF = {
    "stopped": "Not run: the turn was stopped before the person answered the card.",
    "shutdown": "Not run: Lectern shut down before the person answered the card.",
}


async def _cut_off(run: TurnRun, call: dict, confirmation_id: int) -> None:
    """The turn ended while the card waited: the card is kept, cancelled with why, and the
    call gets a result saying so. Without it the card vanished on a reload, and the model's
    history held a call with no answer."""
    # A reason with no words here (a stop added later) is kept as a Stop, not lost on a KeyError
    reason = run.stop_reason if run.stop_reason in CUT_OFF else "stopped"
    await run_in_threadpool(_record_decision, run, confirmation_id, False, reason)
    run.emit(
        {
            "type": "confirmed",
            "confirmation_id": confirmation_id,
            "approved": False,
            "reason": reason,
        }
    )
    await _record(run, call, ToolResult(CUT_OFF[reason]))


# --- the turn ------------------------------------------------------------------------------


async def run_turn(run: TurnRun) -> str:
    """Runs until the model answers without calling a tool. Returns "done", "error" or
    "stopped"; a stop (cancel) keeps what was written so far."""
    started = time.perf_counter()
    first_token: float | None = None
    tokens = 0
    tps: float | None = None
    failures: dict[str, int] = {}
    failed: dict[tuple[str, str], str] = {}
    calls_left = MAX_MODEL_CALLS
    calc = _Calc()
    calls_checked = False  # a call writing a number nobody gave: asked about once a turn
    held: _Held | None = None  # the call that check dropped, until its tool is called again
    try:
        if run.force is not None:
            forced = await _forced_call(run, failures, failed)
            if forced.answer:
                await _answer(run, forced.answer)
                return await _finish(run, started, time.perf_counter(), tps, tokens)
        if run.force is None:
            translated = await _translation(run)
            if translated:
                await _answer(run, translated)
                return await _finish(run, started, time.perf_counter(), tps, tokens)
        while calls_left:
            calls_left -= 1
            history = await run_in_threadpool(load_history, run)
            # A reply that could be a sum from memory isn't shown until it's known not to be
            may_check = not calc.started and _may_check(run, history)
            hold = may_check or held is not None or calc.failed
            reply = await _call(run, _with_held(history, held), hold=hold)
            first_token = first_token or reply.first_token_at
            tokens += reply.tokens
            tps = reply.tps or tps
            if may_check and not reply.calls and _worked_out(run, history, reply.content, calc):
                # A number from memory: Lectern computes it, and the draft is never shown
                calc.started = True
                explicit = asks_to_work_out(_asked(history))
                if calls_left < 2 and explicit:  # the arguments, then the answer from it
                    calc.failed = True
                elif calls_left < 2:  # asked for no number: the draft stands, saying so
                    reply = Reply(content=f"{reply.content}\n\n{NOT_CALCULATED}", calls=[])
                else:
                    calls_left -= 1
                    try:
                        result = await _calculate(run, history, failures, failed, explicit)
                    except TurnFailed:  # no arguments, so no call
                        if explicit:
                            calc.failed = True
                            continue  # the next reply is held, and gives no guess
                        # Asked for no number: the draft stands, saying it wasn't calculated
                        reply = Reply(content=f"{reply.content}\n\n{NOT_CALCULATED}", calls=[])
                        result = None
                    if result is not None:
                        calc.fail(result)
                        if explicit or not calc.failed:
                            continue
                        # Asked for no number, and the model said there was one to work out:
                        # failed, it gets no more script runs, and no guess goes out
                        reply = Reply(content=CALC_FAILED, calls=[])
                    # None: nothing to calculate, the model said; the draft stands as it is
            if calc.failed and not reply.calls and _worked_out(run, history, reply.content, calc):
                # The calculation failed: what the reply states instead would be a guess
                reply = Reply(content=CALC_FAILED, calls=[])
            if held and not held.guarded and not reply.calls and calls_left:
                held.guarded = True  # the turn would end without the held call: asked once
                calls_left -= 1
                guard = await _call(run, _with_guard(history, reply.content, held), hold=True)
                tokens += guard.tokens
                tps = guard.tps or tps
                if guard.calls:  # it goes on: the text reply is dropped, never shown
                    reply = guard
            unchecked = [] if calls_checked or not calls_left else _unchecked(run, history, reply)
            if unchecked:
                calls_checked = True
                calls_left -= 1
                check = await _call(run, _with_call_check(history, unchecked), hold=True)
                tokens += check.tokens
                tps = check.tps or tps
                if check.calls:  # an exact result: computed first, the draft calls dropped
                    reply = check
                    held = unchecked[0]
                    if not hold:  # a held reply is shown below; this one's text was streamed
                        _show(run, reply.content)
            if held and any(c["function"]["name"] == held.tool for c in reply.calls):
                held = None  # made again, as it was or changed: the model's call now
            if hold and _show(run, reply.content):
                first_token = first_token or time.perf_counter()  # when it was seen
            message_id = await run_in_threadpool(
                lambda r=reply: store_message(
                    run,
                    role="assistant",
                    content=r.content,
                    tool_calls=json.dumps(r.calls) if r.calls else None,
                )
            )
            run.stats["partial"] = ""  # stored
            run.emit({"type": "assistant", "message_id": message_id, "tool_calls": reply.calls})
            if not reply.calls:
                return await _finish(run, started, first_token, tps, tokens)
            answers: list[str] = []
            for call in reply.calls:
                try:
                    result = await run_tool(run, call, failures, failed)
                except (TurnFailed, NotAvailable, RunnerError, DownloadError, httpx2.HTTPError):
                    raise  # each ends the turn its own way, below
                except Exception as exc:  # noqa: BLE001 — ends the turn below, said in the chat
                    # The call gets its result all the same: without one, the next turn's model
                    # saw a call that never ended, and said the script "wasn't run yet".
                    await _record(run, call, ToolResult(f"Error: {_unexpected(exc)}"))
                    raise
                await _record(run, call, result)
                if call["function"]["name"] in _CALCULATIONS:  # the model's own calculation
                    calc.fail(result)
                if result.answer:
                    answers.append(result.answer)
            if answers:  # a tool gave the answer itself: it is the reply, as it stands
                await _answer(run, "\n\n".join(answers))
                first_token = first_token or time.perf_counter()
                return await _finish(run, started, first_token, tps, tokens)
        raise TurnFailed(
            f"Stopped after {MAX_MODEL_CALLS} model calls without an answer. Ask again, "
            "or split the request."
        )
    except TurnFailed as exc:
        run.emit({"type": "error", "detail": str(exc)})
        return "error"
    except NotAvailable as exc:
        run.emit({"type": "error", "detail": str(exc)})
        return "error"
    except (RunnerError, DownloadError) as exc:
        run.emit({"type": "error", "detail": str(exc).splitlines()[0]})
        return "error"
    except httpx2.HTTPError as exc:
        run.emit({"type": "error", "detail": f"Lost the model server: {exc}"})
        return "error"
    except Exception as exc:  # noqa: BLE001 — anything else a tool or a step raised
        # Uncaught, it ended the turn's task with nothing said: the chat showed "Working…" for
        # good, and Stop and a reload couldn't end it (docs/acceptance/m4.md, Windows results).
        log.exception("A chat turn failed unexpectedly (project %s, chat %s)",
                      run.project.id, run.session_id)  # fmt: skip
        detail = f"Something went wrong ({_unexpected(exc)}). It's in the log."
        run.emit({"type": "error", "detail": detail})
        return "error"
    except asyncio.CancelledError:
        partial = run.stats.get("partial", "")
        if partial:
            await asyncio.shield(
                run_in_threadpool(lambda: store_message(run, role="assistant", content=partial))
            )
        run.emit({"type": "stopped"})
        return "stopped"


async def _finish(
    run: TurnRun, started: float, first_token: float | None, tps: float | None, tokens: int
) -> str:
    """The turn has its answer: say so, and fold old turns into the summary if it's time."""
    run.emit(
        {
            "type": "done",
            "ttft": round(first_token - started, 3) if first_token else None,
            "tps": round(tps, 1) if tps else None,
            "tokens": tokens + run.argument_tokens,
        }
    )
    try:
        await maybe_compact(run)
    except asyncio.CancelledError:
        # Stop while old turns were being folded: the answer is stored and stands, and the
        # summary is made after a later turn. The task is no longer being cancelled, and says
        # so (a timeout or task group around it reads that).
        if (task := asyncio.current_task()) is not None:
            task.uncancel()
        run.emit({"type": "compaction_failed", "detail": "stopped"})
    return "done"


async def _answer(run: TurnRun, text: str) -> None:
    """A tool's answer as the turn's reply: shown all at once and stored, as a held reply is."""
    run.emit({"type": "delta", "text": text})
    message_id = await run_in_threadpool(lambda: store_message(run, role="assistant", content=text))
    run.emit({"type": "assistant", "message_id": message_id, "tool_calls": None})


# --- a tool the person asked for directly ------------------------------------------------------

FORCED_ARGUMENTS_TOKENS = 600


async def _forced_call(
    run: TurnRun, failures: dict[str, int], failed: dict[tuple[str, str], str]
) -> ToolResult:
    """The tool the person asked for with their message (`run.force`), run before the model
    answers: the model writes the arguments the person didn't give, held to the tool's schema;
    the call and its result go into the transcript like any other. `tool_choice` can't do this:
    llama-server doesn't enforce it, and the 4B answers in text instead."""
    force = run.force or {}
    tool = next((t for t in run.registry.all() if t.name == force.get("name")), None)
    if tool is None or tool.forced_question is None:
        raise TurnFailed(f"{force.get('name')} can't be asked for directly here.")
    given = dict(force.get("arguments") or {})
    history = await run_in_threadpool(load_history, run)
    schema = tool.params.model_json_schema()
    wanted = [k for k in schema.get("required", []) if k not in given]
    ask = (
        f"Write the arguments for {tool.name} from what I just asked: {tool.description} "
        "Answer with the JSON only."
    )
    written = await _write_arguments(run, history, tool, ask, wanted) if wanted else {}
    return await _lecterns_call(run, tool, {**written, **given}, failures, failed, forced=True)


async def _translation(run: TurnRun) -> str | None:
    """A message that plainly asks for a translation (`asks_to_translate`) is translated by
    Lectern: the model writes only the arguments of `translate`, held to their schema, as it
    would for a calculation; a prompt alone doesn't make every model call the tool. The
    translation, when it is text, is the answer as it stands. None: not such a message, or the
    call didn't come about (no arguments, an error, a file's translation, which the model
    tells the person of): the turn goes on as usual, with whatever was stored in it."""
    tool = run.registry.get("translate")
    if tool is None:
        return None
    history = await run_in_threadpool(load_history, run)
    if not history.messages or history.messages[-1]["role"] != "user":
        return None
    if not asks_to_translate(_asked(history)):
        return None
    log.info("A message asks for a translation: Lectern calls translate (project %s, chat %s)",
             run.project.id, run.session_id)  # fmt: skip
    try:
        arguments = await _write_arguments(
            run, history, tool, TRANSLATE_ARGUMENTS, ["source", "target"], optional=("text", "file")
        )
    except TurnFailed:  # no arguments: the model answers as it would
        return None
    if not _is_given(history, arguments.get("text")):
        return None  # the model wrote its own words into `text`: never translate those
    result = await _lecterns_call(run, tool, arguments, {}, {})
    return result.answer


def _is_given(history: History, text: object) -> bool:
    """`text` (None: a file is named instead) is a passage of the conversation, whitespace
    aside: what the person gave, or an earlier reply or tool result they mean by "that", and
    not the request itself (the 4B copied "Translate notes.md into Ukrainian" as the text)."""
    if text is None:
        return True
    if not isinstance(text, str):
        return False
    if asks_to_translate(text):
        return False  # the request itself, copied as the text: "Translate notes.md into Ukrainian"

    def squeezed(value: str) -> str:
        return " ".join(value.split()).casefold()

    seen = [str(m.get("content") or "") for m in history.messages]
    seen += [attached.text for attached in history.attachments]
    return squeezed(text) in squeezed("\n".join(seen))


async def _lecterns_call(
    run: TurnRun,
    tool: AgentTool,
    arguments: dict,
    failures: dict[str, int],
    failed: dict[tuple[str, str], str],
    *,
    forced: bool = False,
    fixes: int | None = None,
) -> ToolResult:
    """A call Lectern makes for the model, run and stored like one the model made. `fixes`:
    fewer than code.write's own (`ToolContext.fixes`)."""
    call = {
        "id": f"call_{uuid.uuid4().hex[:12]}",
        "type": "function",
        "function": {
            "name": tool.wire_name,
            "arguments": json.dumps(arguments, ensure_ascii=False),
        },
    }
    message_id = await run_in_threadpool(
        lambda: store_message(run, role="assistant", content="", tool_calls=json.dumps([call]))
    )
    run.emit({"type": "assistant", "message_id": message_id, "tool_calls": [call]})
    result = await run_tool(run, call, failures, failed, forced=forced, fixes=fixes)
    await _record(run, call, result)
    return result


async def _write_arguments(
    run: TurnRun,
    history: History,
    tool: AgentTool,
    ask: str,
    wanted: list[str],
    optional: tuple[str, ...] = (),
    choice: dict[str, dict] | None = None,
) -> dict:
    """The arguments `wanted` (and those `optional`, if the model gives them), written by the
    chat's model from the conversation and `ask`, its answer held to a JSON schema of just
    those. `choice`: properties that aren't the tool's, asked for first (and returned)."""
    schema = tool.params.model_json_schema()
    properties = dict(choice or {})
    properties.update({k: _plain(schema["properties"][k]) for k in (*wanted, *optional)})
    wanted = [*(choice or {}), *wanted]
    async with run.runtime.lease("main", Priority.CHAT) as lease:
        built = await build_context(run, history, lease.plan.ctx, _counter(run, lease))
        body = {
            "messages": [*built.messages, {"role": "user", "content": ask}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": tool.wire_name,
                    "schema": {"type": "object", "properties": properties, "required": wanted},
                },
            },
            "max_tokens": FORCED_ARGUMENTS_TOKENS,
            "temperature": TEMPERATURE,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        tokens = sum(built.parts.values()) + await _counter(run, lease).count(ask)
        async with _room(run, lease, tokens + FORCED_ARGUMENTS_TOKENS):
            response = await lease.client.post("/v1/chat/completions", json=body)
        response.raise_for_status()
    usage = response.json().get("usage") or {}
    run.argument_tokens += int(usage.get("completion_tokens") or 0)
    try:
        written = json.loads(response.json()["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        raise TurnFailed(f"The model didn't write the arguments for {tool.name}.") from None
    if not isinstance(written, dict):
        raise TurnFailed(f"The model didn't write the arguments for {tool.name}.")
    return {k: written[k] for k in (*wanted, *optional) if k in written}  # choice included


def _plain(prop: dict) -> dict:
    """A property's schema without what a JSON-schema grammar doesn't need: titles, and a
    pattern its validator makes good anyway (code.write cleans the name it is given)."""
    return {k: v for k, v in prop.items() if k not in ("title", "default", "pattern")}


async def _record(run: TurnRun, call: dict, result: ToolResult) -> None:
    """A tool call's result: stored in the transcript, and shown on the call's line."""
    await run_in_threadpool(
        lambda: store_message(
            run,
            role="tool",
            content=result.text,
            tool_call_id=call["id"],
            tool_name=(run.registry.get(call["function"]["name"]) or _Unknown).name,
            refs=json.dumps(result.refs) if result.refs else None,
        )
    )
    run.emit(
        {
            "type": "tool_result",
            "call_id": call["id"],
            "text": result.text[:RESULT_PREVIEW],
            "error": result.text.startswith("Error:"),
            "refs": result.refs,
            "action": result.action,
        }
    )


def _unexpected(exc: BaseException) -> str:
    """An error nothing expected, in a line: its type and the first line of its message."""
    reason = (str(exc).splitlines() or [""])[0][:ERROR_DETAIL]
    return f"{type(exc).__name__}: {reason}" if reason else type(exc).__name__


class _Unknown:
    name = "unknown"


async def _call(run: TurnRun, history: History, *, hold: bool = False) -> Reply:
    """call_model, keeping the text streamed so far in `stats["partial"]`, so a stop in the
    middle of a reply can still store it. `hold`: the reply's text isn't streamed, however
    long it is (a sum worked out from memory can run to thousands of characters: March's
    working days, day by day, in 1,917); the loop shows it once it's checked, and a stop
    meanwhile stores none of it: nobody saw it."""
    original = run.emit
    run.stats["partial"] = ""

    def emit(event: dict) -> None:
        if event.get("type") == "delta":
            if hold:
                return
            run.stats["partial"] += event["text"]
        original(event)

    run.emit = emit
    try:
        reply = await call_model(run, history)
    finally:
        run.emit = original
    if hold:  # its first token is when the person first saw text: when it's shown
        reply.first_token_at = None
    return reply


# --- the exact-results check (docs/acceptance/m1b.md) -------------------------------------


# Tools that only read the project. A reply after them still answers the person's message, and
# can still be a sum from memory: csv-count on the 4B found its file, read it, and counted in
# text (2026-10-19).
READS = frozenset(
    {"project.list", "project.find", "project.search", "document.outline", "document.read"}
)


def _may_check(run: TurnRun, history: History) -> bool:
    """A reply to the person's message could state a sum from memory: the sandbox is running
    (its tools are offered only then), and the turn answers that message itself, right after
    it or after tools that only read (not a follow-up after another tool, an export once an
    OCR session finished: its person's message is an older one). Whether the message has a
    number in it doesn't decide it: a count asked in words ("from one to two hundred") has
    none, and the 4B answered it from memory 3 times in 3 (2026-10-23)."""
    if run.registry.get("code_run") is None:
        return False
    for message in reversed(history.messages):
        if message["role"] == "user":
            return True
        if message["role"] == "tool" and message.get("name") not in READS:
            return False
    return False


_CODE_WRITE = "code_write"
_CALCULATIONS = frozenset({"code_write", "code_run"})
# What the chat says when the calculation Lectern started, or the model's own, failed and the
# reply would give a number no script computed instead.
CALC_FAILED = (
    "I couldn't calculate this, so I'm not giving a number that wasn't computed. Ask again, or "
    "give the numbers in another way."
)


# Added to a held reply whose numbers were to be computed, when the model couldn't write the
# arguments for it, though the question asked for no number: the reply stands, and says so.
NOT_CALCULATED = "(Lectern couldn't check these numbers with a calculation.)"


@dataclass
class _Calc:
    """The turn's calculation: whether Lectern has started one, whether the latest one,
    Lectern's or the model's, failed, and the results of those that failed (their numbers
    aren't given: they are a test run's)."""

    started: bool = False
    failed: bool = False
    failed_results: set[str] = field(default_factory=set)

    def fail(self, result: ToolResult) -> None:
        """Note a code.write or code.run result: a calculation that didn't happen is an error
        (no script, one that couldn't be written, a sandbox that failed), a run that exited
        with an error, timed out or printed nothing, or one the person stopped."""
        self.failed = result.failed or result.text.startswith("Error:")
        if self.failed:
            self.failed_results.add(result.text)


def _worked_out(run: TurnRun, history: History, draft: str, calc: _Calc) -> list[str]:
    """What in a reply looks worked out (`numbers.worked_out`) that no message of the person's,
    no tool result but a failed calculation's, no pin, summary or attached file gave, nor
    today's date where the reply writes it as a date."""
    texts = [
        str(message.get("content") or "")
        for message in history.messages
        if message["role"] == "user"
        or (message["role"] == "tool" and message.get("content") not in calc.failed_results)
    ]
    texts += [pin.text for pin in history.state.pinned]
    texts += [history.state.summary, *(attached.text for attached in history.attachments)]
    given = {n for text in texts for n in numbers_in(text)}
    return worked_out(draft, given, _asked(history), "\n".join(texts), today=date.today())


# Fixes a script Lectern starts for a question that asked for no number may get: one, so a
# calculation that wasn't needed can't cost minutes (the 9B's ru-ideas took 117 s with three).
QUICK_FIXES = 1


async def _calculate(
    run: TurnRun,
    history: History,
    failures: dict[str, int],
    failed: dict[tuple[str, str], str],
    explicit: bool,
) -> ToolResult | None:
    """code.write for the person's question, started by Lectern: the model writes only its
    arguments, held to their JSON schema (llama-server doesn't enforce `tool_choice`), and the
    call and its result go into the transcript as the model's would. When the question itself
    asked for no number (`explicit` false), the schema lets the model say there is nothing to
    calculate instead: then nothing runs, and None is returned. Otherwise there is no way
    out. TurnFailed: the model didn't write the arguments."""
    tool = run.registry.get(_CODE_WRITE)
    if tool is None:
        return ToolResult("Error: there is no script sandbox to compute this with.")
    log.info("A reply stated a number no tool gave: Lectern computes it (project %s, chat %s)",
             run.project.id, run.session_id)  # fmt: skip
    choice = None if explicit else {"calculate": {"type": "boolean"}}
    arguments = await _write_arguments(
        run, history, tool, CALC_ARGUMENTS if explicit else CALC_OR_NOTHING,
        ["name", "brief"], optional=("inputs",), choice=choice,
    )  # fmt: skip
    if not explicit and arguments.pop("calculate", True) is False:
        log.info("Nothing to calculate, the model said (project %s, chat %s)",
                 run.project.id, run.session_id)  # fmt: skip
        return None
    fixes = None if explicit else QUICK_FIXES
    return await _lecterns_call(run, tool, arguments, failures, failed, fixes=fixes)


def _asked(history: History) -> str:
    """The person's latest message in the turn so far."""
    return next(
        (str(m.get("content") or "") for m in reversed(history.messages) if m["role"] == "user"),
        "",
    )


CALL_QUOTE_CHARS = 600  # how much of a held call's arguments the check, note and guard quote


@dataclass
class _Held:
    """A call the call check dropped so its number is computed first: kept for the rest of the
    turn, never stored, until the model calls its tool again."""

    tool: str  # its wire name
    params: BaseModel  # what it would have sent, validated
    numbers: list[str]  # the numbers no message gave
    guarded: bool = False  # the end-of-turn guard has asked about it

    def quoted(self, *, blank: bool) -> str:
        """The call's arguments as the model writes them (pdf.edit's `find`s beside their
        `replace`s), cut to CALL_QUOTE_CHARS. `blank`: each unchecked number in its text is
        HELD_BLANK instead, so the model can't copy the number it worked out in its head."""
        arguments = self.params.model_dump(exclude_defaults=True)
        if blank:
            arguments = _blanked(arguments, self.numbers)
        text = json.dumps(arguments, ensure_ascii=False)
        return text if len(text) <= CALL_QUOTE_CHARS else text[:CALL_QUOTE_CHARS] + "…"


def _blanked(value: object, numbers: list[str]) -> object:
    """`value` with each of `numbers` in its strings replaced by HELD_BLANK where it stands as
    a number of its own: "5" in "Fee 5", not in "150.00" or "5.50". Not in other fields (a
    page number)."""
    if isinstance(value, str):
        for number in numbers:
            alone = rf"(?<![\d.,]){re.escape(number)}(?![.,]?\d)"
            value = re.sub(alone, lambda _: HELD_BLANK, value)
        return value
    if isinstance(value, dict):
        return {key: _blanked(item, numbers) for key, item in value.items()}
    if isinstance(value, list):
        return [_blanked(item, numbers) for item in value]
    return value


def _unchecked(run: TurnRun, history: History, reply: Reply) -> list[_Held]:
    """Each call in the reply to a tool that writes the person's content (`writes`) that would
    write numbers no message, tool result, pin, summary or attached file gave, nor the text it
    writes over (pdf.edit's `find`). Only while the sandbox is offered: the check asks for
    code_run. A call whose arguments don't validate isn't looked at; running it fails."""
    if not reply.calls or run.registry.get("code_run") is None:
        return []
    given = {
        n
        for message in history.messages
        if message["role"] in ("user", "tool")
        for n in numbers_in(str(message.get("content") or ""))
    }
    given.update(n for pin in history.state.pinned for n in numbers_in(pin.text))
    given.update(numbers_in(history.state.summary))
    given.update(n for attached in history.attachments for n in numbers_in(attached.text))
    found = []
    for call in reply.calls:
        tool = run.registry.get(call["function"]["name"])
        if tool is None or tool.writes is None:
            continue
        try:
            params = tool.validate(call["function"]["arguments"])
            written, over = tool.writes(params)
        except ToolError:
            continue
        known = given | set(numbers_in(over))
        new = [
            raw
            for raw, value in written_numbers(LIST_MARKER.sub("", written))
            if value not in known
        ]
        if new:
            found.append(_Held(tool.wire_name, params, list(dict.fromkeys(new))))
    return found


def _with_call_check(history: History, unchecked: list[_Held]) -> History:
    """The turn so far and the question, which quotes the call's arguments, so the model redoes
    all of it, not only the total. The draft call itself isn't shown: a call with no result in
    front of the model made it say the work "wasn't done yet". Not stored."""
    numbers = ", ".join(n for held in unchecked for n in held.numbers)
    first = unchecked[0]
    text = CALL_CHECK.format(tool=first.tool, numbers=numbers, arguments=first.quoted(blank=False))
    asked = {"id": None, "role": "user", "content": text}
    return History([*history.messages, asked], history.attachments, history.state)


def _with_held(history: History, held: _Held | None) -> History:
    """The turn so far and, while a call is held, a note quoting it whole, so the model makes it
    again with every edit, not only the computed number (blanked). Not stored."""
    if held is None:
        return history
    text = HELD_NOTE.format(tool=held.tool, blank=HELD_BLANK, arguments=held.quoted(blank=True))
    noted = {"id": None, "role": "user", "content": text}
    return History([*history.messages, noted], history.attachments, history.state)


def _with_guard(history: History, draft: str, held: _Held) -> History:
    """The turn so far, the reply that would end it, and the question why the held call wasn't
    made. Neither is stored: the reply stands unless the answer makes a call."""
    question = HELD_GUARD.format(
        tool=held.tool, blank=HELD_BLANK, arguments=held.quoted(blank=True)
    )
    asked = [
        {"id": None, "role": "assistant", "content": draft},
        {"id": None, "role": "user", "content": question},
    ]
    return History([*history.messages, *asked], history.attachments, history.state)


def _show(run: TurnRun, text: str) -> bool:
    """A held reply's text, once it stands: all at once. Whether there was any."""
    if text:
        run.emit({"type": "delta", "text": text})
    return bool(text)
