from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import itertools
from pathlib import Path

import httpx2
import pytest

from lectern.hardware.tiers import Tier
from lectern.runners.base import MeasuredMemory, RunnerSpec
from lectern.runtime.planner import FitPlan, ModelShape
from lectern.runtime.supervisor import (
    ModelChoice,
    ModelInUse,
    ModelRuntime,
    NotAvailable,
    Priority,
)

GIB = 1024**3
SHAPE = ModelShape(layers=8, kv_layers=8, kv_heads=1, key_length=64, value_length=64)
# Gemma 4 12B's: 40 layers with a 1,024-token window, so 32 checkpoints of 320 MiB (f16).
SLIDING = ModelShape(
    layers=48, kv_layers=8, kv_heads=1, key_length=512, value_length=512,
    swa_layers=40, swa_kv_heads=8, swa_key_length=256, swa_value_length=256, sliding_window=1024,
)  # fmt: skip


class FakeHandle:
    _pids = iter(range(1000, 100000))

    def __init__(self, spec: RunnerSpec, measured: int | None) -> None:
        self.model_id = spec.model_id
        self.spec = spec
        self.base_url = "http://127.0.0.1:1"
        self.pid = next(self._pids)
        self.alive = True
        self._measured = measured

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            base_url=self.base_url,
            transport=httpx2.MockTransport(
                lambda r: httpx2.Response(200, json={"model": self.model_id})
            ),
        )

    def is_running(self) -> bool:
        return self.alive

    def measured_memory(self) -> MeasuredMemory:
        return MeasuredMemory(device_bytes=self._measured)

    async def stop(self) -> None:
        self.alive = False


class FakeRunner:
    def __init__(self, measured: int | None = None) -> None:
        self.started: list[str] = []
        self.handles: list[FakeHandle] = []
        self.measured = measured

    async def start(self, spec: RunnerSpec) -> FakeHandle:
        await asyncio.sleep(0)  # a real start yields to the loop
        self.started.append(spec.model_id)
        handle = FakeHandle(spec, self.measured)
        self.handles.append(handle)
        return handle


def _runtime(
    budget_gib: float,
    sizes_gib: dict[str, float],
    runner: FakeRunner | None = None,
    *,
    commit_available=lambda: None,  # noqa: ANN001
    ram_available=lambda: None,  # noqa: ANN001
    unified: bool = False,
    shapes: dict[str, ModelShape] | None = None,
):
    runner = runner or FakeRunner()

    def resolve(role: str) -> ModelChoice:
        return ModelChoice(
            role=role,
            model_id=f"{role}-model",
            model_file=Path(f"/m/{role}.gguf"),
            weights=int(sizes_gib[role] * GIB),
            shape=(shapes or {}).get(role, SHAPE),
            tier_ctx=4096,
        )

    runtime = ModelRuntime(
        budget=int(budget_gib * GIB),
        unified=unified,
        tier=Tier.RECOMMENDED,
        resolve=resolve,
        runner_for=lambda choice: runner,
        commit_available=commit_available,
        ram_available=ram_available,
    )
    return runtime, runner


async def _until(condition, *, steps: int = 1000) -> None:
    """Let other tasks run until `condition()` holds. Counts loop turns, not seconds."""
    for _ in range(steps):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition never became true")


def test_first_lease_loads_and_later_leases_reuse():
    runtime, runner = _runtime(8, {"main": 5})

    async def go():
        async with runtime.lease("main") as lease:
            assert (await lease.client.get("/v1/models")).json() == {"model": "main-model"}
        async with runtime.lease("main"):
            pass

    asyncio.run(go())
    assert runner.started == ["main-model"]
    assert runtime.swaps == 0


def test_models_that_fit_together_both_stay_loaded():
    runtime, runner = _runtime(8, {"ocr": 1, "main": 5})

    async def go():
        async with runtime.lease("ocr"):
            pass
        async with runtime.lease("main"):
            pass
        return runtime.state()

    state = asyncio.run(go())
    assert {r["role"] for r in state["residents"]} == {"ocr", "main"}
    assert runtime.swaps == 0


def test_models_that_dont_fit_swap_once():
    runtime, runner = _runtime(6, {"ocr": 1.5, "main": 5})

    async def go():
        for _ in range(12):  # phase 1: every page through the OCR model
            async with runtime.lease("ocr"):
                pass
        for _ in range(12):  # phase 2: every page through the main model
            async with runtime.lease("main"):
                pass

    asyncio.run(go())
    assert runner.started == ["ocr-model", "main-model"]
    assert runtime.swaps == 1
    assert [r["role"] for r in runtime.state()["residents"]] == ["main"]


def test_a_model_in_use_is_never_unloaded():
    runtime, runner = _runtime(6, {"ocr": 1.5, "main": 5})
    order = []

    async def go():
        release = asyncio.Event()

        async def ocr_page():
            async with runtime.lease("ocr"):
                order.append("ocr in use")
                await release.wait()
                order.append("ocr done")

        main_asked = asyncio.Event()

        async def main_request():
            await _until(lambda: order == ["ocr in use"])
            main_asked.set()
            async with runtime.lease("main"):
                order.append("main in use")

        job = asyncio.create_task(ocr_page())
        chat = asyncio.create_task(main_request())
        await main_asked.wait()
        await _until(lambda: runtime.state()["waiting"] == 1)  # main waits for the OCR page
        release.set()
        await asyncio.gather(job, chat)

    asyncio.run(go())
    assert order == ["ocr in use", "ocr done", "main in use"]
    assert runtime.swaps == 1


