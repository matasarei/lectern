"""Chats at once share the model's context (#222): a chat whose model call doesn't fit beside
the ones running waits for its turn, says so, and gets its reply."""

from __future__ import annotations

import asyncio

import pytest

from lectern.agent.core_tools import core_registry
from lectern.agent.turns import TurnManager
from lectern.core.auth import LOCAL_USER
from lectern.projects.tables import SessionRow

from .fake_model import FakeHandle, make_runtime, sse, text_reply
from .test_loop import add_file, events, transcript, until

# The fake tokenizer counts 4 characters a token: on the 8k context make_runtime plans, a chat
# with this file attached asks for more than half of it, so two such chats don't fit at once.
BIG = "The tenant pays the rent by the 10th of each month.\n" * 150


def _with_chats(store, project) -> None:  # noqa: ANN001
    """Chats 2 and 3 beside the one a new project has."""
    with store.db(project).begin() as session:
        session.add_all(SessionRow(owner_id=LOCAL_USER.id, kind="chat", title=t) for t in "23")


@pytest.fixture
def two_chats(store):
    def make(replies: list[bytes]):  # noqa: ANN202
        hold = asyncio.Event()
        handle = FakeHandle(replies, hold=hold)
        runtime = make_runtime(handle)
        manager = TurnManager(runtime, store, core_registry())
        project = store.create(LOCAL_USER, "Lease archive")
        _with_chats(store, project)
        lease = add_file(store, project, "lease.md", BIG)
        return manager, project, handle, runtime, hold, lease

    return make


def _queue(manager, project, session_id: int) -> list[bool]:  # noqa: ANN001
    return [e["waiting"] for e in events(manager, project, session_id) if e["type"] == "queue"]


def _context(runtime) -> dict:  # noqa: ANN001
    return runtime.state()["residents"][0]["context"]


def test_a_chat_that_doesnt_fit_beside_another_waits_for_its_turn_says_so_and_replies(
    two_chats, store
):
    manager, project, handle, runtime, hold, lease = two_chats(
        [text_reply("First."), text_reply("Second.")]
    )

    async def scenario() -> tuple[int, list[bool], list[str | None]]:
        await manager.send(project, LOCAL_USER, 1, "What does the lease say?", [lease])
        await until(lambda: len(handle.requests) == 1)
        await manager.send(project, LOCAL_USER, 2, "And the rent?", [lease])
        await until(lambda: _queue(manager, project, 2) == [True])
        sent_while_waiting = len(handle.requests)  # the second never reached the model
        said_while_waiting = _queue(manager, project, 2)
        hold.set()
        return (
            sent_while_waiting,
            said_while_waiting,
            [await manager.wait((project.id, 1)), await manager.wait((project.id, 2))],
        )

    sent, said, statuses = asyncio.run(asyncio.wait_for(scenario(), 10))
    assert sent == 1
    assert said == [True]
    assert statuses == ["done", "done"]
    assert _queue(manager, project, 2) == [True, False]  # and told when its turn came
    assert _queue(manager, project, 1) == []  # the first never waited
    replies = [c for role, c, _ in transcript(store, project) if role == "assistant"]
    assert sorted(replies) == ["First.", "Second."]
    assert _context(runtime) == {"used": 0, "waiting": 0}


def test_chats_that_fit_together_dont_wait(store):
    handle = FakeHandle([text_reply("One."), text_reply("Two.")], hold=asyncio.Event())
    runtime = make_runtime(handle)
    manager = TurnManager(runtime, store, core_registry())
    project = store.create(LOCAL_USER, "Lease archive")
    _with_chats(store, project)

    async def scenario() -> int:
        await manager.send(project, LOCAL_USER, 1, "Hi", [])
        await manager.send(project, LOCAL_USER, 2, "Hello", [])
        await until(lambda: len(handle.requests) == 2)
        both = len(handle.requests)
        handle.hold.set()
        await manager.wait((project.id, 1))
        await manager.wait((project.id, 2))
        return both

    assert asyncio.run(asyncio.wait_for(scenario(), 10)) == 2
    assert _queue(manager, project, 1) == _queue(manager, project, 2) == []


def test_a_chat_stopped_while_waiting_frees_its_place(two_chats, store):
    manager, project, handle, runtime, hold, lease = two_chats(
        [text_reply("First."), text_reply("Third.")]
    )

    async def scenario() -> list[str | None]:
        await manager.send(project, LOCAL_USER, 1, "What does the lease say?", [lease])
        await until(lambda: len(handle.requests) == 1)
        await manager.send(project, LOCAL_USER, 2, "And the rent?", [lease])
        await until(lambda: _queue(manager, project, 2) == [True])
        await manager.send(project, LOCAL_USER, 3, "And the deposit?", [lease])
        await until(lambda: _context(runtime)["waiting"] == 2)
        await manager.stop((project.id, 2))
        stopped = await manager.wait((project.id, 2))
        hold.set()
        return [stopped, await manager.wait((project.id, 1)), await manager.wait((project.id, 3))]

    assert asyncio.run(asyncio.wait_for(scenario(), 10)) == ["stopped", "done", "done"]
    assert len(handle.requests) == 2  # the stopped chat's call was never sent
    assert _context(runtime) == {"used": 0, "waiting": 0}


def test_a_chat_whose_model_call_fails_frees_its_place(two_chats, store):
    error = {"code": 500, "message": "Out of memory", "type": "server_error"}
    failed = sse({"error": error}).removesuffix(b"data: [DONE]\n\n")
    manager, project, handle, runtime, hold, lease = two_chats([failed, text_reply("Second.")])

    async def scenario() -> list[str | None]:
        await manager.send(project, LOCAL_USER, 1, "What does the lease say?", [lease])
        await until(lambda: len(handle.requests) == 1)
        await manager.send(project, LOCAL_USER, 2, "And the rent?", [lease])
        await until(lambda: _queue(manager, project, 2) == [True])
        hold.set()
        return [await manager.wait((project.id, 1)), await manager.wait((project.id, 2))]

    assert asyncio.run(asyncio.wait_for(scenario(), 10)) == ["error", "done"]
    assert transcript(store, project)[-1] == ("assistant", "Second.", None)
    assert _context(runtime) == {"used": 0, "waiting": 0}


def test_a_chat_stopped_mid_reply_frees_its_room(two_chats, store):
    manager, project, handle, runtime, hold, lease = two_chats(
        [text_reply("First."), text_reply("Second.")]
    )

    async def scenario() -> list[str | None]:
        await manager.send(project, LOCAL_USER, 1, "What does the lease say?", [lease])
        await until(lambda: len(handle.requests) == 1)
        await manager.send(project, LOCAL_USER, 2, "And the rent?", [lease])
        await until(lambda: _queue(manager, project, 2) == [True])
        await manager.stop((project.id, 1))  # while its call is with the model
        stopped = await manager.wait((project.id, 1))
        await until(lambda: len(handle.requests) == 2)  # the second goes at once
        hold.set()
        return [stopped, await manager.wait((project.id, 2))]

    assert asyncio.run(asyncio.wait_for(scenario(), 10)) == ["stopped", "done"]
    assert _context(runtime) == {"used": 0, "waiting": 0}
