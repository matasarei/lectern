from __future__ import annotations

import dataclasses

import pytest

from lectern.catalog import catalog
from lectern.core import settings
from lectern.core.db import make_engine, make_sessionmaker, migrate
from lectern.downloads.manager import DownloadManager
from lectern.hardware.apple import MacInfo
from lectern.hardware.probe import GIB, Gpu, HardwareInfo, gpu_budget
from lectern.runners import mlx
from lectern.runtime import planner, wiring
from lectern.runtime.supervisor import NotAvailable
from lectern.runtime.wiring import CPU_RESERVE, budget_for, build_runtime, prompt_cache_mib

MIB = 1024**2


def _hw(gpu_budget=0):
    gpus = (
        [Gpu("nvidia", "RTX", 8 * GIB, 8 * GIB, unified=False, cuda_driver="13.0")]
        if gpu_budget
        else []
    )
    return HardwareInfo(
        os="linux",
        arch="x86_64",
        cpu="c",
        cpu_cores=8,
        ram_total=16 * GIB,
        ram_available=8 * GIB,
        gpus=gpus,
        gpu_budget=gpu_budget,
    )


# What the cards report: a little under the size they are sold as (an RTX 5090 shows 32607 MiB).
CARD_MIB = {4: 4096, 8: 8188, 16: 16376, 24: 24576, 32: 32607}


def _card(gb: int) -> HardwareInfo:
    """A PC with a `gb` GB video card and 32 GB of RAM."""
    vram = CARD_MIB[gb] * MIB
    gpus = [Gpu("nvidia", "RTX", vram, vram, unified=False, cuda_driver="13.0")]
    return HardwareInfo(
        os="linux",
        arch="x86_64",
        cpu="c",
        cpu_cores=8,
        ram_total=31 * GIB,
        ram_available=16 * GIB,
        gpus=gpus,
        gpu_budget=gpu_budget(gpus),
    )


def _mac(gb: int) -> HardwareInfo:
    """An Apple Silicon Mac with `gb` GB, and the GPU budget macOS gives it."""
    ram = gb * GIB
    return HardwareInfo(
        os="macos",
        arch="arm64",
        cpu="M4",
        cpu_cores=8,
        ram_total=ram,
        ram_available=ram // 2,
        gpus=[Gpu("apple", "M4", ram, None, unified=True)],
        gpu_budget=MacInfo("M4", True, ram, 0).gpu_budget,
    )


def test_gpu_budget_by_default(monkeypatch):
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    assert budget_for(_hw(int(7.4 * GIB))) == (int(7.4 * GIB), "gpu")


def test_cpu_only_uses_ram_minus_the_reserve(monkeypatch):
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    assert budget_for(_hw()) == (16 * GIB - CPU_RESERVE, "ram")


def test_env_override(monkeypatch):
    monkeypatch.setenv("LECTERN_BUDGET_MB", "5000")
    assert budget_for(_hw(int(7.4 * GIB))) == (5000 * MIB, "LECTERN_BUDGET_MB")


@pytest.mark.parametrize("bad", ["abc", "-5", "0", "1.5", " "])
def test_bad_env_override_says_what_is_wrong(monkeypatch, bad):
    monkeypatch.setenv("LECTERN_BUDGET_MB", bad)
    with pytest.raises(ValueError, match="LECTERN_BUDGET_MB must be a whole number"):
        budget_for(_hw())


def _on(paths, gpus: list[Gpu]):  # noqa: ANN202
    engine = make_engine(paths.app_db)
    migrate(engine)
    sessions = make_sessionmaker(engine)
    hw = dataclasses.replace(_hw(int(7.4 * GIB)), gpus=gpus)
    return build_runtime(paths, DownloadManager(paths.models, sessions), hw, sessions)


def test_only_a_gpu_sharing_system_ram_is_fitted_to_the_ram_free(paths, monkeypatch):
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    monkeypatch.setattr(wiring, "ram_available", lambda: 6 * GIB)
    integrated = Gpu("intel", "Arc", 9 * GIB, 8 * GIB, unified=False, shared=True)
    card = Gpu("amd", "RX", 8 * GIB, 8 * GIB, unified=False)
    assert _on(paths, [integrated]).ram_available() == 6 * GIB
    assert _on(paths, [card]).ram_available() is None
    assert _on(paths, [integrated, card]).ram_available() is None  # the card is the one used
    assert _on(paths, []).ram_available() is None  # on the CPU, the budget already says


@pytest.fixture
def resolve(paths, monkeypatch):
    """The real runtime's resolve on an 8 GB card, with every model 'downloaded' and no
    GGUF read from disk."""
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    engine = make_engine(paths.app_db)
    migrate(engine)
    sessions = make_sessionmaker(engine)
    downloads = DownloadManager(paths.models, sessions)
    monkeypatch.setattr(DownloadManager, "is_downloaded", lambda self, entry: True)
    monkeypatch.setattr(wiring, "_shape", lambda path: planner.ModelShape(8, 8, 1, 64, 64))
    return build_runtime(paths, downloads, _hw(int(7.4 * GIB)), sessions).resolve


