from __future__ import annotations

import asyncio
import errno
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import select

from lectern.agent.core_tools import CORE_TOOLS
from lectern.agent.tools import Registry, ToolError, ToolResult
from lectern.agent.turns import TurnManager
from lectern.catalog import catalog
from lectern.core.auth import LOCAL_USER
from lectern.hardware.tiers import Tier
from lectern.modules.sandbox.container import IMAGE, RunResult, SandboxError
from lectern.modules.sandbox.tools import (
    CODE_RUN,
    CODE_WRITE,
    _runs_the_script,
    extract_code,
    output_labels,
)
from lectern.projects import files
from lectern.projects.tables import MessageRow, ScriptRunRow
from lectern.runners.base import RunnerError
from lectern.runtime.supervisor import NotAvailable

from ..agent.fake_model import (
    GIB,
    FakeHandle,
    counted,
    make_runtime,
    spy_on_holds,
    text_reply,
    tool_reply,
)
from .conftest import FakeDownloads, FakeSandbox, add

GOOD = "```python\nprint('penalty', round(250 * 0.005 * 50, 2))\n```"
BRIEF = {
    "name": "penalty",
    "brief": "Penalty on 250.00 at 0.5% per day for 50 days, payment day included.",
    "expected_output": "one line: penalty <amount>",
}


