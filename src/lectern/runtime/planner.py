"""The fit planner: how to load a model into the memory that's left.

Pure functions. The order of tries (docs/models.md, "Fitting a model"): the tier's context
with an f16 KV cache, then a q8_0 KV cache, then shorter contexts (never below 4096). If even
that doesn't fit on the GPU, llama.cpp's `--fit` moves layers to the CPU; the planner only
checks that the result would still be fast enough for chat.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lectern.hardware.tiers import Tier
from lectern.runtime.gguf_header import read_metadata

MIB = 1024**2
GIB = 1024**3
MIN_CTX = 4096
DEFAULT_OVERHEAD = 300 * MIB  # compute buffers etc.; replaced by the measured value later
DISPLAY_MARGIN_MIB = 512  # what llama.cpp's --fit leaves free for the desktop
KV_BYTES_PER_ELEMENT = {"f16": 2.0, "q8_0": 34 / 32}  # q8_0: 32 values + a 2-byte scale
# How llama-server (b11236) sizes a sliding-window cache: Lectern passes no --parallel, so it
# runs 4 slots on one cache, and the window is kept for each of them plus one batch
# (llama_kv_cache_iswa: n_swa * n_seq + n_ubatch cells, never more than the context).
SLOTS = 4
UBATCH = 512
# Context checkpoints llama-server keeps per slot of a sliding-window model, passed to it as
# --ctx-checkpoints (runtime/wiring.py), in place of its default 32. Each is a copy of one
# sequence's window cache, held in RAM beside the model and outside what llama-server logs as
# loaded: with the default, the slot of a 100-turn chat with Gemma 4 12B filled 31 of them
# (9,920 MiB). With 8 a new chat still reuses the system prompt; with 4 it didn't always
# (docs/acceptance/gemma4-12b-chat.md). Those of a slot that goes idle move into --cache-ram.
CTX_CHECKPOINTS = 8
# The header arrays read in full: a value for each layer.
PER_LAYER = (".attention.head_count_kv", ".attention.sliding_window_pattern")
CHAT_SPEED_FLOOR = 8.0  # tokens/s below which chat isn't usable

# Rough memory bandwidth, used only to predict speed when layers spill to the CPU.
GPU_BANDWIDTH = {
    Tier.BELOW_MINIMUM: 0.0,
    Tier.MINIMUM: 150e9,
    Tier.RECOMMENDED: 250e9,
    Tier.COMFORTABLE: 400e9,
}
CPU_BANDWIDTH = 25e9


@dataclass(frozen=True)
class ModelShape:
    layers: int
    kv_layers: int  # layers with a full-context KV cache (fewer in hybrid models)
    kv_heads: int
    key_length: int
    value_length: int
    # Layers that attend to the last `sliding_window` tokens only (Gemma 4): their cache holds
    # the window, not the context. None in most models.
    swa_layers: int = 0
    swa_kv_heads: int = 0
    swa_key_length: int = 0
    swa_value_length: int = 0
    sliding_window: int = 0


@dataclass(frozen=True)
class FitPlan:
    ctx: int
    kv_type: str
    est_bytes: int
    fit_target_mib: int
    coresident: bool  # fits next to the models already loaded
    on_gpu: bool  # False: llama.cpp will spill layers to the CPU
    predicted_tps: float | None  # only when spilling
    # RAM the model's context checkpoints may take as a chat goes on, beyond est_bytes.
    checkpoint_bytes: int = 0


class DoesNotFit(Exception):
    pass


def read_shape(gguf_file: Path) -> ModelShape:
    """Layer and attention sizes from the GGUF header. Where the header gives the KV heads per
    layer and marks the sliding-window layers (Gemma 4), the two kinds are sized apart; a
    group whose layers differ is counted at its largest."""
    values = read_metadata(gguf_file, whole=PER_LAYER)

    def scalar(key: str) -> int | None:
        value = values.get(key)
        return int(value) if isinstance(value, int | float) else None

    arch = str(values["general.architecture"])
    layers = scalar(f"{arch}.block_count") or 0
    heads = scalar(f"{arch}.attention.head_count") or 1
    embedding = scalar(f"{arch}.embedding_length") or 0
    head_dim = embedding // heads if heads else 0
    key_length = scalar(f"{arch}.attention.key_length") or head_dim
    value_length = scalar(f"{arch}.attention.value_length") or head_dim
    kv_heads = _per_layer(values.get(f"{arch}.attention.head_count_kv"), layers, heads)
    window = scalar(f"{arch}.attention.sliding_window") or 0
    pattern = values.get(f"{arch}.attention.sliding_window_pattern")
    # A window without a per-layer pattern: which layers slide is up to llama.cpp's code for
    # the architecture, so every layer is counted as full, as before.
    marked = pattern if window and isinstance(pattern, tuple) else ()
    sliding = [bool(v) for v in marked[:layers]] + [False] * (layers - len(marked))
    full = [h for h, s in zip(kv_heads, sliding, strict=True) if not s]
    swa = [h for h, s in zip(kv_heads, sliding, strict=True) if s]
    interval = scalar(f"{arch}.full_attention_interval")
    return ModelShape(
        layers=layers,
        kv_layers=layers // interval if interval else len(full),
        kv_heads=max(full, default=0),
        key_length=key_length,
        value_length=value_length,
        swa_layers=len(swa),
        swa_kv_heads=max(swa, default=0),
        swa_key_length=(scalar(f"{arch}.attention.key_length_swa") or key_length) if swa else 0,
        swa_value_length=(scalar(f"{arch}.attention.value_length_swa") or value_length)
        if swa
        else 0,
        sliding_window=window if swa else 0,
    )


def _per_layer(value: object, layers: int, default: int) -> list[int]:
    """A per-layer header value as a list of `layers` numbers: an array as it is (padded with
    its last value if short), a single number for every layer."""
    if isinstance(value, tuple):
        numbers = [int(v) for v in value[:layers]]
        return numbers + [numbers[-1]] * (layers - len(numbers))
    return [int(value) if isinstance(value, int | float) and value else default] * layers


def swa_cells(shape: ModelShape, ctx: int) -> int:
    """The cells of a sliding-window cache, as llama-server sizes it (see SLOTS)."""
    return min(ctx, shape.sliding_window * SLOTS + UBATCH) if shape.swa_layers else 0


def kv_bytes(shape: ModelShape, ctx: int, kv_type: str) -> int:
    full = shape.kv_layers * shape.kv_heads * (shape.key_length + shape.value_length) * ctx
    swa = (
        shape.swa_layers
        * shape.swa_kv_heads
        * (shape.swa_key_length + shape.swa_value_length)
        * swa_cells(shape, ctx)
    )
    return int((full + swa) * KV_BYTES_PER_ELEMENT[kv_type])


def checkpoints_bytes(shape: ModelShape, kv_type: str) -> int:
    """What a slot's context checkpoints may hold at most: CTX_CHECKPOINTS copies of one
    sequence's window cache (320 MiB each for Gemma 4 12B with f16). 0 without a window."""
    one = (
        shape.swa_layers
        * shape.swa_kv_heads
        * (shape.swa_key_length + shape.swa_value_length)
        * shape.sliding_window
    )
    return int(CTX_CHECKPOINTS * one * KV_BYTES_PER_ELEMENT[kv_type])