def test_a_role_gets_the_tiers_default(resolve):
    choice = resolve("ocr")
    assert (choice.role, choice.model_id) == ("ocr", "paddleocr-vl-1.6")
    assert choice.mmproj is not None


def test_a_role_and_model_gets_that_model(resolve):
    choice = resolve("ocr.hand@chandra-ocr-2")
    # The role stays plain: the vision check for MLX runners looks at it.
    assert (choice.role, choice.model_id) == ("ocr.hand", "chandra-ocr-2")
    assert choice.tier_ctx == 4096


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ("ocr@nope", "There's no model 'nope' in the catalog"),
        ("ocr@qwen3-vl-4b", "Qwen3-VL 4B Instruct can't be used for the 'ocr' role"),
        ("stt", "No model is set for the 'stt' role"),
    ],
)
def test_a_key_that_names_nothing_usable_says_why(resolve, key, message):
    with pytest.raises(NotAvailable, match=message):
        resolve(key)


def test_only_a_model_that_gives_places_has_special_tokens_in_its_replies(resolve):
    # Without --special, llama-server leaves a line's place out of the reply.
    assert "--special" in resolve("ocr").extra_args
    assert "--special" not in resolve("ocr.hand").extra_args
    assert "--special" not in resolve("main").extra_args


@pytest.mark.parametrize("key", ["main", "code", "ocr", "ocr.hand"])
def test_every_llama_server_is_held_to_a_share_of_the_ram(resolve, key):
    # On its own it keeps up to 8 GiB of earlier conversations: half of this PC's 16.
    args = resolve(key).extra_args
    assert args[args.index("--cache-ram") + 1] == "1024"


@pytest.mark.parametrize(
    ("ram_gib", "mib"),
    [(8, 512), (16, 1024), (32, 2048), (128, 8192), (512, 8192)],  # never over its default
)
def test_the_prompt_cache_grows_with_the_ram_up_to_the_default(ram_gib, mib):
    assert prompt_cache_mib(ram_gib * GIB) == mib


def test_an_mlx_model_gets_no_llama_server_arguments():
    build = next(m for m in catalog.load().models if m.format == "mlx")
    assert wiring._runner_args(build, 16 * GIB) == ()


def test_a_chosen_model_must_be_downloaded(resolve, monkeypatch):
    monkeypatch.setattr(DownloadManager, "is_downloaded", lambda self, entry: False)
    with pytest.raises(
        NotAvailable, match="Chandra OCR 2 isn't downloaded yet. Download it in Models"
    ):
        resolve("ocr.hand@chandra-ocr-2")


def test_the_engines_download_progress_reaches_the_runtime(paths, monkeypatch):
    from lectern.runners.llamacpp import InstallingLlamaCppRunner

    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    engine = make_engine(paths.app_db)
    migrate(engine)
    sessions = make_sessionmaker(engine)
    monkeypatch.setattr(DownloadManager, "is_downloaded", lambda self, entry: True)
    monkeypatch.setattr(wiring, "_shape", lambda path: planner.ModelShape(8, 8, 1, 64, 64))
    runtime = build_runtime(paths, DownloadManager(paths.models, sessions),
                            _hw(int(7.4 * GIB)), sessions)  # fmt: skip

    runner = runtime.runner_for(runtime.resolve("main"))
    assert isinstance(runner, InstallingLlamaCppRunner)
    runner.on_progress(runner.variant, 5, 50)
    assert runtime.state()["activity"] == {
        "kind": "engine",
        "variant": runner.variant,
        "done": 5,
        "total": 50,
        "rate": 0,
    }


# --- on a Mac: a model's MLX build in its place, when MLX is on and the build is there --------


@pytest.fixture
def mac(paths, monkeypatch):
    """The runtime of a 64 GB Apple Silicon Mac (roomy: the chat model is the 35B) with MLX
    installed and every model downloaded. Returns (runtime, switch): switch(True) turns MLX on
    in the settings."""
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    engine = make_engine(paths.app_db)
    migrate(engine)
    sessions = make_sessionmaker(engine)
    monkeypatch.setattr(DownloadManager, "is_downloaded", lambda self, entry: True)
    monkeypatch.setattr(wiring, "_shape", lambda path: planner.ModelShape(8, 8, 1, 64, 64))
    monkeypatch.setattr(mlx, "read_shape", lambda folder: planner.ModelShape(8, 8, 1, 64, 64))
    monkeypatch.setattr(mlx, "mlx_supported", lambda: True)
    monkeypatch.setattr(mlx, "mlx_available", lambda: True)
    hw = HardwareInfo(
        os="macos",
        arch="arm64",
        cpu="M4",
        cpu_cores=8,
        ram_total=64 * GIB,
        ram_available=32 * GIB,
        gpus=[Gpu("apple", "M4", 64 * GIB, None, unified=True)],
        gpu_budget=48 * GIB,
    )
    runtime = build_runtime(paths, DownloadManager(paths.models, sessions), hw, sessions)

    def switch(on: bool) -> None:
        settings.put(sessions, settings.RUNTIME_KEY, {"mlx_enabled": on})

    return runtime, switch


