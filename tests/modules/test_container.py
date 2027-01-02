from __future__ import annotations

import asyncio
import csv
import gc
import os
import pathlib
import shutil
import sys
import threading
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from lectern.hardware.sandbox import SandboxRuntime
from lectern.modules.sandbox import container
from lectern.modules.sandbox.container import LOCKDOWN, Sandbox, SandboxError, _bind, _collect

RUNNING = SandboxRuntime(runtime="docker", version="29", engine_running=True, found=("docker",))


class FakeProcess:
    def __init__(self, stdout: bytes = b"", stderr: bytes = b"", code: int = 0, hang=False):
        self.stdout = asyncio.StreamReader()
        self.stderr = asyncio.StreamReader()
        self.returncode: int | None = None
        self._code = code
        self._done = asyncio.Event()
        self.stdout.feed_data(stdout)
        self.stderr.feed_data(stderr)
        if not hang:
            self.finish()

    def finish(self, code: int | None = None) -> None:
        if not self.stdout.at_eof():
            self.stdout.feed_eof()
            self.stderr.feed_eof()
        self.returncode = self._code if code is None else code
        self._done.set()

    async def wait(self) -> int:
        await self._done.wait()
        return self.returncode  # type: ignore[return-value]

    def kill(self) -> None:
        self.finish(-9)


class FakeEngine:
    """Records every command. `run` answers with a process made by `make_run`, inside the
    event loop (asyncio streams need one)."""

    def __init__(  # noqa: ANN001
        self, make_run=None, image_code: int = 0, tags: bytes = b"", rmi_code: int = 0
    ):
        self.calls: list[tuple[str, ...]] = []
        self.make_run = make_run
        self.run_process: FakeProcess | None = None
        self.image_code = image_code
        self.tags = tags  # what `images --format {{.Tag}}` prints, one per line
        self.rmi_code = rmi_code

    async def __call__(self, *argv, **_kwargs):
        self.calls.append(argv)
        if argv[1] == "run":
            self.run_process = self.make_run()
            return self.run_process
        if argv[1] == "kill":
            self.run_process.kill()
            return FakeProcess()
        if argv[1:3] == ("image", "inspect"):
            return FakeProcess(code=self.image_code)
        if argv[1] == "build":
            return FakeProcess(stdout=b"Step 1/3 : FROM python:3.12-slim\nSuccessfully built\n")
        if argv[1] == "images":
            return FakeProcess(stdout=self.tags)
        if argv[1] == "rmi":
            return FakeProcess(code=self.rmi_code)
        raise AssertionError(argv)


def sandbox_with(engine: FakeEngine, runtime: SandboxRuntime = RUNNING) -> Sandbox:
    return Sandbox(detect=lambda: runtime, which=lambda name: f"/usr/bin/{name}", exec_=engine)


def job(tmp_path: Path) -> tuple[Path, dict[str, Path], Path]:
    script = tmp_path / "main.py"
    script.write_text("print(1)")
    data = tmp_path / "rent,1998.csv"
    data.write_text("a\n1\n")
    return script, {"rent.csv": data}, tmp_path / "job"


PODMAN = SandboxRuntime(runtime="podman", version="5", engine_running=True, found=("podman",))


class Labels:
    """Stands in for the file system's SELinux labels: every path has `label`, or (None) the
    file system has none, as on macOS, Windows and Linux without SELinux."""

    def __init__(self, label: bytes | None):
        self.label = label
        self.set: dict[Path, bytes] = {}

    def get(self, path, name):  # noqa: ANN001, ANN201
        assert name == "security.selinux"
        if self.label is None:
            raise OSError(61, "No data available")
        return self.set.get(Path(path), self.label)

    def put(self, path, name, value):  # noqa: ANN001, ANN201
        self.set[Path(path)] = value


@pytest.fixture
def labels(monkeypatch):  # noqa: ANN201 — call it with the label every file has, or None
    def make(label: bytes | None) -> Labels:
        found = Labels(label)
        monkeypatch.setattr(container.os, "getxattr", found.get, raising=False)
        monkeypatch.setattr(container.os, "setxattr", found.put, raising=False)
        return found

    return make


