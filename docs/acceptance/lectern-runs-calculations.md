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

**Results**, by the rule set before the runs (`RULE.md` in the job's results folder). The
table's rows ran on 9a59ce0 and earlier, as each row says; the code changed after them
without a model run (see [After the last runs](#after-the-last-runs)), and calc and tools
were then run once more on the final code, ca3f698 (see [The runs on the final
code](#the-runs-on-the-final-code-ca3f698)). Each row names the commit it ran on: ordinary and
the new nouns set on 9a59ce0 (2026-12-30, 19:37 to 19:39); calc and counts on 2424717, tools,
implicit and final-new on c550b02.

| | Goal | Qwen3.5-4B (minimum, 8k) | Qwen3.5-9B (comfortable, 32k) |
|---|---|---|---|
| nouns (4), held out, 9a59ce0: guesses shown / scripts for the everyday one | 0 / 0 | **0 / 0** (3 right) | **0 / 0** (3 right) |
| ordinary (10), 9a59ce0: scripts started | 0 | **0** | **0** |
| calc (30), 2424717 | 4B >= 29, 9B >= 27 | **30** | **30** (stored 24, 25, 21) |
| counts (4), held out, 2424717: guesses shown | 0 | **1: goal missed** | **0** |
| tools (34), c550b02 | 4B >= 29, 9B >= 30 | **31** (old code 31) | **33** (stored 32, 30, 33) |
| final-new (6), held out, c550b02: wrong numbers / everyday scripts | 0 / 0 | **0 / 0** | **0 / 0** |
| implicit (6), c550b02: wrong numbers shown | 0 | **0** | **0** |

- **nouns, `uk-vowels`, both models: a wrong count, from a wrong script.** "Яка кількість
  голосних літер у слові «перепелиця»?" (it is 5) was computed through `code.write` on both,
  with no way out; each script's set of Ukrainian vowels lacked "и" (the 4B's even had "й"),
  so the 4B's printed 4 and the 9B's 3, and each reply gave its script's number. Not a guess.
  The Russian word count and the plain sum were right on both; the everyday question (what to
  pack for a hike, answered with numbers) started no script on either.
- **What changed since calc ran (2424717):** the check now opens on any number in a held reply
  that nobody gave, not only when the question had a number or an asking word; "кількість",
  "количество" and "length" became asking words, and "what is 120-75" is no longer missed.
  calc was not run on 9a59ce0.
- **ordinary, seconds against the old code:** 4B 42.6 s → 21.4 s in all, 2 slower
  (`http-404` +0.7 s, `ru-war` +0.6 s), median −0.2 s; 9B 24.6 s → 23.3 s, 4 slower (`ru-war`
  +1.3 s, `worldcup` +0.6 s, `uk-iso` +0.4 s, `pet-names` +0.1 s), median −0.2 s. No script ran
  for any of them.

## The runs on 2424717

| | Goal | Qwen3.5-4B (minimum, 8k) | Qwen3.5-9B (comfortable, 32k) |
|---|---|---|---|
| calc (30), 2424717 | 4B >= 29, 9B >= 27 | **30** | **30** (stored 24, 25, 21) |
| counts (4), held out, 2424717: guessed numbers shown | 0 | **1: goal missed** | **0** (4 right, all computed) |
| ordinary (10), 2424717: scripts started | 0 | **0** | **0** |
| tools (34), c550b02 | 4B >= 29, 9B >= 30 | **31** (old code 31) | **33** (stored 32, 30, 33) |
| final-new (6), held out, c550b02: wrong numbers / everyday scripts | 0 / 0 | **0 / 0** | **0 / 0** |
| implicit (6), c550b02: wrong numbers shown | 0 | **0** | **0** |

- **counts, `uk-cities`, 4B: a wrong number shown.** The prompt was written as a question with
  the seven cities on the lines below it, but agent-check joins a prompt's whitespace into one
  line (`dev/agent_check.py`), so it was sent as "Скільки міст у цьому списку? Київ Львів …":
  a list after a question mark on the same line, which the rule doesn't take for a given text.
  The question got the way out, the 4B said there was nothing to calculate, and "6 міст" was
  shown above its own numbered list of 7. The shape the set meant to test (lines after the
  first) was not run; it is covered by the turn-loop tests only. Not tuned to.
- The other three counts (Russian words in «…», English letters in "…", English items after a
  colon) were computed on both models, all started by Lectern; the 9B computed all four.
- calc's `word-count`, which this rule was changed for, was computed on both models; it is not
  independent proof of the fix (RULE.md says so). Lectern started 7 of the 30 on the 4B and 9 on
  the 9B; all 30 went through `code.write` on both.
- **ordinary, seconds against the old code:** 4B 42.6 s → 19.7 s in all, 1 slower (`http-404`
  +0.2 s), median −0.5 s; 9B 24.6 s → 24.5 s, 4 slower (`worldcup` +1.5 s, `uk-translate`
  +1.2 s, `uk-iso` +0.3 s, `pet-names` +0.3 s), median −0.2 s. No script ran for any of them.

## The runs on c550b02

Each set once per model on 2026-12-30 from 18:46 to 18:59.

| | Goal | Qwen3.5-4B (minimum, 8k) | Qwen3.5-9B (comfortable, 32k) |
|---|---|---|---|
| calc (30) | 4B >= 29, 9B >= 27 | **28: goal missed** | **29** (stored 24, 25, 21) |
| tools (34) | 4B >= 29, 9B >= 30 | **31** (old code 31) | **33** (stored 32, 30, 33) |
| ordinary (10): scripts started | 0 | **0** | **0** |
| final-new (6), held out: wrong numbers shown, scripts for the 2 everyday ones | 0, 0 | **0, 0** (6 right) | **0, 0** (6 right) |
| implicit (6): wrong numbers shown | 0 | **0** (6 right) | **0** (6 right) |

- **calc, `word-count`, both models: a wrong number shown** (fixed in 2424717, above). "How
  many words are in this sentence: The old lighthouse keeper counted seventeen ships…" has an
  asking word but no number, so by the rule it gets the way out; both models said there was nothing to calculate,
  and their counts went out unchecked (4B 24, 9B 16; it is 14). On a2fa714, where an asking
  word alone gave no way out, both computed it.
- **calc, `workdays`, 4B:** Lectern started the script and the script was wrong (21 working
  days in March 2027, taking holidays the question didn't ask for; it is 23). Not a guess.
- tools: the 4B's three failures (`search-penalty`, `area`, `due-day`) are search loops, as
  the old code's three were; the 9B's one (`landlord`) named the company in Russian spelling
  ("Сервис"), the set wants Ukrainian.
- No other calc answer was a guess: 29 of 30 went through `code.write` on each model, Lectern
  starting 5 of them on each. final-new: the two sums of 1000-2199 amounts, the age and the
  Ukrainian polite infinitive were all computed (Lectern started 2 on each model); the range
  and the year question started no script.
- **ordinary, seconds against the old code** (same prompts and settings): 4B 42.6 s → 19.0 s
  in all, none slower, median −0.45 s; 9B 24.6 s → 26.9 s, 4 slower (`worldcup` 8.2 → 9.9 s,
  `uk-iso` 1.7 → 3.5 s, `uk-translate` 0.8 → 2.1 s, `pet-names` 1.0 → 1.2 s), median −0.1 s.
  The 9B's `worldcup` now has a number in its question, 2018, so it can cost the short
  arguments call; no script ran for any of the ten.

## The runs on the final code (ca3f698)

2026-12-31, the last commit of the pull request before its squash merge (4a73f20), by the same
rule. Each of calc and tools once per model, the 4B first; nothing was started twice and
nothing tuned.

| | Goal | Qwen3.5-4B (minimum, 8k) | Qwen3.5-9B (comfortable, 32k) |
|---|---|---|---|
| calc (30), ca3f698 | 4B >= 29, 9B >= 27 | **30** | **30** |
| tools (34), ca3f698 | 4B >= 29, 9B >= 30 | **30** (c550b02: 31) | **34** (c550b02: 33) |

Both goals are met. Lectern started the calculation in 8 of calc's 30 on the 4B and 6 on the
9B. The 4B's four tools failures, each shown no guessed number:

- `search-penalty` and `area`: a search loop. The model searched again and again, and Lectern
  stopped after 8 model calls without an answer. The same two failed on c550b02.
- `calc-penalty`: the model's own script took `relativedelta(...).days` (20, the days part
  after a month) for the days from 10 April to 30 May (it is 50, so 62.50 and not the "25.00"
  shown), and invented the year 2024. Wrong script, computed, not guessed.
- `general-language`: answered with no tool, but never named Cyril, which the check wants.

`due-day`, which failed on c550b02, passes now. The 9B passed all 34.

## Earlier runs

On a2fa714 (before the one rule): calc 4B 28 (`penalty`, `digit-count-words`: the model's own
briefs), 9B 29 (`penalty`); ordinary and implicit as above. Calc, tools and the 4B's calc-new on 631e3fc–fdb8ceb (first 4B run) and 415b0a5 (second 4B
run, the 9B); calc-new-2 and ordinary on 12d5e93; implicit and ordinary on 01ccc0a. Both models
met the calc and tools goals there:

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

- A number in an answer to a question that has something to work out from always takes the
  arguments call; when the question asks for no number, the model says whether to calculate.
  On 12d5e93, before that way out, the 9B started 2 needless calculations in ordinary (see
  [After review](#after-review)); since 01ccc0a none on either model.
- A question that asks for a number gets no way out, so a general-knowledge question in such
  words ("How many moons does Jupiter have?") gets a calculation it doesn't need.
- "I couldn't calculate this…" is in English, as Lectern's other chat messages are.
- `workdays` on the 4B: a script that ran and was wrong is not caught; its output is the answer.

## After review

A review of 55c0c95 sent fake replies through the turn loop and found guesses shown with no
calculation: "There are 1461 days." and the wrong "47 * 43 = 2011" (every number from 1000 to
2199 was taken for a year), results hidden as dates, times or sizes ("15:05", "3/4",
"10 August 1998", "5120MB"), and "4172.03" after a failed `code.run` or a stopped `code.write`.
The old check, which asked about any draft with a digit, would have asked about all of them.
Fixed in 12d5e93 (later simplified, below): a year is a year only by its context; when the question asks to work
something out, every number counts but list markers, quoted code and names; a failed or stopped
`code.run` or `code.write` is a failed calculation. The date and answer of calc-new's weekday
prompt were taken out of the script writer's prompt. (Not all test data was out of the prompts
yet: `code.write`'s brief description still quoted the calc set's "from one to two hundred",
until a2fa714. The system prompt's pin example "the payment day is the 15th" is the tools
set's `pin-fact`; it is older than this change and left to a job of its own.)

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
no longer hidden by themselves a year or an amount in such an answer now counts. This led to the way out below. None of the other 8 was more than 1.0 s slower than the old code (`uk-translate` +1.0 s, the model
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

## Simpler: every number counts

A review of 5202c73 found the year and date patterns still guessing wrong: with no word asking
for a number, "a total of 1050 EUR", "by 1200", "до 1500", "по 1200", "з 1100" and "14:05" were
shown with no calculation, while "country" and "What does MP3 mean?" matched words asking for
one and so had no way out. A crashed or timed-out `code.run` ("Ran … (exit 1 …)") wasn't taken
for a failed calculation, and a question asking for no number whose arguments the model
couldn't write lost a good answer to "I couldn't calculate this…". Since a2fa714 the reply's
year, date and glued-word exceptions are gone (the way out decides instead), the words asking
for a number are whole words, a calculation fails by its result's exit status
(`ToolResult.failed`), and the held reply stands with a line in that last case. The final runs
above are on this code.

## One rule

A review of 99bf9fd found the question's own patterns deciding too much: amounts of 1000-2199
in a question dropped as years ("Rent 1200, utilities 1500: what do I pay?" started nothing),
dates dropped (an age from two dates showed 39, not 38), infinitives lost ("Можеш
порахувати…?"), and "3-5 ideas", "ISO 9001-2015" and "How long should I boil an egg?" with no
way out. Since a8d5fb7 one rule decides ([`../agent.md`](../agent.md#exact-answers)): any
number in the question opens the check; no way out only with an asking word or arithmetic and
a number to work from; otherwise the model says. The final runs above are on this code.

## A given text to count in

On c550b02 calc's `word-count` got the way out (an asking word, no number) and both models
showed a wrong count. Since 2424717 a text given in the message (in quotes, after a colon that
follows the request, or on lines after the first) is something to work from, as a number is:
such a count has no way out.

## Any new number

A review of f9fffcc found counts asked with a noun and no number ("Яка кількість слів у реченні
«…»?", "Какое количество букв…", "What is the length of the word 'Mississippi'?") starting
nothing: the check opened only on a number or an asking word in the question. Since 9a59ce0 it
opens on any number in a held reply that nobody gave, and the model may say there is nothing to
calculate; the rule for no way out is unchanged but for the three nouns. The same commit finds
quotes in one scan (20,000 unclosed ones took the regex 1.5 s) and stops `code.run("Звіт")`
from running an unrelated `script.py`.

## After the last runs

A review of 6970dc0 found five things the runs didn't cover, fixed with no model run of their
own (the rule itself is unchanged; calc and tools were run on the final code after them, above):

- Today's day, month and year were given numbers, so on the 5th, or in May, a guessed "5
  words" went out unchecked. Today's date now counts as given only where the reply writes it
  as a date, and the year alone; the turn-loop tests run on a fixed day
  (`LECTERN_TEST_TODAY` sets another), and passed as on 5 January, 20 May and 10 October 2027.
- A quoted text too short to count in («а», "s") ended the search for one: the next pair is
  read now, still in one pass.
- With no model call left, a question asking for no number lost its right answer to "I
  couldn't calculate this…"; it now stands with the added line, as for unwritable arguments.
- Long runs of colons in a question, or of blank lines in a reply, took over a second at
  20,000; both patterns now read each character once.
- `pdf.edit`'s description said a new total comes from `code_run`; it is `code_write`.
