from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lectern.app import create_app
from lectern.catalog import catalog
from lectern.core import settings
from lectern.runtime.wiring import Engine

BASE = "http://127.0.0.1:8765"


@pytest.fixture(autouse=True)
def minimum_tier(monkeypatch):
    monkeypatch.setenv("LECTERN_TIER", "minimum")


def _client(paths):
    app = create_app(paths)
    headers = {"X-Lectern-Token": app.state.token, "Origin": BASE}
    return TestClient(app, base_url=BASE), headers, app


def _fake_downloaded(app, model_id):
    entry = catalog.load().get(model_id)
    for f in entry.files.all():
        path = app.state.downloads.file_path(entry, f)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def test_starts_at_hardware_with_the_tiers_chat_model(paths):
    client, headers, _ = _client(paths)

    body = client.get("/api/first-run", headers=headers).json()

    assert body["step"] == "hardware"
    assert body["chat_model"]["id"] == "qwen3.5-4b"
    assert body["chat_model"]["licence"] == "Apache-2.0"
    assert body["can_finish"] is False


def test_it_is_the_chat_model_chosen_in_models_and_memory_that_setup_waits_for(paths):
    client, headers, app = _client(paths)
    app.state.runtime.engine = FakeEngine(installed=True)
    chosen = {**settings.MODEL_DEFAULTS, "main": "qwen3.5-9b"}
    settings.put(app.state.sessions, settings.MODELS_KEY, chosen)

    assert client.get("/api/first-run", headers=headers).json()["chat_model"]["id"] == "qwen3.5-9b"

    client.post("/api/first-run", json={"to": "download"}, headers=headers)
    _fake_downloaded(app, "qwen3.5-4b")  # the recommended one being there isn't enough
    assert client.post("/api/first-run", json={"to": "done"}, headers=headers).status_code == 409
    _fake_downloaded(app, "qwen3.5-9b")
    assert client.post("/api/first-run", json={"to": "done"}, headers=headers).status_code == 200


def test_moves_forward_one_step_at_a_time(paths):
    client, headers, _ = _client(paths)

    skip = client.post("/api/first-run", json={"to": "done"}, headers=headers)
    assert skip.status_code == 409

    forward = client.post("/api/first-run", json={"to": "download"}, headers=headers)
    assert forward.status_code == 200
    assert forward.json()["step"] == "download"


def test_cannot_finish_without_the_chat_model(paths):
    client, headers, _ = _client(paths)
    client.post("/api/first-run", json={"to": "download"}, headers=headers)

    response = client.post("/api/first-run", json={"to": "done"}, headers=headers)

    assert response.status_code == 409
    assert "chat model" in response.json()["detail"]


def test_finishes_once_the_chat_model_is_there(paths):
    client, headers, app = _client(paths)
    app.state.runtime.engine = FakeEngine(installed=True)  # setup downloads it too now
    client.post("/api/first-run", json={"to": "download"}, headers=headers)
    _fake_downloaded(app, "qwen3.5-4b")

    response = client.post("/api/first-run", json={"to": "done"}, headers=headers)

    assert response.json()["step"] == "done"
    assert response.json()["can_finish"] is True


def test_step_survives_a_restart(paths):
    client, headers, _ = _client(paths)
    client.post("/api/first-run", json={"to": "download"}, headers=headers)

    client2, headers2, _ = _client(paths)

    assert client2.get("/api/first-run", headers=headers2).json()["step"] == "download"


class FakeEngine:
    """The llama.cpp build, as first-run sees it, without downloading anything."""

    variant = "linux-cuda12"

    def __init__(self, *, installed: bool = False, fail: str | None = None) -> None:
        self._installed = installed
        self.fail = fail
        self.installs = 0

    def installed(self) -> bool:
        return self._installed

    def size(self) -> int:
        return 0 if self._installed else 400

    def variant_bytes(self) -> int:
        return 400

    async def install(self) -> None:
        self.installs += 1
        if self.fail:
            raise RuntimeError(self.fail)
        self._installed = True


def _with_engine(paths, engine):  # noqa: ANN001, ANN202
    app = create_app(paths)
    app.state.runtime.engine = engine
    headers = {"X-Lectern-Token": app.state.token, "Origin": BASE}
    return app, headers