HOME_LABEL = b"unconfined_u:object_r:user_home_t:s0:c1,c2\0"  # categories, as the review saw


def mounts_of(argv: tuple[str, ...]) -> dict[str, Path]:
    """A run's mounts, target → source, read as the engine reads the CSV-style values."""
    found = {}
    for i, arg in enumerate(argv):
        if arg == "--mount":
            fields = dict(f.split("=", 1) for f in next(csv.reader([argv[i + 1]])) if "=" in f)
            found[fields["target"]] = Path(fields["source"])
    return found


class Scripted(FakeEngine):
    """Answers the script's run with `script` and the check's with `check` (FakeProcess
    arguments). A check that exits 0 writes to /out what the check's code would (`writes`;
    None: nothing). Records each run's mounts, with what their sources held and their modes
    at the time."""

    def __init__(self, script=None, check=None, writes: str | None = container.CHECK_TEXT):  # noqa: ANN001
        super().__init__()
        self.script, self.check, self.writes = script or {}, check or {}, writes
        self.seen: list[dict[str, str | None]] = []
        self.modes: list[dict[str, str]] = []

    def runs(self) -> list[str]:
        return [
            "check" if c[-1] == container.CHECK_CODE else "script"
            for c in self.calls
            if c[1] == "run"
        ]

    async def __call__(self, *argv, **kwargs):
        if argv[1] != "run":
            return await super().__call__(*argv, **kwargs)
        self.calls.append(argv)
        mounts = mounts_of(argv)
        self.seen.append({t: p.read_text() if p.is_file() else None for t, p in mounts.items()})
        self.modes.append({t: oct(p.stat().st_mode & 0o777) for t, p in mounts.items()})
        is_check = argv[-1] == container.CHECK_CODE
        answer = self.check if is_check else self.script
        if is_check and answer.get("code", 0) == 0 and self.writes is not None:
            (mounts["/out"] / "check.txt").write_text(self.writes, encoding="utf-8")
        self.run_process = FakeProcess(**answer)
        return self.run_process


@pytest.mark.parametrize("runtime", [RUNNING, PODMAN], ids=["docker", "podman"])
def test_without_selinux_a_run_mounts_the_files_themselves(tmp_path, labels, runtime):
    found = labels(None)
    engine = FakeEngine(lambda: FakeProcess(stdout=b"42\n"))
    script, inputs, job_dir = job(tmp_path)

    result = asyncio.run(sandbox_with(engine, runtime).run(script, inputs, job_dir))

    argv = engine.calls[0]
    assert argv[:3] == (f"/usr/bin/{runtime.runtime}", "run", "--rm")
    assert argv[3] == "--name" and argv[4].startswith("lectern-job-")
    assert list(argv[5 : 5 + len(LOCKDOWN)]) == LOCKDOWN
    assert {"--network", "none"} <= set(argv) and "--read-only" in argv
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "--mount"]
    assert mounts == [
        f"type=bind,source={script},target=/job/main.py,readonly",
        f'type=bind,"source={inputs["rent.csv"]}",target=/in/rent.csv,readonly',
        f"type=bind,source={job_dir / 'out'},target=/out",
    ]
    assert argv[-3:] == (container.IMAGE, "python", "/job/main.py")
    assert (result.ok, result.stdout, result.exit_code) == (True, "42\n", 0)
    assert found.set == {} and sorted(p.name for p in job_dir.iterdir()) == ["out"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes; Windows has ACLs")
def test_the_job_folder_is_the_accounts_own_and_its_out_folder_the_containers(tmp_path):
    engine = FakeEngine(lambda: FakeProcess(stdout=b"42\n"))
    script, inputs, job_dir = job(tmp_path)

    asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))

    assert oct((job_dir / "out").stat().st_mode & 0o777) == "0o777"
    assert oct(job_dir.stat().st_mode & 0o777) == "0o700"  # other accounts can't get to it