def test_a_chat_arriving_mid_page_goes_before_the_jobs_next_page():
    runtime, runner = _runtime(6, {"ocr": 1.5, "main": 5})
    served = []

    async def go():
        page_one_done = asyncio.Event()

        async def job():
            async with runtime.lease("ocr", Priority.JOB):
                served.append("page 1")
                await page_one_done.wait()
            # The next page is requested right after the first is released...
            async with runtime.lease("ocr", Priority.JOB):
                served.append("page 2")

        chat_asked = asyncio.Event()

        async def chat():
            await _until(lambda: served == ["page 1"])  # ...but this chat arrived during page 1
            chat_asked.set()
            async with runtime.lease("main", Priority.CHAT):
                served.append("chat")

        tasks = [asyncio.create_task(job()), asyncio.create_task(chat())]
        await chat_asked.wait()
        # The job holds page 1, so the only request that can be queued now is the chat's.
        await _until(lambda: runtime.state()["waiting"] == 1)
        page_one_done.set()
        await asyncio.gather(*tasks)

    asyncio.run(go())
    assert served == ["page 1", "chat", "page 2"]
    assert runtime.swaps == 2  # ocr out for the chat, main out for page 2


def test_a_loaded_model_serves_several_leases_at_once():
    runtime, runner = _runtime(6, {"ocr": 1.5})

    async def go():
        async with runtime.lease("ocr"), runtime.lease("ocr"):
            return runtime.state()["residents"][0]["leases"]

    assert asyncio.run(go()) == 2
    assert runner.started == ["ocr-model"]


def test_a_crashed_runner_shows_as_crashed_and_restarts_on_next_lease():
    runtime, runner = _runtime(8, {"main": 5})

    async def go():
        async with runtime.lease("main"):
            pass
        runner.handles[0].alive = False  # killed by hand
        crashed = runtime.state()["residents"][0]["status"]
        async with runtime.lease("main"):
            pass
        return crashed

    assert asyncio.run(go()) == "crashed"
    assert runner.started == ["main-model", "main-model"]
    assert runtime.state()["residents"][0]["status"] == "loaded"


def _resolving_to(runtime: ModelRuntime, model_id: str) -> None:
    """From now on every role asks for `model_id`: a setting changed, or a download finished."""
    before = runtime.resolve
    runtime.resolve = lambda role: dataclasses.replace(before(role), model_id=model_id)


def test_an_idle_model_gives_way_when_its_role_asks_for_another():
    runtime, runner = _runtime(8, {"main": 5})

    async def go():
        async with runtime.events.listen() as queue:
            async with runtime.lease("main"):
                pass
            _resolving_to(runtime, "main-other")
            async with runtime.lease("main") as lease:
                served = (await lease.client.get("/v1/models")).json()
            async with runtime.lease("main"):
                pass  # and the new one is reused, not loaded again
            return served, [queue.get_nowait() for _ in range(queue.qsize())]

    served, events = asyncio.run(go())
    assert served == {"model": "main-other"}
    assert runner.started == ["main-model", "main-other"]
    assert not runner.handles[0].alive  # the old one was stopped, not left behind
    assert [(r["role"], r["model_id"]) for r in runtime.state()["residents"]] == [
        ("main", "main-other")
    ]
    unloaded = [e for e in events if e["event"] == "unloaded"]
    assert [(e["model_id"], e["reason"]) for e in unloaded] == [("main-model", "changed")]
    assert runtime.swaps == 0  # a change of model isn't a swap for room


def test_a_model_in_use_stays_until_it_is_idle_even_if_its_role_asks_for_another():
    runtime, runner = _runtime(8, {"main": 5})

    async def go():
        async with runtime.lease("main"):
            _resolving_to(runtime, "main-other")
            async with runtime.lease("main") as second:  # a reply is being written on it
                during = (await second.client.get("/v1/models")).json()
            assert runner.handles[0].alive
        async with runtime.lease("main") as lease:
            return during, (await lease.client.get("/v1/models")).json()

    during, after = asyncio.run(go())
    assert during == {"model": "main-model"} and after == {"model": "main-other"}
    assert runner.started == ["main-model", "main-other"]


def test_a_reply_being_written_keeps_its_model_between_its_model_calls():
    """A turn leases the model once per model call, so between a tool call and the next one
    nothing is leased. The model still mustn't change under the reply: it changes for the
    next turn."""
    runtime, runner = _runtime(8, {"main": 5})

    async def served(priority: Priority = Priority.CHAT) -> str:
        async with runtime.lease("main", priority) as lease:
            return (await lease.client.get("/v1/models")).json()["model"]

    async def go():
        await runtime.turn_started(message=True)
        first = await served()
        _resolving_to(runtime, "main-other")  # another model chosen for it, say
        second = await served()  # the same reply, after a tool call
        by_a_job = await served(Priority.JOB)  # OCR cleanup, on the same model meanwhile
        await runtime.turn_ended()
        await runtime.turn_started(message=True)
        next_turn = await served()
        await runtime.turn_ended()
        return first, second, by_a_job, next_turn

    assert asyncio.run(go()) == ("main-model", "main-model", "main-model", "main-other")
    assert runner.started == ["main-model", "main-other"]


def test_a_change_of_settings_unloads_what_no_reply_is_being_written_with():
    runtime, runner = _runtime(8, {"ocr": 1, "main": 5})

    async def go():
        async with runtime.lease("ocr"):
            pass
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass
        mid_reply = await runtime.unload_between_replies()
        left = [r["role"] for r in runtime.state()["residents"]]
        await runtime.turn_ended()
        return mid_reply, left, await runtime.unload_between_replies()

    assert asyncio.run(go()) == (["ocr"], ["main"], ["main"])
    assert runner.started == ["ocr-model", "main-model"]


def test_a_change_to_one_role_unloads_that_roles_models_only():
    sizes = {"ocr": 1, "main": 2, "main@other": 2, "code": 1}
    runtime, _ = _runtime(16, sizes)

    async def go():
        for key in sizes:
            async with runtime.lease(key):
                pass
        unloaded = await runtime.unload_between_replies("main")
        return unloaded, [r["role"] for r in runtime.state()["residents"]]

    # The role's own model, and a copy of one loaded for it by name.
    assert asyncio.run(go()) == (["main", "main@other"], ["ocr", "code"])


def _residents(runtime: ModelRuntime) -> list[str]:
    return [r["role"] for r in runtime.state()["residents"]]


