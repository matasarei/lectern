# The chat model as its own coder, against Qwen2.5-Coder

`code.write` has a model of its own: the `code` role, Qwen2.5-Coder (November 2024) at
1.5B, 7B or 14B by tier. This page measures whether the chat model can write the scripts itself,
so that no second model is needed. It measures only: the catalog, the defaults and the chat's
and the coder's system prompts are unchanged, and the change of defaults is a separate job. The
only change it makes is seven more prompts in the calc test set.

**Result, by the rule set before the runs:** the chat model passes on all four pairs, but only
two of them show it at least as good as the coder. The 4B against Coder-1.5B and the 35B against
Coder-14B got more right with no more script mistakes. The 9B against Coder-7B and the 9B against
Coder-14B got 2 fewer right, which is exactly the noise the rule allows. Against Coder-7B it also
made 2 script mistakes to none, also within that allowance.

| Tier | Chat model | Coder | Decision |
|---|---|---|---|
| Minimum | Qwen3.5-4B | Qwen2.5-Coder-1.5B | **replace**: 84 against 80 of 90; script mistakes of its own 0 against 7 |
| Recommended | Qwen3.5-9B | Qwen2.5-Coder-7B | **replace**, only within the noise allowance: 66 against 68; 2 against 0 |
| Comfortable, not roomy | Qwen3.5-9B | Qwen2.5-Coder-14B | **replace**, only within the noise allowance: 72 against 74; 0 against 1 |
| Roomy (35B) | Qwen3.5-35B-A3B | Qwen2.5-Coder-14B | **replace**: 87 against 86; 0 against 0 |

Counts are over three runs of 30 prompts (90); the second pair of numbers is the script
mistakes of its own. No next candidate was tested (Qwen3.5-2B, Granite 4.2, Ministral 3), because
the chat model passed on every tier.

