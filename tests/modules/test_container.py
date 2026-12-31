from __future__ import annotations

import asyncio
import os
import sys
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


@pytest.mark.parametrize("runtime", [RUNNING, PODMAN], ids=["docker", "podman"])
def test_a_run_is_locked_down_and_mounts_only_copies_of_what_it_was_given(tmp_path, runtime):
    engine = FakeEngine(lambda: FakeProcess(stdout=b"42\n"))
    script, inputs, job_dir = job(tmp_path)

    result = asyncio.run(sandbox_with(engine, runtime).run(script, inputs, job_dir))

    argv = engine.calls[0]
    assert argv[:3] == (f"/usr/bin/{runtime.runtime}", "run", "--rm")
    assert argv[3] == "--name" and argv[4].startswith("lectern-job-")
    assert list(argv[5 : 5 + len(LOCKDOWN)]) == LOCKDOWN
    assert {"--network", "none"} <= set(argv) and "--read-only" in argv
    assert not any("label=" in a for a in argv)  # SELinux stays on for the container
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "--mount"]
    assert mounts == [
        f"type=bind,source={job_dir / 'job' / 'main.py'},target=/job/main.py,readonly",
        f"type=bind,source={job_dir / 'in' / 'rent.csv'},target=/in/rent.csv,readonly",
        f"type=bind,source={job_dir / 'out'},target=/out",
    ]
    assert (job_dir / "job" / "main.py").read_text() == script.read_text()
    assert (job_dir / "in" / "rent.csv").read_text() == inputs["rent.csv"].read_text()
    assert argv[-3:] == (container.IMAGE, "python", "/job/main.py")
    assert (result.ok, result.stdout, result.exit_code) == (True, "42\n", 0)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes; Windows has ACLs")
def test_the_job_folder_is_the_accounts_own_and_its_copies_the_containers(tmp_path):
    engine = FakeEngine(lambda: FakeProcess(stdout=b"42\n"))
    script, inputs, job_dir = job(tmp_path)
    script.chmod(0o600)  # the person's own files, as a umask of 077 leaves them
    inputs["rent.csv"].chmod(0o600)

    asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))

    def mode(path: Path) -> str:
        return oct(path.stat().st_mode & 0o777)

    assert mode(job_dir / "out") == "0o777"
    assert mode(job_dir / "job" / "main.py") == mode(job_dir / "in" / "rent.csv") == "0o644"
    assert mode(job_dir) == "0o700"  # other accounts can't get to it
    assert mode(script) == mode(inputs["rent.csv"]) == "0o600"  # the originals are as they were