@pytest.mark.parametrize("runtime", [RUNNING, PODMAN], ids=["docker", "podman"])
def test_with_selinux_a_run_gets_copies_labelled_for_any_container(tmp_path, labels, runtime):
    found = labels(HOME_LABEL)
    engine = Scripted({"stdout": b"42\n"})
    script, inputs, job_dir = job(tmp_path)

    result = asyncio.run(sandbox_with(engine, runtime).run(script, inputs, job_dir))

    argv = engine.calls[0]
    assert list(argv[5 : 5 + len(LOCKDOWN)]) == LOCKDOWN  # the same command for both
    assert not any("label=" in a for a in argv)  # SELinux keeps confining the container
    mounts = mounts_of(argv)
    assert mounts["/job/main.py"] == job_dir / "job" / "main.py"
    assert mounts["/in/rent.csv"] == job_dir / "in" / "0" / "rent,1998.csv"
    assert mounts["/out"] == job_dir / "out"
    assert (
        engine.seen[0]["/in/rent.csv"] == "a\n1\n" and engine.seen[0]["/job/main.py"] == "print(1)"
    )
    # Type container_file_t, no categories, user and role kept; the originals untouched.
    assert set(found.set.values()) == {b"unconfined_u:object_r:container_file_t:s0"}
    assert {job_dir, *mounts.values()} <= set(found.set)
    assert not {script, *inputs.values()} & set(found.set)
    assert result.ok and sorted(p.name for p in job_dir.iterdir()) == ["out"]  # copies gone


def test_inputs_whose_names_differ_only_in_case_stay_two_files(tmp_path, labels):
    # Real files: on a disk that ignores case (macOS, Windows) one folder would hold one.
    labels(HOME_LABEL)
    (tmp_path / "scripts" / "out").mkdir(parents=True)
    first, second = tmp_path / "Rent.csv", tmp_path / "scripts" / "out" / "rent.csv"
    first.write_text("FIRST")
    second.write_text("SECOND")
    script = tmp_path / "main.py"
    script.write_text("print(1)")
    engine = Scripted()

    asyncio.run(
        sandbox_with(engine).run(script, {"Rent.csv": first, "rent.csv": second}, tmp_path / "job")
    )

    assert (engine.seen[0]["/in/Rent.csv"], engine.seen[0]["/in/rent.csv"]) == ("FIRST", "SECOND")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes; Windows has ACLs")
def test_a_private_inputs_copy_is_made_where_no_other_account_can_reach_it(
    tmp_path, labels, monkeypatch
):
    labels(HOME_LABEL)
    script, inputs, job_dir = job(tmp_path)
    inputs["rent.csv"].chmod(0o600)
    folder_modes = []
    copyfile = shutil.copyfile

    def watched(source, target):  # noqa: ANN001, ANN202
        folder_modes.append(oct(job_dir.stat().st_mode & 0o777))
        return copyfile(source, target)

    monkeypatch.setattr(container.shutil, "copyfile", watched)
    engine = Scripted()

    asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))

    assert folder_modes == ["0o700", "0o700"]  # set before the first copy
    assert engine.modes[0]["/in/rent.csv"] == "0o644"  # the container's user can read it
    assert oct(inputs["rent.csv"].stat().st_mode & 0o777) == "0o600"  # the original as it was


def test_a_full_disk_while_copying_is_said_plainly(tmp_path, labels, monkeypatch):
    labels(HOME_LABEL)

    def full(source, target):  # noqa: ANN001, ANN202
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(container.shutil, "copyfile", full)
    engine = Scripted()
    script, inputs, job_dir = job(tmp_path)

    with pytest.raises(SandboxError) as caught:
        asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))

    assert str(caught.value) == (
        "The script sandbox couldn't prepare the files for the run: No space left on device. "
        "No script ran; it is not a mistake in the script."
    )
    assert engine.runs() == []


