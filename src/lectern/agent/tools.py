"""The contract every agent tool follows, core or module.

A tool has a dotted name (`project.find`) shown in the chat, and a wire name (`project_find`)
the model sees: OpenAI-style function names allow only letters, digits, `_` and `-`. Its
parameters are a pydantic model, which gives both the JSON schema the model gets and the
validation of what the model sends. A tool never returns more than `max_tokens`: a longer
result comes back as a page plus a cursor, and calling again with the cursor continues it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from lectern.core.auth import User
from lectern.projects.store import Project

CHARS_PER_TOKEN = 3  # a rough, cautious estimate; the context builder counts real tokens
DEFAULT_MAX_TOKENS = 800


async def _nobody_to_ask(_question: str, kind: str = "allow") -> bool:
    return False


class ToolError(Exception):
    """A failure the model should see and can react to (unknown file, bad range…)."""


# What the person left in one of a card's fields: a text or a choice, or the pictures of an
# "images" field they kept.
CardValue = str | list[str]


@dataclass(frozen=True)
class Decision:
    """The person's answer to a card: yes or no, and on a card with fields, the values they
    left there (field name → value), which the tool runs with instead of the model's."""

    approved: bool
    values: dict[str, CardValue] | None = None


@dataclass
class ToolContext:
    project: Project
    sessions: sessionmaker[Session]  # the project's database
    user: User
    session_id: int  # the chat running the tool
    # How the chat is doing: "idle" | "running" | "waiting", by session id.
    turn_state: Callable[[int], str] = lambda _session_id: "idle"
    # For tools that wait: ask the person with a card (True = Run), and report progress
    # to the chat ({"type": "progress", ...}). Outside a turn, nobody can answer: refuse.
    # The card's kind names its buttons: "allow" (Run / Cancel) or "retry" (Try
    # again / Stop); True is the first either way.
    confirm: Callable[..., Awaitable[bool]] = field(default=_nobody_to_ask)
    emit: Callable[[dict], None] = lambda _event: None
    # Services a module's tools use; None where the app doesn't provide them (tests).
    runtime: Any = None  # lectern.runtime.supervisor.ModelRuntime
    downloads: Any = None  # lectern.downloads.manager.DownloadManager
    sandbox: Any = None  # lectern.modules.sandbox.container.Sandbox
    ocr_jobs: Any = None  # lectern.modules.ocr.jobs.OcrJobs
    images: Any = None  # lectern.modules.image.generate.Images
    registry: Any = None  # this turn's Registry, for tools that name other tools
    # The person already allowed this call, on task.after's card: a tool that asks only
    # sometimes (artifact.write, when the message asked for no file) doesn't ask again.
    allowed: bool = False
    # What the tool's `prepare` found out, for its card and its run in this same call (the
    # context is made once per call): image.generate keeps why its prompt wasn't rewritten.
    prepared: Any = None
    # How many fixes code.write may try, when the loop wants fewer than its own (a calculation
    # Lectern started for a question that didn't ask for one). None: the tool's own.
    fixes: int | None = None


@dataclass
class ToolResult:
    text: str
    # What the tool touched, for the chat's "In this chat" list:
    # {"kind": "artifact" | "session", "id": 3, "name": "…", "ref": "#c2"}
    refs: list[dict] = field(default_factory=list)
    cursor: str | None = None
    # Something for the page to do, such as {"type": "open_tab", "tab": {...}}.
    action: dict | None = None
    # The turn's answer, word for word: shown and stored as the reply, and the turn ends with
    # no further model call (a translation: the chat model would only copy it, after loading
    # again on a small GPU, and might reword it).
    answer: str | None = None
    # The tool ran and its work didn't come about: a script that exited with an error, timed
    # out or printed nothing (code.run, code.write), or a call the person stopped.
    failed: bool = False