def test_with_mlx_on_a_role_gets_its_models_mlx_build(mac, paths):
    runtime, switch = mac
    switch(True)
    choice = runtime.resolve("main")
    assert (choice.role, choice.model_id, choice.format) == ("main", "qwen3.5-35b-a3b-mlx", "mlx")
    assert choice.model_file == paths.models / "qwen3.5-35b-a3b-mlx"  # the folder, not a file
    assert choice.mmproj is None
    runner = runtime.runner_for(choice)
    assert isinstance(runner, mlx.MlxRunner) and not runner.vision


def test_mlx_is_a_choice_and_off_until_switched_on(mac):
    runtime, switch = mac
    assert runtime.resolve("main").model_id == "qwen3.5-35b-a3b"  # nothing was switched
    switch(True)
    switch(False)
    assert runtime.resolve("main").model_id == "qwen3.5-35b-a3b"


def test_until_the_mlx_build_is_downloaded_the_gguf_runs(mac, monkeypatch):
    runtime, switch = mac
    switch(True)
    # Turning the switch on never breaks a chat: nothing changes until the build is there.
    monkeypatch.setattr(
        DownloadManager, "is_downloaded", lambda self, entry: entry.format == "gguf"
    )
    choice = runtime.resolve("main")
    assert (choice.model_id, choice.format) == ("qwen3.5-35b-a3b", "gguf")


def test_with_mlx_on_and_neither_file_downloaded_the_build_is_the_one_asked_for(mac, monkeypatch):
    runtime, switch = mac
    switch(True)
    # The usual file only stands in while it is there. With nothing on disk MLX was asked
    # for, so the build is what's missing, and cleanup is planned for the chat on its build.
    monkeypatch.setattr(DownloadManager, "is_downloaded", lambda self, entry: False)
    with pytest.raises(NotAvailable, match=r"Qwen3.5 35B-A3B \(MLX\) isn't downloaded yet"):
        runtime.resolve("main")
    assert runtime.cleanup_default() == "qwen3.5-4b"
    assert runtime.cleanup_key() == "main@qwen3.5-4b"
    assert wiring.cleanup_model(runtime).id == "qwen3.5-4b"
    switch(False)
    with pytest.raises(NotAvailable, match=r"Qwen3.5 35B-A3B isn't downloaded yet"):
        runtime.resolve("main")
    assert runtime.cleanup_key() == "main"


@pytest.mark.parametrize("missing", ["mlx_available", "mlx_supported"])
def test_without_mlx_on_this_machine_the_switch_changes_nothing(mac, monkeypatch, missing):
    runtime, switch = mac
    switch(True)  # a setting carried over from another machine, say
    monkeypatch.setattr(mlx, "mlx_available", lambda: False)  # false off Apple Silicon too
    monkeypatch.setattr(mlx, missing, lambda: False)
    assert runtime.resolve("main").model_id == "qwen3.5-35b-a3b"


def test_a_named_model_is_what_runs_whatever_the_switch_says(mac):
    runtime, switch = mac
    switch(True)
    assert runtime.resolve("main@qwen3.5-35b-a3b").format == "gguf"
    assert runtime.resolve("main@qwen3.5-4b").model_id == "qwen3.5-4b"
    switch(False)
    # Asked for by name, an MLX build is resolved; whether it may run is runner_for's answer.
    named = runtime.resolve("main@qwen3.5-4b-mlx")
    assert named.format == "mlx"
    with pytest.raises(NotAvailable, match="MLX is off"):
        runtime.runner_for(named)


def test_a_role_whose_model_has_no_mlx_build_is_unchanged(mac):
    runtime, switch = mac
    switch(True)
    assert runtime.resolve("ocr").format == "gguf"


def test_cleanup_is_kept_off_the_mlx_build_and_on_the_model_it_was_tuned_on(mac, monkeypatch):
    runtime, switch = mac
    # MLX's server can't hold a model to a JSON schema, which OCR cleanup relies on.
    assert runtime.cleanup_key() == "main"  # MLX off: the chat's own model can, and is loaded
    assert runtime.cleanup_default() == "qwen3.5-35b-a3b"
    assert wiring.cleanup_model(runtime) is None  # nothing but the chat's model to fetch
    switch(True)
    key = runtime.cleanup_key()
    # Not the chat model's own GGUF (22 GB beside its MLX build): the minimum tier's chat
    # model, the one cleanup was tuned and timed on.
    assert key == "main@qwen3.5-4b"
    assert runtime.cleanup_default() == "qwen3.5-4b"
    assert runtime.resolve(key).format == "gguf"
    assert runtime.resolve("main").format == "mlx"  # the chat itself is on MLX
    assert wiring.cleanup_model(runtime).id == "qwen3.5-4b"

    monkeypatch.setattr(
        DownloadManager, "is_downloaded", lambda self, entry: entry.format == "gguf"
    )
    assert runtime.cleanup_key() == "main"  # the build isn't there: nothing to avoid


