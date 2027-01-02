"""Runs a script in a locked-down container, through the Podman or Docker command line.

A run has no network, a read-only root filesystem, no capabilities, an unprivileged user,
limits on processes, memory and CPU, and a time limit. It sees only its script, the input
files it was given (read-only, in /in) and an empty /out. Nothing else from the machine.

Where the files carry an SELinux label (Fedora, RHEL), a container may not read them, so the
run gets copies instead, in a job folder only it uses, labelled for containers; the person's
own files keep their labels. Everywhere else it gets the files themselves, read-only.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from starlette.concurrency import run_in_threadpool

from lectern.hardware import sandbox as engines

IMAGE = "lectern-sandbox:3"  # bump when image/Dockerfile changes, so installs rebuild
IMAGE_DIR = Path(__file__).parent / "image"
RUN_TIMEOUT = 60.0
REMOVE_TIMEOUT = 30.0
BUILD_TIMEOUT = 15 * 60.0
STREAM_CAP = 1024 * 1024  # bytes kept of stdout and of stderr
OUT_FILES_MAX = 20
OUT_BYTES_MAX = 50 * 1024 * 1024

# Run in a container to empty /out of what a script left there, folders included.
_EMPTY_OUT = (
    "import pathlib, shutil\n"
    "for p in pathlib.Path('/out').iterdir():\n"
    "    shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()\n"
)

# The limits every run gets. Kept in one place so a test can check them as a whole.
LOCKDOWN = [
    "--network", "none",
    "--read-only",
    "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges",
    "--user", "65534:65534",
    "--pids-limit", "128",
    "--memory", "1g",
    "--cpus", "2",
    "--tmpfs", "/tmp",  # noqa: S108 — the container's own /tmp, in memory, not the host's
]  # fmt: skip


SELINUX_ATTR = "security.selinux"
CONTAINER_FILE_TYPE = "container_file_t"  # the SELinux type a container may read and write
SHARED_LEVEL = "s0"  # no categories: any container may read it (Podman's ":z" gives s0 too)
SELINUX_ENFORCE = Path("/sys/fs/selinux/enforce")
ENGINE_FAILED = 125  # Podman's and Docker's exit code when the run itself failed

# The check runs this instead of the script, with the same mounts: the script and every input
# can be opened and read (one byte: an input may be bigger than the container's memory), and
# /out written.
CHECK_TEXT = "Lectern sandbox check\n"
CHECK_CODE = (
    "from pathlib import Path\n"
    "for path in [Path('/job/main.py'), *Path('/in').rglob('*')]:\n"
    "    if path.is_file():\n"
    "        with path.open('rb') as file:\n"
    "            file.read(1)\n"
    f"Path('/out/check.txt').write_text({CHECK_TEXT!r})\n"
)


class SandboxError(Exception):
    """The container engine is missing, or it failed (not the script: that's a RunResult)."""


@dataclass
class RunResult:
    exit_code: int | None  # None when it was killed for taking too long
    stdout: str
    stderr: str
    seconds: float
    timed_out: bool = False
    truncated: bool = False  # stdout or stderr was longer than STREAM_CAP
    outputs: list[Path] = field(default_factory=list)  # files in /out, within the caps
    dropped: list[str] = field(default_factory=list)  # files in /out over the caps

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


Exec = Callable[..., Awaitable[asyncio.subprocess.Process]]


class Sandbox:
    def __init__(
        self,
        *,
        image: str = IMAGE,
        detect: Callable[[], engines.SandboxRuntime] = engines.detect,
        which: Callable[[str], str | None] = shutil.which,
        exec_: Exec = asyncio.create_subprocess_exec,
    ) -> None:
        self.image = image
        self.checked = False  # a test script ran: see check()
        self._detect = detect
        self._which = which
        self._exec = exec_

    async def engine(self) -> str:
        """The running engine's command-line binary. Raises SandboxError when none runs."""
        found = await run_in_threadpool(self._detect)
        if not found.engine_running or found.runtime is None:
            raise SandboxError("Neither Podman nor Docker is running.")
        return self._which(found.runtime) or found.runtime

    async def image_present(self) -> bool:
        engine = await self.engine()
        process = await self._exec(
            engine, "image", "inspect", self.image,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        return await process.wait() == 0

    async def build(self, on_line: Callable[[str], None] = lambda _line: None) -> None:
        """Build the image from the pinned Dockerfile, reporting each line of output."""
        engine = await self.engine()
        self.checked = False
        process = await self._exec(
            engine, "build", "-t", self.image, str(IMAGE_DIR),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )  # fmt: skip
        last: list[str] = []

        async def follow() -> None:
            assert process.stdout is not None  # noqa: S101 — PIPE was asked for
            async for raw in process.stdout:
                line = raw.decode(errors="replace").rstrip()
                if line:
                    last[:] = [*last[-19:], line]
                    on_line(line)

        try:
            await asyncio.wait_for(asyncio.gather(follow(), process.wait()), BUILD_TIMEOUT)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            raise SandboxError("Building the sandbox took too long and was stopped.") from None
        if process.returncode != 0:
            raise SandboxError("Building the sandbox failed:\n" + "\n".join(last[-5:]))
        await self._remove_older_images(engine)

    async def _remove_older_images(self, engine: str) -> None:
        """Once the current image is built, an earlier version's (lectern-sandbox:1 after
        :2) only takes disk space. Best effort: one the engine won't remove stays. Only
        Lectern's own image: a sandbox given another one never touches that one's tags."""
        repository, _, current = self.image.partition(":")
        if repository != IMAGE.partition(":")[0]:
            return
        with contextlib.suppress(OSError):
            listing = await self._exec(
                engine, "images", "--format", "{{.Tag}}", repository,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )  # fmt: skip
            assert listing.stdout is not None  # noqa: S101 — PIPE was asked for
            tags = (await listing.stdout.read()).decode(errors="replace").split()
            await listing.wait()
            for tag in tags:
                if tag in (current, "<none>"):
                    continue
                removal = await self._exec(
                    engine, "rmi", f"{repository}:{tag}",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )  # fmt: skip
                await removal.wait()

    async def check(self, job_dir: Path) -> None:
        """Run a test script that reads an input and writes to /out. Raises SandboxError,
        saying why, when that fails: a sandbox that can't run any script says so before the
        first calculation, not as a mistake in it. `job_dir` as in run()."""
        try:
            job_dir.mkdir(parents=True, exist_ok=True)
            script = job_dir / "main.py"
            script.write_text("", encoding="utf-8")
            data = job_dir / "check.txt"
            data.write_text(CHECK_TEXT, encoding="utf-8")
        except OSError as exc:
            raise SandboxError(_cant_prepare(exc)) from None
        if why := await self._fault(script, {"check.txt": data}, job_dir / "run"):
            raise SandboxError(_broken(why))
        self.checked = True

    async def _fault(self, script: Path, inputs: dict[str, Path], job_dir: Path) -> str | None:
        """Why the sandbox can't give a script these files and an /out it may write to; None
        when it can."""
        result = await self._run(script, inputs, job_dir, command=("python", "-c", CHECK_CODE))
        if not result.ok:
            return f"a test of its files failed ({_reason(result.stderr)})."
        written = job_dir / "out" / "check.txt"
        if not written.is_file() or written.read_text(encoding="utf-8") != CHECK_TEXT:
            return "a test script ran, but what it wrote to /out is lost."
        return None

    def run_argv(
        self,
        engine: str,
        name: str,
        script: Path,
        inputs: dict[str, Path],
        out_dir: Path,
        command: tuple[str, ...] = ("python", "/job/main.py"),
    ) -> list[str]:
        argv = [engine, "run", "--rm", "--name", name, *LOCKDOWN]
        argv += ["--mount", _bind(script, "/job/main.py", readonly=True)]
        for input_name, path in inputs.items():
            argv += ["--mount", _bind(path, f"/in/{input_name}", readonly=True)]
        argv += ["--mount", _bind(out_dir, "/out", readonly=False)]
        argv += [self.image, *command]
        return argv

    async def run(
        self,
        script: Path,
        inputs: dict[str, Path],
        job_dir: Path,
        *,
        timeout: float = RUN_TIMEOUT,
    ) -> RunResult:
        """Run `script` with `inputs` (name in /in → file) and collect what it writes to
        /out. `job_dir` is a fresh folder this run may use; the caller removes it. A run that
        failed in a way the sandbox may be to blame for (the engine's exit 125, a "Permission
        denied") is checked on the same mounts: when the check fails too, SandboxError says
        why; when it passes, the failure is the script's own."""
        result = await self._run(script, inputs, job_dir, timeout=timeout)
        suspect = result.exit_code == ENGINE_FAILED or "Permission denied" in result.stderr
        if result.ok or result.timed_out or not suspect:
            return result
        if why := await self._fault(script, inputs, job_dir / "check"):
            raise SandboxError(_broken(why))
        return result

    async def _run(
        self,
        script: Path,
        inputs: dict[str, Path],
        job_dir: Path,
        *,
        timeout: float = RUN_TIMEOUT,
        command: tuple[str, ...] = ("python", "/job/main.py"),
    ) -> RunResult:
        engine = await self.engine()
        try:
            # In a thread: copying a big input mustn't hold up every chat. Stopped meanwhile,
            # the tool returns at once; what the thread still copies is a leftover.
            script, inputs, out_dir = await asyncio.to_thread(_mounts, job_dir, script, inputs)
        except OSError as exc:
            raise SandboxError(_cant_prepare(exc)) from None
        name = f"lectern-job-{uuid.uuid4().hex[:12]}"
        argv = self.run_argv(engine, name, script, inputs, out_dir, command)
        loop = asyncio.get_running_loop()
        started = loop.time()
        try:
            process = await self._exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            streams = asyncio.gather(_read(process.stdout), _read(process.stderr))
            timed_out = False
            try:
                (stdout, cut_out), (stderr, cut_err) = await asyncio.wait_for(
                    asyncio.shield(streams), timeout
                )
                await process.wait()
            except TimeoutError:
                timed_out = True
                await self._stop(engine, name, process)
                (stdout, cut_out), (stderr, cut_err) = await streams
                await process.wait()
            except BaseException:
                # Stop, a closed page, any other cancel: the engine's client ending doesn't
                # end the container, and the time limit was kept by this call. Shielded so a
                # second cancel can't leave it running.
                streams.cancel()
                streams.add_done_callback(_read_end)
                await asyncio.shield(self._stop(engine, name, process))
                raise
        finally:
            for copies in (job_dir / "job", job_dir / "in"):  # done with: only /out is kept
                shutil.rmtree(copies, ignore_errors=True)
        outputs, dropped = _collect(out_dir)
        return RunResult(
            exit_code=None if timed_out else process.returncode,
            stdout=stdout,
            stderr=stderr + (f"\n[Stopped after {timeout:.0f} s.]" if timed_out else ""),
            seconds=round(loop.time() - started, 2),
            timed_out=timed_out,
            truncated=cut_out or cut_err,
            outputs=outputs,
            dropped=dropped,
        )

    async def _stop(self, engine: str, name: str, process: asyncio.subprocess.Process) -> None:
        """End the container by name, and the engine client that waits for it."""
        with contextlib.suppress(OSError):
            killer = await self._exec(
                engine, "kill", name,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )  # fmt: skip
            await killer.wait()
        with contextlib.suppress(ProcessLookupError):
            process.kill()

    async def remove_job(self, job_dir: Path) -> None:
        """Remove a job folder after its run. A folder the script made in /out belongs to the
        container's user (with rootless Podman, a sub-uid), so the account can't delete what
        is in it: the same user, in a container with only that folder, empties it first."""
        shutil.rmtree(job_dir, ignore_errors=True)
        if not job_dir.exists():
            return
        outs = [p for p in [*job_dir.glob("out"), *job_dir.glob("*/out")] if p.is_dir()]
        with contextlib.suppress(SandboxError, OSError, TimeoutError):
            engine = await self.engine()
            for out_dir in outs:
                argv = [engine, "run", "--rm", *LOCKDOWN]
                argv += ["--mount", _bind(out_dir, "/out", readonly=False)]
                argv += [self.image, "python", "-c", _EMPTY_OUT]
                process = await self._exec(
                    *argv, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
                )
                try:
                    await asyncio.wait_for(process.wait(), REMOVE_TIMEOUT)
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        process.kill()
                    raise
        shutil.rmtree(job_dir, ignore_errors=True)


def _mounts(
    job_dir: Path, script: Path, inputs: dict[str, Path]
) -> tuple[Path, dict[str, Path], Path]:
    """What the run mounts, and its empty out folder. The job folder is the account's alone
    (made so before anything goes in it), so no other account on this machine can reach what
    is in it; out is open to all, since the container's user (65534) writes there. (The
    engine resolves the mounts itself; the container never walks the job folder.)"""
    job_dir.mkdir(parents=True, exist_ok=True)
    job_dir.chmod(0o700)
    out_dir = job_dir / "out"
    out_dir.mkdir(exist_ok=True)
    out_dir.chmod(0o777)
    if _selinux_label(script) is None:
        return script, inputs, out_dir
    (job_dir / "in").mkdir(exist_ok=True)
    # With SELinux a container may not read the person's files (user_home_t in the home
    # folder): it gets copies, each in a folder of its own, so two inputs whose names differ
    # only in case stay two files on any disk.
    copy = _copy(script, job_dir / "job")
    copies = {
        name: _copy(path, job_dir / "in" / str(number))
        for number, (name, path) in enumerate(inputs.items())
    }
    _label_for_containers(job_dir)
    return copy, copies, out_dir


def _copy(source: Path, folder: Path) -> Path:
    folder.mkdir()  # never its parents: a job folder removed meanwhile isn't made again, open
    folder.chmod(0o755)
    copy = folder / source.name
    shutil.copyfile(source, copy)
    copy.chmod(0o644)  # readable by the container's user, whatever the original's rights
    return copy


def _selinux_label(path: Path) -> str | None:
    """The file's SELinux label; None without one (macOS, Windows, Linux without SELinux)."""
    getxattr = getattr(os, "getxattr", None)
    if getxattr is None:
        return None
    try:
        return getxattr(path, SELINUX_ATTR).rstrip(b"\0").decode()
    except OSError:
        return None


def _label_for_containers(job_dir: Path) -> None:
    """The job folder and all in it get the type container_file_t and the level s0, without
    categories, so any container may read them; the user and role stay. Done here because
    Docker's --mount can't relabel. A label that can't be set is left: the check then fails,
    and says why."""
    for path in [job_dir, *job_dir.rglob("*")]:
        parts = (_selinux_label(path) or "").split(":", 3)  # user:role:type:level
        if len(parts) == 4:
            label = ":".join([*parts[:2], CONTAINER_FILE_TYPE, SHARED_LEVEL])
            with contextlib.suppress(OSError):
                os.setxattr(path, SELINUX_ATTR, label.encode())


def _cant_prepare(exc: OSError) -> str:
    return (
        f"The script sandbox couldn't prepare the files for the run: {exc.strerror or exc}. "
        "No script ran; it is not a mistake in the script."
    )


def _broken(why: str) -> str:
    hint = ""
    with contextlib.suppress(OSError):
        if SELINUX_ENFORCE.read_text(encoding="utf-8").strip() == "1":
            hint = " SELinux is enforcing on this computer and may be what refuses it."
    return (
        f"The script sandbox doesn't work on this computer: {why}{hint} No script can run "
        "until that is fixed; it is not a mistake in the script."
    )


def _reason(stderr: str) -> str:
    """The last line of the error output that says something: Docker ends an error with
    "Run 'docker run --help' for more information", Podman with "See 'podman run --help'"."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip() and "--help'" not in line]
    return lines[-1][:300] if lines else "no error output"


def _bind(source: Path, target: str, *, readonly: bool) -> str:
    """A --mount value. Fields are quoted CSV-style, so paths with commas or quotes (or a
    Windows drive's colon) survive; -v would split them."""

    def quoted(field_: str) -> str:
        return (
            f'"{field_.replace(chr(34), chr(34) * 2)}"'
            if any(c in field_ for c in ',"')
            else field_
        )

    parts = ["type=bind", quoted(f"source={source}"), quoted(f"target={target}")]
    if readonly:
        parts.append("readonly")
    return ",".join(parts)


def _read_end(streams: asyncio.Future) -> None:
    """Reads how the cancelled output readers ended, which asyncio otherwise logs as an error
    nobody retrieved."""
    if not streams.cancelled():
        streams.exception()


async def _read(stream: asyncio.StreamReader | None) -> tuple[str, bool]:
    """The stream's text, up to STREAM_CAP bytes; the rest is read and thrown away so the
    process never blocks on a full pipe."""
    if stream is None:
        return "", False
    kept = bytearray()
    cut = False
    while chunk := await stream.read(65536):
        room = STREAM_CAP - len(kept)
        if room > 0:
            kept += chunk[:room]
        if len(chunk) > room:
            cut = True
    return kept.decode(errors="replace"), cut


def _collect(out_dir: Path) -> tuple[list[Path], list[str]]:
    """Regular files the script wrote to /out (no links), within the count and size caps."""
    kept: list[Path] = []
    dropped: list[str] = []
    total = 0
    for path in sorted(out_dir.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        size = path.stat().st_size
        if len(kept) >= OUT_FILES_MAX or total + size > OUT_BYTES_MAX:
            dropped.append(path.relative_to(out_dir).as_posix())
            continue
        kept.append(path)
        total += size
    return kept, dropped
