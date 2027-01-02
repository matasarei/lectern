from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
from gguf import GGUFWriter

from lectern.hardware.tiers import Tier
from lectern.runtime.planner import (
    CHAT_SPEED_FLOOR,
    CTX_CHECKPOINTS,
    DEFAULT_OVERHEAD,
    DISPLAY_MARGIN_MIB,
    MIN_CTX,
    DoesNotFit,
    ModelShape,
    checkpoints_bytes,
    kv_bytes,
    plan,
    predicted_tps,
    read_shape,
    swa_cells,
)

MIB = 1024**2
GIB = 1024**3

# Qwen3.5-4B, from its GGUF header: 32 layers, full attention every 4th, 4 KV heads of 256.
QWEN35_4B = ModelShape(layers=32, kv_layers=8, kv_heads=4, key_length=256, value_length=256)
QWEN35_4B_WEIGHTS = 2_740_937_888
# A dense 9B-class model: 36 layers, 8 KV heads of 128.
DENSE_9B = ModelShape(layers=36, kv_layers=36, kv_heads=8, key_length=128, value_length=128)
DENSE_9B_WEIGHTS = 5_680_000_000
# Gemma 4 12B, from its GGUF header: 48 layers; every 6th attends to the whole context with one
# KV head of 512, the other 40 to the last 1,024 tokens with 8 KV heads of 256.
GEMMA4_12B = ModelShape(
    layers=48, kv_layers=8, kv_heads=1, key_length=512, value_length=512,
    swa_layers=40, swa_kv_heads=8, swa_key_length=256, swa_value_length=256, sliding_window=1024,
)  # fmt: skip
GEMMA4_12B_WEIGHTS = 7_121_861_440


def test_kv_matches_what_llama_cpp_allocated():
    # The real b11236 log for Qwen3.5-4B at -c 8192 -ctk/-ctv q8_0: "KV buffer size = 136.00 MiB".
    assert kv_bytes(QWEN35_4B, 8192, "q8_0") == 136 * MIB


def test_kv_f16_is_the_plain_formula():
    assert kv_bytes(DENSE_9B, 16384, "f16") == 36 * 8 * (128 + 128) * 16384 * 2


def _write_gguf(path, arch, **ints):
    writer = GGUFWriter(str(path), arch)
    for key, value in ints.items():
        writer.add_uint32(f"{arch}.{key}", value)
    writer.add_tensor("dummy", np.zeros(4, dtype=np.float32))
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()


def test_read_shape_of_a_hybrid_model(tmp_path):
    f = tmp_path / "hybrid.gguf"
    _write_gguf(
        f,
        "qwen35",
        **{
            "block_count": 32,
            "attention.head_count": 16,
            "attention.head_count_kv": 4,
            "attention.key_length": 256,
            "attention.value_length": 256,
            "embedding_length": 2560,
            "full_attention_interval": 4,
        },
    )
    assert read_shape(f) == QWEN35_4B


def test_read_shape_of_a_dense_model_without_key_length(tmp_path):
    f = tmp_path / "dense.gguf"
    _write_gguf(
        f,
        "llama",
        **{
            "block_count": 36,
            "attention.head_count": 32,
            "attention.head_count_kv": 8,
            "embedding_length": 4096,
        },
    )
    assert read_shape(f) == DENSE_9B


REAL_GGUF = os.environ.get("LECTERN_TEST_GGUF")


@pytest.mark.gpu
@pytest.mark.skipif(not REAL_GGUF, reason="needs a real GGUF")
def test_read_shape_of_the_real_file():
    shape = read_shape(Path(REAL_GGUF))
    assert shape.layers > 0 and shape.kv_layers > 0


def _plan(**overrides):
    args = dict(
        weights=DENSE_9B_WEIGHTS,
        shape=DENSE_9B,
        tier=Tier.RECOMMENDED,
        tier_ctx=16384,
        budget=int(7.4 * GIB),
        resident=0,
        unified=False,
    )
    return plan(**{**args, **overrides})


def test_fits_with_the_tiers_context_and_f16_when_there_is_room():
    p = _plan(budget=40 * GIB)
    assert (p.ctx, p.kv_type, p.on_gpu, p.coresident) == (16384, "f16", True, False)
    assert p.est_bytes == DENSE_9B_WEIGHTS + kv_bytes(DENSE_9B, 16384, "f16") + DEFAULT_OVERHEAD


def test_then_q8_kv_before_shrinking_the_context():
    f16 = DENSE_9B_WEIGHTS + kv_bytes(DENSE_9B, 16384, "f16") + DEFAULT_OVERHEAD
    p = _plan(budget=f16 - 1)
    assert (p.ctx, p.kv_type) == (16384, "q8_0")


