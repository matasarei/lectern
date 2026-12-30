# Gemma 4 12B on MLX: why the catalog has no MLX build of it

Gemma 4 12B is in the catalog as a GGUF chat model ([gemma4-12b-chat.md](gemma4-12b-chat.md)).
Its MLX build, mlx-community/gemma-4-12B-it-4bit at revision `73bcf090` (4-bit affine, group
64, 6.8 GB on disk), was tried through Lectern's MLX server before any measured run. It failed
that first check.

**In Ukrainian it wrote Gemma's end-of-image token, `<image|>`, inside words.** It did so in
the first Ukrainian reply, and in 5 of 10 Ukrainian replies when asked directly. It never did in
English, and the GGUF build never drew that token. So the catalog has no MLX build of Gemma 4 12B.
Rejected on these numbers, with no further runs. Since then MLX has been removed from Lectern
altogether, this page among the reasons ([models.md](../models.md#mlx-removed)).

## How it was run

MacBook Pro, Apple M4 Max, 48 GB, on 2026-12-29 (the first check from 22:11 to 22:12).
- **Code:** the code of [gemma4-12b-chat.md](gemma4-12b-chat.md), plus a trial catalog entry
  `gemma-4-12b-mlx` that replaced `gemma-4-12b`. That entry was never merged.
- **Engines:** mlx-lm 0.32.0, which maps the build's model type `gemma4_unified` to its `gemma4`
  model, and llama.cpp b11236.
- **Server:** a scratch `LECTERN_HOME` with the models hard-linked in, and a port of its own. The
  comfortable tier, MLX on, and the `main` role set to Gemma 4 12B.

## The first check, through Lectern

| Check | Result |
|---|---|
| Loads through Lectern's MLX server | yes: `lectern.runners.mlx_text_server` on the build's folder |
| Plain chat, English ("In two sentences: why is the sky blue?") | clean, 43 tokens; first token 5.7 s, the load included |
| Plain chat, Ukrainian (the same question) | **no:** `<image|>` three times inside words: "розсі`<image|>`юють", "промен`<image|>`і", "розсі`<image|>`юється" |
| Tool calls (four `tools` cases) | 4 of 4 |
| Thinking off | yes: "17 times 23" answered "391" in 4 tokens |
| Scripts through `code.write` and `code.run` (four `calc` cases) | 3 of 4. In `csv-sum` the model passed `inputs` as the string `"['payments.csv']"`, and it was refused as not an array |

## The token, outside Lectern

**Directly in mlx-lm:**
- Setup: the build's own chat template, thinking off, temperature 0.6, seeds 0 to 4, two
  Ukrainian and two English prompts, up to 300 tokens each.
- Result: token 258882 (`<image|>`) in 5 of 10 Ukrainian replies, 7 times in all. Its
  probability where it was drawn was 1.0 (rounded) six times and 0.883 once.
- In English: in none of the 10 replies.

**On the GGUF build:** llama-server with Lectern's arguments, the same prompts and seeds, and the
token ids returned. Token 258882 was in 0 of the 20 replies, so llama-server isn't hiding a token
the model draws.

**Ruled out:**
- The tokenizers: both builds give the same ids for two Ukrainian sentences and one English
  one, and token 258882 is `<image|>` in both.
- The chat templates: both render a user turn with an array-typed tool parameter
  identically.

**Left, and not measured:** the build's 4-bit weights, or mlx-lm 0.32.0's `gemma4` code for this
build, which has no vision encoder. Which of the two is open.

**Not tried:** the build's `generation_config.json` lists 258882 and 258883 under
`suppress_tokens`. `mlx_lm.server` doesn't read that list, and Lectern sends no logit bias.
mlx-lm wasn't patched, and neither was tried.

**The decision:** Gemma 4 12B stays on GGUF, and no MLX build of it is in the catalog. A later
MLX build, or a later mlx-lm, would have needed this check again before it was added; with MLX
removed, none is.

Raw outputs, the probes and their scripts are kept with the test runs of that job
(`w85-gemma4-12b-mlx`), not in the repository.