def reply(text: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": text}}]}).encode()


def write(ctx, **arguments):
    return asyncio.run(CODE_WRITE.run(ctx, CODE_WRITE.validate({**BRIEF, **arguments})))


CODER = "qwen2.5-coder-1.5b"


def chose_a_coder(runtime, coder: str = CODER) -> None:  # noqa: ANN001
    """An admin chose a coding model for the code role in Models & memory."""
    runtime.chosen_models = lambda: {"code": coder}


def ctx_for(make_ctx, replies, *, sandbox=None, downloads=None, answers=(), runtime=None):  # noqa: ANN001
    handle = FakeHandle([reply(r) for r in replies])
    ctx = make_ctx(
        sandbox or FakeSandbox(behave=lambda c, i, o: RunResult(0, "penalty 62.5\n", "", 0.3)),
        answers=answers,
        runtime=runtime or make_runtime(handle),
        downloads=downloads or FakeDownloads(),
    )
    return ctx, handle


def test_writes_tests_and_saves_the_script_with_its_manifest(make_ctx):
    ctx, handle = ctx_for(make_ctx, [GOOD])
    add(ctx, "rent.csv", "month,amount\nApril,250.00\n")

    result = write(ctx, inputs=["rent.csv"])

    # One step: the script's output comes back with the write, as code.run would give it
    assert result.text.startswith(
        "Wrote scripts/penalty.py (1 lines) with qwen3.5-4b, and ran it. Answer from its "
        "output.\nRan scripts/penalty.py (exit 0, "
    )
    assert result.text.endswith("Output:\npenalty 62.5\n")
    assert [r["name"] for r in result.refs] == ["scripts/penalty.py"]
    script = (ctx.project.root / "scripts" / "penalty.py").read_text()
    assert script == "print('penalty', round(250 * 0.005 * 50, 2))\n"
    manifest = json.loads((ctx.project.root / "scripts" / "penalty.json").read_text())
    assert manifest["entry"] == "scripts/penalty.py" and manifest["model"] == "qwen3.5-4b"
    assert manifest["image"] == IMAGE and manifest["brief"] == BRIEF["brief"]
    assert (
        manifest["inputs"][0]["path"] == "rent.csv" and len(manifest["inputs"][0]["sha256"]) == 64
    )
    assert manifest["test_run"]["exit_code"] == 0
    request = handle.requests[0]
    assert request["messages"][0]["content"].startswith("You write one Python 3.12 script")
    assert "/in/rent.csv" in request["messages"][1]["content"]
    assert "month,amount\nApril,250.00" in request["messages"][1]["content"]
    with ctx.sessions() as session:
        rows = {r.path: r for r in files.live(session)}
        runs = session.scalars(select(ScriptRunRow)).all()
    assert rows["scripts/penalty.py"].from_kind == "session"
    assert rows["scripts/penalty.json"].from_id == rows["scripts/penalty.py"].id
    assert [r.test_run for r in runs] == [True]


def test_a_script_that_prints_ukrainian_reaches_the_sandbox_as_utf8(make_ctx):
    """Written in a Windows code page (cp1251): Cyrillic was a SyntaxError in the sandbox, and
    "₴", which cp1251 hasn't got, couldn't be written at all (docs/acceptance/m4.md)."""
    code = 'print("Сума:", round(6125.80 * 0.14, 2), "₴")'
    box = FakeSandbox(behave=lambda c, i, o: RunResult(0, "Сума: 857.61 ₴\n", "", 0.2))
    ctx, _ = ctx_for(make_ctx, [f"```python\n{code}\n```"], sandbox=box)

    result = write(ctx)

    assert result.text.startswith("Wrote scripts/penalty.py")
    assert box.runs[0]["code"].strip() == code  # the test run's main.py, read as UTF-8
    saved = (ctx.project.root / "scripts" / "penalty.py").read_bytes().decode("utf-8")
    assert saved.strip() == code


def _said(ctx, *messages: tuple[str, str]) -> None:  # noqa: ANN001
    with ctx.sessions.begin() as session:
        for role, content in messages:
            session.add(MessageRow(session_id=ctx.session_id, role=role, content=content))


PENALTY = (
    "Rent is 250.00 UAH a month, due on the 10th. April's rent was paid on 30 May. "
    "The penalty is 0.5% a day from the due date. How much is the penalty?"
)


def test_the_coder_sees_the_persons_own_message_before_the_task(make_ctx):
    """The brief is the chat's retelling: on the 4B it carried facts worked out from memory
    ("20 days late"), and the coder followed them. The person's own words come first, and
    win where the two differ."""
    ctx, handle = ctx_for(make_ctx, [GOOD])
    _said(ctx, ("user", "Hello"), ("assistant", "Hi."), ("user", PENALTY))

    write(ctx, brief="Penalty on 250.00 at 0.5% a day for a rent payment 20 days late.")

    system, request = handle.requests[0]["messages"]
    assert request["content"].startswith(f"The person asked:\n{PENALTY}\n\nTask:\nPenalty on")
    assert "the person's message is right" in system["content"]


def test_a_long_message_from_the_person_is_cut_before_it_reaches_the_coder(make_ctx):
    """A chat message may be 100,000 characters (a pasted table and "sum column B"); the
    coder's context is 8,192 tokens. The brief has the task: the start of the person's own
    words is enough to check it against."""
    from lectern.modules.sandbox.tools import PERSON_CHARS

    ctx, handle = ctx_for(make_ctx, [GOOD])
    pasted = "".join(f"row {i}, 250.00\n" for i in range(3000))  # about 45,000 characters
    _said(ctx, ("user", pasted + "Sum the second column."))

    write(ctx)

    request = handle.requests[0]["messages"][1]["content"]
    asked = request.split("\n\nTask:\n", 1)[0]
    assert asked.startswith("The person asked:\nrow 0, 250.00")
    assert len(asked) < PERSON_CHARS + 200
    assert asked.endswith("(cut here: the message goes on)")


def test_without_a_message_from_the_person_the_coder_gets_the_task_alone(make_ctx):
    ctx, handle = ctx_for(make_ctx, [GOOD])

    write(ctx)

    assert handle.requests[0]["messages"][1]["content"].startswith("Task:\n")


def test_the_coder_is_shown_how_a_tax_included_in_a_price_is_worked_out(make_ctx):
    """Both coders computed "20% VAT included in a gross price of 1,500.00" as 1500 * 0.2 =
    300, every time (10 of 10 each), the person's question in front of them. A worked example
    fixed the 7B (9 of 10) and kept "VAT on a net price" right; the 1.5B ignores it. (Its
    numbers are no longer the calc set's vat prompt's.)"""
    ctx, handle = ctx_for(make_ctx, [GOOD])

    write(ctx)

    system = " ".join(handle.requests[0]["messages"][0]["content"].split())  # as wrapped
    assert "10% tax included in 330.00 is 330.00 * 0.1 / 1.1 = 30.00" in system
    assert "10% tax on 300.00 is 30.00" in system


def test_code_run_right_after_reuses_the_test_run(make_ctx):
    ctx, _ = ctx_for(make_ctx, [GOOD])
    add(ctx, "rent.csv", "a\n1\n")
    write(ctx, inputs=["rent.csv"])

    result = asyncio.run(CODE_RUN.run(ctx, CODE_RUN.validate({"name": "penalty"})))

    assert "the stored result of an identical earlier run" in result.text
    assert len(ctx.sandbox.runs) == 1  # only the test run


def test_up_to_three_fixes_without_reloading_the_model(make_ctx):
    def behave(code, inputs, out):  # noqa: ANN001
        if "boom" in code:
            return RunResult(1, "", "NameError: name 'boom' is not defined", 0.1)
        return RunResult(0, "penalty 62.5\n", "", 0.1)

    replies = [
        "Sure, here is the idea without code.",
        "```python\nprint(1\n```",
        "```python\nprint(boom)\n```",
        GOOD,
    ]
    ctx, handle = ctx_for(make_ctx, replies, sandbox=FakeSandbox(behave=behave))

    result = write(ctx)

    assert result.text.startswith("Wrote scripts/penalty.py")
    followups = [r["messages"][-1]["content"] for r in handle.requests[1:]]
    assert followups[0].startswith("There was no ```python block")
    assert followups[1].startswith("The script doesn't compile: '(' was never closed")
    assert followups[2].startswith("The test run failed with exit 1. Error output:\nNameError")
    assert ctx.runtime.state()["swaps"] == 0 and len(ctx.runtime.state()["residents"]) == 1


def test_it_gives_up_after_three_fixes_and_saves_nothing(make_ctx):
    ctx, handle = ctx_for(make_ctx, ["no code"] * 4)
    with pytest.raises(ToolError, match="after 3 fixes.*not computed"):
        write(ctx)
    assert len(handle.requests) == 4
    assert not (ctx.project.root / "scripts").exists()


BROKEN = "The script sandbox doesn't work on this computer: the container may not read it."


def test_a_sandbox_that_cant_run_any_script_is_said_before_the_coder_is_asked(make_ctx):
    ctx, handle = ctx_for(make_ctx, [GOOD], sandbox=FakeSandbox(broken=BROKEN))

    with pytest.raises(ToolError) as caught:
        write(ctx)

    assert str(caught.value) == f"{BROKEN} Say the result is not computed."
    assert handle.requests == [] and ctx.sandbox.runs == []
    assert not (ctx.project.root / "scripts").exists()


def test_a_sandbox_failure_in_a_test_run_is_not_sent_back_as_a_fix(make_ctx):
    def behave(code, inputs, out):  # noqa: ANN001
        raise SandboxError(BROKEN)

    ctx, handle = ctx_for(make_ctx, [GOOD, GOOD], sandbox=FakeSandbox(behave=behave))

    with pytest.raises(ToolError, match="doesn't work on this computer.*not computed"):
        write(ctx)

    assert len(handle.requests) == 1  # written once, never "fixed"
    assert not any(e.get("label", "").startswith("Fixing") for e in ctx.events)


def test_the_coding_model_downloaded_is_the_one_chosen_for_the_role(make_ctx):
    downloads = FakeDownloads(downloaded=False)
    ctx, _ = ctx_for(make_ctx, [GOOD], downloads=downloads, answers=[True])
    ctx.runtime.chosen_models = lambda: {"code": "qwen2.5-coder-7b"}

    write(ctx)

    assert "Qwen2.5-Coder 7B" in ctx.asked[0]
    assert downloads.started == ["qwen2.5-coder-7b"]


def test_the_coding_model_is_downloaded_after_a_card(make_ctx):
    downloads = FakeDownloads(downloaded=False)
    ctx, _ = ctx_for(make_ctx, [GOOD], downloads=downloads, answers=[True])
    chose_a_coder(ctx.runtime)

    write(ctx)

    entry = catalog.load().get(CODER)
    assert ctx.asked == [
        f"Download {entry.title} ({entry.size / 1e9:.1f} GB, {entry.licence}) to write scripts?"
    ]
    assert downloads.started == [entry.id]
    bars = [e for e in ctx.events if e.get("label", "").startswith("Downloading")]
    assert [b["done"] for b in bars] == [entry.size // 2, entry.size]


def test_no_download_means_no_script_and_says_not_computed(make_ctx):
    downloads = FakeDownloads(downloaded=False)
    ctx, handle = ctx_for(make_ctx, [GOOD], downloads=downloads, answers=[False])
    chose_a_coder(ctx.runtime)
    with pytest.raises(ToolError, match="didn't allow downloading.*not computed"):
        write(ctx)
    assert downloads.started == [] and handle.requests == []


def test_a_member_is_told_the_download_is_the_admins_and_no_card_offers_it(make_ctx):
    from dataclasses import replace

    from lectern.core.auth import MEMBER, User

    downloads = FakeDownloads(downloaded=False)
    ctx, handle = ctx_for(make_ctx, [GOOD], downloads=downloads, answers=[True])
    chose_a_coder(ctx.runtime)
    member = replace(ctx, user=User(id=ctx.user.id, name=ctx.user.name, role=MEMBER))
    entry = catalog.load().get(CODER)

    with pytest.raises(ToolError, match=f"only an admin.*{entry.title}.*not computed"):
        write(member)
    assert ctx.asked == [] and downloads.started == [] and handle.requests == []


def test_a_failed_download_is_reported(make_ctx):
    ctx, _ = ctx_for(make_ctx, [GOOD], downloads=FakeDownloads(False, fail=True), answers=[True])
    chose_a_coder(ctx.runtime)
    with pytest.raises(ToolError, match="download failed: disk full"):
        write(ctx)


def test_a_chosen_coder_and_the_chat_swap_when_they_dont_fit_together(make_ctx):
    handle = FakeHandle([reply(GOOD)])
    # The fake model reports 2 GB in use once loaded; 2 + 7 > 8 GB, so code can't join main.
    runtime = make_runtime(handle, weights=7 * GIB, per_role=True)
    chose_a_coder(runtime)

    async def scenario(ctx):
        async with runtime.lease("main"):
            pass  # main is loaded and idle, as after a chat reply
        await CODE_WRITE.run(ctx, CODE_WRITE.validate(BRIEF))
        return runtime.state()

    ctx, _ = ctx_for(make_ctx, [], runtime=runtime)
    state = asyncio.run(scenario(ctx))

    assert state["swaps"] == 1
    assert [r["role"] for r in state["residents"]] == ["code"]


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("```python\nx = 1\nprint(x)\n```", "x = 1\nprint(x)\n"),
        ("Here:\n```py\nprint(2)\n```\nDone.", "print(2)\n"),
        ("print(3)", "print(3)\n"),
        ("just words, no code", None),
        ("```python\nprint(1)", None),
    ],
)
def test_extract_code(text, code):
    assert extract_code(text) == code


