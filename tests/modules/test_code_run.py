from __future__ import annotations

import asyncio
import json
import os

import pytest

from lectern.agent.tools import ToolError
from lectern.modules import ToolEnv
from lectern.modules.sandbox import SandboxModule, tools
from lectern.modules.sandbox.container import RunResult
from lectern.modules.sandbox.tools import CODE_RUN
from lectern.projects import files
from lectern.projects.tables import ScriptRunRow

from .conftest import FakeSandbox, add


def run(ctx, **arguments):
    return asyncio.run(CODE_RUN.run(ctx, CODE_RUN.validate(arguments)))


def test_offered_only_while_an_engine_runs():
    assert SandboxModule().tools(ToolEnv(sandbox=False)) == []
    assert [t.name for t in SandboxModule().tools(ToolEnv(sandbox=True))] == [
        "code.write", "code.run"
    ]  # fmt: skip


def test_runs_a_script_with_its_inputs_and_keeps_the_run(make_ctx):
    box = FakeSandbox(behave=lambda code, inputs, out: RunResult(0, "sum 3\n", "", 0.4))
    ctx = make_ctx(box)
    add(ctx, "sum.py", "print(3)", folder="scripts")
    add(ctx, "rent.csv", "a\n1\n2\n")

    result = run(ctx, name="sum", inputs=["rent.csv"])

    assert result.text.startswith("Ran scripts/sum.py (exit 0, 0.4 s).\nOutput:\nsum 3")
    assert box.runs == [{"code": "print(3)", "inputs": {"rent.csv": "a\n1\n2\n"}}]
    with ctx.sessions() as session:
        stored = session.query(ScriptRunRow).one()
    assert (stored.exit_code, stored.stdout, stored.test_run) == (0, "sum 3\n", False)


def test_an_identical_run_comes_from_the_store(make_ctx):
    box = FakeSandbox()
    ctx = make_ctx(box)
    add(ctx, "a.py", "print(1)", folder="scripts")
    add(ctx, "in.csv", "x")

    run(ctx, name="scripts/a.py", inputs=["in.csv"])
    again = run(ctx, name="a", inputs=["in.csv"])

    assert len(box.runs) == 1
    assert "the stored result of an identical earlier run" in again.text
    add(ctx, "in2.csv", "y")
    run(ctx, name="a", inputs=["in2.csv"])  # other inputs: runs again
    assert len(box.runs) == 2


def test_files_written_to_out_become_project_files_from_the_script(make_ctx):
    def behave(code, inputs, out):  # noqa: ANN001
        (out / "table.csv").write_text("due,penalty\n10,62.50\n")
        return RunResult(0, "wrote table.csv\n", "", 0.2)

    ctx = make_ctx(FakeSandbox(behave=behave))
    script_id = add(ctx, "penalty.py", "...", folder="scripts")

    result = run(ctx, name="penalty", inputs=[])

    assert "Files written: scripts/out/table.csv" in result.text
    with ctx.sessions() as session:
        row = [r for r in files.live(session) if r.path == "scripts/out/table.csv"][0]
    assert (row.kind, row.from_kind, row.from_id) == ("generated", "artifact", script_id)
    assert (ctx.project.root / "scripts" / "out" / "table.csv").read_text().startswith("due")
    assert not any((ctx.project.root / ".lectern" / "jobs").iterdir())


def test_a_failing_script_shows_its_errors_and_is_not_reused(make_ctx):
    box = FakeSandbox(behave=lambda c, i, o: RunResult(1, "", "ZeroDivisionError: x", 0.1))
    ctx = make_ctx(box)
    add(ctx, "bad.py", "1/0", folder="scripts")

    first = run(ctx, name="bad", inputs=[])
    run(ctx, name="bad", inputs=[])

    assert "(exit 1," in first.text and "Errors:\nZeroDivisionError: x" in first.text
    assert len(box.runs) == 2


def test_long_output_comes_in_pages(make_ctx):
    lines = "".join(f"row {i:04d} value {i * 7}\n" for i in range(400))
    ctx = make_ctx(FakeSandbox(behave=lambda c, i, o: RunResult(0, lines, "", 0.1)))
    add(ctx, "many.py", "...", folder="scripts")

    first = run(ctx, name="many", inputs=[])
    second = run(ctx, name="many", inputs=[], cursor=first.cursor)

    assert first.cursor and "row 0000" in first.text and "row 0399" not in first.text
    assert "row 0000" not in second.text


def test_the_manifest_gives_the_default_inputs(make_ctx):
    box = FakeSandbox()
    ctx = make_ctx(box)
    add(ctx, "rent.csv", "a\n1\n")
    add(ctx, "sum.py", "...", folder="scripts")
    add(ctx, "sum.json", json.dumps({"inputs": [{"path": "rent.csv"}]}), folder="scripts")

    run(ctx, name="sum")

    assert box.runs[0]["inputs"] == {"rent.csv": "a\n1\n"}


