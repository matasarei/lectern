# Translation acceptance

Translation adds a `translate` role, a language's own model picked on **Settings ›
Languages** (see [Models and memory](../models.md#languages)), and the chat's `translate` tool
(see [The chat](../agent.md#translating)). Two things are measured:
- **Part 1:** how well each model translates each language, which decides what the Languages
  page offers.
- **Part 2:** whether the 4B calls `translate` when asked for a translation, and only then.

## Part 1: translation quality

### How to run it

`lectern dev translate-check` translates sentences into and out of English with each model,
through the same requests the tool sends (the translation model's own prompt, or the chat
model's), at temperature 0, and scores them with chrF (sacrebleu). The sentences were
FLORES-200 devtest (CC-BY-SA-4.0), the first 50 of each language, from the public archive,
kept in a scratch folder and not in the repository:

```sh
S=<a scratch folder>; D="$HOME/Library/Application Support/Lectern"
curl -L -o $S/flores.tgz https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz
mkdir $S/flores && tar xzf $S/flores.tgz -C $S/flores
# en.txt, uk.txt, …: one sentence per line, copied from flores200_dataset/devtest/<code>.devtest
mkdir -p $S/home/models && ln -s "$D/models/qwen3.5-4b" $S/home/models/ && ln -s "$D/runners" $S/home/
LECTERN_HOME=$S/home LECTERN_TIER=minimum uv run lectern dev translate-check $S/sentences \
  --model salamandrata-2b --model hy-mt2-1.8b --model qwen3.5-4b --sentences 50 \
  --language uk --language ru --language pl --language cs --language de --language fr \
  --language es --language it --language ja --language zh
```

It writes `src/lectern/catalog/translation_scores.yaml` as it goes, a model and language at a
time, and skips pairs already there unless `--again` is passed. The models it needs download
first, through Lectern's own manager into the scratch home.

### Results

#### MacBook Pro, Apple M4 Max, 48 GB, macOS 27.0 · llama.cpp b11236

Run on 2026-11-08 (Hy-MT3 replaced Hy-MT2 on 2026-12-28,
[below](#hy-mt3-against-hy-mt2--same-mac-llamacpp-b11236)). The scores depend on the model and
its quant, not on the computer: the tiers decide only which models a computer is offered. Each
cell is chrF into the language (from English) / out of it (into English), and their mean, which
the page compares.

**Minimum tier (4 GB):** the two small translation models against Qwen3.5-4B, the chat model.

| Language | SalamandraTA 2B | Hy-MT2 1.8B | Qwen3.5-4B |
|---|---|---|---|
| uk | 56.0 / 63.2 (59.6) | 54.3 / 63.9 (59.1) | 54.0 / 66.1 (60.0) |
| ru | 58.5 / 60.4 (59.5) | 56.4 / 61.1 (58.8) | 58.9 / 64.1 (61.5) |
| pl | 53.9 / 59.6 (56.8) | 52.7 / 59.3 (56.0) | 51.1 / 61.6 (56.4) |
| cs | 55.7 / 65.2 (60.5) | 58.5 / 63.8 (61.1) | 53.7 / 65.9 (59.8) |
| de | 62.4 / 67.7 (65.0) | 60.1 / 66.1 (63.1) | 61.6 / 69.5 (65.5) |
| fr | 72.0 / 67.5 (69.8) | 68.5 / 67.2 (67.8) | 70.7 / 70.8 (70.8) |
| es | 58.9 / 61.6 (60.2) | 56.4 / 60.9 (58.6) | 56.5 / 60.7 (58.6) |
| it | 62.6 / 61.3 (62.0) | 58.1 / 59.6 (58.9) | 59.9 / 62.2 (61.0) |
| ja | — | 43.1 / 56.4 (49.8) | 40.1 / 58.2 (49.2) |
| zh | — | 39.6 / 59.6 (49.6) | 39.7 / 60.4 (50.0) |

What it means:
- On a 4 GB card the chat model translates about as well as the small translation models.
  Most gaps in the mean are under a point, and the chat model leads in Ukrainian, Russian,
  German and French. With an option required to beat the chat model by a point
  (`MARGIN`), a 4 GB card is offered two: Czech (Hy-MT2 1.8B) and Spanish (SalamandraTA 2B).
- The direction matters. The translation models write the other language better (into
  Ukrainian 56.0 against 54.0, Czech 58.5 against 53.7, Polish 53.9 against 51.1); the chat
  model writes English better (out of Ukrainian 66.1 against 63.2). The mean hides that; a
  translation model used only for the direction it wins would do better than either.
- SalamandraTA 2B didn't stop on 2 of the 1,000 sentences (one French, one Russian): it
  repeated itself until it ran out of room. The tool then hands the text to the chat model.

**Recommended tier (8 GB):** the two 7B translation models against Qwen3.5-9B, the chat model.
The small ones (above) suit this tier too, and are compared against the 9B here.

| Language | SalamandraTA 7B | Hy-MT2 7B | SalamandraTA 2B | Hy-MT2 1.8B | Qwen3.5-9B |
|---|---|---|---|---|---|
| uk | 60.2 / 68.6 (64.4) | 57.5 / 66.0 (61.8) | 56.0 / 63.2 (59.6) | 54.3 / 63.9 (59.1) | 56.3 / 68.7 (62.5) |
| ru | 62.8 / 64.6 (63.7) | 60.5 / 64.0 (62.2) | 58.5 / 60.4 (59.5) | 56.4 / 61.1 (58.8) | 58.9 / 64.7 (61.8) |
| pl | 57.2 / 64.1 (60.6) | 56.1 / 62.2 (59.2) | 53.9 / 59.6 (56.8) | 52.7 / 59.3 (56.0) | 54.4 / 62.4 (58.4) |
| cs | 60.2 / 69.2 (64.7) | 61.7 / 67.8 (64.8) | 55.7 / 65.2 (60.5) | 58.5 / 63.8 (61.1) | 57.9 / 67.4 (62.7) |
| de | 66.1 / 70.2 (68.2) | 66.2 / 70.2 (68.2) | 62.4 / 67.7 (65.0) | 60.1 / 66.1 (63.1) | 63.7 / 68.8 (66.2) |
| fr | 75.2 / 72.5 (73.8) | 71.9 / 69.8 (70.8) | 72.0 / 67.5 (69.8) | 68.5 / 67.2 (67.8) | 72.8 / 70.6 (71.7) |
| es | 59.3 / 64.8 (62.0) | 57.5 / 61.8 (59.6) | 58.9 / 61.6 (60.2) | 56.4 / 60.9 (58.6) | 57.6 / 62.5 (60.0) |
| it | 61.9 / 65.7 (63.8) | 60.4 / 64.0 (62.2) | 62.6 / 61.3 (62.0) | 58.1 / 59.6 (58.9) | 60.7 / 64.7 (62.7) |
| ja | 41.8 / 60.5 (51.1) | 46.2 / 59.6 (52.9) | — | 43.1 / 56.4 (49.8) | 43.1 / 59.9 (51.5) |
| zh | 42.7 / 62.2 (52.5) | 44.3 / 60.9 (52.6) | — | 39.6 / 59.6 (49.6) | 44.0 / 60.9 (52.5) |

What it means:
- On an 8 GB card a translation model does help. SalamandraTA 7B beats the 9B by 1.1 to 2.3
  points in eight languages, all but Japanese (51.15 against 51.5) and Chinese (level); it is
  GPL-3.0, so it is offered as restricted.
  Hy-MT2 7B (Apache-2.0) beats it in Czech, German and Japanese, so those three languages have
  an open-licence option too. Chinese gets nothing: no model is a point ahead.
- The small models lose to the 9B everywhere, so they aren't offered on this tier.
- The direction shows again: SalamandraTA 7B leads most into the language (Ukrainian 60.2
  against 56.3, Russian 62.8 against 58.9), and about level out of it (Ukrainian 68.6 against
  68.7).

#### Hy-MT3 against Hy-MT2 · same Mac, llama.cpp b11236

Run on 2026-12-28, the same command and the same 50 sentences, one model at a time on a scratch
install. Hy-MT2 was measured again first and gave its stored scores to the decimal. Runs are
deterministic: Hy-MT3 1.8B, run twice, gave the same scores; the other models ran once. The rule
set before the run was that Hy-MT3 takes Hy-MT2's place only if no language gets worse. It was
read as each language's mean, into and out of English, on these 50 sentences; read per
direction, the 7B would not pass (below).

| Language | Hy-MT2 1.8B | Hy-MT3 1.8B | Hy-MT2 7B | Hy-MT3 7B |
|---|---|---|---|---|
| uk | 54.3 / 63.9 (59.1) | 57.4 / 65.2 (61.3) | 57.5 / 66.0 (61.8) | 59.5 / 68.0 (63.8) |
| ru | 56.4 / 61.1 (58.8) | 58.4 / 63.2 (60.8) | 60.5 / 64.0 (62.2) | 60.4 / 65.3 (62.8) |
| pl | 52.7 / 59.3 (56.0) | 55.2 / 59.8 (57.5) | 56.1 / 62.2 (59.2) | 58.3 / 63.2 (60.8) |
| cs | 58.5 / 63.8 (61.1) | 61.1 / 65.7 (63.4) | 61.7 / 67.8 (64.8) | 61.9 / 68.7 (65.3) |
| de | 60.1 / 66.1 (63.1) | 63.6 / 67.8 (65.7) | 66.2 / 70.2 (68.2) | 66.1 / 72.0 (69.0) |
| fr | 68.5 / 67.2 (67.8) | 70.1 / 70.3 (70.2) | 71.9 / 69.8 (70.8) | 73.4 / 70.6 (72.0) |
| es | 56.4 / 60.9 (58.6) | 56.5 / 61.0 (58.8) | 57.5 / 61.8 (59.6) | 59.4 / 61.7 (60.5) |
| it | 58.1 / 59.6 (58.9) | 60.9 / 62.4 (61.6) | 60.4 / 64.0 (62.2) | 61.9 / 63.6 (62.8) |
| ja | 43.1 / 56.4 (49.8) | 44.2 / 58.9 (51.5) | 46.2 / 59.6 (52.9) | 47.0 / 59.2 (53.1) |
| zh | 39.6 / 59.6 (49.6) | 41.5 / 60.8 (51.1) | 44.3 / 60.9 (52.6) | 45.7 / 61.3 (53.5) |

- **Hy-MT3 1.8B** is better in every language, both ways, by 0.1 to 3.5 points.
- **Hy-MT3 7B** has a higher mean in every language, but five directions are lower, by 0.1 to
  0.4: into German and Russian, and out of Spanish, Italian and Japanese. Both 7B models, once
  each, translated sentences 51 to 150 of those five languages:

  | Language | Hy-MT2 7B | Hy-MT3 7B |
  |---|---|---|
  | de | 65.5 / 67.2 | 66.0 / 68.3 |
  | ru | 60.2 / 62.8 | 60.2 / 62.9 |
  | es | 56.7 / 59.5 | 57.0 / 58.9 |
  | it | 60.3 / 62.3 | 62.0 / 62.1 |
  | ja | 42.6 / 59.2 | 42.9 / 59.9 |

  German, Russian and Japanese were no longer lower. Spanish and Italian into English were lower
  again, and so was Spanish's mean (57.95 against 58.1; Italian's was higher). Over all 150
  sentences, by sacrebleu's paired bootstrap (1,000 resamples), Spanish into English is 60.4
  with Hy-MT2 and 59.9 with Hy-MT3 (p = 0.15), Italian into English 62.9 and 62.6 (p = 0.20):
  too small to tell from chance, but lower on every set of sentences measured.
- **Offered:** on a 4 GB card Hy-MT3 1.8B is offered for Ukrainian, Polish, Czech, Japanese and
  Chinese (Hy-MT2 1.8B for Czech alone). On an 8 GB card Hy-MT3 7B is the open-licence option in
  seven languages (Hy-MT2 7B in three), and the best of all in Polish, Czech, German, Japanese and
  Chinese, which had no option before. Neither Hy-MT 7B model is offered for Spanish or Italian;
  SalamandraTA 7B is. Neither Hy-MT 7B beats the 9B by a point there (Hy-MT3 7B 60.55 against
  60.05, and 62.75 against 62.7). Hy-MT2 stays in the catalog for the languages that have it, and
  isn't offered any more.
- **The scores file's date,** 2026-12-28, is the day `translate-check` last wrote it. Hy-MT3 was
  measured that day, and Hy-MT2 again with the same result; the other models' scores date from
  2026-11-08. The file holds the first 50 sentences only.

**Comfortable tier:** not measured on its own. Its chat model is the 9B, the recommended tier's,
so it is offered what the recommended tier is. A roomy machine (32 GB cards, 64 GB Macs) chats
with Qwen3.5-35B-A3B, which has no scores, so it is offered nothing until that is measured.

## Part 2: does the 4B call `translate`?

### How to run it

`lectern dev agent-check --set translate` against a scratch server on the minimum tier, with
the 4B: ten requests for a translation, in Ukrainian, English and Russian, two of them for a
file, which must call `translate` with the right languages; and three that mustn't (what a
word means, a question answered in Ukrainian, which language a phrase is in). Each runs in a
fresh chat. Run each wording at least twice: the 4B varies between runs.

### Results

#### MacBook Pro, Apple M4 Max, 48 GB · llama.cpp b11236 · Qwen3.5-4B Q4_K_M

The rule is in the tool's description only: the system prompt is at its length budget.

| Run | Wording | Translations calling `translate` | Controls without it |
|---|---|---|---|
| 1 | "Use it whenever the person asks for a translation; don't translate yourself." | 7/10 | 3/3 |
| 2 | + "or what something says in another language"; `source` is the text's or file's language, "not the person's" | 9/10 | 3/3 |
| 3 | same as 2 | 9/10 | 3/3 |

In run 1 the 4B called Russian text `uk`, gave a file's source as the person's language
(`uk` to `uk`, then rewrote the file by hand when that was refused), and translated "What does
this say in English? «…»" itself. The tool now tells Ukrainian and Russian apart by their
letters, its `source` field says whose language it is, and the refusal says what to give
instead. "What does this say in English?" is still answered without the tool in every run:
it reads like asking what a word means, which mustn't call it.

## Part 3: the page and the chat in a browser

Chrome on the MacBook Pro above, a scratch server on the minimum tier (2026-11-08):
- **Settings › Languages**, opened from Models & memory's header: Czech and Spanish in "Add a
  language"; the languages measured with no better model, and those not tested yet, each in a
  line under it. (The first version said every language without an option was as good on the
  chat model, the untested ones too: fixed.)
- **Adding Spanish**: a new row on SalamandraTA 2B (its only option, so no dropdown), with
  its help (best results, 60.2 against the chat model's 58.6, open licence). Nothing was sent
  before **Download**; after it, the row said Downloaded (the model was on disk) with Remove.
- **At 390 px wide**: nothing wider than the page; the dropdown capped at 192 px; the table
  inside its card.
- **The chat**: "Traduce al inglés: …" was translated by SalamandraTA 2B
  (`translate@salamandrata-2b` among the runtime's residents) and its translation was the
  reply as it stands. "Translate into Czech: …" was translated by the chat model, with
  "Czech gets better translations from a model made for translation. Add Czech in Languages."
  under the tool's line; after reloading the page it was still there.

Not checked in the browser: a restricted model's licence acceptance and changing a model
(no restricted option and no second option on the minimum tier with these scores; both are
in the page's tests), download progress (the models were on disk), and a member's view
(in the page's tests and the API's).


## Part 3: Lectern starts a plain translation request itself

A prompt alone doesn't make every model call `translate` (Qwen3.6 35B translated by itself).
For a message that opens with the ask and names a language, Lectern now calls the tool: the
model writes only its arguments (`asks_to_translate`, [The chat](../agent.md#translating)).

**Pass rule, written before the runs:** the 13 prompts of `--set translate` on the 4B
(`LECTERN_TIER=minimum`): every plain request calls `translate` with the right target, no
question about a word or language calls it, and new must score at least what the code before it
scored. The 9B was not run (it isn't on this computer); bigger models are expected to act alike,
which isn't proven.

**Result** (MacBook Pro M4 Max, Qwen3.5-4B, llama.cpp b11236, 2027-01-02, scratch home, one run each):

| Code | Passed | Missed |
|---|---|---|
| before (origin/main 9fe6501) | 11 of 13 | `uk-to-pl`, `fr-to-en`: answered in text, no call |
| Lectern starts it | 12 of 13 | `fr-to-en`: "What does this say in English? «…»" doesn't open with the ask, so the model decides as before |

The three word and language questions called nothing, and took no extra call (no arguments
request: the test is words only). A first run of the new code scored 11 of 13, and showed two
ways the 4B writes arguments wrongly: the German letter's own words put into `text`, and "Translate
notes.md into Ukrainian" copied as the text instead of `file`. Both are now refused, and the turn
goes on with the model as before (`_is_given` in `agent/loop.py`); the run above is after that.
Decision for the 4B: keep. Raw outputs and settings: `~/Projects/lectern-test-runs/w109-translation/`.