@pytest.mark.parametrize(
    ("name", "cleaned"),
    [
        ("calc-23-percent-3718.40", "calc-23-percent-3718-40"),  # seen on the 4B
        ("penalty.py", "penalty"),
        ("scripts/penalty.PY", "penalty"),
        ("Penalty by Due Day", "penalty-by-due-day"),
        ("../evil", "evil"),
        ("--vat__", "vat"),
        ("x" * 80, "x" * 61),
        ("розрахунок", "script"),  # nothing left of it
        ("", "script"),
    ],
)
def test_a_script_name_is_cleaned_into_a_file_name(name, cleaned):
    assert CODE_WRITE.validate({**BRIEF, "name": name}).name == cleaned


def test_a_dotted_name_is_saved_under_its_cleaned_name(make_ctx):
    ctx, _ = ctx_for(make_ctx, [GOOD])

    result = write(ctx, name="calc-23-percent-3718.40")

    assert result.text.startswith("Wrote scripts/calc-23-percent-3718-40.py")
    assert (ctx.project.root / "scripts" / "calc-23-percent-3718-40.py").exists()
    # code.run finds it by the name the model gave, as well as by the one it was saved as
    for asked in ("calc-23-percent-3718.40", "calc-23-percent-3718-40"):
        ran = asyncio.run(CODE_RUN.run(ctx, CODE_RUN.validate({"name": asked})))
        assert ran.text.startswith("Ran scripts/calc-23-percent-3718-40.py"), asked


def test_a_name_with_nothing_left_runs_no_other_script(make_ctx):
    """A name in Cyrillic cleans to the fallback "script": code.run("Звіт") ran whatever
    script.py there was."""
    ctx, _ = ctx_for(make_ctx, [GOOD])
    assert write(ctx, name="script").text.startswith("Wrote scripts/script.py")

    with pytest.raises(ToolError, match="No script 'Звіт'"):
        asyncio.run(CODE_RUN.run(ctx, CODE_RUN.validate({"name": "Звіт"})))


def test_the_repeat_guard_lifts_no_run_by_a_name_with_nothing_left():
    saved = ToolResult("Wrote scripts/script.py", refs=[{"name": "scripts/script.py"}])
    assert not _runs_the_script(saved, "code.run", json.dumps({"name": "Звіт"}))
    assert _runs_the_script(saved, "code.run", json.dumps({"name": "script"}))
    dotted = ToolResult("Wrote …", refs=[{"name": "scripts/calc-3718-40.py"}])
    assert _runs_the_script(dotted, "code.run", json.dumps({"name": "calc-3718.40"}))


@pytest.mark.parametrize("name", [None, 7, ["penalty"]])
def test_a_name_that_isnt_text_is_refused(name):
    with pytest.raises(ToolError, match="name"):
        CODE_WRITE.validate({**BRIEF, "name": name})


# --- the chat's model writes the scripts, on the chat's own server ---------------------------