def test_stop_while_a_big_input_is_copied_returns_at_once(tmp_path, labels, monkeypatch):
    labels(HOME_LABEL)
    started, release, copied = threading.Event(), threading.Event(), threading.Event()
    copyfile = shutil.copyfile

    def slow(source, target):  # noqa: ANN001, ANN202 — stands in for a big file
        started.set()
        release.wait(10)
        copied.set()
        return copyfile(source, target)

    monkeypatch.setattr(container.shutil, "copyfile", slow)
    engine = Scripted()
    script, inputs, job_dir = job(tmp_path)

    async def stop_while_copying() -> None:
        task = asyncio.create_task(sandbox_with(engine).run(script, inputs, job_dir))
        await asyncio.to_thread(started.wait, 10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not copied.is_set()  # it ended while the copy still waited

    try:
        asyncio.run(stop_while_copying())
        assert engine.runs() == []
    finally:
        release.set()


def test_a_label_that_cant_be_set_doesnt_stop_the_run(tmp_path, labels, monkeypatch):
    found = labels(HOME_LABEL)

    def refused(path, name, value):  # noqa: ANN001, ANN202
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(container.os, "setxattr", refused, raising=False)
    script, inputs, job_dir = job(tmp_path)
    result = asyncio.run(sandbox_with(Scripted({"stdout": b"42\n"})).run(script, inputs, job_dir))
    assert result.ok and found.set == {}


@pytest.fixture
def no_selinux(tmp_path, monkeypatch):
    monkeypatch.setattr(container, "SELINUX_ENFORCE", tmp_path / "no-selinux")


CANT_READ = b"python: can't open file '/job/main.py': [Errno 13] Permission denied\n"
DOCKER_125 = (
    b"docker: Error response from daemon: no such image.\n"
    b"Run 'docker run --help' for more information\n"
)
DENIED = b"PermissionError: [Errno 13] Permission denied: '/in/rent.csv'\n"


@pytest.mark.usefixtures("no_selinux")
@pytest.mark.parametrize(
    ("script", "check", "reason"),
    [
        (
            {"stderr": CANT_READ, "code": 2},
            {
                "stderr": b"PermissionError: [Errno 13] Permission denied: '/job/main.py'\n",
                "code": 1,
            },
            "PermissionError: [Errno 13] Permission denied: '/job/main.py'",
        ),
        (
            {"stderr": b"Traceback\n" + DENIED, "code": 1},
            {"stderr": DENIED, "code": 1},
            DENIED.decode().strip(),
        ),
        (
            {
                "stderr": DOCKER_125,
                "code": 125,
            },
            {
                "stderr": DOCKER_125,
                "code": 125,
            },
            "docker: Error response from daemon: no such image.",
        ),
    ],
    ids=["script-unreadable", "input-unreadable-after-the-check-passed", "docker-exit-125"],
)
def test_when_the_check_fails_too_it_is_the_sandboxs_error(tmp_path, script, check, reason):
    engine = Scripted(script, check)
    script_path, inputs, job_dir = job(tmp_path)

    with pytest.raises(SandboxError) as caught:
        asyncio.run(sandbox_with(engine).run(script_path, inputs, job_dir))

    message = str(caught.value)
    assert message == (
        f"The script sandbox doesn't work on this computer: a test of its files failed ({reason}). "
        "No script can run until that is fixed; it is not a mistake in the script."
    )
    assert engine.runs() == ["script", "check"]
    assert mounts_of(engine.calls[1])["/in/rent.csv"] == inputs["rent.csv"]  # the same mounts


@pytest.mark.parametrize(
    ("script", "runs"),
    [
        ({"code": 125}, ["script", "check"]),  # sys.exit(125)
        ({"stderr": b"Traceback\n" + DENIED, "code": 1}, ["script", "check"]),  # its own
        ({"stderr": CANT_READ, "code": 0}, ["script"]),  # printed it, and exited 0
        ({"stderr": b"NameError: name 'boom' is not defined\n", "code": 1}, ["script"]),
    ],
    ids=["exit-125", "permission-error", "says-cant-open-but-exits-0", "plain-error"],
)
def test_a_scripts_own_failure_is_a_result_for_the_coder(tmp_path, script, runs):
    engine = Scripted(script)
    script_path, inputs, job_dir = job(tmp_path)

    result = asyncio.run(sandbox_with(engine).run(script_path, inputs, job_dir))

    assert (result.exit_code, result.stderr) == (
        script.get("code", 0),
        script.get("stderr", b"").decode(),
    )
    assert engine.runs() == runs


def test_with_selinux_enforcing_the_message_says_so(tmp_path, monkeypatch):
    enforce = tmp_path / "enforce"
    enforce.write_text("1", encoding="utf-8")
    monkeypatch.setattr(container, "SELINUX_ENFORCE", enforce)
    engine = Scripted({"stderr": CANT_READ, "code": 2}, {"stderr": CANT_READ, "code": 2})
    script, inputs, job_dir = job(tmp_path)
    with pytest.raises(SandboxError, match="SELinux is enforcing on this computer"):
        asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))


