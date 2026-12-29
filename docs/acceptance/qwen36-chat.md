# Qwen3.6-35B-A3B against Qwen3.5-35B-A3B, then the comfortable tier's chat model

Qwen3.6-35B-A3B was measured as a replacement for Qwen3.5-35B-A3B, at the time the comfortable
tier's `main` model (since then the 9B is, and the 35B only on roomy machines: 32 GB cards,
64 GB Macs). **It isn't adopted**: on the chat's own checks it uses its tools less. It works
out sums in its head and translates by itself instead of calling `translate`. The catalog is
unchanged.

## How it was run

MacBook Pro, Apple M4 Max, 48 GB, macOS 27, on 2026-12-29. llama.cpp b11236, a scratch
`LECTERN_HOME` and `lectern serve` on its own port, the comfortable tier (detected), a
32k context, llama.cpp (MLX off). Docker Desktop was running for the sandbox. One model at a
time; the other's weights weren't loaded.

| | Qwen3.5-35B-A3B | Qwen3.6-35B-A3B |
|---|---|---|
| File | unsloth `Qwen3.5-35B-A3B-Q4_K_M.gguf`, 22,016,023,168 B | unsloth `Qwen3.6-35B-A3B-UD-Q4_K_M.gguf` (revision `a483e9e6`), 22,134,528,992 B; unsloth publishes this one only as a UD quant |
| Licence | Apache-2.0 | Apache-2.0 |

Every other role was at its comfortable default except `code`, which was set to
Qwen2.5-Coder-1.5B for both models. With the default Coder-14B loaded beside the 35B,
the first attempt took swap to a peak of 7.7 GB and free memory to 12%. That attempt was
stopped and its results thrown away.

**Downloads and memory differed between the two models:**
- **Downloads ran during both of Qwen3.5's runs** (02:41–03:07) and during none of Qwen3.6's
  (06:08–06:19). One was Qwen3.6's own 22 GB file (02:07–05:05). The other was a set of test
  models another job downloaded, until 04:20. If that had any effect, it was against Qwen3.5.
- **Qwen3.6 was loaded with less memory free:** 21.9 GB free and inactive, against 24.0 GB for
  Qwen3.5's first run.
  - This job had set itself a line of 23 GB, and it refused the load twice, at 05:05 and 05:06.
  - In the hour that followed, available memory stayed between 20.0 and 22.3 GB.
  - A watchdog then replaced the line. It would have stopped the runs and unloaded the model if
    swap grew by more than 1 GB, and it never fired.

Each model ran the whole suite twice:
- `lectern bench`, three times;
- `lectern dev agent-check --set` `calc`, `tools`, `long`, `pdf` and `translate`;
- `--set ocr --no-allow-cards`.

`web` was left out: it answers from live pages, so the two models wouldn't see the same input.
Memory was sampled every second (`ps` RSS of each llama-server, `vm_stat`, swap).

**The rule:** Qwen3.6 goes in only if nothing gets worse.
- Every set: Qwen3.6's sum over its two runs is at least Qwen3.5's.
- Speed: no more than 10% lower.
- First token after a load: no more than 10% slower.
- Peak memory: no more than 0.5 GB higher.
- Swap: grows by less than 1 GB during the runs.

**When it was set:** the rule was written before the first run, then amended twice after Qwen3.5
runs. It was fixed before any Qwen3.6 run, which began at 06:08.
- **Amended at about 02:11**, after the discarded first attempt: the code role went to the 1.5B,
  `calc` came back in, and the swap limit became growth during the runs rather than swap in use.
  Swap stood at 7.3 GB after that attempt's models were unloaded.
- **Amended between 03:01:35 and 03:01:48**, after Qwen3.5's first full run ended and before its
  second began: two runs per model, decided on their sums. Until then a single run decided, with
  one more run for a set that came out one or two prompts lower. One run moves by a few prompts
  at the chat's temperature of 0.6: Qwen3.5's `calc` gave 18, then 21.

## Results

Prompts passed, run 1 + run 2:

| Set | Prompts | Qwen3.5 | Qwen3.6 | |
|---|---|---|---|---|
| `calc` | 23 | 18 + 21 = **39** | 17 + 13 = **30** | worse |
| `tools` | 34 | 31 + 32 = **63** | 32 + 30 = **62** | worse |
| `translate` | 13 | 13 + 13 = **26** | 9 + 9 = **18** | worse |
| `pdf` | 15 | 12 + 14 = **26** | 15 + 13 = **28** | better |
| `ocr` | 2 | 1 + 2 = **3** | 2 + 2 = **4** | better |
| `long` | 1 | 0 + 0 | 0 + 0 | level: neither passes |

| | Qwen3.5 | Qwen3.6 |
|---|---|---|
| Chat speed, median of the six bench runs | 89.9 tokens/s | 89.7 tokens/s |
| First token after a load, median of six | 1.87 s | 2.13 s (+14%) |
| Peak RSS of the chat's llama-server, run 1 / run 2 | 24.2 / 26.7 GB | 24.7 / 26.8 GB |
| Lowest free + inactive memory | 3.9 GB | 3.3 GB |
| Swap, start → end of the runs (highest) | 2.90 → 2.82 GB (3.14 GB) | 2.45 → 2.42 GB (2.45 GB) |

The speed was the same. Neither model's runs left more in swap than they started with.
Qwen3.5's run 1 rose to 3.14 GB, 0.23 GB above its start, and came back down; Qwen3.6's runs
never went above their start. Each model's first load from disk
was slower than the median: 10.4 s for Qwen3.5 and 4.7 s for Qwen3.6.

**By the rule it is worse:** in `calc`, `tools` and `translate`, and in the first token after a
load.

### What Qwen3.6 got wrong

- **Calculations without `code.run`:** it used `code.run` on 17 and 15 of the 23 prompts,
  against 19 and 21 for Qwen3.5. Its answers were right in 22 and 16 of the 23 (Qwen3.5: 22
  and 23). Among the wrong ones, from memory:
  - the median of 13, 27, 8, 41, 19, 33 as 22, then as 20 (it is 23);
  - 24 August 1991 as a Sunday in run 2 (it was a Saturday, as run 1 said).
- **Translating by itself:** in both runs it answered `uk-to-en`, `ru-to-en`, `uk-to-pl` and
  `fr-to-en` with a correct translation of its own. It didn't call `translate`, which is what
  the set checks. Qwen3.5 called it every time.
- **Better at PDFs:** 15 of 15 in one run. Its misses, both in run 2:
  - a signatory change it answered without saving a PDF;
  - a fee change whose saved PDF didn't have the new total, "fee is EUR 1,325.00".

### `long` on this tier

`long` fails for both models on "compaction ran". The set was written for the minimum tier's
8k context ([m1c.md](m1c.md)); at 32k its 99 short turns never fill the context.
- **Quoted clause 3.3 as expected:** Qwen3.5's run 1 and both of Qwen3.6's runs. They failed only
  because compaction never ran.
- **Qwen3.5's run 2 failed on the answer too:** it read only the outline, said the file had no
  block labelled `#c3.3`, and quoted nothing (right tools 0/1, right answer 0/1).

### The default code model beside the 35B

The comfortable defaults load Qwen3.5-35B-A3B (24–27 GB resident) beside Qwen2.5-Coder-14B
(9 GB). On this 48 GB Mac, with Docker Desktop and the usual apps open, the first attempt
had about 20 GB free and inactive before the load, and swapped heavily. Nothing was changed
for this here; it is written down for the tier.
