"""Chats at once on a real llama-server (#222): on b11236, with its default four slots on one
unified KV cache, three chats of about 5,400 tokens on a 16k context all failed with "Context
size has been exceeded". Each now waits for room in the context, and every one replies.

Needs LECTERN_TEST_LLAMA_SERVER (the llama-server binary) and LECTERN_TEST_GGUF (a chat
model; Qwen3.5 4B was used)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from lectern.agent.core_tools import core_registry
from lectern.agent.turns import TurnManager
from lectern.core.auth import LOCAL_USER
from lectern.hardware.tiers import Tier
from lectern.projects.tables import SessionRow
from lectern.runners.llamacpp import LlamaCppRunner
from lectern.runtime import planner
from lectern.runtime.supervisor import ModelChoice, ModelRuntime

from .test_loop import add_file, events, transcript

REAL_SERVER = os.environ.get("LECTERN_TEST_LLAMA_SERVER")
REAL_GGUF = os.environ.get("LECTERN_TEST_GGUF")
GIB = 1024**3

# About 1,800 tokens. On 16k it goes in whole: each chat's call holds some 4,500 tokens of
# prompt and 1,536 of answer, so two fit and the others wait. On 8k it goes as a stub the model
# reads with document_read: the first calls of both chats (2,250 tokens and 1,536 of answer
# each) fit together, and a later one of 2,500 to 3,100 tokens waits for the other chat's.
LEASE = "".join(
    f"Clause {n}. The tenant pays {400 + n} euros by the {n % 28 + 1}th of month {n % 12 + 1}, "
    f"and the landlord repairs item {n} within {n % 9 + 2} days.\n"
    for n in range(1, 61)
)

pytestmark = [
    pytest.mark.gpu,
    pytest.mark.skipif(
        not (REAL_SERVER and REAL_GGUF), reason="needs a real llama-server and GGUF"
    ),
]


def _runtime(work: Path, ctx: int) -> ModelRuntime:
    model = Path(REAL_GGUF)
    choice = ModelChoice(
        role="main",
        model_id="real-chat-model",
        model_file=model,
        weights=model.stat().st_size,
        shape=planner.read_shape(model),
        tier_ctx=ctx,
    )
    return ModelRuntime(
        budget=24 * GIB,
        unified=True,
        tier=Tier.RECOMMENDED,
        resolve=lambda role: choice,
        runner_for=lambda _choice: LlamaCppRunner(Path(REAL_SERVER), work),
    )


@pytest.mark.parametrize(("ctx", "chats"), [(16384, 4), (8192, 2)], ids=["16k-four", "8k-two"])
def test_chats_at_once_all_reply(store, tmp_path, ctx: int, chats: int):
    runtime = _runtime(tmp_path / "runners", ctx)
    manager = TurnManager(runtime, store, core_registry())
    project = store.create(LOCAL_USER, "Lease archive")
    with store.db(project).begin() as session:
        session.add_all(
            SessionRow(owner_id=LOCAL_USER.id, kind="chat", title=f"Chat {n}")
            for n in range(2, chats + 1)
        )
    lease = add_file(store, project, "lease.md", LEASE)

    async def scenario() -> list[str | None]:
        try:
            for n in range(1, chats + 1):
                await manager.send(
                    project, LOCAL_USER, n,
                    f"From the attached lease.md only: what does clause {n} say? One sentence.",
                    [lease],
                )  # fmt: skip
            return [await manager.wait((project.id, n)) for n in range(1, chats + 1)]
        finally:
            await manager.stop_all()
            await runtime.stop_all()

    statuses = asyncio.run(asyncio.wait_for(scenario(), 600))

    errors = [
        e["detail"]
        for n in range(1, chats + 1)
        for e in events(manager, project, n)
        if e["type"] == "error"
    ]
    assert errors == []
    assert statuses == ["done"] * chats
    replies = [c for role, c, _ in transcript(store, project) if role == "assistant" and c]
    assert len(replies) >= chats  # every chat answered in words
    waited = [
        n
        for n in range(1, chats + 1)
        if any(e["type"] == "queue" for e in events(manager, project, n))
    ]
    assert waited, "no chat had to wait: the prompts fit together, so this tested nothing"
