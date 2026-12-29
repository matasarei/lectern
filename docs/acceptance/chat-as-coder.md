# The chat model as its own coder, against Qwen2.5-Coder

`code.write` has a model of its own: the `code` role, Qwen2.5-Coder (November 2024) at
1.5B, 7B or 14B by tier. This page measures whether the chat model can write the scripts itself,
so that no second model is needed. It measures only: the catalog, the defaults and the prompts
are unchanged, and the change of defaults is a separate job.

**Result, by the rule set before the runs:** on all three pairs the chat model writes its own
scripts at least as well as the coder.

| Tier | Chat model | Coder | Decision |
|---|---|---|---|
| Minimum | Qwen3.5-4B | Qwen2.5-Coder-1.5B | **replace**: 84 against 80 of 90; script mistakes of its own 0 against 7 |
| Recommended | Qwen3.5-9B | Qwen2.5-Coder-7B | **replace**, at the edge of the rule: 66 against 68; 2 against 0 |
| Roomy (35B) | Qwen3.5-35B-A3B | Qwen2.5-Coder-14B | **replace**: 87 against 86; 0 against 0 |

No next candidate was tested (Qwen3.5-2B, Granite 4.2, Ministral 3), because the first one
passed on every tier.

## How it was run

MacBook Pro, Apple M4 Max, 48 GB, macOS 27, in normal use, on 2026-12-29 from 12:58 to 13:58.
llama.cpp b11236, MLX off, a scratch `LECTERN_HOME` with the models hard-linked in, and
`lectern serve` on its own port, started fresh for each run, so each run began with no model
loaded. Docker Desktop for the sandbox (`lectern-sandbox:3`). One run at a time, nothing else
heavy beside it. The tier was set with `LECTERN_TIER`, and both `main` and `code` were set
explicitly in Models & memory for every run.

The code was this branch at `e62f25e` with a patch that is not committed, kept with the raw
outputs (`measure.patch`). The patch:
- gives the three Qwen3.5 chat models (and their MLX builds) the `code` role, so they can be
  chosen for it;
- when `code` names the chat's own model, `code.write` leases the chat's server (`main`) instead
  of loading a second copy;
- sends `enable_thinking: false` in the coder's request, as every other call to Qwen3.5 in
  Lectern does. Without it Qwen3.5 thinks first and can spend the 1,500 tokens before the script.
  Qwen2.5-Coder's template has no thinking switch, so both arms ran the same request.

The coder's other settings were as on `main`: its system prompt, temperature 0.2, 1,500 tokens,
up to three fixes.

**The set:** `lectern dev agent-check --set calc`, scored by its own rules. The 23 prompts on
`main` were too few calculations of the kinds people ask for in a chat: four on files and none
on text. Seven were added before the first run (`e62f25e`), which makes 30:
- `csv-late-total`, a total over some rows of a CSV file;
- `xlsx-mean`, an average from a spreadsheet;
- `date-add`, `age` and `shift`: a date, an age and a night shift's length;
- `letter-count` and `word-count`, on a sentence.

The runs used a small harness around agent-check's scoring. It kept each chat's events with
their times, the runtime's load and unload events, and memory every second: the RSS of each
llama-server, free plus inactive memory, and swap. Each run's project was kept too, with every
script's manifest (brief, model, test output).

### The rule, and when it was set

Written at 12:55:39, before the first run, and not changed after:
- **Two arms per tier:** *own*, with `code` set to the chat model, and *coder*, with `code` set
  to the tier's coder.
- **Repeats:** three runs each, alternating own, coder, own, coder, own, coder.
- **Correct results:** prompts agent-check passes (`code.run` used, expected values in the
  answer), summed over the three runs (90).
- **Script mistakes of its own:** scripts whose test output is wrong for a brief that was right,
  whether or not the wrong number reached the answer. A `code.write` that ended without a
  working script after its fixes also counts. A wrong brief, or a right output read wrongly, is
  the chat model's mistake, and is counted apart.
- **Noise:** a difference of 2 or fewer in 90. A single calc run moves by 2 or 3 by itself.
- **Decision:** the chat model replaces the coder when its correct results are at least the
  coder's minus 2, and its own script mistakes at most the coder's plus 2. If not, the next
  candidate is tried as the coder, against the same coder runs:
  - minimum: Qwen3.5-2B, then Granite 4.2 3B, then Ministral 3 3B;
  - recommended: Granite 4.2 8B, then Ministral 3 8B;
  - roomy: none named.