**The switch was made after this page:** the chat model writes the scripts on every tier, on
its own server, and no coding model is a default ([On the finished code](#on-the-finished-code)).

Since #242 a comfortable machine that isn't roomy (16 and 24 GB cards, 32 and 48 GB Macs) runs
the 9B as chat with Coder-14B as coder. That pair was measured after the first three, on the
user's request, with its rule added before its first run.

## How it was run

MacBook Pro, Apple M4 Max, 48 GB, macOS 27, in normal use, on 2026-12-29 from 12:58 to 13:58,
and the 9B against Coder-14B from 16:47 to 17:08.
llama.cpp b11236, MLX off, a scratch `LECTERN_HOME` with the models hard-linked in, and
`lectern serve` on its own port, started fresh for each run, so each run began with no model
loaded. Docker Desktop for the sandbox (`lectern-sandbox:3`). One run at a time, nothing else
heavy beside it. The tier was set with `LECTERN_TIER`, and both `main` and `code` were set
explicitly in Models & memory for every run.

The code was this branch at `e62f25e`, before #242 was merged, for all four pairs. #242 only
changed which models are the defaults, and every run set its tier and both roles itself. The code
had a patch that is not committed, kept with the raw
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

Written at 12:55:39, before the first run. Nothing in it was changed after a result was seen;
two additions, at 13:33 and 16:43, are described below the list.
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

**The first addition, at 13:33: the swap guard's fallback, applied as the rule provided.** The
first 35B + Coder-14B run, at the default budget, was stopped by the guard on its first prompt.
Both models were loaded, up to 31.2 GB resident, and 12.6 s into the run swap went from 1.4 to
3.7 GB within one second. The run is kept with the others and its result is not counted.

The coder arm then ran with `LECTERN_BUDGET_MB=30000`. The planner put the 35B at 23.0 GB and
Coder-14B at 10.9 GB, so either fits alone and the two don't fit together: the 35B is unloaded
for each script and loaded again for the answer. Runs 2 and 3 of the own arm used the same
budget. The 35B alone fits in it, so they ran as run 1, which used the default.

Swap reached 4.1 GB as that run was stopped, and stayed at about 4.0 GB through the rest of the
roomy runs; it was 3.7 GB during the fourth pair. No later run grew it by more than 0.05 GB.

**The second addition, at 16:43: a fourth pair,** written before its first run (16:47) and not
changed after:
- tier comfortable, main Qwen3.5-9B;
- *own* with `code` = the 9B, *coder* with `code` = Coder-14B;
- the same 30 prompts, settings, counting, noise and rule; three runs each, alternating;
- the default budget and the same swap guard;
- no next candidate: if the 9B fails, Coder-14B stays.

None of its runs was stopped.

## Results

Passed per run, and the sum:

| Tier | Own | Coder |
|---|---|---|
| Minimum (4B / Coder-1.5B) | 28, 28, 28 = **84** | 26, 27, 27 = **80** |
| Recommended (9B / Coder-7B) | 22, 22, 22 = **66** | 21, 23, 24 = **68** |
| Comfortable (9B / Coder-14B) | 25, 22, 25 = **72** | 25, 24, 25 = **74** |
| Roomy (35B / Coder-14B) | 28, 30, 29 = **87** | 28, 29, 29 = **86** |

| Tier | Without `code.run` (own / coder) | of them from memory, no tool called | Script mistakes of its own (own / coder) | Wrong briefs (own / coder) | of them changed the result |
|---|---|---|---|---|---|
| Minimum | 5 / 3 | 3 / 1 | **0 / 7** | 4 / 5 | 1 / 3 |
| Recommended | 21 / 19 | 21 / 19 | **2 / 0** | 1 / 2 | 1 / 1 |
| Comfortable (9B / Coder-14B) | 17 / 14 | 17 / 14 | **0 / 1** | 2 / 1 | 0 / 0 |
| Roomy | 3 / 4 | 2 / 4 | **0 / 0** | 1 / 1 | 0 / 0 |

Prompts in 90, per arm.
- **Without `code.run`:** the answer used no script run. Most were answered from memory, with no
  tool called at all. The rest:
  - on the minimum tier, four percent-uah answers that ended on a refused script name (below);
  - on the roomy tier, one csv-count, where the 35B read the file with `document.read` and
    counted itself.
- **A wrong brief** is one that states something false (a date, a weekday, a figure, a
  formula), or adds, drops or changes a condition of the question that the result depends on
  (holidays, which month, the range). Hedging between readings and settling on the usual one
  is not counted.
  - It counts once per prompt and run, however many briefs that answer sent, and whether or not
    the result came out wrong.
  - A wrong output on a wrong brief is the brief's. A script that fails on an error in its own
    code is the coder's, whatever the brief asked.
- This counting was settled after the first write-up, which counted unevenly: on the first
  three pairs only some of the wrong briefs that changed a result, on the fourth also those that
  didn't. Under it the script mistakes stay as they were, and so do the decisions.

### Who made the mistakes

**Minimum.** Coder-1.5B's own mistakes, seven, all on right briefs:
- median 27 (it took the 4th of six sorted numbers);
- VAT 300.00 where 250.00 is included;
- the penalty as 26.25 and as 25.00 UAH;
- workdays 29: a formula, not a count;
- two `code.write` calls on workdays that found no working script after three fixes. Both
  failed on errors in the script's own code (`timedelta` has no `weekday`; a `datetime` plus
  an `int`). Their briefs had also asked it to check for holidays, but that is not what failed.

The 4B wrote no wrong script.

The wrong briefs, all the 4B's:
- **Own arm, four:**
  - the penalty from "10 May", which changed the result;
  - workdays with "March 1, 2027 is a Sunday" (it is a Monday);
  - workdays with "check for any public holidays";
  - VAT as gross × rate / 100.

  The last three did no harm: the scripts printed 23 and 250.
- **Coder arm, five:**
  - days-between "inclusive of the end date", giving 599;
  - digit-count-words as "1 to 100", giving 21;
  - workdays with holidays and then "Friday March 31", giving 29;
  - workdays with holidays and then "March 1, 2027 is a Sunday", which gave 23 on the second try;
  - the penalty "due date (10 May)", which gave 62.50 anyway.

Other misses:
- percent-uah failed in four of the six runs, two in each arm. The 4B named the script
  `calc-23-percent-3718.40` (three times) or `calc-23-percent-of-3718.40`. The pattern
  `^[a-z0-9][a-z0-9_-]{0,60}$` refuses the dot. Its second name kept the dot each time, and the
  second refusal ended the answer with an error. That is the chat's tool call, not a script.
- letter-count and word-count were answered from memory four times: three times in the own
  arm and once in the coder arm.

**Recommended.** The 9B's own mistakes, two, both on right briefs:
- for miles it computed the result and then printed a hard-coded `"72.67"` (it is 115.87);
- durations came out as "93 hours and 0 minutes". The chat answered 9 h 25 min anyway, so that
  prompt passed.

Coder-7B made none. The wrong briefs:
- **Own arm:** the penalty as "30 − 10 = 20 days".
- **Coder arm:**
  - the penalty from "the 10th" to 30 May with April left out; both penalty scripts printed
    25.00;
  - workdays with "the first day of March 2027 is a Sunday". That did no harm: 23.

Misses that used a script:
- those two penalties;
- miles;
- percent-uah three times (once own, twice coder), where the script printed 855.232 and the
  chat wrote "855,232", which the set's number reader takes as 855232.

All other misses, 21 and 19 in 90, were answered from memory, with no tool called (own /
coder):
- the increase 3 / 3, the letter count 3 / 3, the shift 3 / 2;
- the word count 2 / 3, the weekday 2 / 3, the VAT 2 / 2, the age 2 / 1, the sum 2 / 0;
- the median 1 / 1, the durations 1 / 0, date-add 0 / 1.

That is the chat's behaviour, the same with either coder, and it is why this tier scores lowest.
It's noted below, not looked into here.

**Comfortable, 9B against Coder-14B.** The 9B wrote no wrong script. Coder-14B wrote one: the
working days in March 2027 as 3, on a right brief. The wrong briefs changed no result:
- **Own arm, two:**
  - workdays with "the first day of March 2027 is a Sunday"; the script counted 23 anyway;
  - the penalty from "the 10th" to "the 30th" with April left out; the script printed 62.50.
- **Coder arm, one:** VAT as gross / (1 + rate), which is the net price; Coder-14B printed
  250.00.

In the coder arm the 9B twice gave `code.write` a script name ending in `.py`, which the pattern
refuses, and called it again without it. On the recommended tier it did the same three times.
Those calls are the chat's, not scripts.

percent-uah failed once in each arm. Both scripts printed 855.232, which scores, and the chat
wrote it as "855,232 грн", which the number reader takes as 855232.

All other misses were the 9B answering from memory, with no tool called: 17 prompts in 90 in the
own arm and 14 in the coder arm. That is fewer than the 21 and 19 on the recommended tier, with
the same model and code. One thing differs between the tiers: the chat's context, 32,768 tokens
here and 16,384 there. Whether that is the cause wasn't looked into.

**Roomy.** Neither coder wrote a wrong script. The misses, each without `code.run`:
- the weekday, answered from memory in four of six runs;
- word-count and power, from memory once each;
- csv-count once, which the 35B counted itself after reading the file.

Two briefs were wrong, one in each arm, and neither changed the result. In the own arm,
csv-count in com-own-2: the brief said the file has a description column, which it hasn't; the
output was right. In the coder arm, workdays with "March 2027 starts on a Sunday"; the script
counted 23 anyway.

`date-add`'s scripts printed `2027-02-13` on every tier and in both arms. That is right, though
the set's number reader can't match it in a script's output. Every chat that ran such a script
then wrote the date out, as "13 February 2027" or "February 13, 2027", which scores.

### Time

Seconds; a run is the 30 prompts. A `code.write` call's time runs from the call to its result:
the coder's lease (with any load), writing, the test run and the fixes.

| Tier | `code.write`, mean (median) own | coder | Run, mean own | coder |
|---|---|---|---|---|
| Minimum | 2.46 (2.08) | 0.93 (0.72) | 163 | 122 |
| Recommended | 3.33 (2.69) | 1.59 (1.55) | 182 | 144 |
| Comfortable (9B / Coder-14B) | 3.73 (3.27) | 3.26 (3.12) | 208 | 202 |
| Roomy | 2.14 (1.99) | 5.09 (5.00) | 141 | 394 |

**Loading the second model saves less than the chat model's slower scripts cost, on every pair
but the roomy one.**
- **The coder loads once a run:**
  - minimum: Coder-1.5B in 0.5 s;
  - recommended: Coder-7B in 0.8–2.3 s;
  - comfortable, beside the 9B: Coder-14B in 4.0 s in the first run, its first load in that
    session, and about 1 s in the other two;
  - read cold from disk, the first time this session: 3.4 s for the 1.5B, 5.8 s for the 14B.
- **The chat model's scripts are slower:** 1.5 s more each on the 4B, 1.7 s on the 9B against
  Coder-7B, and 0.5 s on the 9B against Coder-14B, which writes slower than Coder-7B.
  - The 4B wrote its 85 scripts in 1,811 lines, about 21 a script. Coder-1.5B wrote 88 in 840
    lines, about 10 a script.
  - The chat wasn't slower to go on after its own script call: 0.47 s against 0.45 s from
    `code.write`'s result to the chat's next step.
- **Where it breaks even:** on the minimum tier own is quicker only when the coder would be
  read cold from disk (3.4 s), and only for the first two scripts. Once the coder's file is in
  memory (0.5 s), the coder is quicker from the first script.

**On the roomy pair the saving is large, but only because the two don't fit together here.**
- **Swapped one at a time,** the 35B was unloaded for Coder-14B and loaded back 28, 29 and 29
  times in the three runs, and Coder-14B unloaded for it as often.
  - Each load took 1.8–2.8 s for the 35B and 1.0–2.5 s for the coder.
  - A script took 5.1 s instead of 2.1 s, and a run 394 s instead of 141 s.
- **Loaded together,** there was no time to measure: the guard stopped that run.

**Swaps**, the runtime's count of models unloaded to make room for another, were 0 in every run
except the roomy coder arm's 56, 58 and 58: each is one unload of the 35B and one of Coder-14B
per script.

### Memory

| Tier | Peak RSS of the llama-servers, own | coder | Lowest free + inactive, own | coder |
|---|---|---|---|---|
| Minimum | 5.1–5.4 GB | 5.6–5.8 GB | 20.5–21.0 GB | 19.3–20.5 GB |
| Recommended | 8.1–9.0 GB | 12.7–13.0 GB | 18.3–18.6 GB | 15.6–16.0 GB |
| Comfortable (9B / Coder-14B) | 8.6–8.7 GB | 19.0–19.2 GB | 16.6–18.5 GB | 11.3–11.4 GB |
| Roomy | 24.4–25.7 GB | 23.6 GB, swapped one at a time | 6.8–7.9 GB | 7.3–7.9 GB |

The coder arm on the roomy pair, both models loaded, came to 31.2 GB and 2.5 GB free + inactive.
Swap grew by 2.3 GB within a second, 12.6 s into the run, and the guard stopped it. Apart from
that run, no run grew swap by more than 0.05 GB.

## What this does and doesn't settle

- **Settled, by the rule:** the 4B, the 9B and the 35B may replace the coder paired with them.
  The 4B against Coder-1.5B and the 35B against Coder-14B did at least as well; the 9B, against
  Coder-7B and against Coder-14B, passed only within the noise allowance.
  - On the minimum tier the 4B is clearly better: it made none of the coder's seven mistakes,
    including the VAT one the coder rules couldn't fix for the 1.5B ([m1b.md](m1b.md)).
  - On the recommended tier the result is at the edge of the rule on both counts. The 9B
    passed 2 fewer and made 2 script mistakes where Coder-7B made none. One of them was a
    hard-coded result, which the coder's rules forbid.
  - Against Coder-14B the 9B also passed 2 fewer, at the edge, but made no script mistake
    where Coder-14B made one. Leaving Coder-14B out saves 10.4 GB of memory there, on machines
    of 16 to 48 GB, and the scripts take 0.5 s longer.
- **Not measured:**
  - MLX as either model.
  - Linux and Windows.
  - Several chats writing scripts at once on one server. `code.write`'s call holds no context
    room on the chat's server ([models.md](../models.md)), and the chat's own server is now the
    one it would share.
- **To build it,** the role needs the chat models listed for `code`, the lease of the chat's own
  server when the two are the same, and thinking off in the coder's request, as in the patch.
- **Noticed, and left alone:**
  - **Answers from memory**, with no tool called, in 90 calculations per arm:
    - the 4B: 3 and 1;
    - the 9B: 21 and 19 on the recommended tier, 17 and 14 on comfortable;
    - the 35B: 2 and 4.
  - **Refused script names:** `code.write` refuses a script name with a dot in it.
    - The 4B's names with a dot (`…-3718.40`) ended four percent-uah answers, because its second
      name kept the dot.
    - The 9B's names ending in `.py` were refused five times; each time it tried again without
      the ending, and the answer passed.

## Raw outputs

The rule, the patch and the raw outputs are kept on the test Mac, outside the repository:
- `RULE.md`: the rule, with the time it was written and each addition;
- `measure.patch`;
- `scripts/`: the harness, the driver and the analysis;
- `runs/<tier>-<arm>-<n>/`, one folder per run, the stopped one too:
  - `results.json`: answers and scores;
  - `events/`: each chat's events with their times;
  - `runtime-events.jsonl`: loads, unloads and swaps;
  - `memory.csv`: memory every second;
  - `project/`: the scripts and their manifests;
- `scripts-<tier>.csv`: every `code.write` call with its brief and test output;
- `home-cmf/`: the scratch home's database and users folder after the 9B against Coder-14B,
  without models or token.

## On the finished code

Measured after the switch, with the same calc set and harness, the tier's defaults and nothing
chosen for the `code` role, the three coders on disk; its rule was written before the runs.
llama.cpp b11236, MLX off, M4 Max with 48 GB (not roomy, so the 35B was chosen as the chat model).

| Tier | Runs | Correct | Rule | Loaded |
|---|---|---|---|---|
| Minimum (4B) | 30, 30, 29 | **89** of 90 | ≥ 82: pass | the 4B only |
| Recommended (9B) | 22, 22, 23 | **67** of 90 | ≥ 64: pass | the 9B only |
| Comfortable, the 35B chosen | 30 | **30** of 30 | nothing beside it: pass | the 35B only |

No swaps, and every script was written by the chat's own model. Every miss was an answer
without `code.run`, answered from memory with no tool called: the 9B's 23, and the 4B's one,
word-count in min-3. On the 4B, none of the four percent-uah answers lost to a refused script
name above came back: a name with a dot is now cleaned.
