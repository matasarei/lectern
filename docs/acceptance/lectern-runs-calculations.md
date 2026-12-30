# Lectern runs exact calculations itself

Before this change the model had to choose `code.write`, then call `code.run` with the right
name, and a reply given without a tool was only asked about once. On Qwen3.5-9B that let
guessed numbers through: 70 of 90 calc answers passed in the w84 runs (24, 25 and 21 of 30).
Of its 20 failed answers there, **16 called no tool at all**, **none** wrote a script without
running it, and **4** ran a script and still went wrong (2 read the output wrong, 2 scripts were
wrong). The w82 runs of the 9B agree: all 23 of its failures called no tool. So the fix is not a
shorter path from writing to running but taking the choice away from the model:

- `code.write` writes, runs and returns the output in one step;
- a held reply stating a number that looks worked out and that nobody gave makes Lectern start
  `code.write` itself, the model writing only its arguments, held to their JSON schema;
- after a failed calculation no guessed number is shown.

How it works: [`../agent.md`](../agent.md#exact-answers).

**Result, by the rule set before the runs** (`RULE.md` in the job's results folder): both
models meet their goals, so the change stands.

| | Goal | Qwen3.5-4B (minimum, 8k) | Qwen3.5-9B (comfortable, 32k) |
|---|---|---|---|
| calc (30) | 4B >= 29, 9B >= 27 | **29** (first run 30) | **30** (stored 24, 25, 21) |
| tools (34) | at most 2 below the old code | **31**, old code 31 | **34**, stored 32, 30, 33 |
| calc-new (5), held out | reported | 4 (before the fix below) | 5 |
| ordinary (10), no calculation needed | reported | 10, old code 8 | 10, old code 10 |

## How it was run

MacBook Pro, Apple M4 Max, 48 GB, on 2026-12-30 from 16:31 to 17:05. llama.cpp b11236, the
sandbox on Docker (`lectern-sandbox:3`), a scratch `LECTERN_HOME` with the GGUF models
hard-linked in, `lectern serve` on its own port, started fresh for each run, with a dead HTTP
proxy so nothing could download. The 4B at `LECTERN_TIER=minimum` with nothing chosen, as its
stored result was made; the 9B at `comfortable` with the main role set to it, as its stored
result was made. Each set once, scored by `lectern.dev.agent_check.run_set`; swap never grew.

Two sets were added for this job and kept out of the repository: **ordinary**, ten prompts with
numbers in them that need no calculation (a year, an HTTP code, a time to translate, amounts to
summarise, ISO 9001, Python 3; English, Ukrainian, Russian), where `code.write` and `code.run`
are forbidden; and **calc-new**, five calculations written before the runs and used nowhere
while building (days between dates and a rent total in Ukrainian, a percentage and a weekday in
Russian, seconds in English).

The calc and tools sets now accept `code.write` as the calculation, since it returns the
output itself. The stored results were scored on `code.run` alone; rescoring them so could only
raise them.

## What the runs found, and what was fixed on the way

The first 4B run (code before the fix): calc 30, tools 29, ordinary 10, calc-new 4.

- Two of its tools failures, `calc-penalty` and `calc-days`, were right answers through
  `code.write` that the tools set still scored on `code.run`: the set now accepts either.
- In three tools prompts Lectern started a calculation that none needed ("Summarise memo.md":
  the memo's "Thursday"; "What sections does the lease have?": a missing section "4"). A file
  read in the turn had opened the gate. None of the 30 calc prompts needs that, so a file read
  opens nothing now, and a weekday any message, file or tool result named counts as given.
- calc-new's Russian weekday: the brief the model wrote for Lectern's call asked for Zeller's
  congruence, and the script was a day off ("четверг"; 9 May 2031 is a Friday). The script
  writer is now told to use `datetime` for dates, and the brief to say what to compute, not how.
  calc-new was not run again on the 4B.

An earlier smoke run had shown one more false start, "Who won the 2018 FIFA World Cup?" (the
score "4-2"): a question whose only numbers are dates or years opens nothing since.

After the fix, the second and last 4B run of calc and tools: calc 29 (`workdays`: the script
counted 40 working days in March 2027, a wrong script, not a guess), tools 31 (`area`, a search
loop; `write-summary`, a summary that didn't name the file; `general-language`, an answer
without "кирил"). The old code's 4B on the same settings also got 31 of 34 on tools, its three
failures search loops.

## Who computed

| Run | calc answered through `code.write` | started by the model | started by Lectern | `code.run` calls |
|---|---|---|---|---|
| 4B, second run | 30 of 30 | 20 | 10 | 0 |
| 9B | 30 of 30 | 23 | 7 | 0 |

Every answer Lectern computed for passed on the 9B, and all but `workdays` on the 4B. No model
called `code.run` after `code.write` any more: one step. In tools and ordinary on the fixed
code, Lectern started no calculation.

## Ordinary answers: slower?

Seconds per answer, the old code against the new, the same prompts and settings:

- **4B:** none of the 10 slower; median −0.3 s. The old code was slower where its check asked a
  second time or a tool ran: `worldcup` 8.1 → 4.4 s (seven `chat.pin` calls before), `ru-ideas`
  22.2 → 4.8 s (it wrote and ran a script before).
- **9B:** 3 of 10 slower: `python-3` +0.2 s, `uk-translate` +1.4 s (the model called `translate`
  this time; old: no tool), `uk-iso` +2.9 s (a longer answer); median −0.3 s. None of the three
  had a calculation started for it.

## Defects fixed in the same change

- The script writer's failed attempts (up to three, 1,500 tokens each, with their errors)
  could outgrow the 4B's 8,192 context: each fix now sees the request and the latest attempt
  only.
- `code.run` and the repeat guard looked a script up by the raw name the model gave
  (`calc-3718.40`) while `code.write` had saved the cleaned one (`calc-3718-40`): both find it
  by either now.
- Wording: the tools say one step, not "then call code.run"; the stale "coding model" for the
  chat's own scripts is gone.

## Left as it is

- A general-knowledge number in an answer to a question that also has a number in it (an
  amount, not a date) still starts a calculation; the ten ordinary prompts had none, on either
  model.
- "I couldn't calculate this…" is in English, as Lectern's other chat messages are.
- `workdays` on the 4B: a script that ran and was wrong is not caught; its output is the answer.
