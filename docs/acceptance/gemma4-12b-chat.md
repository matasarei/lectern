# Gemma 4 12B against Qwen3.5-9B, the chat model of comfortable machines that aren't roomy

Gemma 4 12B was measured as the chat model of the comfortable machines that aren't roomy (16
and 24 GB cards, 32 and 48 GB Macs), where Qwen3.5-9B is the default. It was measured for chat
and for the short scripts the chat model writes itself.

**Decision, by the rule below: Gemma 4 12B becomes the chat default there.** It passed 269 of
285 prompts, against 237 for the 9B. It ran a script for every one of the 90 calculations; the
9B answered 16 of them from memory. No set got worse. Its speed and first token stay within the
tier's targets.

This change adds Gemma to the catalog as a chat model to choose, with no default. Making it the
default is a change of its own, and that change needs three things first; see [Before it becomes
the default](#before-it-becomes-the-default). The main one is memory: Gemma's llama-server
reached 22.7 GB here, which the rule didn't weigh: in the 100-turn chat against 10.8 GB for the
9B, and over a whole run against 12.3 GB. Most of Gemma's growth is probably llama.cpp's context
checkpoints in the chat's slots; that part is an estimate, not measured.

## How it was run

MacBook Pro, Apple M4 Max, 48 GB, macOS 27, on 2026-12-29, from 20:07 to 21:20.
- **Code and engine:** the code of #244, so the chat model writes its own scripts and no coding
  model loads, plus a catalog entry for Gemma. llama.cpp b11236, the pinned engine.
- **Server:** a scratch `LECTERN_HOME` and `lectern serve` on its own port. The comfortable tier
  set with `LECTERN_TIER`, default budget, MLX off. Docker Desktop running for the sandbox.
- **Chat model:** the `main` role set explicitly to the model measured; nothing else chosen.
- **Context:** both models ran at 32k with an f16 KV cache, as each run's llama-server command
  line shows.
- **Sampling and thinking:** the chat loop's temperature of 0.6, and thinking off as the loop
  sends it (`enable_thinking: false`). Gemma's chat template reads the same switch. A direct
  check on its llama-server showed no `<|think|>` in the prompt and no reasoning in the reply
  with the switch off, and 247 characters of reasoning with it on.
- **No downloads:** the server had a dead proxy for everything but localhost, so no model could
  be downloaded.

| | Qwen3.5-9B | Gemma 4 12B |
|---|---|---|
| File | unsloth `Qwen3.5-9B-Q4_K_M.gguf`, 5,680,522,464 B | unsloth `gemma-4-12b-it-Q4_K_M.gguf` (revision `fc034cff`), 7,121,861,440 B |
| Kind | dense, hybrid attention | dense; 8 global-attention layers of 48, the rest with a 1,024-token window |
| Licence | Apache-2.0 | Apache-2.0 |

**A run** started on a freshly started server with no model loaded:
- `lectern bench` three times;
- the agent-check sets `calc` (30 prompts), `tools` (34), `long` (one 100-turn chat), `pdf` (15)
  and `translate` (13);
- then `ocr` (2) with cards refused.

`web` was left out: it answers from live pages. Each set was scored by `run_set`, which
`lectern dev agent-check` runs. Each model had three runs, alternating 9B, Gemma, 9B, Gemma, 9B,
Gemma, one at a time. Memory and swap were sampled every second. A guard would have stopped a
run if swap grew by more than 1 GiB (1,024 MiB), and it never fired.

Before the counted runs, smoke runs checked the setup. They are kept and weren't counted. They
showed that b11236 loads Gemma, that its tool calls work through the chat loop (`tools` 34 of
34), that thinking switches off, and that it writes and runs its own scripts (`calc` 30 of 30).

## The rule

Written at 19:43, before the first counted run (20:07). Two changes were made before any
counted run, and none after:
- **19:46**, after a smoke run of the 9B: the bench targets are judged on the median of the
  nine benches. The first bench after a server start pays a one-off start cost: 5.5 s in that
  smoke run, against 1.2 s after it.
- **19:47**: the way a prompt's language is told apart. This only affects what is reported.

For each set, d is Gemma's passes minus the 9B's, over their three runs. N is the set's
prompts times three.

| Set | N | clearly better | equal | worse | much worse |
|---|---|---|---|---|---|
| `calc` | 90 | d ≥ +5 | −4 … +4 | d ≤ −5 | d ≤ −9 |
| `tools` | 102 | d ≥ +6 | −5 … +5 | d ≤ −6 | d ≤ −11 |
| `long` | 3 | d ≥ +3 | −2 … +2 | d ≤ −3 | d ≤ −3 |
| `pdf` | 45 | d ≥ +3 | −2 … +2 | d ≤ −3 | d ≤ −5 |
| `translate` | 39 | d ≥ +3 | −2 … +2 | d ≤ −3 | d ≤ −4 |
| `ocr` | 6 | d ≥ +3 | −2 … +2 | d ≤ −3 | d ≤ −3 |
| sum | 285 | d ≥ +15 | −14 … +14 | d ≤ −15 | — |

Gemma becomes the default only when all of these hold:
1. The sum is clearly better.
2. No set is much worse.
3. Comfort:
   - none of its runs was stopped by the swap guard;
   - the medians of its nine benches meet the comfortable targets: 30 tokens/s or more, and
     5.0 s or less to the first token after a load;
   - its size once loaded, plus the tier's OCR model, fits the smallest card of the tier:
     15.0 GiB less the 0.6 GiB display margin, 14.4 GiB.

Otherwise the 9B stays; when the two are about equal, the smaller 9B stays.

## Results

Prompts passed in runs 1, 2 and 3:

| Set | Prompts | Qwen3.5-9B | Gemma 4 12B | d | |
|---|---|---|---|---|---|
| `calc` | 30 | 24 + 25 + 21 = **70** | 30 + 30 + 30 = **90** | +20 | clearly better |
| `tools` | 34 | 32 + 30 + 33 = **95** | 33 + 34 + 34 = **101** | +6 | clearly better |
| `long` | 1 | 0 + 0 + 0 = **0** | 0 + 0 + 0 = **0** | 0 | equal |
| `pdf` | 15 | 13 + 12 + 12 = **37** | 12 + 12 + 12 = **36** | −1 | equal |
| `translate` | 13 | 9 + 10 + 10 = **29** | 12 + 12 + 12 = **36** | +7 | clearly better |
| `ocr` | 2 | 2 + 2 + 2 = **6** | 2 + 2 + 2 = **6** | 0 | equal |
| sum | 95 | 80 + 79 + 78 = **237** | 89 + 90 + 90 = **269** | **+32** | clearly better |

| | Qwen3.5-9B | Gemma 4 12B |
|---|---|---|
| Chat speed, median of nine benches | 65.7 tokens/s | 43.6 tokens/s (−34%) |
| First token after a load, median of nine | 1.16 s | 1.46 s |
| The same, first bench after a server start | 2.98, 2.98, 2.98 s | 1.52, 1.52, 1.51 s |
| Load (`loading` → `loaded`), first after a start / the rest | 2.79 s / 1.01–1.02 s | 1.26–1.27 s, all nine |
| Size the runtime counts once loaded, 32k | 7.18 GB | 9.36 GB |
| Planner's estimate before the load | 7.07 GB | 33.21 GB (see below) |
| RSS of the chat's llama-server when `calc` began / at the end, runs 1 / 2 / 3 | 7.5 / 11.0, 7.5 / 10.8, 7.5 / 10.9 GB | 9.6 / 16.3, 9.5 / 14.8, 9.5 / 15.1 GB |
| Its peak in `long`, the 100-turn chat, runs 1 / 2 / 3 | 10.8 / 9.7 / 9.7 GB | 22.4 / 22.5 / 22.7 GB |
| Its peak over the whole run, runs 1 / 2 / 3 | 12.3 / 11.7 / 12.0 GB (in `pdf`) | 22.4 / 22.5 / 22.7 GB (in `long`) |
| Lowest free + inactive memory, runs 1 / 2 / 3 | 16.1 / 15.8 / 15.6 GB | 14.4 / 11.9 / 11.7 GB |
| Swap (`vm.swapusage`), start → end of each run | 3,587 → 3,507, 3,507 → 3,475, 3,459 → 3,459 MiB | 3,507 → 3,507, 3,475 → 3,459, 3,459 → 3,435 MiB |
| Time of a whole run | 10.9, 10.2, 9.7 min | 13.8, 13.7, 14.8 min |
| `calc` set alone | 190, 236, 204 s | 322, 309, 327 s |

Swap never rose above its start in any run, and the runtime made no swaps. Gemma's speed fell on
the second and third bench of every run, from about 51 to 38–44 tokens/s. The 9B's fell in runs
2 and 3, from 70.1 to 54.3 and 55.2, but not in run 1 (65.7, 69.0, 68.4). Gemma's medians, 43.6
tokens/s and 1.46 s, meet the targets of 30 tokens/s and 5.0 s.

**By the rule it is clearly better:**
- **Prompts:** +32 of 285, with `calc`, `tools` and `translate` clearly better and none worse.
- **Comfort, as the rule measures it:** no swap stop, and bench within the targets. Loaded, it
  is 9.36 GB (8.72 GiB). With PaddleOCR-VL 1.6 at the planner's 2.13 GiB that makes 10.84 GiB,
  under the 14.4 GiB of the smallest card. PaddleOCR-VL counted 2.11 GB when Gemma had it
  loaded.

### Calculations without a script

|  | Qwen3.5-9B | Gemma 4 12B |
|---|---|---|
| `calc` answered without a successful `code.run`, runs 1 / 2 / 3 | 5 / 3 / 8 = **16** of 90 | 0 / 0 / 0 = **0** of 90 |
| … of those, right anyway | 8 | — |
| Scripts whose output was wrong | 2 (`days-between` 599 days, `workdays` 25 in run 2) | 0 |
| Right script output, answer wrong | 2 (`percent-uah` "855,232 грн" in runs 1 and 3) | 0 |

From memory, the 9B got these wrong:
- the letters e in a sentence, in all three runs (15, 13, 15; there are 19);
- the words in a sentence, in all three runs (16; there are 14);
- the median of 13, 27, 8, 41, 19, 33 (20.5; it is 23);
- 24 August 1991 as a Sunday, in run 3.

Outside `calc` the 9B answered `tools`' `calc-days` from memory once. In run 3 it also wrote
a script for `calc-penalty` that counted 51 days.

### By language

| Set | Language | Qwen3.5-9B | Gemma 4 12B |
|---|---|---|---|
| `calc` | English | 69 / 87 | 87 / 87 |
| | Ukrainian | 1 / 3 | 3 / 3 |
| `tools` | English | 89 / 96 | 95 / 96 |
| | Ukrainian | 3 / 3 | 3 / 3 |
| | Russian | 3 / 3 | 3 / 3 |
| `pdf` | English | 34 / 39 | 30 / 39 |
| | Ukrainian | 3 / 6 | 6 / 6 |
| `translate` | English | 17 / 21 | 21 / 21 |
| | Ukrainian | 11 / 15 | 12 / 15 |
| | Russian | 1 / 3 | 3 / 3 |

A prompt is Ukrainian when its Cyrillic has і, ї, є or ґ, Russian otherwise. `long` and
`ocr` are in English only.

### Who made the mistakes

Every failure is the model's own: no server or sandbox error cost either model a prompt. Two
of the 9B's `tools` failures in run 2, `search-penalty` and `area`, are the chat loop stopping
after 8 model calls without an answer: the model kept searching.

**Qwen3.5-9B, 48 failures:**
- `calc` 20: above.
- `translate` 10: it translated by itself instead of calling `translate`. That was `fr-to-en`
  in all three runs, `uk-to-pl` in all three (once explaining a word instead), `ru-to-en` twice,
  `en-to-ja` and `uk-to-en` once each. In `uk-to-en` it answered in Ukrainian.
- `pdf` 8, none with a PDF saved:
  - It read the agreement and saved nothing: `instalments` in all three runs, `deadline` in
    run 2, `birth-certificate` in run 3.
  - `signatory-uk` in all three runs. In runs 1 and 3 it called only `pdf.edit`, which failed,
    and asked the user for the exact line. In run 2 it called only `chat.pin`, and pinned the
    new signatory as a fact.
- `tools` 7: two loop stops, the landlord's name in Russian spelling ("Сервис"), the due day
  taken from the notes, `trash-draft` refused without a call, `calc-days` from memory, and the
  51-day `calc-penalty`.
- `long` 3.

**Gemma 4 12B, 16 failures:**
- `pdf` 9:
  - It started OCR on the form instead of filling it: `fill-choice` in all three runs and
    `fill-form` once. It said that `form.pdf` "is a scan (no text layer)"; the 9B filled
    the same form in every run.
  - For `instalments` it worked out EUR 416.67 with a script and saved no PDF, in all three runs.
  - For `deadline` it edited the PDF with its own words, "10 working days (by 2026-03-26)".
    The set wants "within 10 working days of". That was in runs 1 and 3.
- `translate` 3: `uk-to-pl`, translated by itself in all three runs.
- `tools` 1: `write-summary` in run 1; it saved the file, but its summary lacked what the set
  checks for.
- `long` 3.

### `long`

Both models failed `long` in every run on "compaction ran": at 32k its turns never fill the
context ([qwen36-chat.md](qwen36-chat.md#long-on-this-tier)).
- **The 9B** quoted clause 3.3 right in run 1. In runs 2 and 3 it read one block, took `#c3`
  for clause 3.3 and said the clause wasn't there.
- **Gemma** quoted the wrong block in run 1. In runs 2 and 3 it read the outline and said the
  file has no clause 3.3. So it is level with the 9B on the set, and not better on the
  quote.

## Before it becomes the default

These are what the decision's own change needs. None of them is done here.

1. **Memory beyond the loaded size.** Both models' llama-servers grew during each run, Gemma's
   much more:
   - Gemma: from 9.5–9.6 GB when `calc` began to 22.4–22.7 GB in the 100-turn chat, which is
     also its peak over the whole run. It ended the runs at 14.8–16.3 GB.
   - The 9B: from 7.5 GB when `calc` began to 9.7–10.8 GB in the 100-turn chat, and
     11.7–12.3 GB at its peak over the whole run, in `pdf`. It ended the runs at 10.8–11.0 GB.
   - For a model with windowed attention llama.cpp keeps context checkpoints, up to 32 per slot
     ("context checkpoints enabled, max = 32"). The largest single checkpoint in run 3's log
     is 320 MiB, at about 9,000 tokens.
   - **Saved, inside `--cache-ram`:** when a slot goes idle, its prompt is saved to the prompt
     cache with its checkpoints. The largest such entry was 2,949 MiB: 4,435 tokens with 8
     checkpoints. That cache is capped at 3,072 MiB, and it was at most 3,046 MiB.
   - **Live, outside `--cache-ram`:** the checkpoints of the conversations in the slots.
     The log gives no running total of these. That they make up most of the rest, about 10.1 GB
     (22.7 GB less 9.36 GB loaded and at most 3.19 GB of cache), is an estimate, not
     measured.
   - The runtime counts only the 9.36 GB.
   - On this 48 GB Mac free and inactive memory went down to 11.7 GB and nothing swapped. On a
     32 GB Mac (34.4 GB) the same 22.7 GB would be 66% of the RAM, just under two thirds.
   - Capping the checkpoints in `runners/llamacpp.py` (`--ctx-checkpoints`), then running the
     sets again with the cap, comes before the default. If the RSS doesn't come down, the 9B's
     comfort is the better deal.
2. **The planner's estimate.** `runtime/gguf_header.py` keeps only the first value of an array,
   and `planner.read_shape` takes every layer as full-context. So it puts Gemma's KV cache at
   24 GiB for 32k with f16, where llama.cpp allocates 1,952 MiB (1.9 GiB), as its log shows:
   - 512 MiB for the 8 global layers, one KV head of 512, 32,768 cells;
   - 1,440 MiB for the 40 windowed layers, 4,608 cells.

   The estimate came out at 33.2 GB before each load, against 9.36 GB loaded. This Mac had room,
   so the runs got 32k with f16. On the tier's smaller machines the planner would cut it:
   - a 16 GB card: 16k with a q8_0 cache;
   - a 24 GB card or a 32 GB Mac: 32k, but q8_0.

   Reading per-layer `head_count_kv` and the sliding window, with tests, fixes that.
3. **The defaults.** Gemma's `defaults: main: [comfortable]` takes over from the 9B's there, and
   the tables in [models.md](../models.md#hardware-tiers) and [choosing-models.md](../choosing-models.md)
   change with it. The roomy machines keep the 35B. No translation scores were measured for
   Gemma, so the Languages page offers each translation model against it as against an
   unmeasured chat model.

Raw outputs, the chats and scripts of every run, the harness and the rule are kept with the
test runs of this job (`w84-gemma4-12b`), not in the repository.