# --- a model chosen for a role, in place of the one recommended for the computer --------------


@pytest.fixture
def card(paths, monkeypatch):
    """The runtime of an 8 GB card (tier recommended: the chat model is the 9B) with every
    model downloaded. Returns (runtime, choose): choose(role, model_id) stores a choice."""
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    engine = make_engine(paths.app_db)
    migrate(engine)
    sessions = make_sessionmaker(engine)
    monkeypatch.setattr(DownloadManager, "is_downloaded", lambda self, entry: True)
    monkeypatch.setattr(wiring, "_shape", lambda path: planner.ModelShape(8, 8, 1, 64, 64))
    monkeypatch.setattr(mlx, "read_shape", lambda folder: planner.ModelShape(8, 8, 1, 64, 64))
    runtime = build_runtime(
        paths, DownloadManager(paths.models, sessions), _hw(int(7.4 * GIB)), sessions
    )

    def choose(role: str, model_id: str | None) -> None:
        chosen = settings.get(sessions, settings.MODELS_KEY, settings.MODEL_DEFAULTS)
        settings.put(sessions, settings.MODELS_KEY, {**chosen, role: model_id})

    choose.sessions = sessions  # for the tests that switch MLX on as well
    return runtime, choose


def test_every_role_can_have_a_chosen_model():
    from typing import get_args

    from lectern.catalog.catalog import LAYOUT_ROLE, TRANSLATE_ROLE, VOICE_ROLE, Role

    # And cleanup of scanned pages, which isn't a catalog role: a chat model does it. Not
    # translation or voices: their models are picked per language; nor the layout of scanned
    # pages, which one model finds.
    roles = set(get_args(Role)) - {TRANSLATE_ROLE, VOICE_ROLE, LAYOUT_ROLE}
    assert set(settings.MODEL_DEFAULTS) == {*roles, settings.CLEANUP}
    assert set(settings.MODEL_DEFAULTS.values()) == {None}  # nothing chosen: the recommended


def test_a_role_uses_the_model_chosen_for_it(card):
    runtime, choose = card
    assert runtime.resolve("main").model_id == "qwen3.5-9b"  # recommended for this card
    choose("main", "qwen3.5-4b")
    assert runtime.resolve("main").model_id == "qwen3.5-4b"
    assert runtime.resolve("ocr").model_id == "paddleocr-vl-1.6"  # the other roles as before
    assert wiring.role_model(runtime, "main").id == "qwen3.5-4b"
    choose("main", None)
    assert runtime.resolve("main").model_id == "qwen3.5-9b"


@pytest.mark.parametrize(
    "stored",
    [
        "gone-from-the-catalog",
        "paddleocr-vl-1.6",  # in the catalog, not a chat model
        "qwen3.5-4b-mlx",  # a build belongs to its model: never a role's own choice
    ],
)
def test_a_stored_choice_that_cannot_be_used_falls_back_to_the_recommended(card, stored):
    runtime, choose = card
    choose("main", stored)
    assert runtime.resolve("main").model_id == "qwen3.5-9b"


def test_a_key_that_names_a_model_is_not_the_roles_choice(card):
    runtime, choose = card
    choose("ocr.hand", "qwen3-vl-4b")
    assert runtime.resolve("ocr.hand@chandra-ocr-2").model_id == "chandra-ocr-2"
    assert runtime.resolve("ocr.hand").model_id == "qwen3-vl-4b"


def test_the_roles_model_is_none_for_a_role_nothing_fills(card):
    runtime, _ = card
    assert wiring.role_model(runtime, "stt") is None
    assert wiring.role_model(runtime, "code").id == "qwen3.5-9b"  # the chat's model


def test_with_mlx_on_the_chosen_models_build_runs_and_cleanup_names_the_chosen_gguf(
    card, monkeypatch
):
    runtime, choose = card
    monkeypatch.setattr(mlx, "mlx_supported", lambda: True)
    monkeypatch.setattr(mlx, "mlx_available", lambda: True)
    settings.put(choose.sessions, settings.RUNTIME_KEY, {"mlx_enabled": True})
    choose("main", "qwen3.5-4b")
    assert runtime.resolve("main").model_id == "qwen3.5-4b-mlx"
    assert runtime.cleanup_key() == "main@qwen3.5-4b"
    choose("main", "qwen3.5-9b")  # whatever the chat model, cleanup stays on the small one
    assert runtime.resolve("main").model_id == "qwen3.5-9b-mlx"
    assert runtime.cleanup_key() == "main@qwen3.5-4b"


def test_a_model_chosen_for_cleanup_cleans_on_llama_cpp(card):
    runtime, choose = card  # the chat is on the 9B's GGUF
    choose("clean", "qwen3.5-4b")
    assert runtime.cleanup_key() == "main@qwen3.5-4b"
    assert wiring.cleans_pages(runtime).id == "qwen3.5-4b"
    assert wiring.cleanup_model(runtime).id == "qwen3.5-4b"
    assert runtime.cleanup_default() == "qwen3.5-9b"  # what it would be, left alone

    choose("clean", "qwen3.5-9b")  # the chat's own model: its loaded copy is used
    assert runtime.cleanup_key() == "main"
    assert wiring.cleans_pages(runtime).id == "qwen3.5-9b"
    assert wiring.cleanup_model(runtime) is None