def test_then_a_shorter_context_but_never_below_4096():
    at_4k = DENSE_9B_WEIGHTS + kv_bytes(DENSE_9B, MIN_CTX, "q8_0") + DEFAULT_OVERHEAD
    p = _plan(budget=at_4k)
    assert (p.ctx, p.kv_type, p.on_gpu) == (MIN_CTX, "q8_0", True)


def test_next_to_a_resident_model_when_both_fit():
    p = _plan(budget=40 * GIB, resident=1 * GIB)
    assert p.coresident and p.on_gpu


def test_needs_the_gpu_to_itself_when_both_dont_fit():
    alone = DENSE_9B_WEIGHTS + kv_bytes(DENSE_9B, 16384, "f16") + DEFAULT_OVERHEAD
    p = _plan(budget=alone, resident=2 * GIB)  # even q8_0 KV can't make room for 2 GiB
    assert not p.coresident and p.on_gpu and (p.ctx, p.kv_type) == (16384, "f16")


def test_spills_to_cpu_when_it_cannot_fit_alone_if_still_fast_enough():
    p = _plan(budget=int(5 * GIB), chat=True)
    assert not p.on_gpu and p.ctx == MIN_CTX
    assert p.predicted_tps is not None and p.predicted_tps >= CHAT_SPEED_FLOOR


def test_refuses_chat_below_the_speed_floor():
    with pytest.raises(DoesNotFit, match="tokens/s"):
        _plan(weights=20 * GIB, budget=2 * GIB, chat=True)


def test_background_jobs_may_run_slowly():
    p = _plan(weights=20 * GIB, budget=2 * GIB, chat=False)
    assert not p.on_gpu and p.predicted_tps < CHAT_SPEED_FLOOR


def test_short_of_spare_ram_a_shared_gpu_takes_a_shorter_context():
    roomy = _plan(weights=3 * GIB, budget=8 * GIB, tier_ctx=65536)
    short = _plan(weights=3 * GIB, budget=8 * GIB, tier_ctx=65536, spare=roomy.est_bytes - 1)
    assert short.ctx < roomy.ctx and short.est_bytes <= roomy.est_bytes - 1 and short.on_gpu


@pytest.mark.parametrize("chat", [True, False])
def test_a_model_over_what_can_be_spared_is_refused_for_every_role(chat):
    """Spilling layers to the CPU saves nothing here: they're in the same RAM."""
    with pytest.raises(DoesNotFit) as refused:
        _plan(weights=6 * GIB, budget=8 * GIB, spare=int(4.2 * GIB), chat=chat)
    message = str(refused.value)
    assert "4.2 GB" in message and "shares system RAM" in message and "close some apps" in message
    assert "6." in message  # what it needs, in the same units
    assert "smaller" not in message


def test_nothing_to_spare_doesnt_read_as_a_negative_amount():
    with pytest.raises(DoesNotFit, match="only 0.0 GB of RAM"):
        _plan(weights=6 * GIB, budget=8 * GIB, spare=-1 * GIB)


def test_over_the_gpus_share_but_within_what_can_be_spared_it_spills_as_before():
    p = _plan(weights=6 * GIB, budget=4 * GIB, spare=12 * GIB)
    assert not p.on_gpu and p.predicted_tps is not None


def test_a_shared_gpus_chat_too_slow_to_use_isnt_told_to_choose_a_smaller_model():
    """Decided in #151: this GPU is the exception, and the person's model isn't the problem."""
    with pytest.raises(DoesNotFit, match="tokens/s") as refused:
        _plan(weights=20 * GIB, budget=2 * GIB, spare=40 * GIB, chat=True)
    assert "smaller" not in str(refused.value)


def test_without_a_figure_for_spare_ram_nothing_changes():
    assert _plan(weights=3 * GIB, budget=8 * GIB) == _plan(
        weights=3 * GIB, budget=8 * GIB, spare=None
    )


def test_fit_target_keeps_other_models_out_only_on_unified_memory():
    discrete = _plan(budget=40 * GIB, resident=2 * GIB, unified=False)
    unified = _plan(budget=40 * GIB, resident=2 * GIB, unified=True)
    assert discrete.fit_target_mib == DISPLAY_MARGIN_MIB
    assert unified.fit_target_mib == DISPLAY_MARGIN_MIB + 2048


def test_minimum_tier_chat_model_fits_a_4gb_card():
    # A 4 GB card leaves 3.4 GiB after the display margin.
    p = plan(
        weights=QWEN35_4B_WEIGHTS,
        shape=QWEN35_4B,
        tier=Tier.MINIMUM,
        tier_ctx=8192,
        budget=int(3.4 * GIB),
        resident=0,
        unified=False,
        chat=True,
    )
    assert p.on_gpu and p.ctx == 8192