def test_a_copy_loaded_by_name_goes_when_its_job_is_done_with_it_after_a_change():
    """OCR cleanup's copy of a model, cleaning a page when another cleanup model is chosen:
    the next page asks for another copy, and nothing asks for this one again. It goes once
    the page is done, not when something needs its room."""
    runtime, runner = _runtime(16, {"main": 2, "main@old": 2})

    async def go():
        async with runtime.events.listen() as queue:
            async with runtime.lease("main@old"):
                during = await runtime.unload_between_replies("main")
                still = _residents(runtime)
            return during, still, [queue.get_nowait() for _ in range(queue.qsize())]

    during, still, events = asyncio.run(go())
    assert (during, still) == ([], ["main@old"])  # not from under the page
    assert _residents(runtime) == []
    assert not runner.handles[0].alive
    unloaded = [(e["role"], e["reason"]) for e in events if e["event"] == "unloaded"]
    assert unloaded == [("main@old", "changed")]


def test_a_copy_loaded_again_by_that_name_after_it_went_stays():
    """Cleanup's model chosen away and back: the copy that went as its page ended is loaded
    again by the next page that asks for it by name, and isn't unloaded for the old change."""
    runtime, runner = _runtime(16, {"main@old": 2})

    async def go():
        async with runtime.lease("main@old"):
            await runtime.unload_between_replies("main")
        gone = _residents(runtime)
        async with runtime.lease("main@old"):
            pass
        return gone

    assert asyncio.run(go()) == []
    assert _residents(runtime) == ["main@old"]
    assert runner.started == ["main@old-model", "main@old-model"]


def test_a_copy_loaded_by_name_stays_after_its_lease_when_nothing_changed():
    runtime, _ = _runtime(16, {"main@old": 2})

    async def go():
        async with runtime.lease("main@old"):
            pass
        async with runtime.lease("main@old"):
            pass

    asyncio.run(go())
    assert _residents(runtime) == ["main@old"]


def test_a_copy_leased_twice_goes_when_the_second_lease_ends():
    runtime, _ = _runtime(16, {"main@old": 2})

    async def go():
        first = runtime.lease("main@old")
        await first.__aenter__()
        async with runtime.lease("main@old"):
            await runtime.unload_between_replies()
        after_one = _residents(runtime)
        await first.__aexit__(None, None, None)
        return after_one

    assert asyncio.run(go()) == ["main@old"]
    assert _residents(runtime) == []


def test_a_roles_own_model_in_use_during_a_change_stays_for_its_next_lease():
    """A role's own model is asked for again by its role, and that lease changes it over if
    the change gave the role another model: unloading it now would only load it again."""
    runtime, runner = _runtime(16, {"ocr": 1})

    async def go():
        async with runtime.lease("ocr"):
            await runtime.unload_between_replies()
        left = _residents(runtime)
        async with runtime.lease("ocr"):
            pass
        return left

    assert asyncio.run(go()) == ["ocr"]
    assert runner.started == ["ocr-model"]


def test_a_models_files_can_go_once_every_idle_copy_of_it_is_unloaded():
    sizes = {"ocr": 1, "main": 2, "main@main-model": 2}
    runtime, runner = _runtime(16, sizes)
    # As wiring does: a key that names a model loads that model.
    runtime.resolve = lambda key: ModelChoice(
        key.partition("@")[0],
        key.partition("@")[2] or f"{key}-model",
        Path("/m/x.gguf"),
        GIB,
        SHAPE,
        4096,
    )
    seen: list[list[str]] = []

    async def remove_files() -> None:
        await asyncio.sleep(0)
        seen.append([r["model_id"] for r in runtime.state()["residents"]])

    async def go():
        for key in sizes:
            async with runtime.lease(key):
                pass
        await runtime.without_model("main-model", remove_files)

    asyncio.run(go())
    # Both copies were gone before the files were touched; the other model wasn't disturbed.
    assert seen == [["ocr-model"]]


def test_a_model_in_use_keeps_its_files():
    runtime, _ = _runtime(16, {"main": 2})
    ran: list[str] = []

    async def remove_files() -> None:
        ran.append("removed")

    async def go():
        async with runtime.lease("main"):
            with pytest.raises(ModelInUse):
                await runtime.without_model("main-model", remove_files)
        # Between two model calls of one reply nothing is leased, and it's still in use.
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass
        with pytest.raises(ModelInUse):
            await runtime.without_model("main-model", remove_files)
        await runtime.turn_ended()
        return [r["model_id"] for r in runtime.state()["residents"]]

    assert asyncio.run(go()) == ["main-model"]  # still loaded
    assert ran == []


def test_an_update_waits_for_the_model_to_be_free_instead_of_giving_up():
    runtime, runner = _runtime(16, {"main": 2})
    order: list[str] = []

    async def swap() -> None:
        order.append(f"swapped with {[r['model_id'] for r in runtime.state()['residents']]}")

    async def go():
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            waiting = asyncio.create_task(runtime.without_model("main-model", swap, wait=True))
            for _ in range(20):
                await asyncio.sleep(0)
            order.append("still leased")
        for _ in range(20):  # the lease is back, the reply isn't finished
            await asyncio.sleep(0)
        order.append("turn still running")
        await runtime.turn_ended()
        await waiting

    asyncio.run(go())
    # Not while it was leased, not between two model calls of the reply: once the turn ended,
    # with the model unloaded.
    assert order == ["still leased", "turn still running", "swapped with []"]


def test_nothing_loads_the_model_while_its_files_are_going():
    runtime, runner = _runtime(16, {"main": 2})
    order: list[str] = []

    async def remove_files() -> None:
        order.append("removing")
        for _ in range(20):  # a slow delete: other tasks get every chance to run
            await asyncio.sleep(0)
        order.append("removed")

    async def chat() -> None:
        async with runtime.lease("main"):
            order.append("leased")

    async def go():
        async with runtime.lease("main"):
            pass
        removal = asyncio.create_task(runtime.without_model("main-model", remove_files))
        await _until(lambda: "removing" in order)
        await asyncio.gather(removal, chat())

    asyncio.run(go())
    assert order == ["removing", "removed", "leased"]
    assert runner.started == ["main-model", "main-model"]  # loaded afresh, after the delete