- **Times, swaps and memory** are reported but don't decide.
- **The swap guard:** a run is stopped when swap grows by more than 1 GB. If that stops the
  35B + Coder-14B arm, the arm runs again with a budget under which the two models don't fit
  together.

**The one change, at 13:33, as the rule provided for:** the first 35B + Coder-14B run, at the
default budget, was stopped by the guard on its first prompt, 15 s in. Both models were loaded,
31.2 GB resident, and swap went from 1.4 to 3.7 GB. Its result is thrown away.

The coder arm then ran with `LECTERN_BUDGET_MB=30000`. The planner put the 35B at 23.0 GB and
Coder-14B at 10.9 GB, so either fits alone and the two don't fit together: the 35B is unloaded
for each script and loaded again for the answer. Runs 2 and 3 of the own arm used the same
budget. The 35B alone fits in it, so they ran as run 1, which used the default.

Swap stayed at about 4.0 GB after that stopped run. It didn't grow in any later run.

## Results

Passed per run, and the sum:

| Tier | Own | Coder |
|---|---|---|
| Minimum (4B / Coder-1.5B) | 28, 28, 28 = **84** | 26, 27, 27 = **80** |
| Recommended (9B / Coder-7B) | 22, 22, 22 = **66** | 21, 23, 24 = **68** |
| Roomy (35B / Coder-14B) | 28, 30, 29 = **87** | 28, 29, 29 = **86** |

| Tier | Answered without `code.run` (own / coder) | Script mistakes of its own (own / coder) | Mistakes in the chat's briefs (own / coder) |
|---|---|---|---|
| Minimum | 5 / 3 | **0 / 7** | 1 / 3 |
| Recommended | 21 / 19 | **2 / 0** | 1 / 1 |
| Roomy | 3 / 4 | **0 / 0** | 0 / 0 |

### Who made the mistakes

**Minimum.** Coder-1.5B's own mistakes, seven:
- median 27 (it took the 4th of six sorted numbers);
- VAT 300.00 where 250.00 is included;
- the penalty as 26.25 and 25.00 UAH, on briefs that had the right dates;
- workdays 29, on a right brief: a formula, not a count;
- two `code.write` calls on workdays that found no working script after three fixes. In both,
  the 4B's brief had asked it to "check for any known holidays", so these two are partly the
  brief's. Without them the count is still five against none.

The 4B wrote no wrong script.

The mistakes in the briefs, all the 4B's:
- days-between "inclusive of the end date", giving 599;
- digit-count-words as "1 to 100";
- workdays with "Friday March 31";
- in the own arm, the penalty counted from "10 May".

Other misses, the same in both arms:
- percent-uah failed in four of the six runs, because the 4B gave `code.write` a script name
  the pattern refuses. That is the chat's own tool call, not the script.
- letter-count and word-count were answered from memory four times: three times in the own
  arm and once in the coder arm.

**Recommended.** The 9B's own mistakes, two:
- for miles it computed the result and then printed a hard-coded `"72.67"` (it is 115.87);
- durations came out as "93 hours and 0 minutes". The chat answered 9 h 25 min anyway, so that
  prompt passed.

Coder-7B made none. The briefs' mistakes were the penalty from "the 10th" of May, once in each
arm.

Most misses on this tier were the 9B answering from memory, without `code.run`: 19 to 21
prompts in 90 in both arms. Increase, VAT, shift, the letter and word counts, the weekday and the
sum were answered as "a general calculation". That is the chat's behaviour, the same with either
coder, and it is why this tier scores lowest. It's noted below, not looked into here.

**Roomy.** Neither coder wrote a wrong script. The misses were the weekday (answered from
memory, in four of six runs), word-count, power and csv-count, each without `code.run`.

`date-add`'s scripts printed `2027-02-13` in both arms. That is right, though the set's number
reader can't match it in a script's output. Every chat then wrote the date out, as "13 February
2027", which scores.

### Time

Seconds; a run is the 30 prompts. A `code.write` call's time runs from the call to its result:
the coder's lease (with any load), writing, the test run and the fixes.

| Tier | `code.write`, mean (median) own | coder | Run, mean own | coder |
|---|---|---|---|---|
| Minimum | 2.46 (2.08) | 0.93 (0.72) | 163 | 122 |
| Recommended | 3.33 (2.69) | 1.59 (1.55) | 182 | 144 |
| Roomy | 2.14 (1.99) | 5.09 (5.00) | 141 | 394 |