def test_cpu_only_prediction_uses_cpu_bandwidth():
    assert predicted_tps(5 * 10**9, 0.0, Tier.BELOW_MINIMUM) == pytest.approx(5.0)


def test_sharing_may_cost_q8_kv_but_never_context():
    alone_f16 = DENSE_9B_WEIGHTS + kv_bytes(DENSE_9B, 16384, "f16") + DEFAULT_OVERHEAD
    alone_q8 = DENSE_9B_WEIGHTS + kv_bytes(DENSE_9B, 16384, "q8_0") + DEFAULT_OVERHEAD
    shared = _plan(budget=alone_q8 + GIB, resident=GIB)
    assert (shared.coresident, shared.ctx, shared.kv_type) == (True, 16384, "q8_0")
    assert alone_f16 > alone_q8


def test_the_reader_and_the_9b_dont_share_an_8gb_card():
    """With its projector counted, PaddleOCR-VL holds 1.7 GiB of an RTX 4060, not 0.9: too
    much for the estimate of Qwen3.5 9B beside it."""

    def beside(resident: int) -> bool:
        return plan(
            weights=5_680_522_464,
            shape=QWEN35_4B,  # the 9B's KV cache is the same size
            tier=Tier.RECOMMENDED,
            tier_ctx=16384,
            budget=8188 * MIB - int(0.6 * GIB),
            resident=resident,
            unified=False,
        ).coresident

    assert beside(897 * MIB)  # the reader without its projector's weights
    assert not beside(1738 * MIB)


def test_a_sliding_window_model_is_sized_as_llama_cpp_allocated():
    # b11236's log for Gemma 4 12B at -c 32768 f16: "512.00 MiB (32768 cells, 8 layers)" and
    # "1440.00 MiB (4608 cells, 40 layers)": the window for each of 4 slots, plus a batch.
    assert swa_cells(GEMMA4_12B, 32768) == 4608
    assert kv_bytes(GEMMA4_12B, 32768, "f16") == (512 + 1440) * MIB


def test_a_window_never_holds_more_than_the_context():
    assert swa_cells(GEMMA4_12B, 4096) == 4096
    assert kv_bytes(GEMMA4_12B, 4096, "f16") == (8 * 1 * 1024 + 40 * 8 * 512) * 4096 * 2


def test_a_model_without_a_window_has_no_windowed_cache():
    assert swa_cells(DENSE_9B, 32768) == 0
    assert kv_bytes(DENSE_9B, 16384, "f16") == 36 * 8 * (128 + 128) * 16384 * 2


def test_gemmas_estimate_is_within_a_tenth_of_what_it_loaded():
    # Loaded at 32k f16 on a 48 GB Mac: 9,359,285,288 bytes, as the runtime read it from
    # llama-server's log. Read as 48 full-context layers it was put at 33.2 GB.
    p = _plan(weights=GEMMA4_12B_WEIGHTS, shape=GEMMA4_12B, tier=Tier.COMFORTABLE,
              tier_ctx=32768, budget=36 * GIB, unified=True)  # fmt: skip
    assert (p.ctx, p.kv_type) == (32768, "f16")
    assert abs(p.est_bytes - 9_359_285_288) / 9_359_285_288 < 0.10


def test_gemma_gets_its_whole_context_on_the_tiers_smallest_card():
    # A 16 GB card's budget. Read as 48 full-context layers it was cut to 16k with q8_0 here.
    p = _plan(weights=GEMMA4_12B_WEIGHTS, shape=GEMMA4_12B, tier=Tier.COMFORTABLE,
              tier_ctx=32768, budget=int(14.4 * GIB))  # fmt: skip
    assert (p.ctx, p.kv_type, p.on_gpu) == (32768, "f16", True)
    assert p.est_bytes == GEMMA4_12B_WEIGHTS + (512 + 1440) * MIB + DEFAULT_OVERHEAD


def _write_sliding(path, *, pattern=True, window=1024):
    writer = GGUFWriter(str(path), "gemma4")
    writer.add_uint32("gemma4.block_count", 48)
    writer.add_uint32("gemma4.embedding_length", 3840)
    writer.add_uint32("gemma4.attention.head_count", 16)
    full = [i % 6 == 5 for i in range(48)]
    writer.add_array("gemma4.attention.head_count_kv", [1 if f else 8 for f in full])
    writer.add_uint32("gemma4.attention.key_length", 512)
    writer.add_uint32("gemma4.attention.value_length", 512)
    writer.add_uint32("gemma4.attention.key_length_swa", 256)
    writer.add_uint32("gemma4.attention.value_length_swa", 256)
    if window:
        writer.add_uint32("gemma4.attention.sliding_window", window)
    if pattern:
        writer.add_array("gemma4.attention.sliding_window_pattern", [not f for f in full])
    writer.add_tensor("dummy", np.zeros(4, dtype=np.float32))
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()
    return path