def test_a_model_chosen_for_cleanup_cleans_with_the_chat_on_mlx(card, monkeypatch):
    runtime, choose = card
    monkeypatch.setattr(mlx, "mlx_supported", lambda: True)
    monkeypatch.setattr(mlx, "mlx_available", lambda: True)
    settings.put(choose.sessions, settings.RUNTIME_KEY, {"mlx_enabled": True})
    choose("clean", "qwen3.5-9b")
    assert runtime.resolve("main").model_id == "qwen3.5-9b-mlx"
    # The chat's own model, but not the copy the chat runs on: that one is the MLX build.
    assert runtime.cleanup_key() == "main@qwen3.5-9b"
    assert runtime.cleanup_default() == "qwen3.5-4b"


def test_without_a_chat_model_in_the_catalog_nothing_is_named_for_cleanup(card, monkeypatch):
    runtime, _ = card
    real = catalog.load()
    no_chat = [m for m in real.models if "main" not in m.roles]
    readers = real.model_copy(update={"models": no_chat})
    monkeypatch.setattr(catalog, "load", lambda: readers)

    assert runtime.cleanup_default() is None
    assert runtime.cleanup_key() == "main"  # leasing it says there's no chat model
    assert wiring.cleanup_model(runtime) is None


@pytest.mark.parametrize(
    "stored",
    [
        "gone-from-the-catalog",
        "paddleocr-vl-1.6",  # in the catalog, not a chat model
        "qwen3.5-4b-mlx",  # an MLX build can't be held to cleanup's schema
    ],
)
def test_a_cleanup_choice_that_cannot_be_used_falls_back_to_the_automatic_one(card, stored):
    runtime, choose = card
    choose("clean", stored)
    assert runtime.cleanup_key() == "main"
    assert wiring.cleans_pages(runtime).id == "qwen3.5-9b"


# --- after a change of hardware, a role nobody set keeps the model it has ---------------------


@pytest.fixture
def started(paths, monkeypatch):
    """started(tier, on_disk, hw) builds the runtime as a start on a computer of that tier
    would (None: the tier `hw` has), over one database, with only the models in `on_disk`
    downloaded. `hw` is an 8 GB card unless given. Returns (runtime, the stored choices)."""
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    engine = make_engine(paths.app_db)
    migrate(engine)
    sessions = make_sessionmaker(engine)
    monkeypatch.setattr(wiring, "_shape", lambda path: planner.ModelShape(8, 8, 1, 64, 64))

    def start(tier: str | None, on_disk: set[str], hw: HardwareInfo | None = None):
        if tier is None:
            monkeypatch.delenv("LECTERN_TIER", raising=False)  # the tier the hardware has
        else:
            monkeypatch.setenv("LECTERN_TIER", tier)
        monkeypatch.setattr(
            DownloadManager, "is_downloaded", lambda self, entry: entry.id in on_disk
        )
        hw = hw or _hw(int(7.4 * GIB))
        runtime = build_runtime(paths, DownloadManager(paths.models, sessions), hw, sessions)
        return runtime, settings.get(sessions, settings.MODELS_KEY, settings.MODEL_DEFAULTS)

    start.sessions = sessions
    return start


def test_a_role_keeps_its_installed_model_when_the_computer_moves_up_a_tier(started):
    runtime, chosen = started("minimum", {"qwen3.5-4b"})
    assert chosen["main"] is None  # the recommended model is the one on disk: nothing to keep
    assert runtime.resolve("main").model_id == "qwen3.5-4b"

    # A new video card: the 9B is recommended now, and it isn't downloaded.
    runtime, chosen = started("recommended", {"qwen3.5-4b"})
    assert chosen["main"] == "qwen3.5-4b"
    assert runtime.resolve("main").model_id == "qwen3.5-4b"  # the chat goes on working
    assert chosen["code"] is None  # a role with nothing on disk follows the recommendation

    # It's a choice from here on: later starts, and the 9B arriving, change nothing.
    _, chosen = started("recommended", {"qwen3.5-4b", "qwen3.5-9b"})
    assert chosen["main"] == "qwen3.5-4b"


def test_a_fresh_install_stores_nothing_and_asks_for_the_recommended_model(started):
    runtime, chosen = started("recommended", set())
    assert set(chosen.values()) == {None}
    with pytest.raises(NotAvailable, match="Qwen3.5 9B isn't downloaded yet"):
        runtime.resolve("main")


def test_of_several_installed_models_the_largest_is_kept(started):
    on_disk = {"qwen3.5-4b", "qwen3.5-9b", "qwen3.5-9b-mlx"}
    started("recommended", on_disk, _card(32))
    _, chosen = started("comfortable", on_disk, _card(32))  # the 35B is recommended there
    assert chosen["main"] == "qwen3.5-9b"  # and never an MLX build