def test_the_chat_model_writes_the_script_on_its_own_server(make_ctx):
    """Nothing chosen for the code role: the chat's model writes the script, leased as the
    chat, so no second model loads and nothing is downloaded or asked about."""
    handle = FakeHandle([reply(GOOD)])
    runtime = make_runtime(handle, weights=7 * GIB, per_role=True)
    downloads = FakeDownloads(downloaded=False)  # what a coder would have to download

    async def scenario(ctx):
        async with runtime.lease("main"):
            pass  # the chat model is loaded and idle, as after a chat reply
        result = await CODE_WRITE.run(ctx, CODE_WRITE.validate(BRIEF))
        return result, runtime.state()

    ctx, _ = ctx_for(make_ctx, [], runtime=runtime, downloads=downloads)
    result, state = asyncio.run(scenario(ctx))

    assert result.text.startswith("Wrote scripts/penalty.py (1 lines) with main-model")
    assert state["swaps"] == 0
    assert [r["role"] for r in state["residents"]] == ["main"]
    assert ctx.asked == [] and downloads.started == []
    # A Qwen3.5 thinks first unless told not to, and would spend the script's tokens on it.
    assert handle.requests[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_a_chosen_coder_is_asked_with_thinking_off_too(make_ctx):
    ctx, handle = ctx_for(make_ctx, [GOOD])
    chose_a_coder(ctx.runtime)
    write(ctx)
    assert handle.requests[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_scripts_written_at_once_on_one_server_wait_for_room_in_its_context(make_ctx, monkeypatch):
    """Two chats write a script each on the chat's server. Its requests share one context;
    two that don't fit in it together go one after the other, not both at once (where both
    would fail)."""
    from lectern.modules.sandbox import tools

    monkeypatch.setattr(tools, "CODER_MAX_TOKENS", 5000)  # two of them don't fit in 8192
    first_in = asyncio.Event()
    release = asyncio.Event()

    def hold_first(body: dict) -> bool:
        if first_in.is_set():
            return False
        first_in.set()
        return True

    handle = FakeHandle([reply(GOOD), reply(GOOD)], hold=release, hold_if=hold_first)
    runtime = make_runtime(handle)

    async def scenario(one, two):
        first = asyncio.create_task(CODE_WRITE.run(one, CODE_WRITE.validate(BRIEF)))
        await first_in.wait()
        second = asyncio.create_task(CODE_WRITE.run(two, CODE_WRITE.validate(BRIEF)))
        for _ in range(50):
            await asyncio.sleep(0)
        waiting = len(handle.requests)
        release.set()
        await asyncio.gather(first, second)
        return waiting

    one, _ = ctx_for(make_ctx, [], runtime=runtime)
    two, _ = ctx_for(make_ctx, [], runtime=runtime)
    assert asyncio.run(scenario(one, two)) == 1  # the second waited for the first
    assert len(handle.requests) == 2


def _ask(handle: FakeHandle, messages: list[dict]) -> tuple[str, list[int]]:  # noqa: ANN202
    """One request to the coder on its own, and what it held of the model's context."""
    from lectern.agent.context import Counter, runner_tokenizer
    from lectern.modules.sandbox import tools
    from lectern.runtime.supervisor import Priority

    runtime = make_runtime(handle)
    held = spy_on_holds(runtime)

    async def go() -> str:
        async with runtime.lease("main", Priority.CHAT) as lease:
            counter = Counter(runner_tokenizer(lease.client))
            return await tools._ask_coder(runtime, lease, counter, messages)

    return asyncio.run(go()), held


def test_the_coders_request_holds_no_more_than_the_context_leaves(monkeypatch):
    """llama-server stops a reply where the context ends: the room held is up to there."""
    from lectern.modules.sandbox import tools

    monkeypatch.setattr(tools, "CODER_MAX_TOKENS", 8192)
    messages = [{"role": "user", "content": "Task:\nSum 2 and 3."}]

    written, held = _ask(FakeHandle([reply(GOOD)]), messages)

    assert written == GOOD
    assert counted(messages) < 100 and held == [8192]


def test_a_request_too_long_for_the_coders_context_is_refused_and_says_so():
    handle = FakeHandle([])
    messages = [{"role": "user", "content": "слово " * 6000}]  # about 9,000 tokens of 8,192

    with pytest.raises(ToolError) as refused:
        _ask(handle, messages)

    assert str(refused.value) == (
        f"Writing the script failed: the request is too long for qwen3.5-4b (it is about "
        f"{counted(messages):,} tokens, and the model's context holds 8,192). Shorten the brief, "
        "or show the formula and say the result is not computed."
    )
    assert handle.requests == []


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (NotAvailable("Qwen2.5-Coder 1.5B doesn't fit next to the chat model."), "doesn't fit"),
        (RunnerError("llama-server exited with code 1\nlong log"), "exited with code 1"),
    ],
)
def test_a_coding_model_that_cannot_start_means_not_computed(make_ctx, failure, reason):
    class Failing:
        tier = Tier.MINIMUM
        roomy = False
        chosen_models = staticmethod(dict)  # nothing chosen: the recommended coding model

        def lease(self, role, priority):  # noqa: ANN001
            raise failure

    ctx, _ = ctx_for(make_ctx, [], runtime=Failing())
    with pytest.raises(
        ToolError, match=f"writes the script couldn't start: .*{reason}.*not computed"
    ):
        write(ctx)
    assert not (ctx.project.root / "scripts").exists()
    assert not any((ctx.project.root / ".lectern" / "jobs").glob("*"))


def test_in_a_turn_the_model_gets_the_error_and_the_turn_goes_on(store):
    handle = FakeHandle(
        [tool_reply("code_write", BRIEF), text_reply("Not computed: 250 × 0.5% × days.")]
    )
    runtime = make_runtime(handle)
    chose_a_coder(runtime)
    real_lease = runtime.lease

    def lease(role, priority=None):  # noqa: ANN001
        if role == "code":
            raise NotAvailable("The coding model doesn't fit.")
        return real_lease(role, priority) if priority is not None else real_lease(role)

    runtime.lease = lease  # type: ignore[method-assign]
    manager = TurnManager(
        runtime, store, Registry([*CORE_TOOLS, CODE_WRITE]),
        downloads=FakeDownloads(), sandbox=FakeSandbox(),
    )  # fmt: skip
    project = store.create(LOCAL_USER, "Turn")

    async def scenario():
        await manager.send(project, LOCAL_USER, 1, "What's the penalty?", [])
        return await manager.wait((project.id, 1))

    assert asyncio.run(scenario()) == "done"
    tool_result = handle.requests[1]["messages"][-1]["content"]
    assert tool_result.startswith(
        "Error: The model that writes the script couldn't start: The coding model doesn't"
    )