def test_the_check_runs_its_test_on_a_script_an_input_and_out(tmp_path):
    engine = Scripted()
    box = sandbox_with(engine)

    asyncio.run(box.check(tmp_path / "check"))

    assert box.checked and engine.runs() == ["check"]
    assert sorted(mounts_of(engine.calls[0])) == ["/in/check.txt", "/job/main.py", "/out"]
    assert engine.calls[0][-3:] == ("python", "-c", container.CHECK_CODE)


@pytest.mark.usefixtures("no_selinux")
@pytest.mark.parametrize(
    ("check", "writes", "reason"),
    [
        (
            {"stderr": DENIED, "code": 1},
            None,
            f"a test of its files failed ({DENIED.decode().strip()})",
        ),
        ({}, None, "what it wrote to /out is lost"),
        ({}, "something else", "what it wrote to /out is lost"),
    ],
    ids=["input-unreadable", "nothing-in-out", "wrong-content"],
)
def test_a_failed_check_says_why(tmp_path, check, writes, reason):
    box = sandbox_with(Scripted(check=check, writes=writes))
    with pytest.raises(SandboxError) as caught:
        asyncio.run(box.check(tmp_path / "check"))
    assert reason in str(caught.value) and not box.checked


def test_a_check_with_nowhere_to_write_says_so(tmp_path):
    (tmp_path / "file").write_text("")
    box = sandbox_with(Scripted())
    with pytest.raises(SandboxError, match="couldn't prepare the files for the run"):
        asyncio.run(box.check(tmp_path / "file" / "check"))  # a folder can't be made in a file


def test_the_check_reads_one_byte_of_each_file_not_the_whole(tmp_path, monkeypatch):
    # Its code, run here on folders standing in for /job, /in and /out: a 2.6 GB input must
    # not be read whole in a container of 1 GB.
    (tmp_path / "in" / "big.csv").parent.mkdir()
    (tmp_path / "in" / "big.csv").write_bytes(b"x" * 4096)
    (tmp_path / "main.py").write_text("print(1)")
    (tmp_path / "out").mkdir()
    code = (
        container.CHECK_CODE.replace("'/job/main.py'", repr(str(tmp_path / "main.py")))
        .replace("'/in'", repr(str(tmp_path / "in")))
        .replace("'/out/check.txt'", repr(str(tmp_path / "out" / "check.txt")))
    )
    reads: list[tuple[str, tuple]] = []
    opened = pathlib.Path.open

    def watched(path, mode="r", *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        file = opened(path, mode, *args, **kwargs)
        if "r" in mode:
            read = file.read
            file.read = lambda *size: reads.append((path.name, size)) or read(*size)
        return file

    monkeypatch.setattr(pathlib.Path, "open", watched)
    exec(compile(code, "check", "exec"), {})  # noqa: S102 — Lectern's own constant

    assert sorted(reads) == [("big.csv", (1,)), ("main.py", (1,))]
    assert (tmp_path / "out" / "check.txt").read_text(encoding="utf-8") == container.CHECK_TEXT


def test_a_copy_never_makes_a_removed_job_folder_again(tmp_path):
    source = tmp_path / "data.csv"
    source.write_text("private")
    removed = tmp_path / "job"  # cleared while a copy was still to be made
    with pytest.raises(FileNotFoundError):
        container._copy(source, removed / "in" / "0")
    assert not removed.exists()


def test_a_build_asks_for_a_new_check(tmp_path):
    box = sandbox_with(Scripted())
    asyncio.run(box.check(tmp_path / "check"))
    asyncio.run(box.build())
    assert not box.checked


def test_a_run_that_takes_too_long_is_killed(tmp_path):
    engine = FakeEngine(lambda: FakeProcess(stdout=b"partial\n", hang=True))
    script, inputs, job_dir = job(tmp_path)

    result = asyncio.run(sandbox_with(engine).run(script, inputs, job_dir, timeout=0.05))

    assert engine.calls[1][1:] == ("kill", engine.calls[0][4])
    assert result.timed_out and result.exit_code is None and not result.ok
    assert result.stdout == "partial\n"
    assert "Stopped after 0 s" in result.stderr


def test_a_cancelled_run_kills_its_container(tmp_path):
    engine = FakeEngine(lambda: FakeProcess(hang=True))
    script, inputs, job_dir = job(tmp_path)

    unhandled: list[str] = []

    async def stopped() -> None:
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: unhandled.append(context["message"])
        )
        task = asyncio.ensure_future(sandbox_with(engine).run(script, inputs, job_dir))
        while not engine.calls or engine.calls[-1][1] != "run":
            await asyncio.sleep(0)
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        del task
        await asyncio.sleep(0)
        gc.collect()  # a future whose error nobody read says so when it is collected

    asyncio.run(stopped())

    assert engine.calls[1][1:] == ("kill", engine.calls[0][4])
    assert engine.run_process.returncode == -9
    assert unhandled == []  # the output readers' end is read, not left in Lectern's log


