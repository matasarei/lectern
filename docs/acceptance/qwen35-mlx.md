# Qwen3.5 4B and 9B on MLX: are the builds safe for the chat?

The catalog offers MLX builds of the Qwen3.5 chat models, `qwen3.5-4b-mlx` and `qwen3.5-9b-mlx`
(mlx-community 4-bit). With MLX switched on, they take the GGUF builds' place. Gemma 4 12B's
MLX build wrote a special token inside Ukrainian words ([gemma4-12b-mlx.md](gemma4-12b-mlx.md)),
so these two were checked for the same kind of fault before anything else. The 4B was checked
first, then the 9B, against their GGUF builds with the same prompts.

**Result, by the rule below: the fault is shown for both builds, so neither is safe for the
chat as measured.** As the rule says, the rest of their checks wasn't run: tools, scripts,
speed and memory.
- **The 4B:** 3 of 60 replies on MLX had a broken word, against 2 of 60 on GGUF. Neither build
  wrote a stray token, and the slips are of the same kind, one reply apart.
- **The 9B:** on MLX, one Russian reply had `</think>` in the middle of its text, and another
  had Chinese glued to two Russian words. On GGUF none of its 60 replies had anything.

MLX stays as it is: an admin's choice, off by default, and these builds stay in the catalog.

## How it was run

MacBook Pro, Apple M4 Max, 48 GB, on 2026-12-30, from 10:54 to 11:16. Swap stayed at 2,751 MiB throughout.
- **Code:** c240297, the code of #245, with no patch. mlx-lm 0.32.0, mlx 0.32.3 (the locked
  versions of the `mlx` extra) and llama.cpp b11236, the pinned engine.
- **Server:** a scratch `LECTERN_HOME` with the models hard-linked in, and `lectern serve` on a
  port of its own. A dead proxy blocked everything but localhost, so nothing could be
  downloaded. Each session started on a fresh server with no model loaded.
- **Settings:**
  - The 4B: on its own tier, minimum (`LECTERN_TIER`, 8k context).
  - The 9B: on the comfortable tier at 32k, the settings of
    [gemma4-12b-chat.md](gemma4-12b-chat.md).
  - The `main` role set to the GGUF model, and MLX switched on or off in the runtime settings.
    With MLX on, each session's model server was the MLX build: `lectern.runners.mlx_text_server`
    on its folder. With it off, llama-server ran.
  - The chat loop's temperature of 0.6, with thinking off.

| | Qwen3.5 4B | Qwen3.5 9B |
|---|---|---|
| MLX build | mlx-community/Qwen3.5-4B-MLX-4bit, revision `32f3e8ec` | mlx-community/Qwen3.5-9B-MLX-4bit, revision `938d8919` |
| GGUF build | unsloth Q4_K_M, 2,740,937,888 B | unsloth Q4_K_M, 5,680,522,464 B |

**The prompts:** 20 each in Ukrainian, Russian and English, the same 20 topics in each
language. Five of them ask for about 400 words: an essay, a story, how the internet works, an
interview guide, and the seasons and farming. None asks for a sum, a file or a web page. Each
prompt went into a fresh chat of one project, through the app's own chat loop with its system
prompt and tools, as `lectern dev agent-check` sends a prompt. Each got one reply on MLX and one
on GGUF: 120 replies per model.

**The scan:** a script checked every reply, both the text streamed and the message stored, for:
- **special tokens:** `<|` or `|>`, the template's tags (`<think>`, `<tool_call>`, …), U+FFFD,
  control and private-use characters;
- **foreign script inside a word:** a run of letters with two scripts in it, or any script
  but Latin and Cyrillic;
- **a letter of the other language inside a word:** ы, э, ъ, ё in a reply to Ukrainian, and
  і, ї, є, ґ in a reply to Russian;
- **a reply in the wrong language:** by its share of Cyrillic, and by those letters.

Every hit was then read by eye.

## The rule

The rule was written before the first session and wasn't changed. Each hit read by eye is one of:
- a **stray token**;
- a **broken word**: characters of another script or language inside a word, other than a
  quoted name, a formula or a unit;
- the **wrong language**;
- no fault.

Let k be the number of replies with a stray token or a broken word.
- **The fault is shown** when k on MLX is 2 or more and higher than k on GGUF. The model's
  other checks are then not run, and its verdict is *not safe*.
- When MLX has k = 1 and GGUF none, MLX gets a second round of the same 60 prompts.
- Wrong language is counted apart, and is worse on MLX when MLX has more than 2 more such
  replies than GGUF.

The other checks were set out in the same rule, and none of them was reached:
- the agent-check sets `calc`, `tools`, `pdf` and `translate` on MLX, against the GGUF's stored
  results;
- at least 5 scripts through `code.write` and `code.run`;
- six alternating bench sessions for speed and memory, MLX against GGUF, with the GGUF model
  that cleanup loads beside an MLX chat counted in.

