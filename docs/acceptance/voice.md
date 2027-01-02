# Voice acceptance

Replies read aloud by a Piper voice on the CPU (see [Models and memory](../models.md#voices) and
[The chat](../agent.md#reading-replies-aloud)). What was run, where, and what is still open.

## macOS, M4 Max (2026-11-16)

A scratch server on port 8796 from the `feature/voice-reader` worktree, its home in a scratch
folder with only the 4B chat model and the runners linked from the developer's install, so the
voices downloaded into the scratch folder:

```sh
S=<a scratch folder>; D="$HOME/Library/Application Support/Lectern"
mkdir -p $S/home/models && ln -s "$D/models/qwen3.5-4b" $S/home/models/ && ln -s "$D/runners" $S/home/
npm --prefix web run build
LECTERN_HOME=$S/home uv run lectern serve --port 8796 --no-browser
```

The chat ran on the 4B (llama-server, Metal), its replies real.

- **Russian, from the button.** A two-sentence Russian reply: **Read aloud** found `ru`, and with
  no Russian voice on disk showed "Download the Russian voice (63.2 MB)" under the reply. Its
  download finished and passed its SHA-256; **Read aloud** then spoke both sentences, the button
  going Getting the voice ready… → Stop reading → Read aloud.
- **English with a table.** Two sentences and a two-row table: `en`, the English voice downloaded
  the same way, then five sentences spoken (the two, the header row and two rows), each fetched
  while the one before it played, over 13 s.
- **The chat model stayed.** During and after reading, `GET /api/runtime` listed the 4B loaded,
  0 swaps, nothing reserved. The server log had no warning.
- **Read replies aloud.** Switched on, a Russian question sent: when its turn ended the reply was
  found as `ru` and spoken with no click. Reloading the page, the toggle still on, read nothing:
  the replayed turn isn't read.
- **More languages, through the app.** Portuguese (Tugão, whose file path has "ã") and Ukrainian
  (Ukrainian TTS, three speakers) downloaded and checked, then `POST /api/voice/language` and
  `/speak`:

  | Sentence | Found | Speech | Request, first load included |
  |---|---|---|---|
  | "O contrato termina a 3 de maio de 2027." | `pt` | 2.7 s | 0.20 s |
  | "Договір закінчується третього травня…" | `uk` | 4.1 s | 0.20 s |
  | "Договор заканчивается третьего мая." | `ru` | 2.7 s | 0.17 s |
  | A 160-character Russian sentence | | 9.6 s | 0.28 s |

  Finding the language of a 1,800-character German reply took 2 ms once py3langid's model was
  loaded.
- **Voices card.** All 23 languages by name, the four downloaded marked On this computer.
  Choosing Russian Ruslan showed its licence and note first; **Keep the voice it has** sent
  nothing.
- **piper-tts on its own** (step 1, before any app code): Russian Denis loaded in 0.11 s and spoke
  9.1 s of speech in 0.25 s.

I couldn't listen to the sound in these runs. The button's states and the requests, spaced as
long as each sentence played (Web Audio's `ended`), are the evidence that playback ran.

## Windows 11, RTX 4060 Laptop (8 GB), Core Ultra 7 155H, 16 GB (2026-12-25)

The installed app's build of `c39f6ec`, on mains power, as a scratch server on port 8796 with its
own `LECTERN_HOME`. The default voices: LJSpeech (`en`), Denis (`ru`) and Ukrainian TTS (`uk`),
203 MB, downloaded in 22 s and checked.

**A sentence, its voice loaded** (`POST /api/voice/speak`, the median of 5 idle and 3 under load;
2.3 to 4.5 s of speech for the short ones, 9.5 to 10.3 s for the long ones):

| | `en` short, long | `ru` short, long | `uk` short, long |
|---|---|---|---|
| Nothing else running | 0.20, 0.44 s | 0.26, 0.51 s | 0.11, 0.49 s |
| The 9B writing on the GPU | 0.22, 0.53 s | 0.25, 0.68 s | 0.13, 0.53 s |
| A 0.9B model writing on the CPU | 0.51, 1.11 s | 0.53, 1.23 s | 0.30, 1.08 s |

- **The first sentence after the server starts**, finding its language included: 0.9 to 1.9 s in
  six starts, and 6.4 s in the very first one, whose files Windows had probably not read before.
- **The chat model stayed** on the GPU, with 0 swaps, and wrote at 34 tokens/s while sentences
  were spoken.
- **The CPU row is not Lectern's own below-minimum tier.** Its 4B wasn't on this PC, so
  PaddleOCR-VL's language model ran in a `llama-server` beside Lectern, with 16 threads and no GPU:
  51 tokens/s alone, 50 with the reading. A 7B there left 0.2 GiB of RAM free and was stopped.
- **On the page**, in the desktop app's own browser pane (Chromium), with replies from the 9B:
  - **Read aloud** on three Russian sentences: sound 1.4 s after the click with the voice not
    loaded, 0.35 s with it loaded. Each sentence was fetched while the one before it played, and
    started within a millisecond of its end.
  - **Stop reading** ended the sound within 0.1 s.
  - **Read replies aloud**: a Ukrainian reply was found as `uk` and read with no click, sound 0.75 s
    after its language was asked for.

The sound wasn't listened to: the page's `start` and `ended` events, and samples that aren't
silence, are the evidence.

**Memory was nearly used up with the 9B loaded.** During the page's runs, with a WSL machine and
other apps open, Windows had 0.8 GiB of its 22.4 GiB commit limit left, and the test's own guard
stopped the server after the reading. Which part of it is Lectern's wasn't looked into.

## Russian numbers

**A comparison of engines by ear (2026-11-16).** Russian speech was compared on this Mac before the normalizer existed. The voices were Piper Denis as it is, Piper with RUAccent placing the stress, and Vosk TTS's Russian model (two voices), on six phrases: homographs, a date, a sum, «все/всё», «звонить», and a long sentence.
- The developer found Piper's own sound mostly fine. RUAccent (+3 GB RAM, +545 MB) and Vosk (2.4 GB RAM, 894 MB, no digits) weren't worth their cost.
- What sounded clearly better was the sum with its numbers written out by hand.

espeak-ng's reading of digits, seen in the phonemes:
- «до 15 июня» → «до пятнадцать июня»;
- «3 мая 2027 года» → «три мая … двадцать семь года»;
- «56» → one word.

**What `normalize.py` writes (checked as text, not listened to).** The tests assert these words, and the voice was not played with them:
- «до пятнадцатого июня»;
- «третьего мая две тысячи двадцать седьмого года»;
- «пятьдесят шесть» as two words;
- «полтора процента»;
- «в двадцать один тридцать».

Speed, measured on 2026-12-23 with a loop of 1,000 calls: 0.3 ms for a sentence with three numbers, beside 40–100 ms of synthesis (the latter from the 2026-11-16 comparison). The rules were also run over about 760 generated and hand-written sentences, which an AI assistant read one by one (not a person) for wrong or half readings; what it found is in the tests, and the odd readings left are listed in [The chat](../agent.md#reading-replies-aloud).

## Not run yet

- **Listening to the Russian numbers on the developer's install:** dates, sums and times in real replies.
- **The 4 GB PC, and Linux on either PC:** how long the first sentence takes on their CPUs, and
  playback in their browsers.
- **Reading while Lectern's own chat model runs on the CPU** (below the minimum tier).
- **Listening.** Whether the default voices sound right to a speaker of each language, numbers
  and dates included (espeak-ng reads them per language), and Russian stress.
- **Safari and Firefox**, and Chrome or Edge on Windows. Only Chrome on the Mac and the desktop
  app's browser pane on Windows were used.