def test_a_job_folder_the_account_cant_empty_is_emptied_in_a_container(tmp_path, monkeypatch):
    script, inputs, job_dir = job(tmp_path)
    (job_dir / "out").mkdir(parents=True)
    (job_dir / "try-1" / "out").mkdir(parents=True)
    real_rmtree = container.shutil.rmtree
    emptied: list[str] = []

    def rmtree(path, *args, **kwargs):  # noqa: ANN001, ANN202
        # The account can't delete what the script's folders hold, until a container has.
        if Path(path) == job_dir and len(emptied) < 2:
            return None
        return real_rmtree(path, *args, **kwargs)

    class Engine(FakeEngine):
        async def __call__(self, *argv, **kwargs):  # noqa: ANN002, ANN003
            if argv[1] == "run":
                self.calls.append(argv)
                emptied.append(argv[-1])
                return FakeProcess()
            return await super().__call__(*argv, **kwargs)

    monkeypatch.setattr(container.shutil, "rmtree", rmtree)
    engine = Engine()

    asyncio.run(sandbox_with(engine).remove_job(job_dir))

    runs = [c for c in engine.calls if c[1] == "run"]
    assert len(runs) == 2 and all("--user" in c and "--network" in c for c in runs)
    assert not job_dir.exists()


def test_a_job_folder_that_can_be_removed_starts_no_container(tmp_path):
    script, inputs, job_dir = job(tmp_path)
    (job_dir / "out").mkdir(parents=True)
    engine = FakeEngine()

    asyncio.run(sandbox_with(engine).remove_job(job_dir))

    assert engine.calls == [] and not job_dir.exists()


def test_output_beyond_the_cap_is_cut_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(container, "STREAM_CAP", 10)
    engine = FakeEngine(lambda: FakeProcess(stdout=b"x" * 25, stderr=b"err"))
    script, inputs, job_dir = job(tmp_path)
    result = asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))
    assert (result.stdout, result.stderr, result.truncated) == ("x" * 10, "err", True)


@pytest.mark.usefixtures("symlinks")
def test_only_regular_files_within_the_caps_become_outputs(tmp_path, monkeypatch):
    monkeypatch.setattr(container, "OUT_FILES_MAX", 2)
    out = tmp_path / "out"
    (out / "sub").mkdir(parents=True)
    for name in ("a.csv", "b.csv", "sub/c.csv"):
        (out / name).write_text(name)
    os.symlink("/etc/passwd", out / "link")

    kept, dropped = _collect(out)

    assert [p.relative_to(out).as_posix() for p in kept] == ["a.csv", "b.csv"]
    assert dropped == ["sub/c.csv"]