def _candidates(tier_ctx: int) -> list[tuple[int, str]]:
    tries = [(tier_ctx, "f16"), (tier_ctx, "q8_0")]
    ctx = tier_ctx // 2
    while ctx >= MIN_CTX:
        tries.append((ctx, "q8_0"))
        ctx //= 2
    if tier_ctx > MIN_CTX and tries[-1][0] != MIN_CTX:
        tries.append((MIN_CTX, "q8_0"))
    return tries


def predicted_tps(weights: int, gpu_share: float, tier: Tier) -> float:
    """Tokens per second from memory bandwidth: every token reads all weights once."""
    gpu_bw = GPU_BANDWIDTH[tier]
    seconds = (1 - gpu_share) * weights / CPU_BANDWIDTH
    if gpu_share > 0 and gpu_bw > 0:
        seconds += gpu_share * weights / gpu_bw
    return 1 / seconds if seconds > 0 else float("inf")


def plan(
    *,
    weights: int,
    shape: ModelShape,
    tier: Tier,
    tier_ctx: int,
    budget: int,
    resident: int,
    unified: bool,
    overhead: int = DEFAULT_OVERHEAD,
    chat: bool = False,
    spare: int | None = None,
) -> FitPlan:
    """Choose context and KV type. `budget` is what models may use in total, `resident` what the
    already-loaded models hold. On a GPU that shares system RAM, `spare` is the RAM models may
    have right now, the loaded ones' included: the smaller of the two is what fits. Where the
    memory is the computer's own (`unified`, or a GPU sharing system RAM: `spare` given), a
    sliding-window model's context checkpoints must fit too, as they grow in the same RAM; on
    a video card they are in the PC's RAM, and only the plan's checkpoint_bytes says so. Raises
    DoesNotFit when only a CPU spill is left and chat would fall below the speed floor, or when
    even the smallest context is over `spare`, since a spill stays in the same RAM."""

    def fit_target(res: int) -> int:
        # Discrete GPUs report free memory after other processes' allocations; Apple's unified
        # memory doesn't, so there the other models must be kept out explicitly.
        return DISPLAY_MARGIN_MIB + (res // MIB if unified else 0)

    tries = _candidates(tier_ctx)
    # Sharing the GPU may cost a q8_0 KV cache, never context: a shorter context is only for a
    # model that has the GPU to itself. Otherwise the supervisor swaps.
    passes = [(resident, tries[:2]), (0, tries)] if resident > 0 else [(0, tries)]
    limit = budget if spare is None else min(budget, spare)
    in_ram = unified or spare is not None  # where the checkpoints grow in the same memory
    for res, options in passes:
        free = limit - res
        for ctx, kv_type in options:
            est = weights + kv_bytes(shape, ctx, kv_type) + overhead
            checkpoints = checkpoints_bytes(shape, kv_type)
            if est + (checkpoints if in_ram else 0) <= free:
                return FitPlan(ctx, kv_type, est, fit_target(res), res > 0, True, None, checkpoints)

    # Not even alone on the GPU: llama.cpp will spill layers to the CPU at the smallest context.
    ctx, kv_type = tries[-1]
    est = weights + kv_bytes(shape, ctx, kv_type) + overhead
    if spare is not None and est > spare:
        raise DoesNotFit(
            f"This model needs about {est / GIB:.1f} GB and only {max(spare, 0) / GIB:.1f} GB of "
            "RAM can be spared. This GPU shares system RAM: close some apps to free memory, "
            "then try again."
        )
    gpu_share = max(0.0, min(1.0, budget / est)) if budget > 0 else 0.0
    tps = predicted_tps(weights, gpu_share, tier)
    if chat and tps < CHAT_SPEED_FLOOR:
        advice = "" if spare is not None else " Choose a smaller model."
        raise DoesNotFit(
            f"Only {gpu_share:.0%} of the model fits on the GPU; chat would run at about "
            f"{tps:.1f} tokens/s, below {CHAT_SPEED_FLOOR:.0f}.{advice}"
        )
    # Here too when only a sliding-window model's checkpoints were over: on the GPU, alone.
    on_gpu = est <= limit
    return FitPlan(
        ctx, kv_type, est, fit_target(0), False, on_gpu, tps, checkpoints_bytes(shape, kv_type)
    )
