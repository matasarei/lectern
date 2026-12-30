# Qwen3.5 4B and 9B on MLX: are the builds safe for the chat?

The catalog offered MLX builds of the Qwen3.5 chat models, `qwen3.5-4b-mlx` and `qwen3.5-9b-mlx`
(mlx-community 4-bit). With MLX switched on, they took the GGUF builds' place. Gemma 4 12B's
MLX build wrote a special token inside Ukrainian words ([gemma4-12b-mlx.md](gemma4-12b-mlx.md)),
so these two were checked for the same kind of fault before anything else. The 4B was checked
first, then the 9B, against their GGUF builds with the same prompts.

**Outcome: MLX was removed from Lectern** ([models.md](../models.md#mlx-removed)). The user
decided it after the 4B's second round, choosing precision and one well-tested path over a
second engine. The measurements below don't show a fault on every MLX build. What was measured:
- **First round, 60 replies a build, by the first rule:** the fault was shown for both, so
  neither was safe by that rule.
  - The 4B: 3 replies with a broken word on MLX, against 2 on GGUF, and no stray token on
    either.
  - The 9B: on MLX one Russian reply had `</think>` in the middle of its text, and another had
    Chinese glued to two Russian words. On GGUF none of its 60 replies had anything.
- **Why a second round:** 3 against 2 and 2 against 0, of 60, are within chance (one-sided
  Fisher, p = 0.50 and p = 0.25). The slips also differ from Gemma's fault, where one special
  token came back again and again.
- **Second round, the 4B, 180 replies an arm, by a rule written beforehand:** no fault shown.
  - MLX as shipped: no stray token, 4 broken words and 2 wrong-language replies, against 0, 5
    and 1 on GGUF.
  - MLX with llama-server's sampling: 0, 5 and 0.
- **The 9B's second round wasn't run:** stopped by the user's decision. So it has only its
  first round: `</think>` once and Chinese inside Russian words once, in 60 replies, against
  none on GGUF. That is within chance and wasn't repeated. Whether matched sampling changes it
  is untested.
- **Found before the second round:** the two servers didn't sample the same way. mlx-lm drew from
  the whole distribution at temperature 0.6; llama-server cut its tail
  ([below](#sampling-on-the-two-servers)).

Tools, scripts, speed and memory on MLX weren't measured.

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

## Second round

Asked for by the lead after the first round. The first rule and its result above stand as
written. The second round has a rule of its own, appended to the same rule file before its
first session, and is judged on its own replies only.

### Sampling on the two servers

Read from the code and from the servers' own output, before any second-round session:
- **Lectern:** the chat loop sends `temperature` 0.6 and no other sampling value
  (`agent/loop.py`). Neither server was started with sampling flags.
- **llama-server b11236:** the first round's 9B GGUF session logs
  `top_k = 40, top_p = 0.950, min_p = 0.050` at each of its 98 slot launches, with temperature
  0.600 and the repeat, frequency and presence penalties off. The source is its llama-server
  log, `runs/lang-9b-gguf/run-dir/qwen3.5-9b/server.log`, in the job's test-run folder. The
  GGUFs have no `general.sampling.*` keys, so these are llama.cpp's own defaults.
- **mlx-lm 0.32.0:** `server.py` takes `top_p`, `top_k` and `min_p` from the request, else from
  its command line, which defaults to 1.0, 0 (off) and 0.0 (off), with the penalties off. The
  Qwen MLX builds have no `generation_config.json`.
- **So** on MLX the chat drew each token from the whole distribution at 0.6, rare tokens
  included, and on GGUF the tail was cut. Both servers take a `seed` per request.

### Rule and arms

Three arms per model, each 3 rounds of the same 60 prompts, so 180 replies per arm:
- **A:** MLX as shipped, temperature only.
- **B:** GGUF as shipped.
- **C:** MLX with llama-server's values sent in the request: `top_k` 40, `top_p` 0.95,
  `min_p` 0.05.

How the sessions ran:
- The seed and C's values were added to the chat request by a test-only patch to the chat loop,
  never committed. The server log shows what each call sent.
- Seeds were 100000 × the round, plus the call's number in the session.
- The arms were interleaved one session at a time: A B C, then B C A, then C A B.

Every scanner hit was read by eye, with the classes of the first rule. Each was counted as one
of three counts of replies:
- **S:** a stray token;
- **W:** a broken word;
- **L:** wrong language.

How each MLX arm was judged against B, by a one-sided Fisher exact test on each count:
- **Fault shown:** MLX higher and p < 0.017 for any of the three (0.05 shared by three).
- **No fault:** p ≥ 0.10 for all three.
- **Unclear:** anything between, or an arm with fewer than 180 scored replies.

At 180 replies this test can't see a small rise, such as 2 % against 1 %. "No fault" means no
rise that this size of sample can show. It doesn't prove there is none.

### The 4B, 11:42 to 13:00 on 2026-12-30

All nine sessions ran to the end, with 60 replies each, and swap stayed at 2,743 MiB.

| | A, MLX as shipped | B, GGUF | C, MLX with llama-server's sampling |
|---|---|---|---|
| Replies | 180 | 180 | 180 |
| S, stray tokens | 0 | 0 | 0 |
| W, broken words | 4 | 5 | 5 |
| L, wrong language | 2 | 1 | 0 |
| p against B (S, W, L) | 1.0, 0.75, 0.50 | — | 1.0, 0.62, 1.0 |
| Outcome | no fault | — | no fault |

Every hit, as read:
- **A:**
  - W: "Евaporator" (uk-08), "Эvapоратор" (ru-08), "опрыскувальний" (uk-13), and "заліזній"
    (uk-17), which has a Hebrew letter in it;
  - L: two Ukrainian prompts answered wholly in English (uk-13 and uk-07).
- **B:**
  - W: "опрыскування" (uk-13), "коротkohові" (uk-01), "мы呼 out" (ru-05), "розпыскуванні"
    (uk-08) and "Рouters" (ru-18);
  - L: one: asked in Russian for a polite letter, the model wrote it in English and said why, in
    Russian (ru-10). The prompt named no language, so it was counted by the rule's letter.
- **C:**
  - W: "опрыскувач" (uk-13), "Евaporator" twice (uk-08), "піддоны" (uk-13) and "выставки"
    (uk-16);
  - L: none.
- **Replies that ended in an error were counted as no fault,** as in the first round:
  - "doesn't fit this model's context": 3 in A and 3 in C, none in B;
  - one chat.pin call over its 300-character limit in B.

What the 4B's second round shows, and what it doesn't:
- **No stray token** in 540 replies, on either engine, with either sampling.
- **The broken words are the same kinds on both engines,** and at the same rate, such as the
  Russian ы in a Ukrainian word and Latin letters inside a Cyrillic one.
- **The context ending on MLX only,** 6 against 0, fits the first round's finding below: the
  estimated token count, an estimate here too.
- **The 9B wasn't run:** stopped by the user's decision, before its first second-round session.
  So it has only its first round. That round's `</think>` and Chinese inside Russian words
  were within chance by the test above, and the second round was meant to settle that. How
  matched sampling would change the 9B is untested.
- **Not run for either model:** the sets, scripts, speed and memory that a pass would have
  led to.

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

So a broken MLX build stopped the chat altogether until MLX was switched off, or the build was
removed or downloaded again. The error named the model, not the remedy. With MLX removed this
no longer applies.

Raw outputs are kept with the test runs of this job (`w87-qwen35-mlx`), not in the repository:
every reply of both rounds, the scans and their reading, the server logs, the scripts, the
test-only patch and the rule with its second-round part.
