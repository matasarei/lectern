"""The requests on one runner share its context (`ModelRuntime.hold_context`): llama-server's
slots draw on one unified KV cache, and when the requests running don't fit in it together,
every one of them fails (#222)."""

from __future__ import annotations

import asyncio
import dataclasses

import pytest

from lectern.runtime.supervisor import Priority

from .test_supervisor import _runtime, _until

CTX = 4096  # what _runtime's models are planned with


def test_requests_that_fit_together_run_at_once_and_one_that_doesnt_waits():
    runtime, _ = _runtime(6, {"main": 1})
    started: list[str] = []
    waited: list[str] = []
    release = asyncio.Event()

    async def call(name: str, tokens: int) -> None:
        async with (
            runtime.lease("main", Priority.CHAT) as lease,
            runtime.hold_context(lease, tokens, on_wait=lambda: waited.append(name)),
        ):
            started.append(name)
            await release.wait()

    async def go() -> list[str]:
        tasks = [asyncio.create_task(call(n, 1500)) for n in ("a", "b", "c")]
        await _until(lambda: len(started) == 2 and waited)
        during = list(started)
        release.set()
        await asyncio.gather(*tasks)
        return during

    assert asyncio.run(asyncio.wait_for(go(), 5)) == ["a", "b"]
    assert started == ["a", "b", "c"]
    assert waited == ["c"]  # told once, and only the one that waited


def test_one_request_alone_goes_however_large():
    runtime, _ = _runtime(6, {"main": 1})
    waited: list[bool] = []

    async def go() -> bool:
        async with (
            runtime.lease("main", Priority.CHAT) as lease,
            runtime.hold_context(lease, CTX * 2, on_wait=lambda: waited.append(True)),
        ):
            return True

    assert asyncio.run(asyncio.wait_for(go(), 5))
    assert waited == []


def test_a_waiting_request_isnt_overtaken_by_smaller_ones_that_came_later():
    runtime, _ = _runtime(6, {"main": 1})
    order: list[str] = []
    first_in = asyncio.Event()
    release_first = asyncio.Event()

    async def call(name: str, tokens: int, until: asyncio.Event | None = None) -> None:
        async with (
            runtime.lease("main", Priority.CHAT) as lease,
            runtime.hold_context(lease, tokens),
        ):
            order.append(name)
            if name == "first":
                first_in.set()
            if until is not None:
                await until.wait()

    async def go() -> None:
        first = asyncio.create_task(call("first", 2000, release_first))
        await first_in.wait()
        big = asyncio.create_task(call("big", 3000))
        await _until(lambda: _waiting(runtime) == 1)
        small = asyncio.create_task(call("small", 500))  # would fit beside "first"
        await _until(lambda: _waiting(runtime) == 2)
        release_first.set()
        await asyncio.gather(first, big, small)

    asyncio.run(asyncio.wait_for(go(), 5))
    assert order == ["first", "big", "small"]


def _waiting(runtime) -> int:  # noqa: ANN001
    return runtime.state()["residents"][0]["context"]["waiting"]


def test_a_request_stopped_while_waiting_gives_up_its_place():
    runtime, _ = _runtime(6, {"main": 1})
    order: list[str] = []
    release = asyncio.Event()

    async def call(name: str, tokens: int, until: asyncio.Event | None = None) -> None:
        async with (
            runtime.lease("main", Priority.CHAT) as lease,
            runtime.hold_context(lease, tokens),
        ):
            order.append(name)
            if until is not None:
                await until.wait()

    async def go() -> None:
        first = asyncio.create_task(call("first", 3000, release))
        await _until(lambda: order == ["first"])
        stopped = asyncio.create_task(call("stopped", 3000))
        await _until(lambda: _waiting(runtime) == 1)
        later = asyncio.create_task(call("later", 1000))  # fits, but queued behind "stopped"
        await _until(lambda: _waiting(runtime) == 2)
        stopped.cancel()  # the person's Stop
        await later  # goes beside "first" now
        release.set()
        await first
        with pytest.raises(asyncio.CancelledError):
            await stopped

    asyncio.run(asyncio.wait_for(go(), 5))
    assert order == ["first", "later"]
    assert runtime.state()["residents"][0]["context"] == {"used": 0, "waiting": 0}


@pytest.mark.parametrize("ending", ["stopped", "failed"])
def test_a_request_that_ends_early_frees_its_room(ending: str):
    runtime, _ = _runtime(6, {"main": 1})
    holding = asyncio.Event()
    started: list[str] = []

    async def first() -> None:
        async with (
            runtime.lease("main", Priority.CHAT) as lease,
            runtime.hold_context(lease, 3000),
        ):
            holding.set()
            if ending == "failed":
                await _until(lambda: _waiting(runtime) == 1)
                raise RuntimeError("Model error: something")
            await asyncio.Event().wait()  # until stopped

    async def second() -> None:
        async with (
            runtime.lease("main", Priority.CHAT) as lease,
            runtime.hold_context(lease, 3000),
        ):
            started.append("second")

    async def go() -> None:
        one = asyncio.create_task(first())
        await holding.wait()
        two = asyncio.create_task(second())
        await _until(lambda: _waiting(runtime) == 1)
        if ending == "stopped":
            one.cancel()
        with pytest.raises((asyncio.CancelledError, RuntimeError)):
            await one
        await two

    asyncio.run(asyncio.wait_for(go(), 5))
    assert started == ["second"]
    assert runtime.state()["residents"][0]["context"] == {"used": 0, "waiting": 0}


def test_requests_on_different_models_dont_share_a_context():
    runtime, _ = _runtime(6, {"main": 1, "ocr": 1})
    waited: list[str] = []
    both = asyncio.Event()
    inside = 0

    async def call(role: str) -> None:
        nonlocal inside
        async with (
            runtime.lease(role, Priority.CHAT) as lease,
            runtime.hold_context(lease, 3000, on_wait=lambda: waited.append(role)),
        ):
            inside += 1
            if inside == 2:
                both.set()
            await both.wait()

    async def go() -> None:
        await asyncio.gather(call("main"), call("ocr"))

    asyncio.run(asyncio.wait_for(go(), 5))
    assert waited == []


def test_an_mlx_model_holds_no_room():
    # mlx_lm.server gives each request a cache of its own that grows as it goes: there is no
    # context the requests share, so none of them waits for one.
    runtime, _ = _runtime(6, {"main": 1})
    resolve = runtime.resolve
    runtime.resolve = lambda role: dataclasses.replace(resolve(role), format="mlx")
    waited: list[str] = []
    inside = 0
    all_in = asyncio.Event()

    async def call(name: str) -> None:
        nonlocal inside
        async with (
            runtime.lease("main", Priority.CHAT) as lease,
            runtime.hold_context(lease, 3000, on_wait=lambda: waited.append(name)),
        ):
            inside += 1
            if inside == 3:
                all_in.set()
            await all_in.wait()

    async def go() -> None:
        await asyncio.gather(*(call(n) for n in "abc"))

    asyncio.run(asyncio.wait_for(go(), 5))
    assert waited == []
    assert runtime.state()["residents"][0]["context"] == {"used": 0, "waiting": 0}