def test_the_manifest_gives_an_input_named_in_cyrillic(make_ctx):
    """The manifest is UTF-8 (ensure_ascii=False); read in a Windows code page, the name came
    back garbled and the script silently got no inputs."""
    box = FakeSandbox()
    ctx = make_ctx(box)
    add(ctx, "Звіт.csv", "a\n1\n")
    add(ctx, "sum.py", "...", folder="scripts")
    manifest = json.dumps({"inputs": [{"path": "Звіт.csv"}]}, ensure_ascii=False)
    add(ctx, "sum.json", manifest, folder="scripts")

    run(ctx, name="sum")

    assert box.runs[0]["inputs"] == {"Звіт.csv": "a\n1\n"}


def test_the_image_is_built_after_a_card(make_ctx):
    box = FakeSandbox(image=False)
    ctx = make_ctx(box, answers=[True])
    add(ctx, "a.py", "...", folder="scripts")

    run(ctx, name="a", inputs=[])

    assert ctx.asked == [
        "Build the script sandbox? It downloads about 250 MB once (Python and a few libraries)."
    ]
    assert box.builds == 1 and box.checks == 1 and len(box.runs) == 1
    assert any(e.get("line", "").startswith("Step 1/3") for e in ctx.events)


def test_the_sandbox_is_checked_once_before_the_first_script(make_ctx):
    box = FakeSandbox()
    ctx = make_ctx(box)
    add(ctx, "a.py", "print(1)", folder="scripts")
    add(ctx, "b.py", "print(2)", folder="scripts")

    run(ctx, name="a", inputs=[])
    run(ctx, name="b", inputs=[])

    assert box.checks == 1 and len(box.runs) == 2
    assert {"type": "progress", "label": "Checking the script sandbox"} in ctx.events
    assert list((ctx.project.root / files.DATA_DIR / "jobs").iterdir()) == []  # nothing left


def test_a_sandbox_that_cant_run_a_script_says_why_before_any_runs(make_ctx):
    why = "The script sandbox doesn't work on this computer: the container may not read it."
    box = FakeSandbox(broken=why)
    ctx = make_ctx(box)
    add(ctx, "a.py", "print(1)", folder="scripts")

    with pytest.raises(ToolError) as caught:
        run(ctx, name="a", inputs=[])

    assert str(caught.value) == f"{why} Say the result is not computed."
    assert box.runs == [] and not box.checked


def test_no_image_and_dont_allow_means_not_computed(make_ctx):
    box = FakeSandbox(image=False)
    ctx = make_ctx(box, answers=[False])
    add(ctx, "a.py", "...", folder="scripts")
    with pytest.raises(ToolError, match="not computed"):
        run(ctx, name="a", inputs=[])
    assert box.builds == 0 and box.runs == []


@pytest.mark.parametrize(
    ("name", "inputs", "error"),
    [
        ("missing", [], "No script 'missing' in scripts/"),
        ("a", ["nope.csv"], "No file called exactly 'nope.csv'"),
    ],
)
def test_unknown_scripts_and_inputs_are_errors(make_ctx, name, inputs, error):
    ctx = make_ctx(FakeSandbox())
    add(ctx, "a.py", "...", folder="scripts")
    with pytest.raises(ToolError, match=error):
        run(ctx, name=name, inputs=inputs)


def test_a_file_outside_scripts_is_not_a_script(make_ctx):
    ctx = make_ctx(FakeSandbox())
    add(ctx, "evil.py", "import os")
    with pytest.raises(ToolError, match="No script 'evil'"):
        run(ctx, name="evil", inputs=[])


def test_a_script_edited_on_disk_runs_again_instead_of_returning_the_old_result(make_ctx):
    box = FakeSandbox()
    ctx = make_ctx(box)
    add(ctx, "a.py", "print(1)", folder="scripts")
    run(ctx, name="a", inputs=[])

    (ctx.project.root / "scripts" / "a.py").write_text("print(2)")  # edited by hand
    again = run(ctx, name="a", inputs=[])

    assert len(box.runs) == 2 and box.runs[1]["code"] == "print(2)"
    assert "stored result" not in again.text
    run(ctx, name="a", inputs=[])  # unchanged since: stored
    assert len(box.runs) == 2


