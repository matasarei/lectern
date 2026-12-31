"""Runs a script in a locked-down container, through the Podman or Docker command line.

A run has no network, a read-only root filesystem, no capabilities, an unprivileged user,
limits on processes, memory and CPU, and a time limit. It sees only its script, the input
files it was given (read-only, in /in) and an empty /out. Nothing else from the machine.

What it is given are copies, in a job folder only that run uses: on a machine with SELinux
the copies are labelled for containers (the person's own files keep their labels), and the
container's user can read them whatever the originals' rights.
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
BUILD_TIMEOUT = 15 * 60.0
STREAM_CAP = 1024 * 1024  # bytes kept of stdout and of stderr
OUT_FILES_MAX = 20
OUT_BYTES_MAX = 50 * 1024 * 1024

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


# The SELinux type of what a container may read and write; Podman's ":z" gives it too.
SELINUX_ATTR = "security.selinux"
CONTAINER_FILE_TYPE = "container_file_t"
SELINUX_ENFORCE = Path("/sys/fs/selinux/enforce")
ENGINE_FAILED = 125  # Podman's and Docker's exit code when the run itself failed, not the script
CANT_OPEN_SCRIPT = "python: can't open file '/job/main.py'"

# The check: a script that reads an input and writes to /out, as every calculation does.
CHECK_SCRIPT = (
    "from pathlib import Path\n"
    "Path('/out/check.txt').write_text(Path('/in/check.txt').read_text())\n"
)
CHECK_TEXT = "Lectern sandbox check\n"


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
        """Run a tiny script that reads an input and writes to /out. Raises SandboxError,
        saying why, when that fails: a sandbox that can't run any script says so before the
        first calculation, not as a mistake in it. `job_dir` as in run()."""
        job_dir.mkdir(parents=True, exist_ok=True)
        script = job_dir / "check.py"
        script.write_text(CHECK_SCRIPT, encoding="utf-8")
        data = job_dir / "check.txt"
        data.write_text(CHECK_TEXT, encoding="utf-8")
        result = await self.run(script, {"check.txt": data}, job_dir / "run")
        if not result.ok:
            raise SandboxError(_broken(f"a test script failed: {_last_line(result.stderr)}"))
        written = [path for path in result.outputs if path.name == "check.txt"]
        if not written or written[0].read_text(encoding="utf-8") != CHECK_TEXT:
            raise SandboxError(_broken("a test script ran, but what it wrote to /out is lost."))
        self.checked = True

    def run_argv(
        self, engine: str, name: str, script: Path, inputs: dict[str, Path], out_dir: Path
    ) -> list[str]:
        argv = [engine, "run", "--rm", "--name", name, *LOCKDOWN]
        argv += ["--mount", _bind(script, "/job/main.py", readonly=True)]
        for input_name, path in inputs.items():
            argv += ["--mount", _bind(path, f"/in/{input_name}", readonly=True)]
        argv += ["--mount", _bind(out_dir, "/out", readonly=False)]
        argv += [self.image, "python", "/job/main.py"]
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
        /out. `job_dir` is a fresh folder this run may use; the caller removes it."""
        engine = await self.engine()
        script, inputs, out_dir = _stage(job_dir, script, inputs)
        name = f"lectern-job-{uuid.uuid4().hex[:12]}"
        argv = self.run_argv(engine, name, script, inputs, out_dir)
        loop = asyncio.get_running_loop()
        started = loop.time()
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
            killer = await self._exec(
                engine, "kill", name,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )  # fmt: skip
            await killer.wait()
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            (stdout, cut_out), (stderr, cut_err) = await streams
            await process.wait()
        if not timed_out and (why := _engine_failure(process.returncode, stderr)):
            raise SandboxError(_broken(why))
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


def _stage(
    job_dir: Path, script: Path, inputs: dict[str, Path]
) -> tuple[Path, dict[str, Path], Path]:
    """Copies of the script and the inputs in `job_dir`, which only this run uses, and its
    empty out folder. The container is given these, never the person's own files."""
    folders = job_dir / "job", job_dir / "in", job_dir / "out"
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
    copy = folders[0] / "main.py"
    shutil.copyfile(script, copy)
    copies = {name: folders[1] / name for name in inputs}
    for name, path in inputs.items():
        shutil.copyfile(path, copies[name])
    # The container's user (65534) reads the copies and writes to /out, so they are open to
    # all; the job folder is ours alone, so no other account on this machine can reach them.
    # (The engine resolves the mounts itself; the container never walks the job folder.)
    for path in (copy, *copies.values()):
        path.chmod(0o644)
    folders[0].chmod(0o755)
    folders[1].chmod(0o755)
    folders[2].chmod(0o777)
    job_dir.chmod(0o700)
    _label_for_containers(job_dir)
    return copy, copies, folders[2]


def _label_for_containers(job_dir: Path) -> None:
    """With SELinux, the job folder and all in it get the type containers may use, the rest
    of each label kept, as Podman's ":z" would do; otherwise SELinux refuses the container
    the files (in the home folder they are user_home_t). Done here rather than by the engine
    because Docker's --mount can't relabel. Without SELinux (macOS, Windows, most Linux)
    there is no label, and nothing is done. A label that can't be set is left: the run then
    fails, and says why."""
    if not hasattr(os, "setxattr"):
        return
    for path in [job_dir, *job_dir.rglob("*")]:
        try:
            label = os.getxattr(path, SELINUX_ATTR).rstrip(b"\0").decode()
        except OSError:
            return  # no SELinux here, or a file system without labels
        parts = label.split(":", 3)  # user:role:type:level, the level may hold colons
        if len(parts) != 4:
            return
        parts[2] = CONTAINER_FILE_TYPE
        with contextlib.suppress(OSError):
            os.setxattr(path, SELINUX_ATTR, ":".join(parts).encode())


def _engine_failure(exit_code: int | None, stderr: str) -> str | None:
    """Why the run failed for a reason of the sandbox's own, not the script's; None when it
    didn't (or the script failed by itself)."""
    if exit_code == ENGINE_FAILED:
        return f"Podman or Docker couldn't start it: {_last_line(stderr)}"
    if stderr.lstrip().startswith(CANT_OPEN_SCRIPT):
        return f"the container may not read the script it was given ({_last_line(stderr)})."
    return None


def _broken(why: str) -> str:
    hint = ""
    with contextlib.suppress(OSError):
        if SELINUX_ENFORCE.read_text(encoding="utf-8").strip() == "1":
            hint = " SELinux is enforcing on this computer and may be what refuses it."
    return (
        f"The script sandbox doesn't work on this computer: {why}{hint} No script can run "
        "until that is fixed; it is not a mistake in the script."
    )


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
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