@pytest.mark.parametrize(
    ("source", "readonly", "value"),
    [
        (PurePosixPath("/p/a,b"), True, 'type=bind,"source=/p/a,b",target=/in,readonly'),
        (PurePosixPath('/p/say "hi"'), False, 'type=bind,"source=/p/say ""hi""",target=/in'),
        (PureWindowsPath("C:/p/a,b"), True, r'type=bind,"source=C:\p\a,b",target=/in,readonly'),
        (PureWindowsPath('C:/p/say "hi"'), False, r'type=bind,"source=C:\p\say ""hi""",target=/in'),
        (PurePosixPath("/p/plain"), False, "type=bind,source=/p/plain,target=/in"),  # as it is
    ],
)
def test_mount_values_quote_awkward_paths(source, readonly, value):
    # Both path shapes on every OS: the value is written out, not worked out as _bind does.
    assert _bind(source, "/in", readonly=readonly) == value


def test_no_engine_is_an_error_not_a_crash(tmp_path):
    stopped = SandboxRuntime(
        runtime="docker", version=None, engine_running=False, found=("docker",)
    )
    script, inputs, job_dir = job(tmp_path)
    with pytest.raises(SandboxError, match="Neither Podman nor Docker is running"):
        asyncio.run(sandbox_with(FakeEngine(), stopped).run(script, inputs, job_dir))


def test_image_check_and_build(tmp_path):
    missing = FakeEngine(image_code=1)
    lines: list[str] = []
    box = sandbox_with(missing)

    assert asyncio.run(box.image_present()) is False
    asyncio.run(box.build(lines.append))

    assert missing.calls[1][1:4] == ("build", "-t", container.IMAGE)
    assert Path(missing.calls[1][4]) == container.IMAGE_DIR
    assert (container.IMAGE_DIR / "Dockerfile").is_file()
    assert lines == ["Step 1/3 : FROM python:3.12-slim", "Successfully built"]


def _removed(engine: FakeEngine) -> list[str]:
    return [call[2] for call in engine.calls if call[1] == "rmi"]


def test_a_build_removes_the_older_sandbox_images(tmp_path):
    engine = FakeEngine(tags=b"2\n3\n<none>\n1\n")
    asyncio.run(sandbox_with(engine).build())
    listing = next(call for call in engine.calls if call[1] == "images")
    assert listing[1:] == ("images", "--format", "{{.Tag}}", "lectern-sandbox")
    assert _removed(engine) == ["lectern-sandbox:2", "lectern-sandbox:1"]  # never :3 itself


def test_with_no_older_image_nothing_is_removed(tmp_path):
    engine = FakeEngine(tags=b"3\n")
    asyncio.run(sandbox_with(engine).build())
    assert _removed(engine) == []


def test_an_old_image_the_engine_wont_remove_doesnt_fail_the_build(tmp_path):
    engine = FakeEngine(tags=b"1\n", rmi_code=1)  # e.g. a container still uses it
    asyncio.run(sandbox_with(engine).build())
    assert _removed(engine) == ["lectern-sandbox:1"]


def test_a_failed_build_removes_nothing(tmp_path):
    class Failing(FakeEngine):
        async def __call__(self, *argv, **kwargs):
            if argv[1] == "build":
                self.calls.append(argv)
                return FakeProcess(stdout=b"boom\n", code=1)
            return await super().__call__(*argv, **kwargs)

    engine = Failing(tags=b"1\n")
    with pytest.raises(SandboxError, match="Building the sandbox failed"):
        asyncio.run(sandbox_with(engine).build())
    assert not any(call[1] in ("images", "rmi") for call in engine.calls)


def test_a_sandbox_on_another_image_never_removes_that_ones_tags(tmp_path):
    engine = FakeEngine(tags=b"3.11-slim\n")
    box = Sandbox(image="python:3-slim", detect=lambda: RUNNING, which=lambda n: n, exec_=engine)
    asyncio.run(box.build())
    assert not any(call[1] in ("images", "rmi") for call in engine.calls)


# --- a real engine --------------------------------------------------------------------------

REAL_IMAGE = os.environ.get("LECTERN_TEST_SANDBOX_IMAGE")  # e.g. python:3-slim