def _code_turn(store, replies):  # noqa: ANN001, ANN202
    """A turn with code.run and code.write: the chat model's and the coder's replies, in the
    order they're asked for. Returns the turn's status and the model's requests."""
    handle = FakeHandle(replies)
    manager = TurnManager(
        make_runtime(handle), store, Registry([*CORE_TOOLS, CODE_RUN, CODE_WRITE]),
        downloads=FakeDownloads(),
        sandbox=FakeSandbox(behave=lambda c, i, o: RunResult(0, "penalty 62.5\n", "", 0.3)),
    )  # fmt: skip
    project = store.create(LOCAL_USER, "Turn")

    async def scenario():
        await manager.send(project, LOCAL_USER, 1, "What's the penalty?", [])
        return await manager.wait((project.id, 1))

    return asyncio.run(scenario()), handle.requests


def test_a_script_run_before_it_was_written_runs_once_it_is(store):
    # Issue #224: code.run first, then code.write, then code.run was refused as a repeat.
    status, requests = _code_turn(store, [
        tool_reply("code_run", {"name": "penalty"}, "call_1"),
        tool_reply("code_write", BRIEF, "call_2"),
        reply(GOOD),
        tool_reply("code_run", {"name": "penalty"}, "call_3"),
        text_reply("The penalty is 62.50."),
    ])  # fmt: skip

    assert status == "done"
    results = [m["content"] for m in requests[-1]["messages"] if m["role"] == "tool"]
    assert results[0].startswith("Error: No script 'penalty' in scripts/.")
    assert results[1].startswith("Wrote scripts/penalty.py")
    assert "penalty 62.5" in results[2]


def test_the_run_lifted_is_of_the_script_saved_not_the_name_asked_for(store):
    # A file is never replaced: the second "penalty" is saved as "penalty (2)", and the
    # write says to run that.
    status, requests = _code_turn(store, [
        tool_reply("code_write", BRIEF, "call_1"),
        reply(GOOD),
        tool_reply("code_run", {"name": "penalty (2)"}, "call_2"),
        tool_reply("code_write", BRIEF, "call_3"),
        reply(GOOD),
        tool_reply("code_run", {"name": "penalty (2)"}, "call_4"),
        text_reply("The penalty is 62.50."),
    ])  # fmt: skip

    assert status == "done"
    results = [m["content"] for m in requests[-1]["messages"] if m["role"] == "tool"]
    assert results[1].startswith("Error: No script 'penalty (2)' in scripts/.")
    assert results[2].startswith("Wrote scripts/penalty (2).py")
    assert "penalty 62.5" in results[2] and "penalty 62.5" in results[3]


def test_a_run_by_the_dotted_name_given_is_lifted_once_its_cleaned_script_is_saved(store):
    """code.run and the repeat guard took the raw name (calc-3718.40) while code.write saved
    the cleaned one (calc-3718-40): the run after the write was refused as a repeat."""
    dotted = {**BRIEF, "name": "calc-3718.40"}
    status, requests = _code_turn(store, [
        tool_reply("code_run", {"name": "calc-3718.40"}, "call_1"),
        tool_reply("code_write", dotted, "call_2"),
        reply(GOOD),
        tool_reply("code_run", {"name": "calc-3718.40"}, "call_3"),
        text_reply("The penalty is 62.50."),
    ])  # fmt: skip

    assert status == "done"
    results = [m["content"] for m in requests[-1]["messages"] if m["role"] == "tool"]
    assert results[0].startswith("Error: No script 'calc-3718.40' in scripts/.")
    assert results[1].startswith("Wrote scripts/calc-3718-40.py")
    assert results[2].startswith("Ran scripts/calc-3718-40.py")


def test_a_failed_run_repeated_without_a_write_between_is_still_refused(store):
    status, requests = _code_turn(store, [
        tool_reply("code_run", {"name": "penalty"}, "call_1"),
        tool_reply("code_run", {"name": "penalty"}, "call_2"),
        text_reply("There's no such script."),
    ])  # fmt: skip

    assert status == "done"
    assert requests[-1]["messages"][-1]["content"].startswith(
        "Error: code.run already failed with these arguments in this answer: No script"
    )


def test_writing_another_script_doesnt_lift_a_failed_run(store):
    status, requests = _code_turn(store, [
        tool_reply("code_run", {"name": "penalty"}, "call_1"),
        tool_reply("code_write", {**BRIEF, "name": "interest"}, "call_2"),
        reply(GOOD),
        tool_reply("code_run", {"name": "penalty"}, "call_3"),
        text_reply("There's no such script."),
    ])  # fmt: skip

    assert status == "done"
    assert requests[-1]["messages"][-1]["content"].startswith(
        "Error: code.run already failed with these arguments in this answer"
    )


def test_a_write_that_fails_doesnt_lift_a_failed_run(store):
    status, requests = _code_turn(store, [
        tool_reply("code_run", {"name": "penalty"}, "call_1"),
        tool_reply("code_write", BRIEF, "call_2"),
        *[reply("no code here")] * 4,
        tool_reply("code_run", {"name": "penalty"}, "call_3"),
        text_reply("Not computed."),
    ])  # fmt: skip

    assert status == "done"
    results = [m["content"] for m in requests[-1]["messages"] if m["role"] == "tool"]
    assert results[1].startswith("Error: Couldn't write a working script")
    assert results[2].startswith("Error: code.run already failed with these arguments")


def test_a_download_stopped_midway_ends_the_wait(make_ctx):
    downloads = FakeDownloads(downloaded=False, end="paused")
    ctx, handle = ctx_for(make_ctx, [GOOD], downloads=downloads, answers=[True])
    chose_a_coder(ctx.runtime)
    with pytest.raises(ToolError, match="stopped before it finished.*not computed"):
        write(ctx)
    assert handle.requests == []