**Loading the second model saves less than the chat model's slower scripts cost, on the two
smaller tiers.**
- **The coder loads once a run:**
  - minimum: Coder-1.5B in 0.5 s;
  - recommended: Coder-7B in 0.8–2.3 s;
  - read cold from disk, the first time this session: 3.4 s for the 1.5B, 5.8 s for the 14B.
- **The chat model's scripts are slower:** 1.5 s more each on the 4B, 1.7 s on the 9B.
  - The 4B wrote its 85 scripts in 1,811 lines, about 21 a script. Coder-1.5B wrote 88 in 840
    lines, about 10 a script.
  - The chat wasn't slower to go on after its own script call: 0.46 s against 0.44 s from
    `code.write`'s result to the next tool call.
- **Where it breaks even:** on the minimum tier own is quicker only when the coder would be
  read cold from disk (3.4 s), and only for the first two scripts. Once the coder's file is in
  memory (0.5 s), the coder is quicker from the first script.

**On the roomy pair the saving is large, but only because the two don't fit together here.**
- **Swapped one at a time,** the 35B was unloaded for Coder-14B and loaded back 57 or 58 times a
  run.
  - Each load took 1.8–2.8 s for the 35B and 1.0–2.5 s for the coder.
  - A script took 5.1 s instead of 2.1 s, and a run 394 s instead of 141 s.
- **Loaded together,** there was no time to measure: the guard stopped that run.

**Swaps** (a model unloaded to make room for another) were 0 in every run except the roomy coder
arm's 56, 58 and 58.

### Memory

| Tier | Peak RSS of the llama-servers, own | coder | Lowest free + inactive, own | coder |
|---|---|---|---|---|
| Minimum | 5.1–5.4 GB | 5.6–5.8 GB | 20.5–21.0 GB | 19.3–20.5 GB |
| Recommended | 8.1–9.0 GB | 12.7–13.0 GB | 18.3–18.6 GB | 15.6–16.0 GB |
| Roomy | 24.4–25.7 GB | 23.6 GB, swapped one at a time | 6.8–7.9 GB | 7.3–7.9 GB |

The coder arm on the roomy pair, both models loaded, came to 31.2 GB and 2.5 GB free + inactive.
Swap grew by 2.3 GB in 15 s, and the guard stopped it. Apart from that run, swap didn't grow in
any run.

## What this does and doesn't settle

- **Settled, by the rule:** the 4B, the 9B and the 35B write their own scripts at least as well
  as the coder paired with them.
  - On the minimum tier the 4B is clearly better: it made none of the coder's seven mistakes,
    including the VAT one the coder rules couldn't fix for the 1.5B ([m1b.md](m1b.md)).
  - On the recommended tier the result is at the edge of the rule on both counts. The 9B
    passed 2 fewer and made 2 script mistakes where Coder-7B made none. One of them was a
    hard-coded result, which the coder's rules forbid.
- **Not measured:**
  - The 9B against Coder-14B, which is what a comfortable machine that isn't roomy runs since
    #242 (the 9B with the comfortable coder).
  - MLX as either model.
  - Linux and Windows.
  - Several chats writing scripts at once on one server. `code.write`'s call holds no context
    room on the chat's server ([models.md](../models.md)), and the chat's own server is now the
    one it would share.
- **To build it,** the role needs the chat models listed for `code`, the lease of the chat's own
  server when the two are the same, and thinking off in the coder's request, as in the patch.
- **Noticed, and left alone:** the 9B answers 19 to 21 calculations in 90 from memory, against 3
  to 5 for the 4B and the 35B. Also, a script name with Cyrillic in it is refused, which the 4B
  hits in percent-uah four times in six.

## Raw outputs

`/Users/hc/Projects/lectern-test-runs/w81-chat-as-coder/` on the test Mac, outside the
repository:
- `RULE.md`: the rule, with the time it was written and the one change;
- `measure.patch`;
- `scripts/`: the harness, the driver and the analysis;
- `runs/<tier>-<arm>-<n>/`, one folder per run:
  - `results.json`: answers and scores;
  - `events/`: each chat's events with their times;
  - `runtime-events.jsonl`: loads, unloads and swaps;
  - `memory.csv`: memory every second;
  - `project/`: the scripts and their manifests;
- `scripts-min.csv`, `scripts-rec.csv`, `scripts-com.csv`: every `code.write` call with its
  brief and test output.
