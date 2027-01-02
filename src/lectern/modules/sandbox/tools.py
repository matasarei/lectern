"""The Sandbox module's agent tools: code.write, which writes a script, runs it and returns its
output in one step, and code.run, which runs a saved script again.

Scripts live in the project's `scripts/` folder. Their inputs are project files, mounted
read-only; what a script writes to /out becomes project files in `scripts/out/`, From = the
script. A run with the same script and inputs as a stored run returns that run.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from lectern.agent import model_download
from lectern.agent.context import Counter, TooLong, hold_request, runner_tokenizer
from lectern.agent.tools import AgentTool, ToolContext, ToolError, ToolResult, page
from lectern.modules.sandbox.container import IMAGE, RunResult, Sandbox, SandboxError
from lectern.projects import files
from lectern.projects.tables import ArtifactRow, MessageRow, ScriptRunRow
from lectern.projects.text import SPREADSHEET_EXTENSIONS
from lectern.runners.base import RunnerError
from lectern.runtime.supervisor import Lease, ModelRuntime, NotAvailable, Priority
from lectern.runtime.wiring import code_key, role_model

SCRIPTS = "scripts"
OUTPUTS = "scripts/out"
ERROR_TAIL = 2000  # characters of stderr shown to the model
BUILD_QUESTION = (
    "Build the script sandbox? It downloads about 250 MB once (Python and a few libraries)."
)
DECLINED_BUILD = (
    "The person didn't allow building the script sandbox, so scripts can't run. Show the "
    "formula and say the result is not computed."
)


@dataclass(frozen=True)
class Input:
    name: str  # as the script sees it: /in/<name>
    path: Path
    sha256: str
    artifact_id: int


# --- finding scripts and inputs --------------------------------------------------------------


def _live(ctx: ToolContext) -> list[ArtifactRow]:
    with ctx.sessions() as session:
        return [r for r in files.live(session) if r.owner_id == ctx.user.id]


def script_stem(name: str) -> str:
    """A script's name as code.run takes it, without the folder and the .py."""
    return name.removeprefix(f"{SCRIPTS}/").removesuffix(".py")


def find_script(ctx: ToolContext, name: str) -> ArtifactRow:
    """A script in scripts/, by its name with or without the folder and the .py, or by the
    name code.write made of it: "calc-3718.40" was saved as calc-3718-40.py."""
    stems = [script_stem(name), clean_script_name(name)]
    if stems[1] == FALLBACK_NAME:  # nothing left of the name ("Звіт"): not just any script.py
        stems.pop()
    for stem in dict.fromkeys(stems):
        wanted = f"{SCRIPTS}/{stem}.py".casefold()
        for row in _live(ctx):
            if row.path.casefold() == wanted:
                return row
    known = ", ".join(r.path for r in _live(ctx) if r.path.startswith(f"{SCRIPTS}/")) or "none"
    raise ToolError(f"No script {name!r} in {SCRIPTS}/. Scripts: {known}.")