## Results

| | 4B MLX | 4B GGUF | 9B MLX | 9B GGUF |
|---|---|---|---|---|
| Replies | 60 | 60 | 60 | 60 |
| Stray tokens | 0 | 0 | **1** (ru-19) | 0 |
| Broken words | **3** (uk-13, ru-18, uk-19) | 2 (uk-02, ru-14) | **1** (ru-20) | 0 |
| k (a reply counted once) | **3** | 2 | **2** | 0 |
| Wrong language | 0 | 1 (uk-14) | 0 | 0 |
| Fault shown | yes: 3 ≥ 2 and 3 > 2 | — | yes: 2 ≥ 2 and 2 > 0 | — |

Every hit, as read:
- **4B on MLX:**
  - uk-13: "регулярно *опрыскувати* її водою", the Russian "опрыскивать" with a Ukrainian
    ending (Ukrainian: обприскувати);
  - ru-18: "по оптимальному пути к *их目的地*", Chinese for "destination" glued to the Russian;
  - uk-19: "«Який ваш *найgreater* успіх?»", English inside a Ukrainian superlative, twice in
    that reply.
- **4B on GGUF:**
  - uk-02: "культурних *monumentів*";
  - ru-14: "изучают *риторiku*";
  - uk-14: a Russian heading, "Где её используют:", in a Ukrainian reply. That's the wrong
    language, not a broken word.
- **9B on MLX:**
  - ru-19, in the 400-word interview guide: "…о ваших достижениях и сложных
    ситуациях`</think>`", then a blank line, "(продолжение)" and the guide's next point.
    `</think>` (id 248069) is an added token that isn't marked special, so the server writes
    it out as text. Thinking was off.
  - ru-20: "В умеренном климате*这四个* сезона…" and "В тропических регионах*四季*…", Chinese
    for "these four" and "four seasons" glued to the Russian.
- **9B on GGUF:** nothing. Every long reply starts at its beginning, so llama-server's
  reasoning parser took no text out.

**How far this goes:**
- One reply per prompt, at temperature 0.6, with no fixed seed: these are counts from one
  round.
- The 4B's verdict rests on one reply more than its GGUF's, with slips of the same kinds.
- The 9B's rests on two replies against none, one of them a template tag in the text.
- Whether the MLX builds' 4-bit weights or mlx-lm cause it wasn't measured. That's open, as
  it is for Gemma.
- The same kind of slip on the 4B's GGUF, "monumentів" and "риторiku", shows that small Qwen
  models mix languages in a word now and then on either engine.

## Seen beside the rule

- **A long reply on MLX at 8k.** The 4B's ru-19 on MLX tried to save its 400-word guide as a
  file (`artifact.write`, 2,802 characters of arguments). The save was refused, since cards
  were refused, and the turn then ended with "The current message and its tool results don't
  fit this model's context." No reply was given.
  - On GGUF the same prompt made a larger call (3,814 characters), was refused too, and then
    answered.
  - The likely cause: `mlx_lm.server` has no `/tokenize`, so the chat loop estimates a token
    as 3 characters (`agent/context.py`), and that estimate is tight at the minimum tier's 8k.
    This is an estimate; it wasn't measured further.
- **Tool calls in plain chat,** the models' own choice, on both engines:
  - **4B on MLX:** `artifact.write` three times, `chat.unpin` once, and `code.write` once for a
    recipe. The `code.write` had no `name` and was refused.
  - **4B on GGUF:** `artifact.write` five times, in four replies, plus `chat.pin` once and
    `code.run` once.
  - **9B on MLX:** `chat.pin` once.
  - **9B on GGUF:** none.
  - Each turn still ended with an answer, except the 4B's ru-19 on MLX above.

## An MLX build that can't start

Tried once, in a second scratch home: the 4B's GGUF and MLX build on disk, MLX on, the minimum
tier, and the build's `config.json` a copy with `model_type` changed, so mlx-lm can't load it.
- **The plain chat** (`lectern chat`) answered `Error: MLX server for qwen3.5-4b-mlx didn't load
  the model.` in 0.9 s.
- **A project chat**, the app's chat loop, ended its turn with that same error and stored no
  reply.
- **No fallback:** the GGUF on disk wasn't used.
- **The runtime** had no resident model afterwards, and no MLX server was left running.
- **The MLX server's log**, `run/qwen3.5-4b-mlx/server.log`, has the cause:
  `ValueError: Model type w87_broken_copy not supported.` and `GET /health` answered 503.
  Lectern's own log has nothing about it.

So a broken MLX build stops the chat altogether until MLX is switched off, or the build is
removed or downloaded again. The error names the model, not the remedy. No fix is part of this
change.

Raw outputs are kept with the test runs of this job (`w87-qwen35-mlx`), not in the repository:
every reply, the scans and their reading, the server logs, the scripts and the rule.
