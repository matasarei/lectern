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
9B, and over a whole run against 12.3 GB. That most of Gemma's growth is llama.cpp's context
checkpoints was measured after this. They are capped at 8 now, which brought a long chat's peak
down to 11.7 GB (see [Memory in long chats](#memory-in-long-chats)).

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

These are what the decision's own change needs. The first two are done since.

1. **Memory beyond the loaded size.** Both models' llama-servers grew during each run, Gemma's
   much more:
   - Gemma: from 9.5–9.6 GB when `calc` began to 22.4–22.7 GB in the 100-turn chat, which is
     also its peak over the whole run. It ended the runs at 14.8–16.3 GB.
   - The 9B: from 7.5 GB when `calc` began to 9.7–10.8 GB in the 100-turn chat, and
     11.7–12.3 GB at its peak over the whole run, in `pdf`. It ended the runs at 10.8–11.0 GB.
   - The runtime counts only the 9.36 GB loaded.
   - On this 48 GB Mac free and inactive memory went down to 11.7 GB and nothing swapped. On a
     32 GB Mac (34.4 GB) the same 22.7 GB would be 66% of the RAM, just under two thirds.

   Done since: the growth is llama.cpp's context checkpoints. They are capped at 8 for a model
   with sliding-window layers, and the runtime holds room for them. On the final code the
   long chat peaked at 11.66 GB. See [Memory in long chats](#memory-in-long-chats).
2. **The planner's estimate.** Done: it put Gemma at 33.2 GB for 32k with f16, and now at
   9.48 GB, against 9.36 GB loaded. See [The planner's estimate](#the-planners-estimate).
3. **The defaults.** Gemma's `defaults: main: [comfortable]` takes over from the 9B's there, and
   the tables in [models.md](../models.md#hardware-tiers) and [choosing-models.md](../choosing-models.md)
   change with it. The roomy machines keep the 35B. No translation scores were measured for
   Gemma, so the Languages page offers each translation model against it as against an
   unmeasured chat model.

Raw outputs, the chats and scripts of every run, the harness and the rule are kept with the
test runs of this job (`w84-gemma4-12b`), not in the repository.

## Memory in long chats

Measured after the runs above, on the same Mac, on 2026-12-29 (the cause and the first rule)
and 2026-12-30 (the second rule and the check on the final code). The same engine, 32k with
f16 and `--cache-ram 3072`. The rules were written before their runs, and the raw files, scripts
and rules are kept with the test runs (`w86-gemma4-memory`), not in the repository.

**A run** was a fresh server, the `long` set (99 filler turns and the quote, in chat A), then a
probe in the same server:
- two follow-ups in A ("follow-up");
- a new chat B with one message ("new chat"), then 9 more turns in B;
- A, B, A, B, one message each ("switch").

The times are to the first token the chat's stream shows. The peak is the highest RSS of the
chat's llama-server, sampled every second. GB here are 10^9 bytes, MiB 2^20. A cap is
llama-server's `--ctx-checkpoints`; with none it keeps 32 per slot.

### The cause

A context checkpoint is llama-server's copy of a sequence's sliding-window cache, so that a
prompt need not be read again: 320 MiB each for Gemma at 32k with f16. Peaks and llama-server's
own log, two runs per cap; every run started at 9.40–9.41 GB:

| cap | peak, GB (measured) | at the high point, from the log: checkpoints + prompt cache, MiB | start + those, against the peak |
|---|---|---|---|
| none (32) | 19.91 / 19.95 | 7,040 + 3,029 / 7,040 + 3,060 | +0% / +0% |
| 0 | 11.41 / 11.49 | 0 + 1,877 / 0 + 1,950 | −0% / −0% |
| 1 | 12.76 / 12.81 | 320 + 2,382 / 320 + 2,441 | −4% / −4% |
| 2 | 12.95 / 12.97 | 640 + 2,234 / 640 + 2,262 | −4% / −4% |
| 4 | 13.11 / 13.13 | 1,280 + 1,760 / 1,280 + 1,769 | −4% / −4% |
| 8 | 15.13 / 15.13 | 2,240 + 2,723 / 2,240 + 2,726 | −3% / −3% |

So the growth is the checkpoints and the prompt cache: the start plus the two is within 4% of
every peak, and cap 0 takes 8.5 GB of the default's 10.5 GB of growth away. Without a cap, the
100-turn chat's slot held 31 checkpoints (9,920 MiB) in all four default runs, while the prompt
cache was empty ("cache state: 0 prompts, 0.000 MiB"). Its saved state
would have been 10,384 MiB, over the 3,072 MiB of `--cache-ram`, so llama-server didn't keep it.
The table's high point came later, in the probe's 10-turn chat B: 22 checkpoints (7,040 MiB)
beside a prompt cache of up to 3 GiB. An earlier version of this page gave those 22 as the long
chat's.

### The cost, and the choice

Medians over two runs per cap (P: peak; F, N, S: follow-up, new chat and switch, in seconds):

| cap | P, GB | F | N | S |
|---|---|---|---|---|
| none (32) | 19.93 | 8.99 | 2.23 | 7.59 |
| 0 | 11.45 | 13.21 | 11.39 | 15.20 |
| 1 | 12.79 | 15.08 | 11.19 | 15.07 |
| 2 | 12.96 | 16.24 | 12.78 | 16.24 |
| 4 | 13.12 | 12.61 | 2.71 | 10.45 |
| 8 | 15.13 | 11.66 | 2.70 | 10.63 |

- **Caps 0 to 2** lose the new chat's prefix: B's first message read the 3,988-token system
  prompt again, 11–13 s against 2.2 s.
- **The first rule** let a cap through at 1.25 times the default's F, N and S plus 0.3 s. Caps 4
  and 8 were over on F and S, so no cap. A download was running on the Mac meanwhile, and the
  second run of most caps was slower than the first.
- **The second rule** compared cap 4 with the default only: four runs, alternating, nothing
  downloading. It allowed 1.25 times N plus 0.3 s, and 1.5 times F and S plus 0.3 s, since about
  7 GB less matters more for a stable app than a few seconds:

  | | P, GB | F | N | S |
  |---|---|---|---|---|
  | none (32) | 20.02 (20.20, 19.85) | 11.94 | 2.27 | 10.26 |
  | 4 | 13.15 (13.15, 13.15) | 12.28 | 9.96 | 15.60 |
  | limit | | 18.21 | 3.14 | 15.68 |

  The quote was as right (wrong in all four, as in every run here). F and S were within their
  limits, N wasn't: in both runs llama-server read the whole prompt again twice (the new chat,
  then the first switch back to B), where the first rule's cap-4 runs had reused it. The
  command lines were the same.

- **The third rule** was the last: two runs of cap 8, nothing downloading, on the code after
  MLX was removed. It used the second rule's limits against the medians of the four default runs
  above, and it also required no full re-read of the prompt:

  | | P, GB | F | N | S |
  |---|---|---|---|---|
  | none (32), 4 runs | 19.93 | 9.18 | 2.26 | 7.59 |
  | 8 | 15.12 (15.06, 15.17) | 13.06 | 2.21 | 12.07 |
  | limit | | 14.08 | 3.12 | 11.69 |

  Nothing was read again and the new chat kept its prefix, but S was over. Switching back to
  the long chat A took 20.7–23.3 s, against 12.8–20.5 s without a cap.

Under these three rules no cap passed. Those results stand as they were.

### Cap 8, decided after the results

After the results the lead decided that S, as the rules used it, was the wrong measure. It
pooled two different switches: back to the 100-turn chat A (about 20 s) and back to the short
chat B (about 2 s). Without a cap their pooled median, 7.59 s, falls between 2.38 and 12.80 s
and describes neither. Recomputed per direction from every stored run's probe, four runs per
setting and eight switches each (medians, seconds; recorded in the rule file as a correction
after the results):

| cap | back to A | back to B | new chat | full re-reads |
|---|---|---|---|---|
| none (32) | 19.29 | 2.18 | 2.26 | none |
| 8 | 20.19 | 3.25 | 2.40 | none |
| 4 | 19.60 | 3.44 | 5.92 | 2 in each of two runs |

**Cap 8 is set**, only for models whose header has sliding-window layers (Gemma 4); Qwen3.5's
checkpoints are its recurrent state, which any reuse of a prompt needs, and its command line is
unchanged.
- With cap 8, going back to the long chat takes about 1 s longer and to a short one about 1 s
  longer. No new chat read its prompt again.
- Its long chat's peak was 15.12 GB (median of the rule-3 runs) against 19.93 GB.
- Cap 4 stays out because of its new chats: two of four took 9.10 and 10.83 s, where the
  prompt was read again.

The cap-8 runs of the first rule ran with a download on the Mac and on the code before the MLX
removal; those of the third without a download and after it.

**On the final code** (cap 8 and the planner below), `long` once with Gemma: llama-server ran
with `--ctx-checkpoints 8`, read no prompt again, and peaked at 11.66 GB (measured), against
19.83 GB in the same set without a cap. Nothing swapped. Before the cap, the same code's
planner with `long` and then `pdf` had peaked at 19.83 and 20.97 GB; `pdf` passed 11 of 15 there,
against 12 of 15 in each run above.

## The planner's estimate

`runtime/gguf_header.py` kept only the first value of a per-layer array, and the planner took
all 48 layers as full-context: 33.2 GB for 32k with f16. It now reads the KV heads per layer and
the sliding-window pattern, and sizes the windowed layers' cache as llama-server does: the window
for each of its 4 slots plus one batch of 512, never more than the context. At 32k with f16 that
is 512 MiB for the 8 global layers and 1,440 MiB for the 40 windowed ones, the numbers in
llama.cpp's log. The estimate is now 9.48 GB (8.83 GiB) against the 9.36 GB loaded, 1.3% over.

| comfortable machine (estimated) | before | after |
|---|---|---|
| 16 GB card | 16k, q8_0, 13.30 GiB | 32k, f16, 8.83 GiB |
| 24 GB card | 32k, q8_0, 19.68 GiB | 32k, f16, 8.83 GiB |
| 32 GB Mac | 32k, q8_0, 19.68 GiB | 32k, f16, 8.83 GiB |
| 48 GB Mac | 32k, f16, 30.93 GiB | 32k, f16, 8.83 GiB |

The other 17 GGUF models in the catalog get the same plans on all four machines, from their
headers.

The estimate is of what loads, and the checkpoints come on top of it in a long chat. An
estimate that was right but held nothing for them would have let other models load into what a
long chat takes. So the planner also gives the most one slot's checkpoints may take, from the
same header values: the cap's 8 copies of one sequence's window cache, 2.5 GiB with f16 (1.3
with q8_0). This is estimated. With cap 8 a slot held at most 7 in these runs, and the
checkpoints of a slot that goes idle move into `--cache-ram`, which is bounded. Where they are
held depends on the memory:
- **On a Mac**, a GPU sharing the PC's RAM, or no GPU, they grow in the same memory as the
  model. The plan must fit with them, and the runtime counts them from the load: 12.04 GB for
  Gemma on this Mac, 9.36 GB loaded plus 2.5 GiB. On a GPU sharing RAM they are counted once
  in what can be spared, since they stay free RAM until a long chat takes them. Once a long chat
  has filled them, it can count twice: an extra model swap or, when RAM is tight, a refusal of a
  model that would have fitted after a swap (a known limit, below).
- **A 32 GB Mac** (21.3 GiB) keeps 32k with f16 for Gemma and leaves 10.1 GiB beside it: the
  OCR reader and the image model both fit.
- **A 16 GB Mac** (10.7 GiB), where Gemma isn't listed but can be chosen, gets 4k with q8_0. With
  f16 it and its checkpoints are 0.07 GiB over the budget. That leaves about 1.7 GiB beside it
  (estimated).
- **On a video card** they are in the PC's RAM, not on the card. The card's budget is as before,
  and on Windows the commit counts them once.

Known limits:
- On Linux with a video card nothing counts the PC's RAM: Gemma's checkpoints there, at most
  2.5 GiB with cap 8, aren't counted, as `--cache-ram` isn't.
- One slot's checkpoints are held. Several long chats at once could take more.
- On a GPU sharing the PC's RAM, checkpoints a long chat has filled can count twice in what can
  be spared: an extra model swap or, when RAM is tight, a refusal of a model that would have
  fitted after a swap. It is kept for a separate fix.