def test_a_loaded_model_stays_when_what_its_role_asks_for_cannot_be_had():
    runtime, runner = _runtime(8, {"main": 5})

    def gone(role: str) -> ModelChoice:
        raise NotAvailable("The model's file was deleted.")

    async def go():
        async with runtime.lease("main"):
            pass
        runtime.resolve = gone
        async with runtime.lease("main") as lease:
            return (await lease.client.get("/v1/models")).json()

    assert asyncio.run(go()) == {"model": "main-model"}
    assert runner.started == ["main-model"]


def test_measured_memory_replaces_the_estimate():
    runtime, _ = _runtime(8, {"main": 5}, FakeRunner(measured=int(4.2 * GIB)))

    async def go():
        async with runtime.lease("main"):
            pass

    asyncio.run(go())
    assert runtime.state()["used"] == int(4.2 * GIB)


def test_chat_that_cannot_run_fast_enough_is_refused():
    runtime, runner = _runtime(1, {"main": 20})

    async def go():
        async with runtime.lease("main", Priority.CHAT):
            pass

    with pytest.raises(NotAvailable, match="tokens/s"):
        asyncio.run(go())
    assert runner.started == []
    assert runtime.state()["waiting"] == 0


def test_a_failed_start_leaves_the_queue_clean():
    runtime, runner = _runtime(8, {"main": 5})

    async def boom(spec):
        raise RuntimeError("no binary")

    runner.start = boom  # type: ignore[method-assign]

    async def go():
        with pytest.raises(RuntimeError):
            async with runtime.lease("main"):
                pass
        return runtime.state()

    state = asyncio.run(go())
    assert (state["waiting"], state["residents"]) == (0, [])


def test_events_describe_loads_swaps_and_unloads():
    runtime, _ = _runtime(6, {"ocr": 1.5, "main": 5})

    async def go():
        async with runtime.events.listen() as queue:
            async with runtime.lease("ocr"):
                pass
            async with runtime.lease("main"):
                pass
            await runtime.stop_all()
            return [queue.get_nowait() for _ in range(queue.qsize())]

    events = [(e["event"], e.get("role")) for e in asyncio.run(go())]
    assert ("loaded", "ocr") in events and ("loaded", "main") in events
    assert events.index(("unloaded", "ocr")) < events.index(("loaded", "main"))
    assert events[-1] == ("unloaded", "main")


def test_the_runtime_says_how_long_the_chat_has_been_idle():
    runtime, _ = _runtime(8, {"main": 5, "ocr": 2})
    clock = {"now": 100.0}
    runtime.clock = lambda: clock["now"]

    async def go():  # noqa: ANN202
        assert runtime.chat_idle_seconds() == float("inf")  # no chat yet
        async with runtime.lease("ocr", Priority.JOB):
            assert runtime.chat_idle_seconds() == float("inf")  # a job isn't the chat
        async with runtime.lease("main", Priority.CHAT):
            clock["now"] = 130.0
            assert runtime.chat_idle_seconds() == 0.0  # replying now
        clock["now"] = 190.0
        return runtime.chat_idle_seconds()

    assert asyncio.run(go()) == 60.0  # ended at 130


def test_the_runtime_says_when_loading_a_model_would_unload_another():
    small, _ = _runtime(6, {"main": 5, "ocr": 2})  # main and ocr don't fit together
    large, _ = _runtime(16, {"main": 5, "ocr": 2})

    async def go(runtime):  # noqa: ANN001, ANN202
        before = runtime.needs_room("ocr")  # nothing loaded yet
        async with runtime.lease("main", Priority.CHAT):
            pass
        return before, runtime.needs_room("ocr"), runtime.needs_room("main")

    assert asyncio.run(go(small)) == (False, True, False)  # main is loaded: no room needed
    assert asyncio.run(go(large)) == (False, False, False)  # ocr fits beside main


def test_a_job_that_would_unload_the_chats_model_waits_for_the_chat_to_be_idle():
    """A reply is several model calls; a job asking in between waits for the reply to end,
    so the reply isn't split by a swap. (The turn is declared, as the TurnManager does;
    the idle window after the reply is in test_a_message_after_the_job_started_…)"""
    runtime, runner = _runtime(6, {"main": 5, "ocr": 2})  # they don't fit together
    runtime.chat_idle_resume = 0.3
    events: list[dict] = []

    async def go():  # noqa: ANN202
        async with runtime.events.listen() as queue:
            await runtime.turn_started(message=True)
            async with runtime.lease("main", Priority.CHAT):
                pass  # the chat's first model call
            job = asyncio.create_task(job_page())
            await asyncio.sleep(0.05)
            async with runtime.lease("main", Priority.CHAT):  # its next call, 50 ms later
                pass
            during = list(runner.started)
            await runtime.turn_ended()
            await asyncio.wait_for(job, 5)
            while not queue.empty():
                events.append(queue.get_nowait())
            return during

    async def job_page() -> None:
        async with runtime.lease("ocr", Priority.JOB):
            pass

    during = asyncio.run(go())
    assert during == ["main-model"]  # no swap between the chat's calls
    assert runner.started == ["main-model", "ocr-model"]
    assert any(e["event"] == "wait" and e.get("reason") == "chat" for e in events)


def test_a_job_whose_model_fits_beside_the_chats_is_not_held():
    runtime, runner = _runtime(16, {"main": 5, "ocr": 2})
    runtime.chat_idle_resume = 3600.0  # a hold would never end within the test

    async def go():  # noqa: ANN202
        async with runtime.events.listen() as queue:
            async with runtime.lease("main", Priority.CHAT):
                pass
            async with runtime.lease("ocr", Priority.JOB):
                pass
            return [queue.get_nowait() for _ in range(queue.qsize())]

    events = asyncio.run(asyncio.wait_for(go(), 5))
    assert not any(e["event"] == "wait" for e in events)  # admitted at once, beside main
    assert runner.started == ["main-model", "ocr-model"]