def test_read_shape_of_a_sliding_window_model(tmp_path):
    assert read_shape(_write_sliding(tmp_path / "gemma.gguf")) == GEMMA4_12B


def test_without_a_pattern_every_layer_is_counted_as_full(tmp_path):
    # Which layers slide is then up to llama.cpp's code for the architecture: the planner
    # counts too much rather than too little. Every layer at its largest: 8 heads of 512.
    shape = read_shape(_write_sliding(tmp_path / "gemma.gguf", pattern=False))
    assert (shape.kv_layers, shape.kv_heads, shape.swa_layers) == (48, 8, 0)


def test_a_pattern_without_a_window_is_not_a_sliding_window(tmp_path):
    shape = read_shape(_write_sliding(tmp_path / "gemma.gguf", window=0))
    assert (shape.kv_layers, shape.kv_heads, shape.swa_layers) == (48, 8, 0)


def test_a_sliding_window_models_checkpoints_are_8_copies_of_its_window():
    # b11236's log: "created context checkpoint ... size = 320.013 MiB"; Lectern passes 8.
    assert CTX_CHECKPOINTS == 8
    assert checkpoints_bytes(GEMMA4_12B, "f16") == 8 * 320 * MIB
    assert checkpoints_bytes(GEMMA4_12B, "q8_0") == 8 * 170 * MIB
    assert checkpoints_bytes(DENSE_9B, "f16") == 0
    assert checkpoints_bytes(QWEN35_4B, "f16") == 0


def _gemma_on_a_32gb_mac(**overrides):
    # Its budget: 2/3 of 32 GiB.
    args = dict(weights=GEMMA4_12B_WEIGHTS, shape=GEMMA4_12B, tier=Tier.COMFORTABLE,
                tier_ctx=32768, budget=int(32 * GIB * 2 / 3), unified=True)  # fmt: skip
    return _plan(**{**args, **overrides})


def test_on_a_mac_the_checkpoints_must_fit_too():
    p = _gemma_on_a_32gb_mac()
    assert (p.ctx, p.kv_type, p.on_gpu) == (32768, "f16", True)
    assert p.checkpoint_bytes == int(2.5 * GIB)
    # Beside 12 GiB already loaded: q8_0, which makes the checkpoints smaller too (1.3 GiB).
    assert (_gemma_on_a_32gb_mac(resident=12 * GIB).kv_type,
            _gemma_on_a_32gb_mac(resident=12 * GIB).coresident) == ("q8_0", True)  # fmt: skip
    # Beside 12.3 GiB, Gemma and its checkpoints don't fit: a swap. Without them they would.
    assert not _gemma_on_a_32gb_mac(resident=int(12.3 * GIB)).coresident
    assert _gemma_on_a_32gb_mac(resident=int(12.3 * GIB), unified=False).coresident


def test_on_a_gpu_sharing_the_ram_the_checkpoints_must_fit_too():
    # An integrated GPU: not unified memory as the runtime counts it, but the same RAM.
    shared = _gemma_on_a_32gb_mac(unified=False, spare=int(21.33 * GIB),
                                  resident=int(12.3 * GIB))  # fmt: skip
    assert not shared.coresident


def test_on_a_video_card_the_checkpoints_dont_count_against_it():
    p = _plan(weights=GEMMA4_12B_WEIGHTS, shape=GEMMA4_12B, tier=Tier.COMFORTABLE,
              tier_ctx=32768, budget=int(14.4 * GIB), resident=int(4.9 * GIB))  # fmt: skip
    assert p.coresident and p.checkpoint_bytes == int(2.5 * GIB)


def test_a_16gb_mac_runs_gemma_at_4k_with_q8_0():
    # Not listed for the tier, but it can be chosen. At 4k with f16 it and its checkpoints
    # are 0.07 GiB over the budget: q8_0, both smaller.
    p = _plan(weights=GEMMA4_12B_WEIGHTS, shape=GEMMA4_12B, tier=Tier.RECOMMENDED,
              tier_ctx=4096, budget=int(16 * GIB * 2 / 3), unified=True)  # fmt: skip
    assert (p.ctx, p.kv_type, p.on_gpu) == (4096, "q8_0", True)


def test_a_model_without_a_window_plans_as_on_a_card_on_a_mac():
    for resident in (0, 2 * GIB):
        mac, card = _plan(unified=True, resident=resident), _plan(resident=resident)
        assert (mac.ctx, mac.kv_type, mac.est_bytes, mac.coresident, mac.checkpoint_bytes) == (
            card.ctx,
            card.kv_type,
            card.est_bytes,
            card.coresident,
            0,
        )