def find_inputs(ctx: ToolContext, names: list[str]) -> list[Input]:
    """Project files by exact name (case aside). Each is mounted as /in/<its file name>."""
    rows = _live(ctx)
    found: list[Input] = []
    paths: dict[str, list[str]] = {}  # each file name as the script sees it: the paths given it
    for name in names:
        matches = [r for r in rows if r.path.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ToolError(f"No file called exactly {name!r}. Use project.find for its name.")
        row = matches[0]
        found.append(
            Input(Path(row.path).name, files.inside(ctx.project.root, row.path), row.sha256, row.id)
        )
        paths.setdefault(found[-1].name, []).append(row.path)
    for name, given in paths.items():
        if len(given) > 1:
            raise ToolError(
                f"{' and '.join(given)} would both be /in/{name}, and the script couldn't tell "
                "them apart. Give the script one of them per run."
            )
    return found


def named_in(ctx: ToolContext, text: str) -> list[str]:
    """The project files `text` names, by path or by file name (case aside), outside
    scripts/. A file name two files share names neither: the brief doesn't say which."""
    # "/in/hours.xlsx" is how the script will see it (the tool's own description says so)
    lowered = re.sub(r"(?<![\w.-])/in/", " ", text.casefold())
    rows = [r for r in _live(ctx) if not r.path.startswith(f"{SCRIPTS}/")]

    # Not part of a longer name ("hours.xlsx.bak"), but a sentence's full stop may follow it.
    def said(name: str) -> bool:
        found = re.search(rf"(?<![\w./-]){re.escape(name.casefold())}(?![\w-]|\.\w)", lowered)
        return found is not None

    by_name: dict[str, list[str]] = {}
    for row in rows:
        by_name.setdefault(Path(row.path).name.casefold(), []).append(row.path)
    return [
        row.path
        for row in rows
        if said(row.path)
        or (said(Path(row.path).name) and len(by_name[Path(row.path).name.casefold()]) == 1)
    ]


def inputs_sha(inputs: list[Input]) -> str:
    listing = "\n".join(sorted(f"{i.name}:{i.sha256}" for i in inputs))
    return hashlib.sha256(listing.encode()).hexdigest()


# --- the sandbox itself ----------------------------------------------------------------------


LEFTOVER_AGE = 3600.0  # seconds: a job folder nothing touched for this long has no run going on
_IN_USE: set[Path] = set()  # the job folders of this Lectern's tool calls going on


@contextlib.asynccontextmanager
async def job_folder(ctx: ToolContext, box: Sandbox) -> AsyncIterator[Path]:
    """A fresh folder under the project's .lectern/jobs for one tool call's runs, removed
    after, through the sandbox: what a script made in /out may be its container user's. Folders
    a Lectern that crashed or was killed left there go first: those no tool call of this
    Lectern uses, in which nothing changed for LEFTOVER_AGE."""
    jobs = ctx.project.root / files.DATA_DIR / "jobs"
    job_dir = jobs / uuid.uuid4().hex[:12]
    _IN_USE.add(job_dir)
    try:
        clear_leftovers(jobs, time.time())
        yield job_dir
    finally:
        try:
            await asyncio.shield(box.remove_job(job_dir))  # a Stop mustn't leave it half done
        finally:
            _IN_USE.discard(job_dir)


def clear_leftovers(jobs: Path, now: float) -> None:
    with contextlib.suppress(OSError):
        for entry in jobs.iterdir():
            with contextlib.suppress(OSError):
                if entry not in _IN_USE and now - _newest(entry) > LEFTOVER_AGE:
                    shutil.rmtree(entry, ignore_errors=True)


def _newest(folder: Path) -> float:
    """The latest change in the folder or anything in it; links are not followed."""
    times = [folder.lstat().st_mtime]
    for root, folders, names in os.walk(folder):  # os.walk doesn't follow links
        times += [os.lstat(os.path.join(root, name)).st_mtime for name in folders + names]
    return max(times)


def sandbox_of(ctx: ToolContext) -> Sandbox:
    if ctx.sandbox is None:
        raise ToolError("The script sandbox isn't available here. Say the result is not computed.")
    return ctx.sandbox


async def ensure_image(ctx: ToolContext) -> Sandbox:
    """The sandbox, with its image built: asks with a card the first time. Right after a
    build, and before the first script since Lectern started, a test script shows that the
    sandbox can run one: when it can't, the reason comes at once, not as a script's mistake
    that the coder is asked to fix."""
    box = sandbox_of(ctx)
    try:
        if not await box.image_present():
            if not await ctx.confirm(BUILD_QUESTION):
                raise ToolError(DECLINED_BUILD)
            ctx.emit({"type": "progress", "label": "Building the script sandbox", "line": ""})
            await box.build(
                lambda line: ctx.emit(
                    {
                        "type": "progress",
                        "label": "Building the script sandbox",
                        "line": line[-200:],
                    }
                )
            )
        if not box.checked:
            ctx.emit({"type": "progress", "label": "Checking the script sandbox"})
            async with job_folder(ctx, box) as job_dir:
                await box.check(job_dir)
    except SandboxError as exc:
        raise ToolError(f"{exc} Say the result is not computed.") from None
    return box


async def run_script(
    ctx: ToolContext, script: ArtifactRow, inputs: list[Input], *, test_run: bool
) -> tuple[ScriptRunRow, RunResult]:
    """Run a stored script, keep the run, and turn its /out files into project files."""
    box = await ensure_image(ctx)
    try:
        async with job_folder(ctx, box) as job_dir:
            result = await box.run(
                files.inside(ctx.project.root, script.path),
                {i.name: i.path for i in inputs},
                job_dir,
            )
            run = await run_in_threadpool(_store_run, ctx, script, inputs, result, test_run)
    except SandboxError as exc:
        raise ToolError(f"{exc} Say the result is not computed.") from None
    return run, result


def _store_run(
    ctx: ToolContext, script: ArtifactRow, inputs: list[Input], result: RunResult, test_run: bool
) -> ScriptRunRow:
    with ctx.sessions.begin() as session:
        outputs = []
        for path in result.outputs:
            row = files.write_bytes(
                ctx.project.root,
                session,
                owner_id=ctx.user.id,
                name=path.name,
                data=path.read_bytes(),
                origin=files.Origin("artifact", id=script.id),
                folder=OUTPUTS,
            )
            outputs.append(row.id)
        run = ScriptRunRow(
            script_id=script.id,
            script_sha=script_sha(ctx, script),
            inputs_sha=inputs_sha(inputs),
            test_run=test_run,
            exit_code=result.exit_code,
            timed_out=result.timed_out,
            stdout=result.stdout,
            stderr=result.stderr,
            outputs=json.dumps(outputs),
            seconds=result.seconds,
        )
        session.add(run)
        session.flush()
        return run


def script_sha(ctx: ToolContext, script: ArtifactRow) -> str:
    """The script as it is on disk now: someone may have edited it since it was written, and
    a stored run of the old text mustn't be returned for the new one."""
    path = files.inside(ctx.project.root, script.path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stored_run(ctx: ToolContext, script: ArtifactRow, inputs: list[Input]) -> ScriptRunRow | None:
    """The latest successful run of this exact script on these exact inputs."""
    with ctx.sessions() as session:
        return session.scalars(
            select(ScriptRunRow)
            .where(
                ScriptRunRow.script_id == script.id,
                ScriptRunRow.script_sha == script_sha(ctx, script),
                ScriptRunRow.inputs_sha == inputs_sha(inputs),
                ScriptRunRow.exit_code == 0,
            )
            .order_by(ScriptRunRow.id.desc())
        ).first()


def describe_run(
    ctx: ToolContext, script: ArtifactRow, run: ScriptRunRow, *, cursor: str | None,
    max_tokens: int, cached: bool,
) -> ToolResult:  # fmt: skip
    """What the model gets back: the outcome, stdout in pages, the files written, errors."""
    with ctx.sessions() as session:
        outputs = [session.get(ArtifactRow, i) for i in json.loads(run.outputs)]
    outputs = [o for o in outputs if o is not None and o.trashed_at is None]
    status = "stopped: took too long" if run.timed_out else f"exit {run.exit_code}"
    head = f"Ran {script.path} ({status}, {run.seconds:g} s)" + (
        " — the stored result of an identical earlier run." if cached else "."
    )
    if not (run.stdout or "").strip() and not outputs:
        # The first line is what the chat shows of the call, so it says so there too.
        head = head.removesuffix(".") + ": it printed nothing, so nothing was computed."
        head += "\nSay the result is not computed; don't give one of your own."
    body, next_cursor = page(run.stdout or "(no output)", cursor, max_tokens)
    text = f"{head}\nOutput:\n{body}"
    if outputs:
        text += "\nFiles written: " + ", ".join(o.path for o in outputs)
    if run.exit_code != 0 and run.stderr:
        text += f"\nErrors:\n{run.stderr[-ERROR_TAIL:]}"
    refs = [{"kind": "artifact", "id": script.id, "name": script.path, "ref": None}] + [
        {"kind": "artifact", "id": o.id, "name": o.path, "ref": None} for o in outputs
    ]
    failed = run.timed_out or run.exit_code != 0 or not ((run.stdout or "").strip() or outputs)
    return ToolResult(text, refs=refs, cursor=next_cursor, failed=bool(failed))


# --- code.run --------------------------------------------------------------------------------


class RunParams(BaseModel):
    name: str = Field(
        min_length=1, max_length=200, description='The script in scripts/, e.g. "penalty".'
    )
    inputs: list[str] | None = Field(
        default=None,
        max_length=20,
        description="Project files to give it (read-only, in /in). Defaults to the files it "
        "was written for.",
    )
    cursor: str | None = Field(
        default=None, description="From a previous, cut-off result: the next page of output."
    )


async def _code_run(ctx: ToolContext, params: RunParams) -> ToolResult:
    script = await run_in_threadpool(find_script, ctx, params.name)
    names = params.inputs if params.inputs is not None else _manifest_inputs(ctx, script)
    inputs = await run_in_threadpool(find_inputs, ctx, names)
    run = await run_in_threadpool(stored_run, ctx, script, inputs)
    cached = run is not None
    if run is None:
        run, _ = await run_script(ctx, script, inputs, test_run=False)
    return await run_in_threadpool(
        lambda: describe_run(
            ctx, script, run, cursor=params.cursor, max_tokens=CODE_RUN.max_tokens, cached=cached
        )
    )


def _manifest_inputs(ctx: ToolContext, script: ArtifactRow) -> list[str]:
    """The inputs recorded in scripts/<name>.json, if it's there."""
    manifest = files.inside(ctx.project.root, script.path).with_suffix(".json")
    try:
        return [i["path"] for i in json.loads(manifest.read_text(encoding="utf-8"))["inputs"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


CODE_RUN = AgentTool(
    name="code.run",
    description=(
        "Run a script already saved in scripts/ again, in the sandbox (no network), and get its "
        "output: on other inputs, or the next page of a long output. Files it writes to /out "
        "are saved to scripts/out/."
    ),
    params=RunParams,
    run=_code_run,
    max_tokens=800,
)


# --- code.write ------------------------------------------------------------------------------

MAX_FIXES = 3
PRINTED_NOTHING = (
    "The test run printed nothing and wrote no file. Compute the result in the script and "
    "print it, labelled."
)
CODER_MAX_TOKENS = 1500
# code.write's result is the script's output, as code.run would give it.
WRITE_RESULT_TOKENS = 800
CODER_TEMPERATURE = 0.2
PREVIEW_LINES = 5
# Of the person's own message given to the coder: a message may be 100,000 characters (a
# pasted table), the coder's context 8,192 tokens, and the brief carries the task anyway.
PERSON_CHARS = 2000
PREVIEW_LINE_CHARS = 300
SHEET_SUFFIXES = SPREADSHEET_EXTENSIONS
SHEET_PREVIEW_CHARS = 2000  # of one workbook's preview: forty sheets or wide ones are cut
SHEET_MARK = "\x1e"  # starts each file's part of the preview: no cell holds a record separator
# Run in the sandbox before the coder is asked: what pandas, the reader its script will use,
# makes of each spreadsheet in /in. The server itself has no Excel reader.
SHEET_PREVIEW = f"""from pathlib import Path

import pandas as pd

for path in sorted(Path("/in").iterdir()):
    print({SHEET_MARK!r} + path.name)
    sheets = pd.read_excel(path, sheet_name=None, nrows={PREVIEW_LINES})
    for name, frame in sheets.items():
        columns = ", ".join(str(c) for c in frame.columns)
        # One sheet is just the file's table: a name shown would end up in the output
        # ("Total hours in Week 1"), and the chat would take that for a part of it.
        print(f"sheet {{name!r}}: {{columns}}" if len(sheets) > 1 else f"columns: {{columns}}")
        print(frame.to_string(index=False))
"""

CODER_SYSTEM = """You write one Python 3.12 script for a sandbox. Rules:
- Input files are in /in (read them from there, e.g. /in/rent.csv). There is no network.
- Only the standard library and numpy, pandas, python-dateutil and openpyxl are installed.
- Print the result to standard output, clearly labelled. Write files only to /out.
- Compute everything; never hard-code a result you were asked to compute.
- Dates, weekdays and durations: use datetime (and dateutil), never a calendar formula of your
  own.
- The person's own message comes first. Where it and the task differ on a number, a date or a
  condition, the person's message is right; work out everything else in the script (days
  between dates, weekdays, totals), whatever the task says they are.
- A tax included in a price is already part of it: 10% tax included in 330.00 is
  330.00 * 0.1 / 1.1 = 30.00. A tax on or added to a net price is price * rate: 10% tax on
  300.00 is 30.00.
- Reply with the whole script in one ```python block, and nothing else."""


SCRIPT_NAME_CHARS = 61
FALLBACK_NAME = "script"


def clean_script_name(name: str) -> str:
    """A name the model gave a script, made a file name: without a folder or the .py,
    lower case, and every run of other characters a dash. The 4B named one
    "calc-23-percent-3718.40", and a refusal over the dot cost the turn a call. Nothing
    left (a name in Cyrillic): "script", which a name taken already makes "script (2)"."""
    stem = script_stem(name.strip().casefold())
    stem = re.sub(r"[^a-z0-9_]+", "-", stem)
    stem = re.sub(r"^[-_]+", "", stem)[:SCRIPT_NAME_CHARS].rstrip("-_")
    return stem or FALLBACK_NAME


class WriteParams(BaseModel):
    name: str = Field(
        pattern=rf"^[a-z0-9][a-z0-9_-]{{0,{SCRIPT_NAME_CHARS - 1}}}$",
        description='A short file name for the script, e.g. "penalty-by-due-day".',
    )
    brief: str = Field(
        min_length=10,
        max_length=4000,
        description=(
            "What the script must compute, with the person's numbers, dates and file names "
            'copied as they wrote them, in words when they wrote words ("a dozen"). Work '
            "nothing out here: the script does."
        ),
    )
    inputs: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Project files the script reads (they appear in /in).",
    )
    expected_output: str = Field(
        default="", max_length=1000, description="What it should print, e.g. one line per due day."
    )

    @field_validator("name", mode="before")
    @classmethod
    def _a_file_name(cls, value: object) -> object:
        return clean_script_name(value) if isinstance(value, str) else value


async def _code_write(ctx: ToolContext, params: WriteParams) -> ToolResult:
    # A call with no inputs whose brief names a project file ("Read hours.xlsx and sum…") is
    # given that file: seen on the 4B, the script found an empty /in and the turn ran out of
    # model calls on fixes that couldn't help.
    names = params.inputs or await run_in_threadpool(named_in, ctx, params.brief)
    inputs = await run_in_threadpool(find_inputs, ctx, names)
    box = await ensure_image(ctx)
    await ensure_coder(ctx)
    try:
        async with job_folder(ctx, box) as job_dir:
            return await _write_and_test(ctx, box, params, inputs, job_dir)
    except (NotAvailable, RunnerError) as exc:
        # The model that writes the scripts (the chat's, or a coder an admin chose) couldn't
        # be loaded (too big for the memory left, or its server
        # didn't start). The chat carries on, and the model says the result isn't computed.
        reason = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        raise ToolError(
            f"The model that writes the script couldn't start: {reason} Show the formula and "
            "say the result is not computed."
        ) from None


async def _write_and_test(
    ctx: ToolContext, box: Sandbox, params: WriteParams, inputs: list[Input], job_dir: Path
) -> ToolResult:
    sheets = await _sheet_previews(ctx, box, inputs, job_dir)
    request = await run_in_threadpool(coder_request, ctx, params, inputs, sheets)
    messages = [{"role": "system", "content": CODER_SYSTEM}, {"role": "user", "content": request}]
    loop_time = asyncio.get_running_loop().time
    started = loop_time()
    # The chat's own server when the chat model writes the scripts, as it does unless an admin
    # chose a coding model: nothing more loads.
    async with ctx.runtime.lease(code_key(ctx.runtime), Priority.CHAT) as lease:
        counter = Counter(runner_tokenizer(lease.client))
        ctx.emit(
            {
                "type": "progress",
                "label": f"{lease.model_id} ready to write the script",
                "seconds": round(loop_time() - started, 1),
            }
        )
        problem = ""
        fixes = MAX_FIXES if ctx.fixes is None else ctx.fixes
        for attempt in range(fixes + 1):
            if problem:
                # Only the latest failed attempt stays: three of 1,500 tokens each, with their
                # errors, outgrew the 4B's 8,192 context.
                del messages[2:-1]
                messages.append({"role": "user", "content": problem})
                ctx.emit({"type": "progress", "label": f"Fixing the script ({attempt}/{fixes})"})
            reply = await _ask_coder(ctx.runtime, lease, counter, messages)
            messages.append({"role": "assistant", "content": reply})
            code = extract_code(reply)
            if code is None:
                problem = "There was no ```python block. Reply with the whole script in one."
                continue
            try:
                compile(code, "main.py", "exec")  # parses only; nothing runs here
            except SyntaxError as exc:
                problem = f"The script doesn't compile: {exc.msg} (line {exc.lineno}). Fix it."
                continue
            attempt_dir = job_dir / f"try-{attempt}"
            attempt_dir.mkdir(parents=True)
            candidate = attempt_dir / "main.py"
            try:
                candidate.write_text(code, encoding="utf-8")
            except OSError as exc:
                raise ToolError(
                    f"The script couldn't be saved ({exc.strerror or type(exc).__name__}): "
                    "the disk may be full. Show the formula and say the result is not computed."
                ) from None
            ctx.emit({"type": "progress", "label": "Test run in the sandbox"})
            try:
                result = await box.run(candidate, {i.name: i.path for i in inputs}, attempt_dir)
            except SandboxError as exc:
                raise ToolError(f"{exc} Say the result is not computed.") from None
            if result.ok:
                problem = output_problem(result, params.expected_output)
                # A missing label is only a shape check: on the last try it doesn't outrank
                # a script that printed its result.
                if not problem or (attempt == fixes and problem != PRINTED_NOTHING):
                    return await run_in_threadpool(
                        _save_script, ctx, params, inputs, code, result, lease.model_id
                    )
                continue
            problem = (
                "The test run failed"
                + (" (it took too long)" if result.timed_out else f" with exit {result.exit_code}")
                + f". Error output:\n{result.stderr[-ERROR_TAIL:]}\nFix the script."
            )
    raise ToolError(
        f"Couldn't write a working script after {fixes} fixes. Last problem: {problem[:600]} "
        "Show the formula and say the result is not computed."
    )


def output_problem(result: RunResult, expected_output: str) -> str:
    """Why a test run that exited 0 still isn't a result; empty when it is one. On the M4
    laptop a reply of two comments ("# Сума: 855.232") passed, printed nothing, and the chat
    gave the number itself after it, where it read as computed."""
    if not result.stdout.strip():
        # A script whose result is the files it wrote has no printed labels to check.
        return "" if result.outputs else PRINTED_NOTHING
    printed = result.stdout.casefold()
    missing = [label for label in output_labels(expected_output) if label.casefold() not in printed]
    if missing:
        names = ", ".join(f'"{label}"' for label in missing)
        return (
            f"The test run printed:\n{result.stdout[-ERROR_TAIL:]}\nThe expected output names "
            f"{names}, which it doesn't print. Print each result with its label."
        )
    return ""


def output_labels(expected_output: str) -> list[str]:
    """The labels the expected output puts before a value ("Сума: <amount>", "VAT: 20.00"):
    the words before a colon that a number or a placeholder follows. A description
    ("one line: penalty <amount>") names none, and nothing is matched exactly: the coder
    can't know the number."""
    found = re.findall(
        r"(?:^|[,;]\s*)\s*([^\W\d_](?:[^\W\d_]|[ '-])*?)\s*:\s*(?=<|\{|\[|[-+]?\d|\.\.\.|…)",
        expected_output,
        flags=re.MULTILINE,
    )
    return list(dict.fromkeys(found))


async def _ask_coder(
    runtime: ModelRuntime, lease: Lease, counter: Counter, messages: list[dict]
) -> str:
    """One request to the coder. It holds its share of the server's context, as each chat
    call does: on the chat's own server other chats' calls, and their scripts, draw on the
    same context, and when the requests running outgrow it every one of them fails. Thinking
    off: a Qwen3.5 thinks first by default, and spends the reply's tokens on it."""
    try:
        async with hold_request(runtime, lease, messages, CODER_MAX_TOKENS, counter=counter):
            response = await lease.client.post(
                "/v1/chat/completions",
                json={
                    "messages": messages,
                    "max_tokens": CODER_MAX_TOKENS,
                    "temperature": CODER_TEMPERATURE,
                    "stream": False,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
    except TooLong as exc:
        raise ToolError(
            f"Writing the script failed: the request is too long for {lease.model_id} ({exc}). "
            "Shorten the brief, or show the formula and say the result is not computed."
        ) from None
    if response.status_code != 200:
        raise ToolError(f"Writing the script failed: {response.text[:300]}")
    return response.json()["choices"][0]["message"].get("content") or ""


def extract_code(reply: str) -> str | None:
    """The script from the coder's reply: its fenced Python block (or, failing that, the
    whole reply when it has no fence at all and compiles)."""
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", reply, flags=re.DOTALL)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    if "```" in reply:
        return None
    try:
        compile(reply, "main.py", "exec")
    except SyntaxError:
        return None
    return reply.strip() + "\n"


async def _sheet_previews(
    ctx: ToolContext, box: Sandbox, inputs: list[Input], job_dir: Path
) -> dict[str, str]:
    """Each spreadsheet input's sheets, columns and first rows, as pandas reads them in the
    sandbox, by file name. Empty when there are none, or when the sandbox can't read them
    (the coder then gets the plain description, as before)."""
    sheets = {i.name: i.path for i in inputs if i.path.suffix.lower() in SHEET_SUFFIXES}
    if not sheets:
        return {}
    ctx.emit({"type": "progress", "label": "Reading the spreadsheet in the sandbox"})
    folder = job_dir / "sheets"
    folder.mkdir(parents=True)
    script = folder / "main.py"
    script.write_text(SHEET_PREVIEW, encoding="utf-8")
    try:
        result = await box.run(script, sheets, folder)
    except SandboxError:
        return {}
    if not result.ok:
        return {}
    shown: dict[str, str] = {}
    for part in result.stdout.split(SHEET_MARK)[1:]:
        name, _, text = part.partition("\n")
        if name in sheets and text.strip():
            shown[name] = _shortened(text.rstrip(), SHEET_PREVIEW_CHARS)
    return shown


def _shortened(text: str, limit: int) -> str:
    """At most `limit` characters, and saying so when it was cut: at the last line that fits,
    or inside the first one when even that is longer (a sheet of very many columns)."""
    if len(text) <= limit:
        return text
    kept = text[:limit].rsplit("\n", 1)[0]
    return f"{kept}\n(shortened here: the workbook has more sheets, columns or rows)"


def coder_request(
    ctx: ToolContext,
    params: WriteParams,
    inputs: list[Input],
    sheets: dict[str, str] | None = None,
) -> str:
    """The person's own message, the brief, the expected output, and what each input file
    looks like (`sheets`: what pandas read in each spreadsheet, by file name). The brief is
    the chat's retelling, and on the 4B it carried facts it worked out from memory ("20 days
    late", "1 March 2027 is a Sunday"): the coder gets the person's words too."""
    parts = [f"The person asked:\n{asked}"] if (asked := _person_asked(ctx)) else []
    parts.append(f"Task:\n{params.brief}")
    if params.expected_output:
        parts.append(f"Expected output:\n{params.expected_output}")
    if inputs:
        previews = [_preview(i, (sheets or {}).get(i.name)) for i in inputs]
        parts.append("Input files:\n" + "\n\n".join(previews))
    else:
        parts.append("There are no input files; everything needed is in the task.")
    return "\n\n".join(parts)


def _person_asked(ctx: ToolContext) -> str:
    """The person's latest message in this chat, its first PERSON_CHARS characters; empty when
    there's none (outside a turn)."""
    with ctx.sessions() as session:
        asked = session.scalar(
            select(MessageRow.content)
            .where(MessageRow.session_id == ctx.session_id, MessageRow.role == "user")
            .order_by(MessageRow.id.desc())
            .limit(1)
        )
    asked = (asked or "").strip()
    if len(asked) <= PERSON_CHARS:
        return asked
    return asked[:PERSON_CHARS] + "\n(cut here: the message goes on)"


def _preview(item: Input, sheet: str | None = None) -> str:
    size = item.path.stat().st_size
    header = f"/in/{item.name} ({size} bytes)"
    suffix = item.path.suffix.lower()
    if suffix in SHEET_SUFFIXES and sheet:
        return (
            f"{header}: an Excel workbook; read it with pandas.read_excel. Its sheets, their "
            f"columns and first rows, as pandas reads them:\n{sheet}"
        )
    if suffix in SHEET_SUFFIXES:
        return f"{header}: an Excel workbook; read it with pandas.read_excel or openpyxl."
    try:
        with item.path.open(encoding="utf-8", errors="replace") as handle:
            lines = [next(handle, "") for _ in range(PREVIEW_LINES)]
    except OSError:
        return f"{header}: unreadable."
    if "\x00" in "".join(lines):
        return f"{header}: a binary file."
    shown = "".join(line[:PREVIEW_LINE_CHARS] for line in lines if line).rstrip()
    return f"{header}, first lines:\n{shown}"


def _save_script(
    ctx: ToolContext,
    params: WriteParams,
    inputs: list[Input],
    code: str,
    result: RunResult,
    model_id: str,
) -> ToolResult:
    with ctx.sessions.begin() as session:
        script = files.write_text(
            ctx.project.root, session, owner_id=ctx.user.id, name=f"{params.name}.py",
            text=code, origin=files.Origin("session", id=ctx.session_id), folder=SCRIPTS,
        )  # fmt: skip
        manifest = {
            "entry": script.path,
            "image": IMAGE,
            "inputs": [{"path": _input_path(session, i), "sha256": i.sha256} for i in inputs],
            "expected_output": params.expected_output,
            "brief": params.brief,
            "model": model_id,
            "test_run": {
                "exit_code": result.exit_code,
                "seconds": result.seconds,
                "stdout": result.stdout[:2000],
            },
        }
        files.write_text(
            ctx.project.root, session, owner_id=ctx.user.id,
            name=f"{Path(script.path).stem}.json",
            text=json.dumps(manifest, indent=2, ensure_ascii=False),
            origin=files.Origin("artifact", id=script.id), folder=SCRIPTS,
        )  # fmt: skip
    run = _store_run(ctx, script, inputs, result, test_run=True)
    lines = code.count("\n")
    stem = Path(script.path).stem
    # Writing and running are one step: the model gets the output here, as code.run gives it,
    # and needs no second call to read it (docs/agent.md, "Exact answers").
    ran = describe_run(ctx, script, run, cursor=None, max_tokens=WRITE_RESULT_TOKENS, cached=False)
    text = (
        f"Wrote {script.path} ({lines} lines) with {model_id}, and ran it. Answer from its "
        f"output.\n{ran.text}"
    )
    if ran.cursor is not None:  # code.write takes no cursor: page's own line would mislead
        text = text.replace(f'call again with cursor="{ran.cursor}"', "the rest below")
        text += f'\nFor the rest of the output: code_run with name="{stem}", cursor="{ran.cursor}".'
    return ToolResult(text, refs=ran.refs, failed=ran.failed)


def _input_path(session, item: Input) -> str:  # noqa: ANN001
    row = session.get(ArtifactRow, item.artifact_id)
    return row.path if row is not None else item.name


async def ensure_coder(ctx: ToolContext) -> None:
    """The coding model on disk: asks with a card to download it the first time, and waits
    for the download, reporting its progress. Nothing to do when the chat's model writes the
    scripts: it is the chat's, which the chat already runs on."""
    if code_key(ctx.runtime) == "main":
        return
    entry = role_model(ctx.runtime, "code")
    if entry is None:
        raise ToolError("No coding model is set for this computer. Say the result is not computed.")
    if model_download.on_disk(ctx, entry):
        return
    # No card for a download this person couldn't allow.
    if (why := model_download.why_not(ctx, entry)) is not None:
        raise ToolError(
            f"The coding model isn't downloaded yet, and {why}. Show the formula and say the "
            "result is not computed."
        )
    question = (
        f"Download {entry.title} ({entry.size / 1e9:.1f} GB, {entry.licence}) to write scripts?"
    )
    if not await ctx.confirm(question):
        raise ToolError(
            "The person didn't allow downloading the coding model, so no script can be written. "
            "Show the formula and say the result is not computed."
        )
    state = await model_download.download(ctx, entry)
    if state.status == "failed":
        raise ToolError(f"The coding model's download failed: {state.error}")
    if state.status == "paused":
        raise ToolError(
            "The coding model's download was stopped before it finished. Show the formula and "
            "say the result is not computed; asking again resumes the download."
        )


def _runs_the_script(result: ToolResult, tool: str, arguments: str) -> bool:
    """A failed code.run of the script just saved: it can run now (issue #224, a run
    before the write found no script, and the run after it was refused as a repeat). The
    script saved, from the result's ref, not the name asked for: a file is never replaced,
    so a second "penalty" is saved as "penalty (2)"."""
    if tool != CODE_RUN.name:
        return False
    asked = json.loads(arguments)["name"]
    if script_stem(asked).casefold() in {
        script_stem(ref["name"]).casefold() for ref in result.refs
    }:
        return True
    cleaned = clean_script_name(asked)  # nothing left of it ("Звіт"): matches no other script
    return cleaned != FALLBACK_NAME and cleaned in {
        clean_script_name(r["name"]) for r in result.refs
    }


CODE_WRITE = AgentTool(
    name="code.write",
    description=(
        "Compute an exact result (arithmetic, dates, sums, percentages, counts, tables): a "
        "Python script is written from your brief, saved to scripts/, run in the sandbox, and "
        "its output comes back, or why it couldn't be computed. Give the brief every number, "
        "date and file it needs."
    ),
    params=WriteParams,
    run=_code_write,
    max_tokens=WRITE_RESULT_TOKENS + 200,  # the output, and the line before it
    retries=_runs_the_script,
)