def test_a_model_on_disk_only_as_its_mlx_build_is_kept_too(started):
    """A Mac set up with MLX has the build and not its GGUF: the role keeps that model, which
    runs as its build, rather than asking for the new recommendation."""
    on_disk = {"qwen3.5-9b-mlx"}
    started("recommended", on_disk, _mac(64))
    _, chosen = started("comfortable", on_disk, _mac(64))
    assert chosen["main"] == "qwen3.5-9b"  # the model, as above; MLX runs it as its build


def test_on_the_same_computer_a_role_set_back_to_the_recommended_model_stays_there(started):
    """The 9B was chosen and downloaded, then "Use it" put the role back on the recommended
    35B, which stores no choice. Starting again before the 35B is downloaded mustn't undo
    that: nothing about the computer changed."""
    for _ in range(2):
        runtime, chosen = started("comfortable", {"qwen3.5-9b"}, _card(32))
        assert chosen["main"] is None
        with pytest.raises(NotAvailable, match="Qwen3.5 35B-A3B isn't downloaded yet"):
            runtime.resolve("main")


def test_the_first_start_only_notes_the_computer_it_runs_on(started):
    # Nothing to compare with yet, so nothing is taken to have changed.
    _, chosen = started("comfortable", {"qwen3.5-9b"})
    assert set(chosen.values()) == {None}
    seen = settings.get(started.sessions, settings.HARDWARE_KEY, settings.HARDWARE_DEFAULTS)
    assert seen == {"tier": "comfortable", "roomy": False}


def test_a_restricted_licence_model_never_becomes_a_roles_model_by_itself(started):
    """Chandra is on disk because a page was once re-read with it by name. A default must be
    permissively licensed, and so must a model a role takes without being asked."""
    started("minimum", {"chandra-ocr-2"})
    _, chosen = started("recommended", {"chandra-ocr-2"})
    assert chosen["ocr.hand"] is None

    _, chosen = started("comfortable", {"chandra-ocr-2", "qwen3-vl-4b"})
    assert chosen["ocr.hand"] == "qwen3-vl-4b"  # the permissive one that's there


def test_a_model_this_computer_is_not_meant_for_is_not_kept(started):
    # The data moved to a smaller computer: the 35B is on disk and not listed for this tier.
    started("comfortable", {"qwen3.5-35b-a3b"})
    runtime, chosen = started("minimum", {"qwen3.5-35b-a3b"})
    assert chosen["main"] is None
    with pytest.raises(NotAvailable, match="Qwen3.5 4B isn't downloaded yet"):
        runtime.resolve("main")


def test_a_role_that_was_given_a_model_is_left_alone(started):
    stored = {**settings.MODEL_DEFAULTS, "main": "qwen3.5-35b-a3b"}
    settings.put(started.sessions, settings.MODELS_KEY, stored)
    started("minimum", {"qwen3.5-4b"})
    _, chosen = started("recommended", {"qwen3.5-4b"})
    assert chosen["main"] == "qwen3.5-35b-a3b"  # the person's choice, downloaded or not


# --- the chat model each machine gets by default ------------------------------------------------


@pytest.fixture
def machine(paths, monkeypatch):
    """machine(hw, mlx_on) builds the runtime of that machine, its tier the one its hardware
    has, with every model downloaded and MLX switched on or off. Returns the runtime."""
    monkeypatch.delenv("LECTERN_BUDGET_MB", raising=False)
    monkeypatch.delenv("LECTERN_TIER", raising=False)
    engine = make_engine(paths.app_db)
    migrate(engine)
    sessions = make_sessionmaker(engine)
    monkeypatch.setattr(DownloadManager, "is_downloaded", lambda self, entry: True)
    monkeypatch.setattr(wiring, "_shape", lambda path: planner.ModelShape(8, 8, 1, 64, 64))
    monkeypatch.setattr(mlx, "read_shape", lambda folder: planner.ModelShape(8, 8, 1, 64, 64))
    monkeypatch.setattr(mlx, "mlx_supported", lambda: True)
    monkeypatch.setattr(mlx, "mlx_available", lambda: True)

    def build(hw: HardwareInfo, mlx_on: bool = False):
        settings.put(sessions, settings.RUNTIME_KEY, {"mlx_enabled": mlx_on})
        return build_runtime(paths, DownloadManager(paths.models, sessions), hw, sessions)

    return build


@pytest.mark.parametrize(
    ("gb", "expected"),
    [
        (4, "qwen3.5-4b"),
        (8, "qwen3.5-9b"),
        (16, "qwen3.5-9b"),  # comfortable, but the 35B would crowd out the other models
        (24, "qwen3.5-9b"),
        (32, "qwen3.5-35b-a3b"),  # roomy: it fits easily
    ],
)
def test_the_default_chat_model_of_a_video_card(machine, gb, expected):
    runtime = machine(_card(gb))
    assert runtime.resolve("main").model_id == expected
    assert wiring.role_model(runtime, "main").id == expected