@pytest.mark.sandbox
@pytest.mark.skipif(not REAL_IMAGE, reason="set LECTERN_TEST_SANDBOX_IMAGE to a Python image")
def test_a_real_container_has_no_network_a_read_only_root_and_an_unprivileged_user(tmp_path):
    script = tmp_path / "main.py"
    script.write_text(
        "import os, urllib.request\n"
        "print('uid', os.getuid())\n"
        "try:\n"
        "    urllib.request.urlopen('http://example.com', timeout=3); print('network open')\n"
        "except Exception: print('network blocked')\n"
        "for target in ('/job/x', '/in/data.csv', '/usr/x'):\n"
        "    try:\n"
        "        open(target, 'w'); print('wrote', target)\n"
        "    except OSError: print('refused', target)\n"
        "print('input', open('/in/data.csv').read().strip())\n"
        "open('/out/result.txt', 'w').write('done')\n"
    )
    data = tmp_path / "data.csv"
    data.write_text("a,b\n1,2")
    box = Sandbox(image=REAL_IMAGE)

    result = asyncio.run(box.run(script, {"data.csv": data}, tmp_path / "job", timeout=60))

    assert result.ok, result.stderr
    lines = result.stdout.splitlines()
    assert "uid 65534" in lines and "network blocked" in lines
    assert {"refused /job/x", "refused /in/data.csv", "refused /usr/x"} <= set(lines)
    assert "input a,b" in result.stdout
    assert [p.name for p in result.outputs] == ["result.txt"]
    assert data.read_text() == "a,b\n1,2"  # the input is untouched


@pytest.mark.sandbox
@pytest.mark.skipif(not REAL_IMAGE, reason="set LECTERN_TEST_SANDBOX_IMAGE to a Python image")
def test_a_real_run_is_killed_after_its_time_limit(tmp_path):
    script = tmp_path / "main.py"
    script.write_text("import time\nprint('start', flush=True)\ntime.sleep(30)\n")
    box = Sandbox(image=REAL_IMAGE)
    result = asyncio.run(box.run(script, {}, tmp_path / "job", timeout=3))
    assert result.timed_out and "start" in result.stdout


@pytest.mark.sandbox
@pytest.mark.skipif(not REAL_IMAGE, reason="set LECTERN_TEST_SANDBOX_IMAGE to a Python image")
def test_a_real_check_runs_a_script_that_reads_an_input_and_writes_to_out(tmp_path):
    box = Sandbox(image=REAL_IMAGE)
    asyncio.run(box.check(tmp_path / "check"))
    assert box.checked


@pytest.mark.sandbox
@pytest.mark.skipif(not REAL_IMAGE, reason="set LECTERN_TEST_SANDBOX_IMAGE to a Python image")
def test_a_real_scripts_own_permission_error_is_its_result(tmp_path):
    script = tmp_path / "main.py"
    script.write_text("raise PermissionError(13, 'Permission denied')\n")
    result = asyncio.run(Sandbox(image=REAL_IMAGE).run(script, {}, tmp_path / "job"))
    assert result.exit_code == 1 and "Permission denied" in result.stderr  # checked, and passed


@pytest.mark.sandbox
@pytest.mark.skipif(not REAL_IMAGE, reason="set LECTERN_TEST_SANDBOX_IMAGE to a Python image")
def test_a_real_container_is_gone_soon_after_its_call_is_cancelled(tmp_path):
    script = tmp_path / "main.py"
    script.write_text("import time\nprint('start', flush=True)\ntime.sleep(120)\n")
    box = Sandbox(image=REAL_IMAGE)

    async def stopped() -> list[str]:
        task = asyncio.ensure_future(box.run(script, {}, tmp_path / "job", timeout=60))
        engine = await box.engine()
        for _ in range(100):  # up to 10 s for the container to start
            await asyncio.sleep(0.1)
            if await _jobs(engine):
                break
        assert await _jobs(engine), "the container never started"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        for _ in range(50):  # the container is gone within 5 s
            await asyncio.sleep(0.1)
            if not await _jobs(engine):
                break
        return await _jobs(engine)

    assert asyncio.run(stopped()) == []


async def _jobs(engine: str) -> list[str]:
    listing = await asyncio.create_subprocess_exec(
        engine, "ps", "-q", "--filter", "name=lectern-job-", stdout=asyncio.subprocess.PIPE
    )
    out, _ = await listing.communicate()
    return out.decode().split()