def test_a_chat_waiting_for_the_gpu_counts_as_active():
    runtime, _ = _runtime(6, {"main": 5, "ocr": 2})

    async def go():  # noqa: ANN202
        async with runtime.lease("ocr", Priority.JOB):
            chat = asyncio.create_task(chat_once())
            await _until(lambda: any(p == Priority.CHAT for p, _ in runtime._queue))
            idle = runtime.chat_idle_seconds()
        await chat
        return idle

    async def chat_once() -> None:
        async with runtime.lease("main", Priority.CHAT):
            pass

    assert asyncio.run(go()) == 0.0


class GatedRunner(FakeRunner):
    """Its starts wait for `gate`, so a load can be seen while it's happening."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()

    async def start(self, spec: RunnerSpec) -> FakeHandle:
        await self.gate.wait()
        return await super().start(spec)


def test_the_runtime_says_which_model_it_is_loading():
    runner = GatedRunner()
    runtime, _ = _runtime(8, {"main": 5}, runner)

    async def go():  # noqa: ANN202
        async with runtime.events.listen() as queue:
            chat = asyncio.create_task(lease_once())
            await _until(lambda: runtime.state()["activity"] is not None)
            during = runtime.state()["activity"]
            runner.gate.set()
            await chat
            events = [queue.get_nowait() for _ in range(queue.qsize())]
            return during, runtime.state()["activity"], events

    async def lease_once() -> None:
        async with runtime.lease("main", Priority.CHAT):
            pass

    during, after, events = asyncio.run(go())
    assert during == {"kind": "loading", "role": "main", "model_id": "main-model"}
    assert after is None
    assert [e["event"] for e in events][:2] == ["loading", "loaded"]


def test_the_engine_download_shows_as_activity_until_it_is_done():
    runtime, _ = _runtime(8, {"main": 5})

    async def go():  # noqa: ANN202
        async with runtime.events.listen() as queue:
            runtime.engine_progress("cuda-12", 40, 400)
            during = runtime.state()["activity"]
            runtime.engine_progress("cuda-12", 400, 400)
            events = [queue.get_nowait() for _ in range(queue.qsize())]
            return during, runtime.state()["activity"], events

    during, after, events = asyncio.run(go())
    assert during == {"kind": "engine", "variant": "cuda-12", "done": 40, "total": 400, "rate": 0}
    assert after is None
    assert [(e["event"], e.get("done")) for e in events] == [("engine", 40), ("engine", 400)]


def test_a_job_the_chat_started_waits_for_the_reply_not_for_the_idle_window():
    """The chat called ocr.start mid-reply: the job waits until that reply is written, then
    goes, without the idle window (the message that asked for it came before it)."""
    import time

    runtime, runner = _runtime(6, {"main": 5, "ocr": 2})  # they don't fit together
    runtime.chat_idle_resume = 3600.0  # a window would never end within the test

    async def go():  # noqa: ANN202
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass  # the call that ran ocr.start
        job = asyncio.create_task(job_page(time.monotonic()))
        await _until(lambda: runtime.state()["hold"] is not None)
        hold = runtime.state()["hold"]
        async with runtime.lease("main", Priority.CHAT):
            pass  # the reply's last call: main is still there, no swap in between
        started_before_end = list(runner.started)
        await runtime.turn_ended()
        await asyncio.wait_for(job, 5)
        return hold, started_before_end

    async def job_page(since: float) -> None:
        async with runtime.lease("ocr", Priority.JOB, since=since):
            pass

    hold, before = asyncio.run(go())
    assert hold == {"role": "ocr", "resume_in": None}  # waiting for the reply to end
    assert before == ["main-model"]
    assert runner.started == ["main-model", "ocr-model"]


def test_a_message_after_the_job_started_holds_it_for_the_idle_window():
    """The person writes while a job runs: its next page waits until the chat has been
    quiet for the window, as before."""
    import time

    runtime, _ = _runtime(6, {"main": 5, "ocr": 2})
    runtime.chat_idle_resume = 0.3

    async def go():  # noqa: ANN202
        # The job started a second before the message: a moment before isn't one on Windows,
        # whose clock moves in 15 ms steps.
        since = time.monotonic() - 1.0
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass
        await runtime.turn_ended()
        started = time.monotonic()
        async with runtime.lease("ocr", Priority.JOB, since=since):
            return time.monotonic() - started

    assert asyncio.run(go()) >= 0.25


def test_start_now_lets_a_held_job_in():
    runtime, runner = _runtime(6, {"main": 5, "ocr": 2})
    runtime.chat_idle_resume = 3600.0
    # A second a reading, so the message is after the job's start: on Windows' real clock (15 ms
    # steps) the two were the same moment, and the job wasn't held.
    runtime.clock = itertools.count(1000.0).__next__

    async def go():  # noqa: ANN202
        since = runtime.clock()
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass
        await runtime.turn_ended()
        job = asyncio.create_task(job_page(since))
        await _until(lambda: runtime.state()["hold"] is not None)
        hold = runtime.state()["hold"]
        await runtime.skip_hold()
        await asyncio.wait_for(job, 5)
        return hold, runtime.state()["hold"]

    async def job_page(since: float) -> None:
        async with runtime.lease("ocr", Priority.JOB, since=since):
            pass

    hold, after = asyncio.run(go())
    assert hold["role"] == "ocr" and 3590 < hold["resume_in"] <= 3600
    assert after is None
    assert runner.started == ["main-model", "ocr-model"]


def test_a_follow_up_turn_is_not_a_message():
    """A turn the app starts (a follow-up after OCR) keeps the chat busy while it runs, but
    doesn't bring back the idle window for the jobs that were already running."""
    import time

    runtime, _ = _runtime(6, {"main": 5, "ocr": 2})
    runtime.chat_idle_resume = 3600.0

    async def go():  # noqa: ANN202
        since = time.monotonic()
        await asyncio.sleep(0.01)
        await runtime.turn_started(message=False)
        async with runtime.lease("main", Priority.CHAT):
            pass
        await runtime.turn_ended()
        async with runtime.lease("ocr", Priority.JOB, since=since):
            return True

    assert asyncio.run(asyncio.wait_for(go(), 5))