@pytest.mark.parametrize(
    ("gb", "expected"),
    [
        (8, "qwen3.5-4b"),
        (16, "qwen3.5-9b"),
        (24, "qwen3.5-9b"),
        (32, "qwen3.5-9b"),  # comfortable, but the 35B would crowd out the other models
        (48, "qwen3.5-9b"),
        (64, "qwen3.5-35b-a3b"),  # roomy: it fits easily
    ],
)
@pytest.mark.parametrize("mlx_on", [False, True])
def test_the_default_chat_model_of_a_mac(machine, gb, expected, mlx_on):
    runtime = machine(_mac(gb), mlx_on)
    choice = runtime.resolve("main")
    if mlx_on:
        assert (choice.model_id, choice.format) == (f"{expected}-mlx", "mlx")
    else:
        assert (choice.model_id, choice.format) == (expected, "gguf")


def test_only_the_chat_model_moves_off_the_35b(machine):
    """The other roles keep the comfortable tier's defaults on every comfortable machine; the
    scripts go with the chat."""
    usual, roomy = machine(_mac(32)), machine(_mac(64))
    for role in ("ocr", "ocr.hand", "image"):
        assert wiring.role_model(usual, role) == wiring.role_model(roomy, role)
    assert wiring.role_model(usual, "code").id == "qwen3.5-9b"
    assert wiring.role_model(roomy, "code").id == "qwen3.5-35b-a3b"


# --- an update that moves the chat default off the 35B ------------------------------------------


def _before_the_update(started, stored: dict[str, str | None] | None = None) -> None:
    """What a comfortable machine had stored before roomy machines: its tier and nothing more,
    and the 35B as the chat's default."""
    settings.put(started.sessions, settings.HARDWARE_KEY, {"tier": "comfortable"})
    if stored:
        settings.put(started.sessions, settings.MODELS_KEY, {**settings.MODEL_DEFAULTS, **stored})


def test_after_the_update_a_downloaded_35b_that_was_only_the_default_goes_on_chatting(started):
    """A 32 GB Mac used the 35B as its default and has only that downloaded. The 9B is
    recommended now, and isn't on disk: the 35B becomes the chat's choice, so the chat works
    as before, and Models & memory marks the 9B as the one recommended."""
    _before_the_update(started)
    on_disk = {"qwen3.5-35b-a3b", "qwen2.5-coder-7b"}
    runtime, chosen = started(None, on_disk, _mac(32))
    assert chosen["main"] == "qwen3.5-35b-a3b"
    assert runtime.resolve("main").model_id == "qwen3.5-35b-a3b"
    # Another role's default didn't move, so a model on disk doesn't take it over.
    assert chosen["code"] is None
    seen = settings.get(started.sessions, settings.HARDWARE_KEY, settings.HARDWARE_DEFAULTS)
    assert seen == {"tier": "comfortable", "roomy": False}

    # It's a choice from here on: the 9B arriving changes nothing.
    _, chosen = started(None, {*on_disk, "qwen3.5-9b"}, _mac(32))
    assert chosen["main"] == "qwen3.5-35b-a3b"


def test_after_the_update_the_9b_is_used_where_it_is_on_disk(started):
    _before_the_update(started)
    runtime, chosen = started(None, {"qwen3.5-35b-a3b", "qwen3.5-9b"}, _card(16))
    assert chosen["main"] is None  # nothing to keep: the recommendation is there
    assert runtime.resolve("main").model_id == "qwen3.5-9b"


def test_after_the_update_a_machine_with_nothing_on_disk_asks_for_the_9b(started):
    _before_the_update(started)
    runtime, chosen = started(None, set(), _card(24))
    assert chosen["main"] is None
    with pytest.raises(NotAvailable, match="Qwen3.5 9B isn't downloaded yet"):
        runtime.resolve("main")


def test_after_the_update_a_roomy_machine_keeps_the_35b_as_its_default(started):
    _before_the_update(started)
    runtime, chosen = started(None, {"qwen3.5-35b-a3b"}, _mac(64))
    assert chosen["main"] is None  # still the default there: nothing to keep
    assert runtime.resolve("main").model_id == "qwen3.5-35b-a3b"


@pytest.mark.parametrize("hw", [_mac(32), _mac(64), _card(16), _card(32)])
@pytest.mark.parametrize("admin_chose", ["qwen3.5-35b-a3b", "qwen3.5-4b", "qwen3.5-9b"])
def test_an_admins_choice_survives_the_update(started, hw, admin_chose):
    _before_the_update(started, {"main": admin_chose, "code": "qwen2.5-coder-7b"})
    runtime, chosen = started(None, {admin_chose}, hw)
    assert chosen["main"] == admin_chose
    assert chosen["code"] == "qwen2.5-coder-7b"
    assert runtime.resolve("main").model_id == admin_chose