def test_a_file_the_brief_names_is_given_to_the_script_when_no_inputs_are(make_ctx):
    """Seen on the 4B: code_write("Read the file hours.xlsx … sum the 'Hours' column") with
    no inputs. /in was empty, the coder was told there were no input files, and its scripts
    failed to open hours.xlsx three fixes running, twice, until the turn ran out of calls."""
    sandbox = FakeSandbox(behave=lambda c, i, o: RunResult(0, "total 39.25\n", "", 0.2))
    ctx, handle = ctx_for(make_ctx, [GOOD], sandbox=sandbox)
    add(ctx, "hours.xlsx", "Day,Hours")
    add(ctx, "notes.md", "not named in the brief")

    write(ctx, name="sum-hours", brief="Read the file hours.xlsx and sum its 'Hours' column.")

    assert list(sandbox.runs[0]["inputs"]) == ["hours.xlsx"]  # mounted, and nothing else
    assert "/in/hours.xlsx" in handle.requests[0]["messages"][1]["content"]
    manifest = json.loads((ctx.project.root / "scripts" / "sum-hours.json").read_text())
    assert [i["path"] for i in manifest["inputs"]] == ["hours.xlsx"]  # code.run gives it too


@pytest.mark.parametrize(
    ("brief", "mounted"),
    [
        ("Sum the hours in data/hours.xlsx, the 'Hours' column.", ["hours.xlsx"]),  # by its path
        ("Sum HOURS.XLSX's 'Hours' column.", ["hours.xlsx"]),  # case aside
        ("Sum the 'Hours' column of /in/hours.xlsx.", ["hours.xlsx"]),  # as the script sees it
        ("Sum the 'Hours' column of week-hours.xlsx.", []),  # another name, not in the project
        ("Sum the 'Hours' column of hours.xlsx.bak.", []),  # a longer name that starts the same
        ("Penalty on 250.00 at 0.5% per day for 50 days.", []),  # no file at all
    ],
)
def test_only_files_the_brief_names_exactly_are_given(make_ctx, brief, mounted):
    sandbox = FakeSandbox(behave=lambda c, i, o: RunResult(0, "ok\n", "", 0.2))
    ctx, _ = ctx_for(make_ctx, [GOOD], sandbox=sandbox)
    add(ctx, "hours.xlsx", "Day,Hours", folder="data")

    write(ctx, name="sum-hours", brief=brief)

    assert list(sandbox.runs[0]["inputs"]) == mounted


def test_inputs_given_are_used_as_they_are_whatever_the_brief_names(make_ctx):
    sandbox = FakeSandbox(behave=lambda c, i, o: RunResult(0, "ok\n", "", 0.2))
    ctx, _ = ctx_for(make_ctx, [GOOD], sandbox=sandbox)
    add(ctx, "hours.xlsx", "Day,Hours")
    add(ctx, "rent.csv", "month,amount")

    write(
        ctx, name="sum-rent", brief="Sum rent.csv; hours.xlsx is not needed.", inputs=["rent.csv"]
    )

    assert list(sandbox.runs[0]["inputs"]) == ["rent.csv"]


def test_a_name_two_files_share_gives_neither_unless_the_path_is_named(make_ctx):
    sandbox = FakeSandbox(behave=lambda c, i, o: RunResult(0, "ok\n", "", 0.2))
    ctx, _ = ctx_for(make_ctx, [GOOD, GOOD], sandbox=sandbox)
    add(ctx, "hours.xlsx", "Day,Hours", folder="2025")
    add(ctx, "hours.xlsx", "Day,Hours", folder="2026")

    write(ctx, name="sum-hours", brief="Sum the 'Hours' column of hours.xlsx.")
    write(ctx, name="sum-hours-2026", brief="Sum the 'Hours' column of 2026/hours.xlsx.")

    from lectern.modules.sandbox.tools import SHEET_PREVIEW

    tests = [r for r in sandbox.runs if r["code"] != SHEET_PREVIEW]  # not the sheets' preview
    assert [list(run["inputs"]) for run in tests] == [[], ["hours.xlsx"]]


@pytest.mark.parametrize("given", ["in the brief", "as inputs"])
def test_two_inputs_with_one_file_name_are_refused_by_name(make_ctx, given):
    """Both would be /in/hours.xlsx: the error says which two, so the chat can pick one."""
    ctx, _ = ctx_for(make_ctx, [GOOD])
    add(ctx, "hours.xlsx", "Day,Hours", folder="2025")
    add(ctx, "hours.xlsx", "Day,Hours", folder="2026")
    both = ["2025/hours.xlsx", "2026/hours.xlsx"]
    call = (
        {"brief": "Compare the hours in 2025/hours.xlsx and 2026/hours.xlsx."}
        if given == "in the brief"
        else {"inputs": both}
    )

    with pytest.raises(ToolError) as raised:
        write(ctx, name="compare-hours", **call)

    assert all(path in str(raised.value) for path in both)
    assert "/in/hours.xlsx" in str(raised.value)


def test_the_coder_sees_a_spreadsheets_columns_as_pandas_reads_them_in_the_sandbox(make_ctx):
    """Seen on the 4B: told only "an Excel workbook", the coder guessed a column 'hours' for
    'Hours', and finding the name took a write and a run more than the turn had left."""
    from lectern.modules.sandbox.tools import SHEET_MARK, SHEET_PREVIEW

    def behave(code, inputs, out):  # noqa: ANN001, ANN202
        if code == SHEET_PREVIEW:  # what pandas prints of each sheet, inside the sandbox
            return RunResult(
                0, SHEET_MARK + "hours.xlsx\ncolumns: Day, Hours\nDay  Hours\nMon    7.5\n", "", 0.4
            )
        return RunResult(0, "total 39.25\n", "", 0.2)

    sandbox = FakeSandbox(behave=behave)
    ctx, handle = ctx_for(make_ctx, [GOOD], sandbox=sandbox)
    add(ctx, "hours.xlsx", "Day,Hours")

    write(ctx, name="sum-hours", brief="Sum the 'Hours' column of hours.xlsx.")

    asked = handle.requests[0]["messages"][1]["content"]
    assert "columns: Day, Hours" in asked and "Mon    7.5" in asked
    assert [r["code"] == SHEET_PREVIEW for r in sandbox.runs] == [True, False]  # once, first