class Labels:
    """Stands in for the file system's SELinux labels: every path has one, or (None) the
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


def with_labels(monkeypatch, label: bytes | None) -> Labels:  # noqa: ANN001
    labels = Labels(label)
    monkeypatch.setattr(container.os, "getxattr", labels.get, raising=False)
    monkeypatch.setattr(container.os, "setxattr", labels.put, raising=False)
    return labels


@pytest.mark.parametrize("runtime", [RUNNING, PODMAN], ids=["docker", "podman"])
def test_with_selinux_only_the_job_folder_is_labelled_for_containers(
    tmp_path, monkeypatch, runtime
):
    labels = with_labels(monkeypatch, b"unconfined_u:object_r:user_home_t:s0\0")
    engine = FakeEngine(lambda: FakeProcess(stdout=b"42\n"))
    script, inputs, job_dir = job(tmp_path)

    asyncio.run(sandbox_with(engine, runtime).run(script, inputs, job_dir))

    staged = {job_dir, *job_dir.rglob("*")}
    assert set(labels.set) == staged  # the person's script and input are never relabelled
    assert set(labels.set.values()) == {b"unconfined_u:object_r:container_file_t:s0"}
    assert engine.calls[0][5 : 5 + len(LOCKDOWN)] == tuple(LOCKDOWN)  # the same command


def test_a_label_level_with_categories_is_kept(tmp_path, monkeypatch):
    labels = with_labels(monkeypatch, b"system_u:object_r:user_home_t:s0:c1,c2")
    script, inputs, job_dir = job(tmp_path)
    asyncio.run(sandbox_with(FakeEngine(lambda: FakeProcess())).run(script, inputs, job_dir))
    assert set(labels.set.values()) == {b"system_u:object_r:container_file_t:s0:c1,c2"}


def test_without_selinux_nothing_is_labelled(tmp_path, monkeypatch):
    labels = with_labels(monkeypatch, None)
    script, inputs, job_dir = job(tmp_path)
    result = asyncio.run(
        sandbox_with(FakeEngine(lambda: FakeProcess(stdout=b"42\n"))).run(script, inputs, job_dir)
    )
    assert labels.set == {} and result.ok


def test_a_label_that_cant_be_set_doesnt_stop_the_run(tmp_path, monkeypatch):
    labels = with_labels(monkeypatch, b"unconfined_u:object_r:user_home_t:s0")

    def refused(path, name, value):  # noqa: ANN001, ANN202
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(container.os, "setxattr", refused, raising=False)
    script, inputs, job_dir = job(tmp_path)
    result = asyncio.run(
        sandbox_with(FakeEngine(lambda: FakeProcess(stdout=b"42\n"))).run(script, inputs, job_dir)
    )
    assert result.ok and labels.set == {}


CANT_READ = b"python: can't open file '/job/main.py': [Errno 13] Permission denied\n"


@pytest.mark.parametrize(
    ("stderr", "code", "reason"),
    [
        (CANT_READ, 2, "may not read the script it was given"),
        (b"Error: crun: mount: Permission denied: OCI permission denied\n", 125, "couldn't start"),
    ],
    ids=["script-unreadable", "engine-failed"],
)
def test_a_sandbox_that_cant_run_the_script_is_an_error_not_a_scripts_mistake(
    tmp_path, monkeypatch, stderr, code, reason
):
    monkeypatch.setattr(container, "SELINUX_ENFORCE", tmp_path / "no-selinux")
    engine = FakeEngine(lambda: FakeProcess(stderr=stderr, code=code))
    script, inputs, job_dir = job(tmp_path)

    with pytest.raises(SandboxError) as caught:
        asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))

    message = str(caught.value)
    assert message.startswith("The script sandbox doesn't work on this computer:")
    assert reason in message and "not a mistake in the script" in message
    assert stderr.decode().strip() in message  # the engine's own words, for whoever fixes it
    assert "SELinux" not in message


def test_with_selinux_enforcing_the_message_says_so(tmp_path, monkeypatch):
    enforce = tmp_path / "enforce"
    enforce.write_text("1", encoding="utf-8")
    monkeypatch.setattr(container, "SELINUX_ENFORCE", enforce)
    engine = FakeEngine(lambda: FakeProcess(stderr=CANT_READ, code=2))
    script, inputs, job_dir = job(tmp_path)
    with pytest.raises(SandboxError, match="SELinux is enforcing on this computer"):
        asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))


@pytest.mark.parametrize(
    "stderr",
    [
        b"Traceback (most recent call last):\nPermissionError: [Errno 13] Permission denied\n",
        b"python: can't open file '/in/data.csv': [Errno 2] No such file or directory\n",
    ],
)
def test_a_scripts_own_error_is_a_result_for_the_coder(tmp_path, stderr):
    engine = FakeEngine(lambda: FakeProcess(stderr=stderr, code=2))
    script, inputs, job_dir = job(tmp_path)
    result = asyncio.run(sandbox_with(engine).run(script, inputs, job_dir))
    assert (result.ok, result.exit_code, result.stderr) == (False, 2, stderr.decode())


def writes_check(job_dir: Path, text: str | None = container.CHECK_TEXT, **process):  # noqa: ANN003
    """A run, as the check's script would make it: it wrote `text` to /out (None: nothing)."""

    def make() -> FakeProcess:
        if text is not None:
            (job_dir / "run" / "out" / "check.txt").write_text(text, encoding="utf-8")
        return FakeProcess(**process)

    return make


def test_the_check_runs_a_script_that_reads_an_input_and_writes_to_out(tmp_path):
    job_dir = tmp_path / "check"
    engine = FakeEngine(writes_check(job_dir))
    box = sandbox_with(engine)

    asyncio.run(box.check(job_dir))

    assert box.checked
    mounts = [engine.calls[0][i + 1] for i, a in enumerate(engine.calls[0]) if a == "--mount"]
    assert [m.split("target=")[1] for m in mounts] == [
        "/job/main.py,readonly",
        "/in/check.txt,readonly",
        "/out",
    ]
    assert (job_dir / "run" / "job" / "main.py").read_text() == container.CHECK_SCRIPT


@pytest.mark.parametrize(
    ("run", "reason"),
    [
        (
            {
                "stderr": b"PermissionError: [Errno 13] Permission denied: '/in/check.txt'\n",
                "code": 1,
            },
            "a test script failed: PermissionError: [Errno 13] Permission denied: '/in/check.txt'",
        ),
        ({"text": None}, "what it wrote to /out is lost"),
        ({"text": "something else"}, "what it wrote to /out is lost"),
    ],
    ids=["input-unreadable", "nothing-in-out", "wrong-content"],
)
def test_a_failed_check_says_why(tmp_path, monkeypatch, run, reason):
    monkeypatch.setattr(container, "SELINUX_ENFORCE", tmp_path / "no-selinux")
    job_dir = tmp_path / "check"
    text = run.pop("text", None)
    box = sandbox_with(FakeEngine(writes_check(job_dir, text, **run)))

    with pytest.raises(SandboxError) as caught:
        asyncio.run(box.check(job_dir))

    assert reason in str(caught.value) and not box.checked


def test_a_build_asks_for_a_new_check(tmp_path):
    job_dir = tmp_path / "check"
    box = sandbox_with(FakeEngine(writes_check(job_dir)))
    asyncio.run(box.check(job_dir))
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