def test_a_machine_that_becomes_roomy_keeps_its_9b_until_the_35b_is_chosen(started):
    """A 48 GB Mac whose GPU limit was raised: the 35B is recommended now, and only the 9B is on
    disk, so the chat keeps the 9B."""
    started(None, {"qwen3.5-9b"}, _mac(48))
    raised = dataclasses.replace(_mac(48), gpu_budget=46 * GIB)
    runtime, chosen = started(None, {"qwen3.5-9b"}, raised)
    assert chosen["main"] == "qwen3.5-9b"
    assert runtime.resolve("main").model_id == "qwen3.5-9b"


def test_after_the_update_a_machine_with_only_the_4b_keeps_the_4b(started):
    """The 35B was its default but never downloaded; the 4B is there: the chat keeps it, as
    on a tier change, rather than asking for the 9B."""
    _before_the_update(started)
    runtime, chosen = started(None, {"qwen3.5-4b"}, _mac(32))
    assert chosen["main"] == "qwen3.5-4b"
    assert runtime.resolve("main").model_id == "qwen3.5-4b"


def test_after_the_update_the_35b_chosen_while_it_was_recommended_follows_the_9b(started):
    """ "Use it" on the recommended model stores no choice (api/models.py). So an admin who
    picked the 35B while it was recommended, with the 9B on disk too, moves to the 9B."""
    _before_the_update(started, {"main": None})
    runtime, chosen = started(None, {"qwen3.5-35b-a3b", "qwen3.5-9b"}, _mac(48))
    assert chosen["main"] is None
    assert runtime.resolve("main").model_id == "qwen3.5-9b"


# --- the scripts: written by the chat's model, on the chat's server ------------------------------


@pytest.mark.parametrize(
    ("hw", "chat"),
    [
        (_hw(0), "qwen3.5-4b"),  # no video card: minimum
        (_card(8), "qwen3.5-9b"),
        (_card(16), "qwen3.5-9b"),
        (_mac(32), "qwen3.5-9b"),
        (_mac(64), "qwen3.5-35b-a3b"),  # roomy
    ],
)
@pytest.mark.parametrize("mlx_on", [False, True])
def test_on_every_tier_the_chat_model_writes_the_scripts_on_its_own_server(
    machine, hw, chat, mlx_on
):
    runtime = machine(hw, mlx_on)
    assert wiring.role_model(runtime, "code").id == chat
    # Leased as the chat: no second model, and on MLX the chat's build, whose server takes the
    # coder's request as it takes the chat's.
    assert wiring.code_key(runtime) == "main"
    assert runtime.resolve(wiring.code_key(runtime)).format == ("mlx" if mlx_on else "gguf")


def test_the_scripts_follow_the_chat_model_an_admin_chose(card):
    runtime, choose = card
    choose("main", "qwen3.5-4b")
    assert wiring.role_model(runtime, "code").id == "qwen3.5-4b"
    assert wiring.code_key(runtime) == "main"


@pytest.mark.parametrize("coder", ["qwen2.5-coder-7b", "qwen2.5-coder-3b", "qwen3.5-4b"])
def test_a_coding_model_an_admin_chose_loads_beside_the_chat(card, coder):
    """A coder, a restricted one included, or another chat model than the chat's: a model of
    its own, leased under the code role."""
    runtime, choose = card
    choose("code", coder)
    assert wiring.role_model(runtime, "code").id == coder
    assert wiring.code_key(runtime) == "code"
    assert runtime.resolve("code").model_id == coder


def test_a_coder_choice_the_catalog_no_longer_offers_follows_the_chat(card):
    runtime, choose = card
    choose("code", "qwen2.5-coder-99b")
    assert wiring.code_key(runtime) == "main"


@pytest.mark.parametrize(
    ("before", "after"), [("minimum", "recommended"), ("recommended", "comfortable")]
)
def test_a_downloaded_coder_that_was_only_the_default_does_not_become_a_choice(
    started, before, after
):
    """The coder was the default and is on disk. The scripts move to the chat model, which is
    always there; a tier change, which keeps an installed model for a role whose default isn't
    on disk, doesn't keep the old coder for them. Nothing is deleted: Models & memory shows the
    coder as used by nothing, for an admin to remove."""
    on_disk = {"qwen3.5-4b", "qwen3.5-9b", "qwen2.5-coder-1.5b", "qwen2.5-coder-7b"}
    runtime, chosen = started(before, on_disk)
    assert chosen["code"] is None
    assert wiring.code_key(runtime) == "main"
    runtime, chosen = started(after, on_disk)
    assert chosen["code"] is None
    assert wiring.role_model(runtime, "code") == wiring.role_model(runtime, "main")
    assert wiring.code_key(runtime) == "main"


def test_after_the_update_an_admins_coder_stays(started):
    _before_the_update(started, {"code": "qwen2.5-coder-14b"})
    runtime, chosen = started(None, {"qwen3.5-9b", "qwen2.5-coder-14b"}, _mac(32))
    assert chosen["code"] == "qwen2.5-coder-14b"
    assert wiring.code_key(runtime) == "code"
    assert runtime.resolve("code").model_id == "qwen2.5-coder-14b"