@pytest.mark.parametrize("failure", ["the run failed", "the engine failed"])
def test_a_spreadsheet_the_sandbox_cant_read_is_described_as_before(make_ctx, failure):
    """What a failed preview printed before it failed isn't shown: it may be one sheet of
    several, or a half-written table."""
    from lectern.modules.sandbox.tools import SHEET_MARK, SHEET_PREVIEW

    def behave(code, inputs, out):  # noqa: ANN001, ANN202
        if code == SHEET_PREVIEW and failure == "the engine failed":
            raise SandboxError("The sandbox engine stopped answering.")
        if code == SHEET_PREVIEW:
            printed = SHEET_MARK + "hours.xlsx\ncolumns: Day, Hours\n"
            return RunResult(1, printed, "ValueError: Excel file format cannot be determined", 0.4)
        return RunResult(0, "total 39.25\n", "", 0.2)

    ctx, handle = ctx_for(make_ctx, [GOOD], sandbox=FakeSandbox(behave=behave))
    add(ctx, "hours.xlsx", "not really a workbook")

    result = write(ctx, name="sum-hours", brief="Sum the 'Hours' column of hours.xlsx.")

    assert "and ran it" in result.text
    asked = handle.requests[0]["messages"][1]["content"]
    assert "read it with pandas.read_excel or openpyxl" in asked  # the plain description
    assert "as pandas reads them" not in asked and "columns: Day, Hours" not in asked


def test_without_a_spreadsheet_input_there_is_no_preview_run(make_ctx):
    sandbox = FakeSandbox(behave=lambda c, i, o: RunResult(0, "penalty 62.5\n", "", 0.2))
    ctx, _ = ctx_for(make_ctx, [GOOD], sandbox=sandbox)
    add(ctx, "rent.csv", "month,amount\nApril,250.00\n")

    write(ctx, inputs=["rent.csv"])

    assert len(sandbox.runs) == 1  # the test run only


def test_a_big_workbooks_preview_is_cut_and_says_so(make_ctx):
    """Forty sheets, or two hundred columns, would crowd the brief out of the coder's request."""
    from lectern.modules.sandbox.tools import SHEET_MARK, SHEET_PREVIEW, SHEET_PREVIEW_CHARS

    many = "\n".join(f"sheet 'Week {n}': Day, Hours\nDay  Hours\nMon    7.5" for n in range(1, 200))

    def behave(code, inputs, out):  # noqa: ANN001, ANN202
        if code == SHEET_PREVIEW:
            return RunResult(0, f"{SHEET_MARK}hours.xlsx\n{many}\n", "", 0.4)
        return RunResult(0, "total 39.25\n", "", 0.2)

    ctx, handle = ctx_for(make_ctx, [GOOD], sandbox=FakeSandbox(behave=behave))
    add(ctx, "hours.xlsx", "Day,Hours")

    write(ctx, name="sum-hours", brief="Sum the 'Hours' column of every sheet in hours.xlsx.")

    asked = handle.requests[0]["messages"][1]["content"]
    assert "sheet 'Week 1': Day, Hours" in asked and "sheet 'Week 199'" not in asked
    assert "(shortened here: the workbook has more sheets, columns or rows)" in asked
    assert len(asked) < SHEET_PREVIEW_CHARS + 600  # the cut preview, the brief and the header


def test_a_cell_with_two_equals_signs_doesnt_cut_the_preview(make_ctx):
    from lectern.modules.sandbox.tools import SHEET_MARK, SHEET_PREVIEW

    shown = "columns: Rule, Hours\nRule  Hours\n== 8 a day   7.5\nweekend    0\n"

    def behave(code, inputs, out):  # noqa: ANN001, ANN202
        if code == SHEET_PREVIEW:
            return RunResult(0, f"{SHEET_MARK}hours.xlsx\n{shown}", "", 0.4)
        return RunResult(0, "total 7.5\n", "", 0.2)

    ctx, handle = ctx_for(make_ctx, [GOOD], sandbox=FakeSandbox(behave=behave))
    add(ctx, "hours.xlsx", "Rule,Hours")

    write(ctx, name="sum-hours", brief="Sum the 'Hours' column of hours.xlsx.")

    assert "weekend    0" in handle.requests[0]["messages"][1]["content"]


@pytest.mark.sandbox
@pytest.mark.skipif(
    not os.environ.get("LECTERN_TEST_SANDBOX_IMAGE"), reason="set LECTERN_TEST_SANDBOX_IMAGE"
)
def test_the_preview_in_the_real_sandbox_names_sheets_only_when_there_are_several(tmp_path):
    """Lectern's own image (with pandas and openpyxl) writes two workbooks, one of one sheet
    and one of two, and the preview reads them back as the coder will be shown them."""
    from lectern.modules.sandbox.container import Sandbox
    from lectern.modules.sandbox.tools import SHEET_MARK, SHEET_PREVIEW

    box = Sandbox()
    if not asyncio.run(box.image_present()):
        pytest.skip("Lectern's sandbox image isn't built here")
    maker = tmp_path / "make.py"
    maker.write_text(
        "import pandas as pd\n"
        "pd.DataFrame({'Day': ['Mon'], 'Hours': [7.5]}).to_excel('/out/one.xlsx', "
        "sheet_name='Week 1', index=False)\n"
        "with pd.ExcelWriter('/out/two.xlsx') as book:\n"
        "    pd.DataFrame({'Day': ['Mon'], 'Hours': [7.5]}).to_excel(book, 'Week 1', index=False)\n"
        "    pd.DataFrame({'Day': ['Tue'], 'Hours': [8]}).to_excel(book, 'Week 2', index=False)\n"
    )
    made = asyncio.run(box.run(maker, {}, tmp_path / "make", timeout=60))
    assert made.ok, made.stderr
    books = {p.name: p for p in made.outputs}
    script = tmp_path / "main.py"
    script.write_text(SHEET_PREVIEW)

    result = asyncio.run(box.run(script, books, tmp_path / "preview", timeout=60))

    assert result.ok, result.stderr
    one, two = (part for part in result.stdout.split(SHEET_MARK)[1:])
    assert one.startswith("one.xlsx\ncolumns: Day, Hours\n") and "Week 1" not in one
    assert "sheet 'Week 1': Day, Hours" in two and "sheet 'Week 2': Day, Hours" in two