def test_first_run_downloads_the_engine_once_and_reports_it(paths):
    engine = FakeEngine()
    app, headers = _with_engine(paths, engine)

    with TestClient(app, base_url=BASE) as client:
        before = client.get("/api/first-run", headers=headers).json()["engine"]
        client.post("/api/first-run/engine", headers=headers)
        client.post("/api/first-run/engine", headers=headers)  # a second click: not twice
        after = client.get("/api/first-run", headers=headers).json()["engine"]

    assert before == {"variant": "linux-cuda12", "status": "none", "bytes_done": 0,
                      "bytes_total": 400, "rate": 0, "stalled": False,
                      "error": None}  # fmt: skip
    assert (after["status"], after["bytes_done"], after["bytes_total"]) == ("done", 400, 400)
    assert engine.installs == 1


def test_a_failed_engine_download_says_why_and_can_be_tried_again(paths):
    engine = FakeEngine(fail="no network")
    app, headers = _with_engine(paths, engine)

    with TestClient(app, base_url=BASE) as client:
        client.post("/api/first-run/engine", headers=headers)
        failed = client.get("/api/first-run", headers=headers).json()["engine"]
        engine.fail = None
        client.post("/api/first-run/engine", headers=headers)
        again = client.get("/api/first-run", headers=headers).json()["engine"]

    assert (failed["status"], failed["error"]) == ("failed", "no network")
    assert again["status"] == "done" and engine.installs == 2


def test_cannot_finish_without_the_engine(paths):
    app, headers = _with_engine(paths, FakeEngine())
    client = TestClient(app, base_url=BASE)
    client.post("/api/first-run", json={"to": "download"}, headers=headers)
    _fake_downloaded(app, "qwen3.5-4b")

    response = client.post("/api/first-run", json={"to": "done"}, headers=headers)

    assert response.status_code == 409 and "engine" in response.json()["detail"]
    assert client.get("/api/first-run", headers=headers).json()["can_finish"] is False


def _left_by_a_lectern_with_mlx(app, model_id: str) -> Path:
    """The MLX switch stored on, and a model's MLX build in the models folder, as a Lectern
    that had MLX left them. MLX was removed: neither is anything to this one."""
    values = {**settings.RUNTIME_DEFAULTS, "mlx_enabled": True}
    settings.put(app.state.sessions, settings.RUNTIME_KEY, values)
    build = app.state.downloads.models_dir / f"{model_id}-mlx"
    build.mkdir(parents=True)
    (build / "config.json").write_text("{}", encoding="utf-8")
    return build


def test_lists_the_chat_models_with_the_recommended_one_marked(paths):
    client, headers, app = _client(paths)

    models = client.get("/api/first-run", headers=headers).json()["chat_models"]

    assert [(m["id"], m["recommended"], m["suits_tier"]) for m in models] == [
        ("qwen3.5-4b", True, True),
        ("qwen3.5-9b", False, False),
        ("qwen3.5-35b-a3b", False, False),
        ("gemma-4-12b", False, False),
    ]
    four = models[0]
    assert (four["title"], four["licence"], four["download"]["status"]) == (
        "Qwen3.5 4B", "Apache-2.0", "none"
    )  # fmt: skip
    assert "mlx_build" not in four


def test_the_chosen_chat_model_is_one_of_the_list(paths):
    client, headers, app = _client(paths)
    chosen = {**settings.MODEL_DEFAULTS, "main": "qwen3.5-9b"}
    settings.put(app.state.sessions, settings.MODELS_KEY, chosen)

    body = client.get("/api/first-run", headers=headers).json()

    assert body["chat_model"] == body["chat_models"][1]


def test_with_only_an_mlx_build_on_disk_setup_asks_for_the_chat_model(paths):
    """Someone who set up with MLX and has its build alone: setup waits for the chat model,
    as for any model not on disk, downloads nothing by itself, and leaves the build alone."""
    app, headers = _with_engine(paths, FakeEngine(installed=True))
    client = TestClient(app, base_url=BASE)
    build = _left_by_a_lectern_with_mlx(app, "qwen3.5-4b")
    client.post("/api/first-run", json={"to": "download"}, headers=headers)

    body = client.get("/api/first-run", headers=headers).json()
    refused = client.post("/api/first-run", json={"to": "done"}, headers=headers)

    assert "mlx" not in body and body["can_finish"] is False
    assert body["chat_model"]["id"] == "qwen3.5-4b"
    assert body["chat_model"]["download"]["status"] == "none"  # asked for, not started
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Download the chat model before finishing."
    assert (build / "config.json").is_file()

    _fake_downloaded(app, "qwen3.5-4b")
    assert client.post("/api/first-run", json={"to": "done"}, headers=headers).status_code == 200