def test_turns_are_reported_so_the_pages_can_update_the_hold():
    runtime, _ = _runtime(8, {"main": 5})

    async def go():  # noqa: ANN202
        async with runtime.events.listen() as queue:
            await runtime.turn_started(message=True)
            await runtime.turn_ended()
            return [(e["event"], e.get("status")) for e in
                    (queue.get_nowait() for _ in range(queue.qsize()))]  # fmt: skip

    assert asyncio.run(go()) == [("turn", "started"), ("turn", "ended")]


def test_a_held_job_that_is_cancelled_leaves_no_hold_behind():
    """Pause cancels a page's lease while it waits for the chat: the hold the pages show
    goes with it, rather than saying "OCR waits for the chat" until some other job runs."""
    import time

    runtime, _ = _runtime(6, {"main": 5, "ocr": 2})
    runtime.chat_idle_resume = 3600.0

    async def go():  # noqa: ANN202
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass
        job = asyncio.create_task(job_page(time.monotonic()))
        await _until(lambda: runtime.state()["hold"] is not None)
        job.cancel()  # as Pause does
        with contextlib.suppress(asyncio.CancelledError):
            await job
        await runtime.turn_ended()
        return runtime.state()["hold"]

    async def job_page(since: float) -> None:
        async with runtime.lease("ocr", Priority.JOB, since=since):
            pass

    assert asyncio.run(go()) is None


def test_start_now_with_no_job_waiting_does_not_skip_a_later_hold():
    """A click that lands just as the page started mustn't let some later job, after a new
    message, skip its wait."""
    runtime, _ = _runtime(6, {"main": 5, "ocr": 2})
    runtime.chat_idle_resume = 3600.0
    # A second a reading, so the message is after the click: on Windows' real clock (15 ms
    # steps) the two were sometimes the same reading, and the job wasn't held.
    runtime.clock = itertools.count(1000.0).__next__

    async def go():  # noqa: ANN202
        since = runtime.clock()
        await runtime.skip_hold()  # nothing is waiting
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass
        await runtime.turn_ended()
        return runtime.job_hold("ocr", since)

    assert asyncio.run(go()) > 3000  # still held: the stray click was ignored


def test_a_turn_waiting_for_a_card_lets_a_held_job_in():
    """The chat asks the person (a card) mid-turn: the model is idle, so a held job goes.
    Once answered, the chat's next call waits for the job's page, not the other way round;
    no idle window follows (the job started after the message)."""
    import time

    runtime, runner = _runtime(6, {"main": 5, "ocr": 2})
    runtime.chat_idle_resume = 3600.0
    order: list[str] = []
    page_may_end = asyncio.Event()

    async def go():  # noqa: ANN202
        await runtime.turn_started(message=True)
        async with runtime.lease("main", Priority.CHAT):
            pass  # the call that ran ocr.start
        job_since = time.monotonic()  # the job started after the message that asked for it
        job = asyncio.create_task(job_page(job_since))
        await _until(lambda: runtime.state()["hold"] is not None)
        held = runtime.state()["hold"]
        async with runtime.waiting_for_person():  # the export card
            await _until(lambda: "page" in order)
        reply = asyncio.create_task(chat_call())
        await _until(lambda: runtime.state()["waiting"] > 0)  # the reply queues behind the page
        order.append("answered")
        page_may_end.set()
        await asyncio.wait_for(asyncio.gather(job, reply), 5)
        await runtime.turn_ended()
        await asyncio.wait_for(job_page(job_since), 5)  # its next page: no 3600 s window
        return held

    async def job_page(since: float) -> None:
        async with runtime.lease("ocr", Priority.JOB, since=since):
            order.append("page")
            await page_may_end.wait()
            order.append("page done")

    async def chat_call() -> None:
        async with runtime.lease("main", Priority.CHAT):
            order.append("reply")

    held = asyncio.run(go())
    assert held == {"role": "ocr", "resume_in": None}
    assert order[:4] == ["page", "answered", "page done", "reply"]
    assert runner.started[:3] == ["main-model", "ocr-model", "main-model"]


def test_waiting_for_a_person_is_reported_and_undone_on_error():
    runtime, _ = _runtime(6, {"main": 5, "ocr": 2})

    async def go():  # noqa: ANN202
        async with runtime.events.listen() as queue:
            await runtime.turn_started(message=True)
            with pytest.raises(RuntimeError):
                async with runtime.waiting_for_person():
                    raise RuntimeError("cancelled card")
            active = runtime.chat_idle_seconds() == 0  # the turn counts again
            return active, [e.get("status") for e in
                            (queue.get_nowait() for _ in range(queue.qsize()))
                            if e["event"] == "turn"]  # fmt: skip

    active, statuses = asyncio.run(go())
    assert active
    assert statuses == ["started", "waiting", "resumed"]


class FakeRam:
    """System RAM on a shared GPU: what's free now, less the models loaded so far, each taking
    its weights."""

    def __init__(self, free_gib: float, runner: FakeRunner, sizes_gib: dict[str, float]):
        self.free = free_gib * GIB
        self.runner = runner
        self.sizes = sizes_gib

    def __call__(self) -> int:
        loaded = [h for h in self.runner.handles if h.alive]
        return int(
            self.free - sum(self.sizes[h.model_id.removesuffix("-model")] * GIB for h in loaded)
        )


def _shared_runtime(free_gib: float, sizes: dict[str, float], budget_gib: float = 8):
    runner = FakeRunner()
    return _runtime(budget_gib, sizes, runner, ram_available=FakeRam(free_gib, runner, sizes))