def test_a_script_that_prints_nothing_gets_a_fix_round(make_ctx):
    """Seen on the M4 laptop: the coder's reply was two comments, the test run "passed", and
    the chat gave the number itself after it."""
    comments = "```python\n# -*- coding: utf-8 -*-\n# Сума: 855.232\n```"

    def behave(code, inputs, out):  # noqa: ANN001
        return RunResult(0, "penalty 62.5\n" if "print" in code else "", "", 0.1)

    ctx, handle = ctx_for(make_ctx, [comments, GOOD], sandbox=FakeSandbox(behave=behave))

    result = write(ctx)

    assert result.text.startswith("Wrote scripts/penalty.py")
    assert handle.requests[1]["messages"][-1]["content"].startswith(
        "The test run printed nothing and wrote no file."
    )
    saved = (ctx.project.root / "scripts" / "penalty.py").read_text(encoding="utf-8")
    assert "print" in saved


def test_a_script_that_never_prints_is_not_saved(make_ctx):
    box = FakeSandbox(behave=lambda c, i, o: RunResult(0, "", "", 0.1))
    ctx, handle = ctx_for(make_ctx, ["```python\n# 855.232\n```"] * 4, sandbox=box)

    with pytest.raises(ToolError, match="after 3 fixes.*printed nothing.*not computed"):
        write(ctx)
    assert len(handle.requests) == 4
    assert not (ctx.project.root / "scripts").exists()


def test_a_script_that_only_writes_a_file_passes(make_ctx):
    def behave(code, inputs, out):  # noqa: ANN001
        (out / "table.csv").write_text("day,penalty\n10,62.5\n", encoding="utf-8")
        return RunResult(0, "", "", 0.1)

    ctx, _ = ctx_for(make_ctx, [GOOD], sandbox=FakeSandbox(behave=behave))

    assert write(ctx).text.startswith("Wrote scripts/penalty.py")


def test_output_without_the_label_the_expected_output_names_gets_a_fix_round(make_ctx):
    def behave(code, inputs, out):  # noqa: ANN001
        return RunResult(0, "Сума: 855.23\n" if "Сума" in code else "855.23\n", "", 0.1)

    bare = "```python\nprint(round(3718.40 * 0.23, 2))\n```"
    labelled = "```python\nprint('Сума:', round(3718.40 * 0.23, 2))\n```"
    ctx, handle = ctx_for(make_ctx, [bare, labelled], sandbox=FakeSandbox(behave=behave))

    result = write(ctx, expected_output="Сума: <amount> грн")

    assert result.text.startswith("Wrote scripts/penalty.py")
    problem = handle.requests[1]["messages"][-1]["content"]
    assert problem == (
        'The test run printed:\n855.23\n\nThe expected output names "Сума", which it doesn\'t '
        "print. Print each result with its label."
    )


@pytest.mark.parametrize(
    ("expected", "labels"),
    [
        ("Сума: 855.232", ["Сума"]),
        ("Total: <hours>, VAT: {vat}", ["Total", "VAT"]),
        ("Days late: 50\nPenalty: ...", ["Days late", "Penalty"]),
        ("one line: penalty <amount>", []),  # a description, not a label
        ("one line per due day", []),
        ("Time 3:47", []),
        ("see https://example.org: 1", []),
        ("", []),
    ],
)
def test_output_labels(expected, labels):
    assert output_labels(expected) == labels


def test_on_the_last_try_a_missing_label_doesnt_throw_a_result_away(make_ctx):
    """The label check is a shape check: a script that printed its result under another label
    is saved after the fixes, and no number reaches the chat through an error."""
    box = FakeSandbox(behave=lambda c, i, o: RunResult(0, "Разом: 855.23\n", "", 0.1))
    bare = "```python\nprint('Разом:', round(3718.40 * 0.23, 2))\n```"
    ctx, handle = ctx_for(make_ctx, [bare] * 4, sandbox=box)

    result = write(ctx, expected_output="Сума: <amount>")

    assert result.text.startswith("Wrote scripts/penalty.py")
    assert "Разом: 855.23" in result.text  # the saved script's output, not an error's
    assert len(handle.requests) == 4


def test_only_the_latest_failed_attempt_goes_back_to_the_writer(make_ctx):
    """Three failed attempts of up to 1,500 tokens each, with their errors, outgrew the 4B's
    8,192 context: each fix sees the request and the attempt before it, no older ones."""
    ctx, handle = ctx_for(make_ctx, ["no code 1", "no code 2", "no code 3", GOOD])

    write(ctx)

    roles = [[m["role"] for m in r["messages"]] for r in handle.requests]
    assert roles[0] == ["system", "user"]
    assert roles[1:] == [["system", "user", "assistant", "user"]] * 3
    last = handle.requests[3]["messages"]
    assert last[1] == handle.requests[0]["messages"][1]  # the request itself stays
    assert last[2]["content"] == "no code 3" and "no code 1" not in str(last)


def test_a_script_that_only_writes_a_file_isnt_held_to_printed_labels(make_ctx):
    def behave(code, inputs, out):  # noqa: ANN001
        (out / "table.csv").write_text("day,penalty\n10,62.5\n", encoding="utf-8")
        return RunResult(0, "", "", 0.1)

    ctx, handle = ctx_for(make_ctx, [GOOD], sandbox=FakeSandbox(behave=behave))

    assert write(ctx, expected_output="Penalty: <amount>").text.startswith("Wrote scripts/")
    assert len(handle.requests) == 1


def test_a_full_disk_while_the_script_is_saved_is_a_plain_message(make_ctx, monkeypatch):  # noqa: ANN001
    real = Path.write_text

    def write_text(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        if self.name == "main.py":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", write_text)
    sandbox = FakeSandbox()
    ctx, _ = ctx_for(make_ctx, [GOOD], sandbox=sandbox)

    with pytest.raises(ToolError, match="couldn't be saved.*No space left"):
        write(ctx)
    assert sandbox.runs == []