def test_with_the_mlx_switch_left_on_the_usual_model_and_the_engine_finish_setup(paths):
    app, headers = _with_engine(paths, FakeEngine(installed=True))
    client = TestClient(app, base_url=BASE)
    _left_by_a_lectern_with_mlx(app, "qwen3.5-4b")
    client.post("/api/first-run", json={"to": "download"}, headers=headers)
    _fake_downloaded(app, "qwen3.5-4b")

    assert client.get("/api/first-run", headers=headers).json()["can_finish"] is True
    assert client.post("/api/first-run", json={"to": "done"}, headers=headers).status_code == 200


class StallingEngine(FakeEngine):
    """Downloads a quarter of the build, then gets no more bytes until `release` is set."""

    def __init__(self, runtime) -> None:  # noqa: ANN001
        super().__init__()
        self.runtime = runtime
        self.release = threading.Event()

    async def install(self) -> None:
        self.runtime.engine_progress(self.variant, 0, 400)
        self.runtime.clock_now += 2.0
        self.runtime.engine_progress(self.variant, 100, 400)
        while not self.release.is_set():  # the bytes stopped: wait for the test to end it
            await asyncio.sleep(0.01)
        self._installed = True


def test_an_engine_download_with_no_bytes_for_30_s_says_it_seems_stuck(paths):
    app = create_app(paths)
    runtime = app.state.runtime
    runtime.clock_now = 1000.0
    runtime.clock = lambda: runtime.clock_now
    engine = StallingEngine(runtime)
    app.state.runtime.engine = engine
    headers = {"X-Lectern-Token": app.state.token, "Origin": BASE}

    with TestClient(app, base_url=BASE) as client:
        client.post("/api/first-run/engine", headers=headers)
        for _ in range(500):  # until the download has reported its bytes
            moving = client.get("/api/first-run", headers=headers).json()["engine"]
            if moving["bytes_done"] == 100:
                break
        runtime.clock_now += 31.0
        stuck = client.get("/api/first-run", headers=headers).json()["engine"]
        engine.release.set()

    assert (moving["status"], moving["bytes_done"], moving["rate"]) == ("downloading", 100, 50)
    assert moving["stalled"] is False
    assert (stuck["status"], stuck["stalled"], stuck["rate"]) == ("downloading", True, 0)


class SilentInstaller:
    """A llama.cpp build that downloads no byte until `release` is set."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.done = False

    def server_path(self, variant: str):  # noqa: ANN201
        return Path("llama-server") if self.done else None

    def size(self, variant: str) -> int:
        return 0 if self.done else 400

    def variant_bytes(self, variant: str) -> int:
        return 400

    async def install(self, variant: str, on_bytes) -> Path:  # noqa: ANN001
        while not self.release.is_set():
            await asyncio.sleep(0.01)
        self.done = True
        return Path("llama-server")


def test_a_retried_engine_download_isnt_stuck_before_it_has_had_a_chance(paths):
    """The failed one's last report was over two minutes old when Try again was pressed; the
    new one, through the wiring's Engine and install_reporting, starts the clock again."""
    app = create_app(paths)
    runtime = app.state.runtime
    runtime.clock_now = 1000.0
    runtime.clock = lambda: runtime.clock_now
    runtime.engine_progress("linux-cuda12", 100, 400)  # the failed download's last report
    runtime.clock_now += 130.0
    installer = SilentInstaller()
    runtime.engine = Engine(installer, "linux-cuda12", runtime)
    headers = {"X-Lectern-Token": app.state.token, "Origin": BASE}

    with TestClient(app, base_url=BASE) as client:
        client.post("/api/first-run/engine", headers=headers)
        again = client.get("/api/first-run", headers=headers).json()["engine"]
        runtime.clock_now += 31.0
        later = client.get("/api/first-run", headers=headers).json()["engine"]
        installer.release.set()

    assert (again["status"], again["bytes_done"], again["stalled"]) == ("downloading", 0, False)
    assert later["stalled"] is True  # no first byte in 30 s: that's stuck too