def test_on_a_shared_gpu_an_idle_model_goes_when_ram_is_short():
    """Both fit the GPU's 8 GB, but not the RAM the system can spare."""
    runtime, runner = _shared_runtime(8, {"ocr": 3, "main": 4})

    async def go():
        async with runtime.lease("ocr", Priority.JOB):
            pass
        async with runtime.lease("main", Priority.JOB):
            pass

    asyncio.run(go())
    assert runner.started == ["ocr-model", "main-model"]
    assert [r["role"] for r in runtime.state()["residents"]] == ["main"]
    assert runtime.swaps == 1


def test_on_a_shared_gpu_with_ram_to_spare_both_stay_loaded():
    runtime, _ = _shared_runtime(20, {"ocr": 1, "main": 4})

    async def go():
        async with runtime.lease("ocr", Priority.JOB):
            pass
        async with runtime.lease("main", Priority.JOB):
            pass

    asyncio.run(go())
    assert sorted(r["role"] for r in runtime.state()["residents"]) == ["main", "ocr"]
    assert runtime.swaps == 0


def test_on_a_shared_gpu_a_model_in_use_is_waited_for_not_unloaded():
    runtime, runner = _shared_runtime(8, {"ocr": 3, "main": 4})

    async def go():
        lease = runtime.lease("ocr", Priority.JOB)
        await lease.__aenter__()
        second = asyncio.create_task(_use(runtime, "main"))
        await _until(lambda: runtime.state()["waiting"] == 1)
        assert runner.started == ["ocr-model"]
        await lease.__aexit__(None, None, None)
        await second

    asyncio.run(go())
    assert runner.started == ["ocr-model", "main-model"]


async def _use(runtime: ModelRuntime, role: str) -> None:
    async with runtime.lease(role, Priority.JOB):
        pass


def test_alone_and_still_over_what_can_be_spared_says_what_to_do():
    runtime, runner = _shared_runtime(5, {"main": 4})

    with pytest.raises(NotAvailable, match="shares system RAM"):
        asyncio.run(_use(runtime, "main"))
    assert runner.started == []


def test_a_refused_model_can_load_once_ram_has_been_freed():
    runner = FakeRunner()
    ram = FakeRam(5, runner, {"main": 4})
    runtime, _ = _runtime(8, {"main": 4}, runner, ram_available=ram)

    with pytest.raises(NotAvailable):
        asyncio.run(_use(runtime, "main"))
    ram.free = 16 * GIB  # the person closed some apps
    asyncio.run(_use(runtime, "main"))
    assert runner.started == ["main-model"]


def test_needs_room_counts_what_can_be_spared():
    runtime, _ = _shared_runtime(8, {"ocr": 3, "main": 4})
    asyncio.run(_use(runtime, "ocr"))
    assert runtime.needs_room("main")


def test_the_state_says_when_a_gpu_shares_system_ram():
    shared, _ = _shared_runtime(8, {"main": 4})
    own, _ = _runtime(8, {"main": 4})
    assert shared.state()["shared"] is True and own.state()["shared"] is False


class FakeCommit:
    """Windows' commit as the runtime reads it: what's left after the models loaded so far,
    each taking 1.5 times its weights (the fakes' plans are their weights and a little)."""

    def __init__(self, free_gib: float, runner: FakeRunner, sizes_gib: dict[str, float]):
        self.free = free_gib * GIB
        self.runner = runner
        self.sizes = sizes_gib

    def __call__(self) -> int:
        loaded = [h for h in self.runner.handles if h.alive]
        taken = sum(1.5 * self.sizes[h.model_id.removesuffix("-model")] * GIB for h in loaded)
        return int(self.free - taken)


def _commit_runtime(free_gib: float, sizes: dict[str, float]):
    runner = FakeRunner()
    commit = FakeCommit(free_gib, runner, sizes)
    return _runtime(8, sizes, runner, commit_available=commit)


def test_short_of_commit_the_idle_reader_is_unloaded_before_cleanup_loads(caplog):
    """The M4 laptop: the reader and the 9B fit the card together, but not Windows' commit."""
    sizes = {"ocr": 1, "main": 5}
    runtime, runner = _commit_runtime(10, sizes)
    events: list[dict] = []
    runtime.events.publish = events.append

    async def go():
        async with runtime.lease("ocr", Priority.JOB):
            pass
        with caplog.at_level("WARNING", logger="lectern.runtime.supervisor"):
            async with runtime.lease("main", Priority.JOB):
                pass

    asyncio.run(go())
    assert runner.started == ["ocr-model", "main-model"]
    assert [r["role"] for r in runtime.state()["residents"]] == ["main"]
    assert runtime.swaps == 1
    unloaded = [e for e in events if e["event"] == "unloaded"]
    assert [(e["role"], e["reason"]) for e in unloaded] == [("ocr", "commit")]
    assert "Unloading ocr before loading main: 8.5 GB of commit left" in caplog.text
    assert "2 GB is kept free" in caplog.text


def test_with_commit_to_spare_both_stay_loaded():
    runtime, runner = _commit_runtime(20, {"ocr": 1, "main": 5})

    async def go():
        async with runtime.lease("ocr"):
            pass
        async with runtime.lease("main"):
            pass

    asyncio.run(go())
    assert {r["role"] for r in runtime.state()["residents"]} == {"ocr", "main"}
    assert runtime.swaps == 0


def test_short_of_commit_with_everything_in_use_it_loads_as_before():
    runtime, runner = _commit_runtime(10, {"ocr": 1, "main": 5})

    async def go():
        async with runtime.lease("ocr"), runtime.lease("main"):
            pass

    asyncio.run(go())
    assert runner.started == ["ocr-model", "main-model"]
    assert runtime.swaps == 0


def test_short_of_commit_the_first_model_still_loads():
    runtime, runner = _commit_runtime(1, {"main": 5})

    async def go():
        async with runtime.lease("main"):
            pass

    asyncio.run(go())
    assert runner.started == ["main-model"]


@pytest.mark.parametrize(("free_gib", "needs_room"), [(10, True), (20, False)])
def test_a_job_that_would_unload_for_commit_needs_room(free_gib, needs_room):
    """So a job waits out the chat's idle window before taking its model's place."""
    runtime, _ = _commit_runtime(free_gib, {"ocr": 1, "main": 5})

    async def go():
        async with runtime.lease("ocr"):
            pass

    asyncio.run(go())
    assert runtime.needs_room("main") is needs_room


