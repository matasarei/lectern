# Models and memory

Lectern runs every model on the machine it's installed on, each in a runner process of its
own (a voice and the layout model are the exceptions, [below](#voices)), and decides which ones stay in memory. On a small GPU, swapping models is the normal way
it works. The code is in `src/lectern/hardware/`, `catalog/`, `runtime/`, `runners/` and
`downloads/`.

## Roles

A module asks for a **role**, not a model:

| Role | What it does |
|---|---|
| `main` | the chat |
| `ocr` | reads printed pages |
| `ocr.hand` | reads pages marked handwritten |
| `code` | writes the scripts the chat runs in the [sandbox](agent.md#the-script-sandbox) |
| `image` | makes pictures for the chat's [`image.generate`](agent.md#making-pictures) |
| `translate` | translates to and from the languages added on the Languages page ([below](#languages)) |
| `voice` | reads the chat's replies aloud, a voice per language ([below](#voices)) |
| `layout` | finds tables and pictures on scanned pages ([below](#the-layout-model)) |

Cleaning up OCR pages has a choice of its own, `clean`: the chat's model unless another is
picked.

An admin picks a model for each role on the **Models & memory** page, except `translate` and
`voice`, whose models are picked per language, and `layout`, which has one model. Any model the catalog
lists for that role can be chosen; one meant for a bigger tier is marked as more than this
computer is meant for. A change applies from the next reply.

## Hardware tiers

The hardware is probed at every start (`hardware/probe.py`): NVIDIA cards through NVML, AMD
and Intel cards through the Vulkan build of llama-server, Apple Silicon through `sysctl`, RAM
through psutil. The tier comes from the largest GPU (`hardware/tiers.py`):

| Tier | PC: GPU memory | Mac: GPU budget | Chat model | Chat context |
|---|---|---|---|---|
| Comfortable | ≥ 15 GiB | ≥ 20 GiB (32 GB Macs and up) | Qwen3.5-9B; Qwen3.5-35B-A3B when roomy | 32k |
| Recommended | ≥ 7.5 GiB | ≥ 10 GiB (16 GB Macs) | Qwen3.5-9B | 16k |
| Minimum | ≥ 3.5 GiB | ≥ 5 GiB (8 GB Macs) | Qwen3.5-4B | 8k |
| Below minimum | no usable GPU | | Qwen3.5-4B on the CPU | 8k |

A comfortable machine with room to spare is *roomy*: a card with ≥ 30 GiB (32 GB cards) or a
Mac budget of ≥ 45 GiB (64 GB Macs and up; `ROOMY_MIN_*` in `hardware/tiers.py`). Only there is
Qwen3.5-35B-A3B the chat's default. On the other comfortable machines it is the 9B: Lectern is a
chatbot first, and the 9B loads and switches fast and leaves memory, power and heat for OCR
and the rest of the computer. An admin can still choose the 35B there; it is
listed as suiting the machine. Being roomy changes the chat's default only, never another
role's.

A PC with less than 14 GiB of RAM is held at the minimum tier. `LECTERN_TIER` overrides the
detected tier, for testing a small tier on a big machine (a machine held below comfortable is
never roomy). When the tier changes, the *recommended* marks move, and a role without a chosen
model keeps the largest suitable model already on disk. The same happens to the chat when only
roomy changes, and on the first start after the update that made the 9B the default on
comfortable machines that aren't roomy: one that used the 35B as its default and has it on disk
but not the 9B keeps the 35B, now as its choice, and Models & memory marks the 9B as
recommended (with only the 4B on disk, it keeps the 4B). Where the 9B is on disk the chat moves
to it, and so do cleanup of scanned pages and translation, which follow the chat model; such a
machine is then offered the translation models measured better than the 9B. A role an admin
gave another model than the recommended one keeps it. Choosing the recommended model stores no
choice, so an admin who chose the 35B while it was recommended, with the 9B on disk too, moves
to the 9B.

## The catalog

`src/lectern/catalog/models.yaml` lists every model Lectern can download: its Hugging Face
repository and the exact revision, each file's size and SHA-256, the licence, the roles, the
context per tier and which tiers it is the default for. Defaults:

| Role | Below minimum / Minimum | Recommended | Comfortable |
|---|---|---|---|
| `main` | Qwen3.5-4B Q4_K_M (2.7 GB) | Qwen3.5-9B Q4_K_M (5.7 GB) | same; roomy: Qwen3.5-35B-A3B Q4_K_M (22 GB) |
| `ocr` | PaddleOCR-VL-1.6 F16 (1.8 GB), 8k context | same | same |
| `ocr.hand` | Qwen3-VL-4B Q4_K_M (3.0 GB) | Qwen3-VL-8B Q4_K_M (5.8 GB) | same, 8k context |
| `code` | the chat's model: nothing more | same | same |
| `image` | FLUX.2 klein 4B Q4_0 (5.2 GB) | FLUX.2 klein 4B Q8_0 (7.0 GB) | same |

Sizes include the vision models' projector files, and an image model's text encoder and VAE. Every default has a permissive licence
(Apache-2.0); the catalog refuses to load otherwise. Two models with restricted licences can
be chosen but are never a default: Chandra OCR 2 for handwriting and Qwen2.5-Coder-3B. The
licence is shown, and has to be accepted, before any download.

The `code` role, which writes `code.write`'s scripts, has no default of its own: it gets the
chat's model, whichever that is, and writes on the chat's server, so no second model is loaded
or downloaded for it ([writing the scripts](agent.md#writing-the-scripts)). The Qwen2.5-Coders (1.5B,
3B, 7B and 14B) are in the catalog for an admin to choose, and then load beside the chat model.
On an install that had one as its default, the scripts move to the chat model at the update,
the coder on disk included: a coder there doesn't become the role's choice, and keeping an
installed model for a role on a tier change leaves this role alone. A coder an admin chose
stays. Nothing is deleted: **Installed models** marks a coder nothing uses as not needed, for
an admin to remove. The catalog also has Z-Image-Turbo (Q4_K, 6.7 GB) as a second image model
to choose.

Qwen3.6-35B-A3B was measured against the roomy machines' Qwen3.5-35B-A3B and isn't in the
catalog. It is as fast, but calls `code.run` and `translate` less often, so it did worse on
the chat's checks ([acceptance/qwen36-chat.md](acceptance/qwen36-chat.md)).

Gemma 4 12B (unsloth Q4_K_M, 7.1 GB, Apache-2.0) is in the catalog as a chat model to choose,
with no default. Measured against Qwen3.5-9B for the comfortable tier
([acceptance/gemma4-12b-chat.md](acceptance/gemma4-12b-chat.md)), it passed 269 of the chat's
285 checks against 237, and ran a script for every calculation. It is a third slower. Its
llama-server reached 22.7 GB RSS in a 100-turn chat, against 10.8 GB for the 9B there and
12.3 GB at the 9B's peak over a whole run (measured).

That growth is llama.cpp's context checkpoints (measured,
[Memory in long chats](acceptance/gemma4-12b-chat.md#memory-in-long-chats)). For a model with
windowed attention, llama-server keeps copies per slot of a sequence's window cache, so that it
need not read a prompt again; 32 of them by default. They are 320 MiB each for Gemma at 32k. The
100-turn chat's slot held 31 of them (9,920 MiB), while the prompt cache (`--cache-ram`) was
still empty. The cache held up to 3 GiB only later, beside the 22 checkpoints of a short chat
that followed. Capped with `--ctx-checkpoints`, the peak of a long chat and a few more turns came
down from 19.93 GB:
- to 11.45 GB at 0, 12.79 GB at 1 and 12.96 GB at 2. These read the 3,988-token system prompt
  again for a new chat: 11–13 s to the first token, against 2.2 s.
- to 13.12–13.15 GB at 4, where two of four new chats read it again (9.10 and 10.83 s).
- to 15.12 GB at 8. Every new chat kept the prompt (2.40 s against 2.26 s). Going back to the
  long chat took 20.19 s against 19.29 s, and back to a short one 3.25 s against 2.18 s.

The three rules written before these runs judged switching by one median over both directions,
and by them no cap passed. The lead decided on cap 8 after the results, on the times by
direction. So llama-server gets `--ctx-checkpoints 8` for a model with sliding-window layers
(`runtime/wiring.py`), and every other model keeps its default; Qwen3.5's checkpoints are its
recurrent state. On the final code Gemma's long chat peaked at 11.66 GB, and the runtime holds
room for its checkpoints (see [Fitting a model](#fitting-a-model)). The defaults, with the tier
tables, are what's left before Gemma can be the default.

The three Qwen3.5 chat models were measured writing their own scripts in place of the
`code` role's Qwen2.5-Coder on the calc set
([acceptance/chat-as-coder.md](acceptance/chat-as-coder.md)). The 4B against Coder-1.5B and the
35B against Coder-14B did at least as well; the 9B, against Coder-7B and against Coder-14B,
passed only within the rule's noise allowance, which was accepted: a second model costs 4 to
10 GB of memory. So the chat model writes the scripts on every tier now, as above.

An image model is three pieces, often from three repositories, so each of its files can name
its own repository and pinned revision: the diffusion model, the text encoder (Qwen3-4B) and
the VAE. Its version on disk is a digest of all three revisions, so a newer pin of any piece
shows as an update. Its `image:` block gives the steps, the guidance and the sampler, and for
each tier the default square and the most pixels a picture may have. The 4-bit and 8-bit
builds of the default are two models, each with its own copy of the encoder and the VAE; a
machine downloads one of them. Not in the catalog, for their licences: FLUX.2 klein 9B
(non-commercial) and SDXL or SD-Turbo.

## Languages

A translation model is a language's own. On **Settings › Languages** (linked from Models &
memory) an admin adds a language and picks its model; the download starts then. Translating
to or from an added language uses its model when that model translates the other language
too, the target's first; anything else is translated by the chat model
(`modules/translate/languages.py`, `choose`). Members see the page and change nothing.

A language is offered only the models that suit this computer's tier and were measured
translating it better than the chat model this computer runs, by a point at least: chrF, into
and out of English, on 50 sentences of FLORES-200 devtest, in
`src/lectern/catalog/translation_scores.yaml` (written by `lectern dev translate-check`, results
in [`acceptance/translate.md`](acceptance/translate.md)). A model nobody measured isn't offered,
nor is anything against a chat model nobody measured. The page lists the languages where none
beats the chat model, and the ones not measured yet. On a 4 GB card six of the ten measured
languages are offered a model: Hy-MT3 1.8B for Ukrainian, Polish, Czech, Japanese and Chinese,
SalamandraTA 2B for Spanish; in the other four none beats the chat model by a point. On an 8 GB
card SalamandraTA 7B (restricted licence) beats the 9B in eight of the ten measured languages,
all but Japanese (51.15 against 51.5) and Chinese (level); with an open licence, Hy-MT3 7B beats
it in seven (all but French, Spanish and Italian), and gives the best results of all in Polish,
Czech, German, Japanese and Chinese. Each option is marked as the best results, the best with an
open licence, or with a restricted licence, and its help says what that means and how it scored.
A new language starts on the open-licence option, so a restricted one is only ever taken with a
click, and its licence is accepted before the download, as on Models & memory.

A translation model is never a default, whatever its licence (the catalog refuses one). Its
`translate:` block lists its languages and the prompt it was trained on (`{source}`, `{target}`,
`{text}`). The catalog has SalamandraTA 2B (Apache-2.0, 35 European languages), Hy-MT3 1.8B and
7B (Apache-2.0, listed for the 60 of its 102 languages Lectern has a name for), and SalamandraTA
7B v3 (GPL-3.0, 40 languages). The 1.8B and the 2B suit every tier, the 7B models the
recommended and comfortable ones. Hy-MT2 1.8B and 7B, which Hy-MT3 replaced, stay in the catalog
with `superseded_by` in their `translate:` block: a language that has one goes on translating
with it, but it isn't offered to a language any more. A model a language has that isn't offered
shows beside the options with the reason (`not_offered` in `modules/translate/languages.py`): a
newer version replaces it, named only where the language is offered that one; it's more than
this computer is meant for; or it isn't measured translating the language better than the chat
model. Changing a language's model keeps the one it had translating until the new one is on
disk; removing a language leaves its model on disk, for Models & memory to remove. Translation
models run on llama-server.

## The layout model

PP-DocLayoutV4 (Apache-2.0, 137 MB, one `.onnx` file) says what is where on a scanned page, for
the OCR model to read it part by part ([OCR](ocr.md#reading-a-page-with-its-layout)). Like a
voice it runs **inside the Lectern process**, on the CPU through onnxruntime with two threads, and
isn't counted in the GPU budget. It is downloaded with PaddleOCR-VL, from Models & memory or from
the card that starts an OCR session, and has its own row on the page. Without it pages are read
as text only, and Word gets running text instead of [an exact copy](ocr.md#an-exact-copy-in-word).

## Voices

A chat reply can be read aloud ([The chat](agent.md#reading-replies-aloud)) by a **Piper**
voice for its language, run by [piper-tts](https://github.com/OHF-Voice/piper1-gpl) on the CPU
(`modules/voice/`). A voice is a language's own, like a translation model: on Models & memory's
**Voices** card an admin picks one per language, and the download starts then; with none
picked, the language's default reads. Members see the card and change nothing. A reply in a
language whose voice isn't on disk offers an admin its download under the reply, and tells
anyone else to ask one.

The catalog has 38 voices for 23 languages: every official EU language Piper has a voice for
(Bulgarian, Czech, Danish, Dutch, English, Estonian, Finnish, French, German, Greek, Hungarian,
Italian, Latvian, Lithuanian, Polish, Portuguese, Romanian, Slovak, Slovenian, Spanish,
Swedish), Russian and Ukrainian. Croatian, Irish and Maltese have no Piper voice yet. All come
from `rhasspy/piper-voices` at one pinned revision: each is a `.onnx` and its `.onnx.json`
(`files.config`), about 63 MB (77 MB for the Estonian and default Ukrainian voices, which have
several speakers; 114 MB for Ukrainian Tetiana, a `high` voice). A voice's `voice:` block names
its language and whether it is the language's `default`, one per language, which must be
permissive. The voice model is MIT; what limits its use is the licence of the recordings it was
trained on (its `MODEL_CARD`), which `licence` names. Defaults are CC0 or public-domain
recordings where the language has one, else CC-BY. Three restricted voices can be chosen, their
licence shown and accepted first: Greek Joy and Russian Ruslan (non-commercial recordings), and
Russian Irina (the recordings' licence isn't known). Voices under CC-BY-SA or AGPL aren't listed.

Unlike every other model, a voice runs **inside the Lectern process**, on a worker thread: it is
about 63 MB of RAM, runs on the CPU and loads in a fraction of a second, so a runner process, a
port and a key would protect less than they cost. It takes no GPU memory and no lease, so
reading never makes the chat model swap out on a small card, and it isn't counted in the
budget. One sentence is spoken at a time, with two onnxruntime threads, so a llama-server on
the CPU keeps the rest; at most two voices stay loaded, and one nobody used for ten minutes is
let go. On this Mac a sentence takes about 0.2 s, its first load included
([acceptance](acceptance/voice.md)).

piper-tts is GPL-3.0-or-later (it carries espeak-ng, which turns text into the phonemes a voice
reads), installed from PyPI as a dependency of Lectern (Apache-2.0); nothing of it is copied
into Lectern. sherpa-onnx, which runs Piper voices under Apache-2.0, dropped espeak-ng in 2.0
(k2-fsa/sherpa-onnx#4055) and can't read them by itself any more.

Russian numbers are written out in words before a voice reads them
([The chat](agent.md#reading-replies-aloud)). The words come from tables in
`modules/voice/normalize.py`, inflected by pymorphy3 with the Russian dictionary package
pymorphy3-dicts-ru (8.4 MB wheel). Measured on the developer's Mac, with the dictionary in the
disk cache: the analyzer loads in 0.03 s and adds about 29 MB of RAM, and a sentence with three
numbers takes 0.3 ms.

**Licences.** pymorphy3's code is MIT. pymorphy3-dicts-ru's `License` field and classifier say
MIT, but the description at the end of its own package metadata (version 2.4.417150.4580142)
says: «License for Python code in this package is MIT. The data is licensed under Creative
Commons Attribution-Share Alike» (creativecommons.org/licenses/by-sa/3.0). The data comes from
OpenCorpora ([opencorpora.org](https://opencorpora.org); its `data/meta.json` names it as the
source), which is credited here. Lectern doesn't contain the dictionary: it is installed as a
separate package by the package manager, and Lectern's own code stays under Apache-2.0.
num2words wasn't used: it is LGPL, and pymorphy3 inflects the words anyway.

## Downloads

Models download from Hugging Face at their pinned revision, with resumable `.part` files,
each file checked against its SHA-256, and 1 GiB of disk always left free
(`downloads/manager.py`). The first run downloads only the chat model and the llama.cpp
build; the OCR models, and a coding model an admin chose, download the first time they're
needed, after asking. When a
new Lectern pins a newer revision, the installed model shows **Update**: the new files
download beside the old ones, which stay in use until the model is free. Models live in
`<data>/models/`, a folder each.

The first-run page shows each download's bytes and speed. The llama.cpp build's progress
comes every 2 % of it or every second while bytes arrive (`runners/llamacpp.py`
`install_reporting`); after 30 s with none, its row says the download seems stuck, and after
120 s without any it fails (the read timeout) and can be tried again.

## Runners

Each model runs in its own process on `127.0.0.1`, on a free port, with an API key in a file
only the owner can read (`runners/`). Unloading a model ends its process, so the memory is
certain to come back, and a crashed runner is started again on the next request.

- **llama-server** (llama.cpp, build pinned in `runners/binaries.py` with its size and
  SHA-256) runs everywhere. The build is chosen from the machine: CUDA 13 when the driver and
  card support it, else CUDA 12, else Vulkan when a Vulkan loader is present, else CPU; Metal
  on a Mac. It is started with `--jinja`; OCR uses its log-probabilities and cleanup its
  JSON-schema output. An OCR model that gives places also gets `--special`: they come as special
  tokens, which llama-server otherwise leaves out of a reply.
- **sd-cli** (stable-diffusion.cpp) makes pictures: see [Image models](#image-models).
- A Piper voice and the layout model have no runner: they run in the Lectern process (see
  [Voices](#voices) and [The layout model](#the-layout-model)).

### MLX, removed

Lectern could run chat models on MLX until 2026-12. What its checks found:
- **Gemma 4 12B on MLX** wrote `<image|>` inside Ukrainian words in 5 of 10 replies, and 0 of 20
  on GGUF ([acceptance/gemma4-12b-mlx.md](acceptance/gemma4-12b-mlx.md)).
- **Qwen3.5 9B on MLX** wrote `</think>` once, and Chinese inside Russian words once, in 60
  replies, against none on GGUF. That is within chance, and it wasn't repeated
  ([acceptance/qwen35-mlx.md](acceptance/qwen35-mlx.md)).
- **Qwen3.5 4B on MLX** was as clean as its GGUF.

The user chose precision, and one well-tested path, over a second engine. A stored MLX switch is
ignored, the chat runs on the same model's GGUF, and a downloaded MLX build stays on disk, listed
under Installed models for an admin to remove.

### Image models

An image model doesn't stay loaded. stable-diffusion.cpp's `sd-cli` runs once per picture and
exits (`modules/image/generate.py`). It has no port, so there's no key to keep, and its memory
comes back when it ends. The release also has a server, `sd-server`, but it has no API key and
isn't used. stable-diffusion.cpp was chosen over ComfyUI or diffusers, a Python and PyTorch
stack of several GB per backend, because it has llama.cpp's shape: a pinned binary per backend,
GGUF weights and one process per job.

The build is pinned apart from llama.cpp's (`runners/sdcpp.py`, with each asset's size and
SHA-256) and downloads the first time a picture is made. It is chosen from the machine:
- Metal on a Mac;
- CUDA 12 for NVIDIA on Windows;
- Vulkan where a loader is present, which includes NVIDIA on Linux, since there's no Linux CUDA
  build;
- else CPU.

AMD cards on Linux run the Vulkan build too: the ROCm builds aren't used yet.

The Mac build needs macOS 26 or later.

Every tier gets the same pipeline; a bigger GPU gets the 8-bit build and larger pictures:

| Tier | Default picture | Largest | How it runs |
|---|---|---|---|
| Below minimum | 512² | 768² | on the CPU |
| Minimum | 768² | 1024² | weights wait in RAM and come to the GPU part by part; the VAE decodes in tiles |
| Recommended | 1024² | about 1.5 MP | weights are read from disk to the GPU part by part |
| Comfortable | 1024² | about 2 MP | everything on the GPU |

The recommended tier's were measured on an 8 GB card in a 16 GB PC; the minimum tier's are
starting values until measured on a 4 GB one ([acceptance](acceptance/image.md)). On the
recommended tier the weights don't wait in RAM: the 8-bit build is 7 GB, and that left the PC
with almost none free.

The room a picture needs is estimated as:
- the largest piece when the weights come to the GPU part by part, or all three pieces when
  they stay there;
- plus 1 GiB per megapixel, the reference pictures' megapixels included, and 300 MiB.

On the minimum and recommended tiers `sd-cli` is told the same figure (`--max-vram`).

An image model's `image:` block also says:
- **`references`**: how many pictures to work from it takes itself, each passed as `-r`. It is
  4 for FLUX.2 klein and 0 for Z-Image-Turbo, which only makes pictures from text.
  stable-diffusion.cpp's FLUX.2 preset takes a reference at its own size and attends to its
  pixels at every step, so Lectern scales the references to share the picture's own pixel
  count (`modules/image/references.py`).
  - The expected wait counts each step longer by the references' share of the pixels.
  - A picture made with references keeps its step time scaled back to the picture alone, so
    later estimates aren't inflated.
  - The cap of 4 and both estimates are first figures, until measured
    ([acceptance](acceptance/image.md)).
- **`prompt_guide`**: how the model wants its prompt written, which the prompt gate rewrites by
  ([Making pictures](agent.md#making-pictures)). Klein's is written from Black Forest Labs'
  FLUX.2 prompting guide:
  - subject first;
  - 30 to 80 words of prose;
  - no negatives;
  - lettering in quotes, when the request asks for some.

  Z-Image-Turbo's asks for a longer description. What to do with reference pictures isn't in
  a guide: the gate says it only when there are some (name them by number and role, or
  describe them for a model that can't take them). Told about references with none given, the
  4B invented them ([acceptance](acceptance/image.md#part-3-reference-pictures-and-the-prompt-gate)).

## Fitting a model

There is one memory budget (`runtime/wiring.py`): `LECTERN_BUDGET_MB` if set, else the
largest GPU's memory less 0.6 GiB, or on a Mac the GPU's share of unified memory (⅔ of RAM up
to 36 GB, ¾ above, or `iogpu.wired_limit_mb` when it's set). With no GPU it is RAM less
4 GiB.

A model's need is estimated as its file sizes, plus the KV cache for the context (from the
model's header, read by `runtime/gguf_header.py`, which skips the tokenizer's arrays: gguf's
own reader took 9 s over them on a 248k-token vocabulary), plus 300 MiB (`runtime/planner.py`).
Where the header gives the KV heads per layer and marks the layers with a sliding window (Gemma
4), those layers are sized as llama-server sizes them: the window for each of its 4 slots plus
one batch of 512, never more than the context. A window without such a mark counts every layer
as full-context, which over-estimates rather than under. For Gemma 4 12B at 32k with f16 that is
512 + 1,440 MiB, as llama.cpp's log shows. Its estimate is 9.48 GB, against 9.36 GB loaded; read as
48 full-context layers, it was 33.2 GB. On the comfortable tier's machines (estimated):

| | before | after |
|---|---|---|
| 16 GB card | 16k, q8_0, 13.30 GiB | 32k, f16, 8.83 GiB |
| 24 GB card | 32k, q8_0, 19.68 GiB | 32k, f16, 8.83 GiB |
| 32 GB Mac | 32k, q8_0, 19.68 GiB | 32k, f16, 8.83 GiB |
| 48 GB Mac | 32k, f16, 30.93 GiB | 32k, f16, 8.83 GiB |

Every other GGUF in the catalog gets the same plans as before.

The estimate is of what loads. A long chat's context checkpoints come on top (see Gemma under
[the catalog](#the-catalog)), so each plan also says the most one slot's checkpoints may take
(`planner.checkpoints_bytes`). That is the cap's 8 copies of a sequence's window cache
(`planner.CTX_CHECKPOINTS`): 2.5 GiB for Gemma with f16, 1.3 with q8_0, and 0 for a model without
a window. Where they grow in the same memory as the model, the plan must fit with them, and the
runtime counts them from the load, so nothing else loads into what a long chat takes. That is a
Mac, no GPU, or a GPU that shares the PC's RAM. On the last they are counted once in what can be
spared, as they stay free RAM until a chat takes them. Once a long chat has filled them, they are
held and no longer free, so it can count twice: an extra model swap or, when RAM is tight, a
refusal of a model that would have fitted after a swap (a known limit, below).
- A 32 GB Mac keeps 32k with f16 for Gemma and 10.1 GiB beside it: the OCR reader and the image
  model fit.
- On a 16 GB Mac, where Gemma can be chosen though it isn't listed, it gets 4k with q8_0 and about
  1.7 GiB beside it.
- On a video card they are in the PC's RAM: the card's budget is as before, and on Windows the
  commit counts them once. On Linux nothing counts that RAM, so up to 2.5 GiB go uncounted there,
  as `--cache-ram` does.
- One slot's checkpoints are held; several long chats at once can take more.
- On a GPU that shares the PC's RAM, filled checkpoints can count twice in what can be spared: an
  extra model swap or, when RAM is tight, a refusal of a model that would have fitted after a
  swap. That is a known limit, kept for a separate fix.

The planner tries, in order:

1. the tier's context with an f16 KV cache;
2. the same context with a q8_0 KV cache;
3. half the context, then half again, down to 4k, with q8_0.

Next to a model already loaded only the first two are tried: the context is never shortened
to share the GPU, the runtime swaps instead. If even 4k doesn't fit on its own, llama.cpp
puts layers in RAM (`--fit`), unless that would bring a chat below about 8 tokens a second;
then the chat model is refused with a message to choose a smaller one. Once loaded, the
model's real size is read from the runner's log and counted against the budget: the buffers on
the GPU, plus a vision model's projector, whose weights llama-server logs as a file size and not
as a buffer. Buffers in system RAM (`CPU`, `CUDA_Host`, `Vulkan_Host`) aren't counted, on an
integrated GPU either: about 0.2 GB for PaddleOCR-VL.

llama-server also keeps earlier conversations in RAM, so that going back to one doesn't read it
all again. Each may hold a sixteenth of the PC's RAM in them (`--cache-ram`, `prompt_cache_mib` in
`runtime/wiring.py`): 1 GiB of 16, 2 of 32, and at most 8, which is llama-server's own default
whatever the PC has. The oldest go first, and unloading the model lets go of them all. This RAM
isn't counted in the budget. With the 9B on an 8 GB card, a chat of 6,400 tokens takes about
0.45 GiB; going back to one that was let go costs about 5 s, and 0.2 s to one that was kept
([acceptance](acceptance/m4.md)).

On an 8 GB card the OCR reader (1.7 GiB once loaded) and the 9B chat model (estimated at 6.1 GiB)
are over the budget together, so going from one to the other is a swap, whichever was loaded
first.

## Leases and swapping

Work takes a **lease** on a role for as long as it needs the model (`runtime/supervisor.py`).
If the model isn't loaded and doesn't fit, idle models are unloaded, least recently used
first; if memory is still short, the lease waits. Chat requests go ahead of jobs. A job whose
lease would unload the chat model waits until the chat has been idle for two minutes, unless
**Start now** is pressed; an OCR job gives its lease back after every page, so a chat gets in
between pages.

An integrated GPU on a PC has no memory of its own: what it uses is system RAM, shared with
everything else. llama.cpp's Vulkan build says which GPU is which (`uma: 1` in what
`llama-server -v --list-devices` logs, `hardware/vulkan.py`); nothing else is reliable, as an
8 GB card in a 16 GB PC has the same share of RAM as an integrated GPU allowed half of it. If a
discrete GPU is listed too, the budget and the tier come from it. On an integrated GPU alone the
tier is what its memory gives, as for a card, but a model must also fit what the system can
spare at that moment: RAM free now, plus what the loaded models hold, less 2 GB. The planner
then tries a shorter context, and the runtime unloads idle models or waits for one in use, as it
does for the budget. A model that doesn't fit even alone at the smallest context is refused
whatever its role, with what it needs, what can be spared, and to close some apps, since putting
layers on the CPU would keep them in the same RAM. A model over the GPU's share but within what
can be spared does spill. The fit and the refusal were checked on an Intel Arc
([`acceptance/m4.md`](acceptance/m4.md)); the waiting, the unloading and the spill there only by tests.

On Windows a model that fits the GPU can still run out the commit (RAM and page file
together): Windows backs GPU memory with it, and a llama-server commits about 1.5 times the
planner's estimate (measured: PaddleOCR-VL 3.25 GB of an estimated 2.06, the 9B 8.28 of 6.08).
So before a model loads beside others, the runtime reads the commit left
(`GlobalMemoryStatusEx`); when the model would leave less than 2 GB, an idle model is unloaded
first, least recently used first, counted as a swap, and the log says why. With everything
loaded in use it loads anyway, as before. That can be the OCR reader, unloaded when cleanup's
model loads on a PC already short of commit, though both fit the GPU. On such a PC, as on a GPU
too small for both, a chat during the reading also swaps the reader and the chat model, which
stay loaded side by side elsewhere; the two-minute wait above keeps that to a swap there and back
per chat, not per message.

A picture holds room without a runner (`reserve` in `runtime/supervisor.py`). It waits in the
same queue as a lease, by the same rules:
- idle models are unloaded to make room, least recently used first, each counted as a swap;
- a model in use is never unloaded;
- the room is given back however the picture ends.

The picture is part of the chat's reply, so it reserves at the chat's priority, as the coding
model leases. It is never held for the chat's quiet time, and the chat's model, idle while
the tool runs, can be unloaded for it. A chat model that doesn't fit beside a picture being
made waits for it to finish, or for Stop. On a 4 GB or 8 GB card a reply that makes a picture
runs main → image → main. The runtime's state lists the room held under `reserved`.

The requests on one model also share its context. llama-server answers up to four at once,
and they draw on one KV cache of the planned context: when the requests running outgrow it,
llama-server fails every one of them ("Context size has been exceeded"; on b11236 with 16k,
three chats of about 5,400 tokens each did, #222). A finished request takes no room, since
llama-server clears its idle slots when a new request starts. So each request on a model
holds its prompt and the most it may answer (`hold_context` in `runtime/supervisor.py`) while
it runs: the chat's own calls (`agent/loop.py`), and through `hold_request`
(`agent/context.py`) the plain `/api/chat` stream, OCR cleanup, translation, the image prompt
check and `code.write`'s requests. `hold_request` counts the prompt with the model's own
tokenizer, a reference picture the prompt check shows the vision model as 578 tokens (the
most a 768-pixel picture takes in Qwen3-VL's 32-pixel squares), and holds no more answer
than the context leaves, since llama-server stops a reply there. A prompt that fills the whole
context is never sent, and nothing of it is cut to fit: the plain stream ends with an error
event that says so, a page's cleanup fails with why and keeps its reading, translation and
`code.write` fail with why, and the prompt check keeps the chat's draft and says why. A call
that doesn't fit beside the ones running waits, in arrival order, and the chat says "Waiting
for its turn" (a `queue` event); one alone always goes. A call stopped while it waits gives
up its place, and one that ends, fails or is stopped frees its room. The OCR models' readings
don't hold room yet. The runtime's state shows each
model's `context`: the tokens held and the calls waiting. Checked on b11236 with Qwen3.5 4B on an M4 Max
(`tests/agent/test_shared_context_real.py`): four chats at once on 16k, calls of 4,500 tokens,
two waited and all four replied, where without the wait all four ended with that error; two
at once on 8k, one waited and both replied.

The Models & memory page shows the budget, what's loaded, the number of swaps and what's
waiting, and can unload everything. Runtime events stream to the UI over
`/api/runtime/events`.

## Checking a machine

- `lectern doctor` prints what Lectern knows about the machine as JSON; `--runners` adds the
  llama.cpp build it would use and whether it's installed. With Podman or Docker running and
  the sandbox image built, it also runs the sandbox's check script (`sandbox.check`,
  [The script sandbox](agent.md#the-script-sandbox)).
- `lectern bench` measures chat speed and the first token after a load against the tier's
  targets. Results for real machines are in [`acceptance/m0.md`](acceptance/m0.md) and
  [`acceptance/m0-windows-8gb-results.md`](acceptance/m0-windows-8gb-results.md).
- `lectern dev swap-test` runs an OCR-shaped workload and counts the swaps.