@dataclass(frozen=True)
class AgentTool:
    name: str
    description: str
    params: type[BaseModel]
    # Sync (the loop runs it in a worker thread) or async (awaited: tools that wait on a
    # model, a download or a container).
    run: Callable[[ToolContext, Any], ToolResult | Awaitable[ToolResult]]
    confirm: bool = False  # ask the person first
    max_tokens: int = DEFAULT_MAX_TOKENS
    # The question on the confirmation card. It runs before the card is shown, so it can
    # resolve what the tool will act on (and name it) or raise ToolError instead of asking.
    confirm_text: Callable[[ToolContext, Any], str] | None = None
    # For a tool that writes the person's content: (the text a call writes, the text it
    # writes over), from its parameters. The loop asks once before running a call that would
    # write a number no message or tool result gave (docs/agent.md, "Exact answers").
    writes: Callable[[Any], tuple[str, str]] | None = None
    # Fields the person can change on that card, each a parameter of the tool:
    # {"name": "prompt", "kind": "text" | "choice", "value": "…", "choices": [{"value": …}]},
    # or {"kind": "images", "value": [path, …]}: pictures the person can only take away.
    # Runs after confirm_text. The tool then runs with the values the card sends back.
    confirm_fields: Callable[[ToolContext, Any], list[dict]] | None = None
    # A tool the person can ask for directly (the chat's Image toggle): the model writes only
    # the arguments the person didn't give, and no card asks first, but for this question
    # when it has one (something to download first). None: the tool can't be asked for so.
    forced_question: Callable[[ToolContext, Any], str | None] | None = None
    # Asked for directly, it still shows its card (with confirm): the person approves what
    # `prepare` made of the request, not only that they wanted one.
    card_when_forced: bool = False
    # Runs before anything is asked, on every path: returns the parameters the card shows
    # and the tool runs with (image.generate rewrites its prompt for the image model here).
    # A ToolError ends the call, as from `run`.
    prepare: Callable[[ToolContext, Any], Awaitable[Any]] | None = None
    # What a call that worked makes worth trying again: given its result and a call that
    # failed earlier in the turn (that tool's name, its parameters as JSON), whether the loop
    # may run that call again instead of refusing it as a repeat. code.write: a run of the
    # script it saved (issue #224).
    retries: Callable[[ToolResult, str, str], bool] | None = None

    @property
    def wire_name(self) -> str:
        return self.name.replace(".", "_")

    def schema(self) -> dict:
        parameters = self.params.model_json_schema()
        parameters.pop("title", None)
        for prop in parameters.get("properties", {}).values():
            prop.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.wire_name,
                "description": self.description,
                "parameters": parameters,
            },
        }

    def validate(self, arguments: str | dict) -> BaseModel:
        """Parse the model's arguments. Raises ToolError with a message the model can use."""
        try:
            if isinstance(arguments, str):
                return self.params.model_validate_json(arguments or "{}")
            return self.params.model_validate(arguments)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()
            )
            raise ToolError(f"Invalid arguments for {self.name}: {problems}") from None


def page(text: str, cursor: str | None, max_tokens: int) -> tuple[str, str | None]:
    """One page of `text` within `max_tokens`, cut at a line break where possible, and the
    cursor for the rest (None when this is the last page)."""
    try:
        start = int(cursor) if cursor else 0
    except ValueError:
        raise ToolError(f"Unknown cursor {cursor!r}; call again without one.") from None
    if start < 0 or start > len(text):
        raise ToolError(f"Cursor {cursor!r} is past the end; call again without one.")
    budget = max_tokens * CHARS_PER_TOKEN
    end = start + budget
    if end >= len(text):
        return text[start:], None
    cut = text.rfind("\n", start + budget // 2, end)
    end = cut + 1 if cut != -1 else end
    remaining = len(text) - end
    return (
        f'{text[start:end]}\n[{remaining} more characters: call again with cursor="{end}"]',
        str(end),
    )


class Registry:
    def __init__(self, tools: list[AgentTool]) -> None:
        self._by_wire = {t.wire_name: t for t in tools}
        if len(self._by_wire) != len(tools):
            raise ValueError("Two tools share a wire name.")

    def all(self) -> list[AgentTool]:
        return list(self._by_wire.values())

    def get(self, wire_name: str) -> AgentTool | None:
        return self._by_wire.get(wire_name)

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self._by_wire.values()]