def test_short_of_commit_every_idle_model_goes_if_one_isnt_enough_then_it_loads():
    sizes = {"ocr": 1, "code": 1, "main": 5}
    runtime, runner = _commit_runtime(9, sizes)

    async def go():
        for role in ("ocr", "code", "main"):
            async with runtime.lease(role, Priority.JOB):
                pass

    asyncio.run(go())
    assert runner.started == ["ocr-model", "code-model", "main-model"]
    assert [r["role"] for r in runtime.state()["residents"]] == ["main"]
    assert runtime.swaps == 2


def test_short_of_commit_with_everything_in_use_no_room_is_needed():
    """Then it loads beside them (above), and the OCR card mustn't say the chat model goes."""
    runtime, _ = _commit_runtime(10, {"ocr": 1, "main": 5})

    async def go():
        async with runtime.lease("ocr"):
            return runtime.needs_room("main")

    assert asyncio.run(go()) is False


def test_the_engine_download_reports_its_rate_and_how_long_since_bytes_came():
    runtime, _ = _runtime(8, {"main": 5})
    now = {"t": 100.0}
    runtime.clock = lambda: now["t"]

    runtime.engine_progress("cuda-12", 0, 1000)
    assert runtime.state()["activity"]["rate"] == 0  # nothing to measure yet
    now["t"] = 102.0
    runtime.engine_progress("cuda-12", 200, 1000)
    assert runtime.state()["activity"]["rate"] == 100  # 200 bytes in 2 s
    now["t"] = 103.0
    runtime.engine_progress("cuda-12", 400, 1000)
    assert runtime.state()["activity"]["rate"] == 130  # smoothed: 0.7 * 100 + 0.3 * 200
    now["t"] = 140.0
    assert runtime.engine_idle_seconds() == 37.0
    runtime.engine_progress("cuda-12", 1000, 1000)
    assert runtime.engine_idle_seconds() is None  # done


def test_a_restarted_engine_file_starts_its_rate_again():
    runtime, _ = _runtime(8, {"main": 5})
    now = {"t": 100.0}
    runtime.clock = lambda: now["t"]
    runtime.engine_progress("cuda-12", 500, 1000)
    now["t"] = 101.0
    runtime.engine_progress("cuda-12", 100, 1000)  # fewer bytes: the file began again
    assert runtime.state()["activity"]["rate"] == 0


def _chat_then(runtime: ModelRuntime, role: str) -> set[str]:
    async def go():
        async with runtime.lease("main", Priority.CHAT):
            pass
        async with runtime.lease(role):
            pass
        return {r["role"] for r in runtime.state()["residents"]}

    return asyncio.run(go())


def test_on_a_mac_a_sliding_window_models_checkpoints_are_held_from_its_load():
    """A 32 GB Mac's budget: Gemma 4 12B and its 2.5 GiB of checkpoints, then an 11 GiB model,
    which would fit beside what Gemma loads but not beside what a long chat grows to."""
    sizes = {"main": 6.63, "big": 11}
    runtime, _ = _runtime(21.33, sizes, unified=True, shapes={"main": SLIDING})
    assert _chat_then(runtime, "big") == {"big"}
    assert runtime.swaps == 1
    runtime, _ = _runtime(21.33, sizes, unified=True, shapes={"main": SLIDING})
    asyncio.run(_use(runtime, "main"))
    main = runtime._residents["main"]
    assert main.plan.checkpoint_bytes == 8 * 320 * 1024**2
    assert runtime.state()["used"] == main.plan.est_bytes + main.plan.checkpoint_bytes


def test_on_a_mac_the_image_model_still_fits_beside_them():
    sizes = {"main": 6.63, "image": 6.24}
    runtime, _ = _runtime(21.33, sizes, unified=True, shapes={"main": SLIDING})
    assert _chat_then(runtime, "image") == {"main", "image"}


def test_on_a_video_card_the_checkpoints_arent_in_its_memory():
    # They are in the PC's RAM: the card's budget counts what loads, as before.
    sizes = {"main": 6.63, "big": 5.6}
    runtime, _ = _runtime(14.4, sizes, shapes={"main": SLIDING})
    assert _chat_then(runtime, "big") == {"main", "big"}
    assert runtime.state()["used"] < 14.4 * GIB


def test_on_a_gpu_sharing_the_ram_they_are_held_and_counted_once():
    # An integrated GPU: the budget is a share of the RAM, and the checkpoints grow in it.
    sizes = {"main": 6.63}
    runner = FakeRunner()
    free = FakeRam(18, runner, sizes)
    runtime, _ = _runtime(16, sizes, runner, ram_available=free, shapes={"main": SLIDING})
    asyncio.run(_use(runtime, "main"))
    main = runtime._residents["main"]
    assert runtime.state()["used"] == main.plan.est_bytes + main.plan.checkpoint_bytes
    # Not yet taken, they are still in the free RAM: counted once in what can be spared.
    assert runtime._spare_ram() == free() + main.plan.est_bytes - 2 * GIB


def test_a_model_without_a_window_holds_nothing_more_on_a_mac():
    runtime, _ = _runtime(8, {"main": 5}, FakeRunner(measured=int(4.2 * GIB)), unified=True)
    asyncio.run(_use(runtime, "main"))
    assert runtime.state()["used"] == int(4.2 * GIB)


def test_the_checkpoints_count_once_in_windows_commit():
    runtime, _ = _runtime(16, {"main": 5}, commit_available=lambda: 20 * GIB)
    plan = FitPlan(32768, "f16", 8 * GIB, 512, True, True, None, checkpoint_bytes=10 * GIB)
    # 8 GiB x 1.5 + 10 GiB = 22 GiB of 20: short. Without the checkpoints 12 would leave 8.
    assert runtime._commit_short(plan) is not None
    assert runtime._commit_short(dataclasses.replace(plan, checkpoint_bytes=0)) is None
