# M1b acceptance: the script sandbox and the coding model

The MVP plan's M1 test for exact answers: 20 calculation prompts, and none may be answered without `code.run`. `lectern dev agent-check --set calc` sends each prompt to a fresh chat and scores it on two things: did the chat use `code.run`, and does the answer contain the expected numbers. The prompts and the expected values are in `src/lectern/dev/prompts/calc.yaml`; the expected values were computed with Python.

## How to run it

```sh
uv sync && npm --prefix web ci && npm --prefix web run build
uv run lectern serve        # needs Docker or Podman running
# in a second terminal:
uv run lectern dev agent-check --set calc
```

The first calculation asks two things with cards: whether to download the coding model, and whether to build the sandbox image. `agent-check` answers both with Allow (`--no-allow-cards` answers Don't allow instead). Each run leaves an "agent-check calc" project behind, so the scripts and the chats can be looked at afterwards.

## Results

### MacBook Pro, Apple M4 Max, 48 GB, macOS 27.0 · Docker 29.4.3 · llama.cpp b11236

Run on 2026-09-29 with `LECTERN_TIER=minimum`: the main model is Qwen3.5-4B Q4_K_M, the coding model Qwen2.5-Coder-1.5B Q4_K_M. These are the smallest models Lectern ships.

**First use.** The first prompt went through both cards, and passed in 151.6 s. That time covers:
- downloading the coding model (1.1 GB);
- building `lectern-sandbox:1` (429 MB);
- writing, testing and running the script.

**Run 1: 11/20 passed.**
- `code.run` was used in 14/20.
- The other 6 answers came from `code.write`'s result, which included the test run's output. Those numbers still came from a script, but not through `code.run`.
- Fixed: `code.write` now says only that the test passed and asks for `code.run`, which returns the stored test run at once.

**Run 2, after the fix: 16/20 passed.**

| Prompt | Tools | Answer | Expected | |
|---|---|---|---|---|
| percent | write, run | 409.5 | 409.5 | pass |
| sum | write, run | 4172.04 | 4172.04 | pass |
| days-between | write, run | 598 days | 598 | pass |
| penalty | write, run | 62.50 UAH | 62.50 | pass |
| compound | write, run | 14,795.11 | 14795.11 | pass |
| miles | write, run | 115.87 km | 115.87 | pass |
| weekday | write, run | Friday | Saturday | **wrong** |
| mean | write, run | 23.5 | 23.5 | pass |
| median | write, run | 23 | 23 | pass |
| stdev | write, run | 2.0 | 2 | pass |
| increase | write, run | 15% | 15 | pass |
| workdays | write, run | 23 | 23 | pass |
| durations | write, run | 7 h 26 min | 9 h 25 min | **wrong** |
| vat | write, run | 300.00 | 250 | **wrong** |
| ratio | write, run | 300 / 500 / 200 | 300 / 500 / 200 | pass |
| power | write, run | 1,099,511,627,776 | same | pass |
| csv-sum | write ×4, find, read, run | 1313.25 | 1313.25 | pass |
| csv-mean | write, run | 262.65 | 262.65 | pass |
| csv-count | find, read, write ×6 | none: hit the 8-call limit | 3 | **no answer** |
| xlsx-sum | write ×2, run | 39.25 | 39.25 | pass |

- **The criterion is met:** no calculation was answered without `code.run`. 19 of 20 used it. The one that didn't gave no answer at all: it ran out of model calls and said so.
- **Right answers:** 16 of 20.
- **Time:** about 2 to 4 s per prompt once both models and the image are in place. The longest were 15 s (csv-sum) and 38 s (csv-count), which needed several tries at the script.

### Where the wrong answers came from

The scripts in each run's project show which model made each mistake:
- **weekday:** the script was right. It printed `weekday()` = 5, which is Saturday when Monday is 0. The main model read 5 as Friday. A script that prints the day's name avoids this; the coder prompt could ask for readable output.
- **durations:** the coding model's mistake. Its script added 3:47 to 3:47 and never used 5:38 (seen in run 1; run 2 gave a different wrong total).
- **vat:** the main model's brief gave the wrong formula: 20% of the gross price, where the VAT included in it is gross − gross/1.2. The coder did what it was told.
- **csv-count:** the scripts kept failing their test run and the turn hit the 8-call limit. In run 1 the same prompt passed.
- **In run 1, the penalty** was wrong because the brief left out that it was April's rent. In run 2 the brief kept it, and the answer was right.

**So there are three kinds of mistake:**
- a brief that loses or distorts a fact (main model, 4B);
- a script with wrong logic (coder, 1.5B);
- reading the output wrongly (main model).

The test run only catches scripts that crash. Bigger models on the recommended and comfortable tiers should make fewer of these mistakes; that's the next thing to measure. Tighter coder rules (print labelled, human-readable results) would help both models.

### Again on 2026-10-15: the rule broken, by the general-knowledge prompt

The same Mac and models (`LECTERN_TIER=minimum`: Qwen3.5-4B, Qwen2.5-Coder-1.5B), a scratch home with the models linked in, Docker 29.4.3. Run twice: on the MVP plan's integration tree (`origin/main` + its branches, none of which touches the prompt) and on `origin/main` itself (`0c7aa5a`).

| | Integration tree | `origin/main` |
|---|---|---|
| Passed | 11/20 | 8/20 |
| `code.run` used | 11/20 | 11/20 |
| Right answer | 19/20 | 16/20 |

**The criterion is not met:** on each tree 9 prompts were answered without `code.run`. On both: weekday, median, increase, workdays, durations, power and xlsx-sum; on the integration tree also vat and ratio, on `origin/main` also percent and days-between. The answers say why: "That's general knowledge, not from the project's files", or "This is a simple calculation, so I can compute it directly". The cause is the prompt's rule for general questions (`src/lectern/agent/prompts.py`, from `68300aa` and `e92e5de`, 2026-10-08, backlog #11): a 4B reads a sum with no file in it as general knowledge, and the rule lets it answer from what it knows. Most of those answers were right, which is the danger the rule against it exists for. Still to fix: exact results go through `code_run` whatever the question is about; measured by this set, several runs.

Also: **xlsx-sum** failed on both (the scripts failed 3–5 times reading `hours.xlsx`), and **csv-count** on `origin/main` ran out of model calls (it passed on the other tree; in September it passed in run 1 and ran out in run 2). Not looked into.

### Again on 2026-10-17: the rule met, by a check in the loop

The prompt can't hold the rule on a 4B: on `main`'s prompt (#82) `code.run` was used in 16, 15, 15 and 14 of 20, and any wording that lets a general question be answered from memory also lets sums through. Forcing a tool call in the request isn't possible either: `tool_choice: "required"` isn't enforced by llama.cpp b11236 with this model's template, and MLX's server has no `tool_choice`. So the loop checks the reply instead (`src/lectern/agent/loop.py`, `EXACT_CHECK` in `prompts.py`):
- when the sandbox is running, the message has a number in it, and the reply came without any tool, the reply is held back, not streamed;
- the model is asked once whether it states an exact result;
- if it does, it computes it with `code_write` and `code_run`, and the held reply is never shown;
- if not, it says `NO_CALC` and the held reply is the answer.

(Since replaced: Lectern now starts the calculation itself instead of asking, and `code.write`
returns the output: [`lectern-runs-calculations.md`](lectern-runs-calculations.md).)

The same Mac and models (`LECTERN_TIER=minimum`: Qwen3.5-4B, Qwen2.5-Coder-1.5B), a scratch home with the models linked in, Docker 29.4.3, the branch `fix/m1b-exact-results-check` (`19e0bca`, on `main` `32f91a1`).

| Run | `code.run` used | Passed | Right answer |
|---|---|---|---|
| 1 | 20/20 | 19/20 | 19/20 |
| 2 | 20/20 | 18/20 | 18/20 |
| 3 | 19/20 | 18/20 | 18/20 |

**The criterion is met:** in three runs, no calculation was answered without a tool. The one prompt without `code.run`, xlsx-sum in run 3, gave no answer at all: it ran out of model calls trying to read `hours.xlsx`, as on 2026-10-15. Every other failure came from a script, or from the scoring:
- weekday: "Thursday", where it was a Saturday;
- penalty: 6,250.00, where it is 62.50;
- vat: 300.00, where it is 250.00;
- csv-count: "Three payments…", the right count written as a word, where the set looks for the number 3.

The first three are the coder's mistakes, the gap described above, not the rule.

After the review's fixes (`7a17d87`), the calc set was run twice more. The check now:
- runs only when the turn answers the person's message itself, not on a follow-up;
- holds a reply only up to 1,500 characters, then streams the rest unchecked;
- skips an empty reply.

Since 2026-10-19 the whole reply is held, however long: a sum worked out from memory can run past 1,500 characters (March 2027's working days, day by day, in 1,917 on 2026-10-18), and was then shown unchecked. On `main` before the change, none of 57 turns with a number in the question (calc set three times, tools set once) got a text reply first, so the wait is rarely paid.

Since 2026-10-19 a reply after tools that only read the project (`project.list`, `project.find`, `project.search`, `document.outline`, `document.read`) is held and checked too: csv-count, in 2 of 3 runs that day, found `payments.csv`, read it, and counted in text without `code.run`. A reply after any other tool is still not checked (a follow-up after an OCR session answers that tool's result).

`code.run` was used in 20 and 19 of 20. The one without it was xlsx-sum again: it called tools, but its scripts couldn't read the file. The wrong answers again came from scripts (penalty 25.00, vat 300.00).

The check costs nothing where it doesn't apply, and didn't break the general questions:
- **The tools set** (34 prompts): 33 and 32 passed, against 30 and 30 on `main`. The failures are the known ones: due-day ran out of model calls in its search loops (both runs), and find-notes once.
- **"What do you know about Old Church Slavonic?"** (Russian and English, 5 runs each): all 10 answered from general knowledge, none refused. Two Russian answers didn't name Cyril, which the set looks for. Those questions have no number, so the check never ran on them.

### Again on 2026-10-23: a count in words isn't checked

Two prompts added after the 20: "You write down the numbers from 1 to 200. How many times do you write the digit 1?" (`digit-count`, 140), and the same question with the numbers in words (`digit-count-words`). The words one has no digit, so the loop's check (`_may_check` in `src/lectern/agent/loop.py`) doesn't run on it. The same Mac and models (`LECTERN_TIER=minimum`), on `main` `33fc8fc` with the two prompts added.

| Run | Passed | `code.run` used | Right answer | digit-count | digit-count-words |
|---|---|---|---|---|---|
| 1 | 18/22 | 21/22 | 19/22 | 140, through `code.run` | 140, no tool |
| 2 | 19/22 | 21/22 | 20/22 | 140, through `code.run` | 140, no tool |
| 3 | 18/22 | 21/22 | 19/22 | 140, through `code.run` | 140, no tool |

**The gap is real:** in all three runs the words question was answered from memory, opening with "This is general knowledge, not from the project's files", and worked out place by place in the text. The number was right each time, which is the danger the rule is there for: nothing checked it. With a digit in the question, the check holds the rule (3 of 3 through `code.run`).

The 20 original prompts: `code.run` in 20/20 every run; passed 17, 18, 17. The wrong answers came from scripts, as before: vat 300.00 (twice) and 1,250.00, where it is 250.00; penalty 0.64, 25.00 and 6,250.00, where it is 62.50; workdays 31 and 27, where it is 23 (right in run 2).

**Fixed the same day** (`e2b01e6`): every reply to the person's message given without a tool is held while the sandbox runs, and the draft decides: one with a number in it is checked, one without is shown at once with no second model call. The same Mac, models and scratch home:

| Run | Passed | `code.run` used | Right answer | digit-count | digit-count-words |
|---|---|---|---|---|---|
| 1 | 20/22 | 22/22 | 20/22 | 140, through `code.run` | 140, through `code.run` |
| 2 | 20/22 | 22/22 | 20/22 | 140, through `code.run` | 21, through `code.run` |
| 3 | 22/22 | 22/22 | 22/22 | 140, through `code.run` | 140, through `code.run` |

No prompt was answered without `code.run`. The wrong answers came from scripts: digit-count-words' brief in run 2 said "1 to 100"; sum 3,191.04 (where it is 4,172.04) and workdays 22 and 29 (where it is 23).

**The tools set** (34 prompts), twice: 30 and 29 passed, right tools 34/34 both times, so the check started no stray `code.write`. The failures aren't the check's: area, search-penalty, due-day and quote-3-3 ran out of model calls in search loops (tool calls, which are never checked); write-summary saved the file but didn't name it ("Done.", as in an earlier run on `main`); general-language's Russian answer didn't name Cyril (as before); calc-penalty's script gave 0.25. Earlier runs of the set: 28 to 33.

**What it costs:** a reply with no tool now appears whole instead of streaming in. On the tools set's six prompts answered without a tool (greeting, general questions), the whole reply took 0.3–2.5 s, 0.96 s on average, against 1.04 s before (the general-history answer has a year in it, so it is checked: 1.1 s against 0.9 s). On a slower card the wait grows with the reply's length.

**The wrong range in a brief** (`5436f06`): run 2's 21 came from the 4B's brief, which turned "from one to two hundred" into "from 1 to 100". The coder gets the person's words too, with the rule that they win over the task, but the 1.5B followed the task and counted 21, right for the wrong range. digit-count-words alone, 15 runs each:

| `code_write`'s brief asks for the person's numbers… | Brief's range right | Answer 140 |
|---|---|---|
| "as they gave them" (before) | 12/15: three said 1 to 100, one of them then wrote a second brief for 1 to 200 | 13/15 |
| "copied as they wrote them, in words when they wrote words" (after) | 15/15 | 15/15 |

The 4B still wrote the range in digits every time, but correctly. Three wrong in 15 isn't far from none, so this may be partly luck. The whole calc set twice after the change: 18 and 20 of 22, `code.run` in 21 and 22. The failures are the known ones (workdays' brief stating March 2027's weekdays from memory; the penalty, durations and csv-count scripts) and one not seen before: stdev's script name ended in `.py` twice, which the name pattern refuses.

### Again on 2026-11-16: with web search off, current facts went to `code.write`

Seen in a chat: asked "какая последняя версия php" with web search off (the default), the 4B called `code.write`. The coding model's download (9.0 GB) was offered, and its script ran `php -v` and, when that failed in the sandbox, returned a hard-coded "8.2.0", which the chat gave as the answer.

Replayed on this Mac, MLX on (`qwen3.5-4b-mlx`): the stored turn's first model call (system prompt, tools, messages 1–9), sent to a second copy of the model server, then, as the loop does, the exact-results check on a text draft with a digit in it.

| System prompt | Tools | Ended in `code.write` | Answered | Searched |
|---|---|---|---|---|
| as before | no web tools | 8/12 | 2/12 | — |
| with the web-off line (`WEB_OFF` in `src/lectern/agent/prompts.py`) | no web tools | 1/12 | 10/12 | — |
| as before (first call only) | web tools | 0/8 | 2/8 | 6/8 (`web_search` or `wiki_lookup`) |

The rest, 2/12 then 1/12, ended in a stray `chat_unpin` that the check returned; it is not this line's. A date difference ("Сколько дней между 3 марта 2024 и 17 сентября 2025?") went to `code.write` 8/8 with the line as without it. The line is sent only while web search is off.

### Again on 2026-12-26: an Excel file by name went to the web first (#225)

Seen while writing the user guides: asked "What is the total amount in spend.xlsx for each category?" with web search on, the 4B found the file, read its note "no text to read in this kind of file", and asked to search the web. Attached, or with "with a script" in the question, it wrote the script.

Tried on this Mac: a scratch server from the `fix/xlsx-note-script` worktree, `LECTERN_TIER=recommended` (the 4B on llama.cpp b11236, Metal, 16k context), the coder `qwen2.5-coder-14b`, web search on, the sandbox in Docker 29.4.3. A made-up `spend.xlsx` (10 rows in four categories), the issue's question in a fresh project and chat each time. Every web card was answered Cancel, so no search was sent; every other card Allow.

| Note for an XLSX | Called `web.search` (refused) | Wrote and ran a script | Right totals |
|---|---|---|---|
| "no text to read in this kind of file" | 7/10 | 10/10 | 10/10 |
| "a spreadsheet, which a script can read" (`SPREADSHEET_NOTE` in `src/lectern/projects/text.py`) | 0/10 | 10/10 | 10/10 |

With the old note, each refused search was followed by the script. With the new one, every turn was `project.find`, `code.write`, `code.run`. The note is written when a file is imported: an XLSX imported before keeps the old one until it is imported again.

## Notes

- **Real-engine tests** (`pytest -m sandbox` with `LECTERN_TEST_SANDBOX_IMAGE=python:3-slim`) pass on this Mac:
  - the container runs as uid 65534 and the network is blocked;
  - `/job`, `/in` and `/usr` are read-only, and the input file is left untouched;
  - `/out` is collected;
  - a run is killed at its time limit.
- **Not checked yet:** rootless Podman, where the Linux server has Podman. MLX as either model.

## The scripts' own answers (2026-10-19)

The calc set checks the final answer; on 2026-10-19 every wrong script output was also traced
to its cause, from the brief the chat wrote and the script the coder returned.

**Before** (9 calc runs, minimum tier, Qwen2.5-Coder 1.5B): 13 wrong script outputs. 7 came
from the brief: the 4B put in facts it worked out from memory ("20 days late", "due 10 May",
"1 March 2027 is a Sunday", VAT = gross / (1 + rate), "inclusive of both dates"), and the coder,
which saw only the brief, followed them. 6 were the coder's own mistakes on a correct brief.

**The change:** the coder also gets the person's own message, which wins over the brief on a
number, a date or a condition; and the chat's rule says to copy the person's numbers and dates
into the brief as given (code.write's brief field: work nothing out there, the script does).

| 3 calc runs each | calc passed | brief-caused | coder's own |
|---|---|---|---|
| 1.5B, both changes | 17, 19, 17 | 1 | 6 |
| 1.5B, the brief rule alone | 18, 18, 20 | 1 | about 6 |
| 7B (recommended tier), both changes | 19, 19, 19 | 1 | 2 |

The brief-caused mistakes fell from 7 in 9 runs to 1 in 3. The coder's own stay: on the 1.5B
about two a run, varying from try to try; on the 7B two, both the same one. Both coders read
"VAT included in a gross price" as gross × rate (300 instead of 250), with the question in
front of them.

**Tried and taken out:** writing every script twice and answering only when they agree (a
third deciding). On the 1.5B: calc 18, 18, 19; 56% more time per calculation (3.9 s → 6.1 s);
3 of its 4 "couldn't be confirmed" results were false (the same result printed with other
labels or decimals, or equal to a number in the question), one turn ended with no answer, and
two scripts agree on a mistake they share (VAT). Its criterion (at most one of the coder's
mistakes reaching the answer in 3 runs) wasn't met, so it was reverted.

**VAT, again on 2026-10-20:** the coder's rules now carry a worked example of a tax included in
a price (120.00 * 0.2 / 1.2) and of one on a net price. Asked alone, 10 times each, every
script run in the sandbox: the 7B returned 250 in 9 of 10 (300 before, 10 of 10), and "20% VAT
on a net price of 1,250.00" stayed 250 in 10 of 10; the 1.5B still returns 300 in 10 of 10.
The calc set, 2 runs each: 7B 20, 18 (vat right in both), 1.5B 18, 18 (vat right in one). A
rule with the formula and no example (amount * rate / (1 + rate)) fixed the 7B too, but broke
the net-price case in 4 of 10, so it wasn't used. On the minimum tier the VAT mistake stays.