@pytest.mark.parametrize("stdout", ["", " \n"])
def test_a_run_that_prints_nothing_says_nothing_was_computed(make_ctx, stdout):
    """Its first line is what the chat shows of the call: the person sees it too."""
    box = FakeSandbox(behave=lambda code, inputs, out: RunResult(0, stdout, "", 0.2))
    ctx = make_ctx(box)
    add(ctx, "sum.py", "# 3", folder="scripts")

    result = run(ctx, name="sum", inputs=[])

    assert result.text.startswith(
        "Ran scripts/sum.py (exit 0, 0.2 s): it printed nothing, so nothing was computed.\n"
        "Say the result is not computed; don't give one of your own.\nOutput:\n"
    )


def test_a_run_that_only_writes_files_is_a_result(make_ctx):
    def behave(code, inputs, out):  # noqa: ANN001
        (out / "table.csv").write_text("a\n1\n", encoding="utf-8")
        return RunResult(0, "", "", 0.2)

    ctx = make_ctx(FakeSandbox(behave=behave))
    add(ctx, "table.py", "...", folder="scripts")

    result = run(ctx, name="table", inputs=[])

    assert "nothing was computed" not in result.text
    assert "Files written: scripts/out/table.csv" in result.text


def test_a_stored_run_that_printed_nothing_says_so_too(make_ctx):
    box = FakeSandbox(behave=lambda code, inputs, out: RunResult(0, "", "", 0.2))
    ctx = make_ctx(box)
    add(ctx, "sum.py", "# 3", folder="scripts")
    run(ctx, name="sum", inputs=[])

    again = run(ctx, name="sum", inputs=[])

    assert len(box.runs) == 1
    assert again.text.startswith(
        "Ran scripts/sum.py (exit 0, 0.2 s) — the stored result of an identical earlier run: "
        "it printed nothing, so nothing was computed.\n"
    )


NOW = 2_000_000_000.0  # a fixed clock


def folder(path, age: float):  # noqa: ANN001, ANN201
    (path / "in").mkdir(parents=True)
    (path / "in" / "copy.csv").write_text("a full copy")
    os.utime(path, (NOW - age, NOW - age))
    return path


def test_leftover_job_folders_go_but_none_a_run_uses(tmp_path, monkeypatch):
    jobs = tmp_path / "jobs"
    crashed = folder(jobs / "crashed", tools.LEFTOVER_AGE + 1)
    folder(jobs / "recent", tools.LEFTOVER_AGE - 1)  # perhaps another Lectern's run
    running = folder(jobs / "running", tools.LEFTOVER_AGE * 10)  # a long code.write here
    monkeypatch.setattr(tools, "_IN_USE", {running})

    tools.clear_leftovers(jobs, NOW)

    assert sorted(p.name for p in jobs.iterdir()) == ["recent", "running"]
    assert not crashed.exists()


def test_a_folder_written_in_just_now_is_kept_however_old_its_top(tmp_path):
    jobs = tmp_path / "jobs"
    other = folder(jobs / "other-lecterns", tools.LEFTOVER_AGE * 10)
    (other / "try-0" / "out").mkdir(parents=True)
    (other / "try-0" / "out" / "result.csv").write_text("written just now")
    for path in (other / "try-0", other / "try-0" / "out", other):  # only the file is new
        os.utime(path, (NOW - tools.LEFTOVER_AGE * 10,) * 2)
    os.utime(other / "try-0" / "out" / "result.csv", (NOW, NOW))

    tools.clear_leftovers(jobs, NOW)

    assert other.exists()


@pytest.mark.skipif(
    os.utime not in os.supports_follow_symlinks,
    reason="os.utime can't set a link's own time on this platform (Windows)",
)
@pytest.mark.usefixtures("symlinks")
def test_a_link_inside_counts_by_its_own_time_not_its_targets(tmp_path):
    jobs = tmp_path / "jobs"
    crashed = folder(jobs / "crashed", tools.LEFTOVER_AGE * 10)
    target = tmp_path / "elsewhere.txt"
    target.write_text("changed just now")
    os.utime(target, (NOW, NOW))
    old = (NOW - tools.LEFTOVER_AGE * 10,) * 2
    (crashed / "link").symlink_to(target)
    os.utime(crashed / "link", old, follow_symlinks=False)
    os.utime(crashed, old)

    tools.clear_leftovers(jobs, NOW)

    assert not crashed.exists() and target.exists()


def test_a_script_run_clears_what_a_killed_lectern_left(make_ctx):
    ctx = make_ctx(FakeSandbox())
    add(ctx, "a.py", "print(1)", folder="scripts")
    jobs = ctx.project.root / files.DATA_DIR / "jobs"
    left = folder(jobs / "left", 0)
    for path in (left / "in" / "copy.csv", left / "in", left):  # all long ago, by any clock
        os.utime(path, (0, 0))

    run(ctx, name="a", inputs=[])

    assert list(jobs.iterdir()) == []
