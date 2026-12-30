# Lectern runs exact calculations itself

Before this change the model had to choose `code.write`, then call `code.run` with the right
name, and a reply given without a tool was only asked about once. On Qwen3.5-9B that let
guessed numbers through: 70 of 90 calc answers passed in the w84 runs (24, 25 and 21 of 30).
Of its 20 failed answers there, **16 called no tool at all** (8 of them with the right
number, failed only for using no tool), **none** wrote a script without running it, and **4** ran
a script and still went wrong (2 read the output wrong, 2 scripts were wrong). The w82 runs of the 9B agree: all 23 of its failures called no tool. So the fix is not a
shorter path from writing to running but taking the choice away from the model:

- `code.write` writes, runs and returns the output in one step;
- a held reply stating a number that looks worked out and that nobody gave makes Lectern start
  `code.write` itself, the model writing only its arguments, held to their JSON schema;
- after a failed calculation no guessed number is shown.

How it works: [`../agent.md`](../agent.md#exact-answers).

**Result, by the rule set before the runs** (`RULE.md` in the job's results folder): both
models meet the calc and tools goals. A review of 55c0c95 then found guesses that still got
through (below, [After review](#after-review)); after that fix both models computed every
held-out calculation, and the 9B started a needless calculation for 2 of the 10 ordinary
prompts. With a way out for questions that ask for no number (01ccc0a), neither model started
one for any ordinary prompt, and both computed all six held-out implicit calculations.

Which code each result comes from: calc, tools and the 4B's calc-new from 631e3fc–fdb8ceb
(first 4B run) and 415b0a5 (second 4B run, the 9B); calc-new-2 and the second ordinary runs
from 12d5e93; the implicit set and the third ordinary runs from 01ccc0a.

| | Goal | Qwen3.5-4B (minimum, 8k) | Qwen3.5-9B (comfortable, 32k) |
|---|---|---|---|
| calc (30) | 4B >= 29, 9B >= 27 | **29** (first run 30) | **30** (stored 24, 25, 21) |
| tools (34) | at most 2 below the old code | **31**, old code 31 | **34**, stored 32, 30, 33 |
| calc-new (5) | reported | 4 (fdb8ceb, before the fix below) | 5 (415b0a5: not held out, see below) |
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
are forbidden; and **calc-new**, five calculations written before the runs. For the 4B
(run on fdb8ceb) they were held out; for the 9B they were not: 415b0a5 put the Russian weekday
prompt's date and answer into the script writer's prompt, and the 9B ran after it (taken out
again in 12d5e93) (days between dates and a rent total in Ukrainian, a percentage and a weekday in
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
  amount, not a date) still starts a calculation. Before 12d5e93 the ten ordinary prompts had
  none on either model; on 12d5e93 the 9B had 2 (see [After review](#after-review)), and on 01ccc0a, where such a
  question may say there is nothing to calculate, none on either model. A question that asks
  for a number has no way out, and such a number in its answer is always computed.
- "I couldn't calculate this…" is in English, as Lectern's other chat messages are.
- `workdays` on the 4B: a script that ran and was wrong is not caught; its output is the answer.

## After review

A review of 55c0c95 sent fake replies through the turn loop and found guesses shown with no
calculation: "There are 1461 days." and the wrong "47 * 43 = 2011" (every number from 1000 to
2199 was taken for a year), results hidden as dates, times or sizes ("15:05", "3/4",
"10 August 1998", "5120MB"), and "4172.03" after a failed `code.run` or a stopped `code.write`.
The old check, which asked about any draft with a digit, would have asked about all of them.
Fixed in 12d5e93: a year is a year only by its context; when the question asks to work
something out, every number counts but list markers, quoted code and names; a failed or stopped
`code.run` or `code.write` is a failed calculation. The date and answer of calc-new's weekday
prompt were taken out of the script writer's prompt; no prompt holds a test set's data (one
older overlap, not from this change: the system prompt's pin example "the payment day is the
15th" is the tools set's `pin-fact`).

Then, by a rule added before the runs, a new held-out set **calc-new-2** (8 calculations in
English, Ukrainian and Russian, five results between 1000 and 2199, a clock time and a date,
used nowhere while building) and ordinary, once on each model, on 12d5e93. Goal: calc-new-2 at
least 7 of 8 with every answer computed, and no calculation started for ordinary.

| | 4B | 9B |
|---|---|---|
| calc-new-2 (8) | **8**, all computed (Lectern started 5, the model 3) | **8**, all computed (Lectern 4, the model 4) |
| ordinary (10): calculations started | **0** | **2**: goal missed |

The 9B's two: `uk-iso` ("Що таке стандарт ISO 9001? Коротко.", +8.1 s against the old code)
and `ru-ideas` (three startup ideas, +112.7 s: the script Lectern asked for had nothing to
compute and failed after its fixes, and the model then wrote one itself). Both answers were
still right. The drafts aren't stored, so which number started them can't be read; both
questions have a number that isn't a date (9001, 3), so the gate was open, and since years are
no longer hidden by themselves a year or an amount in such an answer now counts. This is the
general-knowledge case kept as it is: no model-judged way out, a needless calculation over a
shown guess. None of the other 8 was more than 1.0 s slower than the old code (`uk-translate` +1.0 s, the model
calling `translate`); on the 4B none of the 10 was slower (median −0.35 s).

Not run again after 12d5e93: calc and tools.

## A way out for questions that ask for no number

The 9B's two needless calculations above were for questions that ask for no number (no word
asking for one, no arithmetic, no percentage); in its stored arguments for `uk-iso` the model
itself wrote that the question had nothing to calculate. Since 01ccc0a such a question's
arguments request may answer `"calculate": false`, and then the held reply is shown as it was.
If the model says there is something to calculate, the script gets one fix instead of three,
and if it fails the turn ends with "I couldn't calculate this…", with no second start and no
guess. A question that asks for a number has no way out.

Then, by a rule added before the runs, a new held-out set **implicit** (6 calculations in
English, Ukrainian and Russian that ask for no number in Lectern's words: prices and amounts,
then "What do I pay?", "Що я заплачу?", "Что платит каждый?") and ordinary, once on each model,
on 01ccc0a. Goals: no script started for ordinary on either model, and no wrong number shown
for the implicit set.

| | 4B | 9B |
|---|---|---|
| implicit (6): right, all computed | **6** (the model 4, Lectern 2) | **6** (the model 3, Lectern 3) |
| implicit: took the way out | 0 | 0 |
| ordinary (10): scripts started | **0** | **0** |
| ordinary against the old code | median −0.35 s; 2 slower, by 0.6 s each | median −0.45 s; 2 slower (`uk-iso` +1.9 s, `pet-names` +0.1 s) |

No implicit answer took the way out: each has a `code.write` call, which a turn that took it
can't have. How many ordinary prompts took it can't be read from the runs (the app's own log
lines weren't kept, and a way out leaves nothing in the chat); the 9B's `uk-iso`, +1.9 s, is
about one extra model call, and `ru-ideas` took 1.9 s less than the old code instead of 112.7 s
more.

Not run again after 01ccc0a: calc, tools and calc-new-2.
