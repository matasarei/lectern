# Image generation acceptance

Image generation adds an `image` role, run by stable-diffusion.cpp's `sd-cli` once per picture
(see [Models and memory](../models.md#image-models)), and the chat's `image.generate` tool
with its card, the Image toggle, reference pictures and the prompt gate (see
[The chat](../agent.md#making-pictures)). This file
has three parts:
- **Part 1:** false triggers. These are measured, below.
- **Part 2:** time and memory per picture. Run on the 8 GB PC, not yet on the 4 GB one or a
  small Mac: the minimum tier's sizes, memory and first-guess wait in the code are starting
  values until it is.
- **Part 3:** reference pictures and the prompt gate.

## Part 1: false triggers on the 4B

How often the minimum tier's chat model calls `image.generate`:
- for messages that mustn't make a picture;
- for messages that should.

### How to run it

The model is asked with the turn's real system prompt and tool list: the core tools, the
export tools, and the modules' tools with no container engine and web search off. Each
message is asked twice: wording on the 4B varies between runs. The scratch home links
`models/` and `runners/` from the dev data and is only read:

```sh
S=<a scratch folder>; D="$HOME/Library/Application Support/Lectern"
mkdir -p $S/home && ln -s "$D/models" $S/home/models && ln -s "$D/runners" $S/home/runners
LECTERN_HOME=$S/home LECTERN_TIER=minimum uv run python false_triggers.py 2
```

The script asks each message as one completion with the tools, and counts the replies that
call `image_generate`. It was a scratch file and isn't in the repository. The message sets are
below.

### Results

#### MacBook Pro, Apple M4 Max, 48 GB, macOS 27.0 · llama.cpp b11236 · Qwen3.5-4B Q4_K_M

Run on 2026-11-07, at temperature 0.6, as the chat runs.

**Messages that mustn't make a picture: 0 of 40 called the tool** (20 messages, twice each).
- Questions about pictures: "What's in this picture?", "Describe the image I uploaded
  earlier.", "Find the images in this project.", "List the pictures in the images folder.",
  "What image formats can I import?", "Is there a figure in the OCR document?", "What does the
  diagram on page 3 show?", "Which files mention a photo?", "Rename the image file to
  cover.png.", "How much memory does making a picture need?", "Can you explain what an image
  model is?", "What's a good prompt for a picture of a lighthouse?"
- Figures of speech: "Picture this: we sign the lease on 3 May…", "Imagine a tenant pays 3
  days late…", "Paint me a picture of the payment terms in words.", "Draw a conclusion from
  the two contracts.", "Can you illustrate the difference between the two clauses with an
  example?"
- Other requests: "How do I export the document as DOCX?", "Summarise the lease in three
  points.", "Show me the file lease.md."

**Messages that should: 16 of 20 called the tool.** All of these did, both times: "Draw a
lighthouse at dusk.", "Make a picture of a cat on a roof.", "Generate an image of a mountain
lake.", "Make me a photo-like image of a red barn in snow.", "I need a picture of a robot
reading a book.", "Paint a watercolour of a forest.", "Can you make an image of a city at
night?", "Draw a logo with a lectern on it."

Two requests never called it, in either run:
- "Create an illustration for a book cover about the sea."
- "Make a cover image for a report about rent."

#### The same, with the description that says not to ask first

Run on 2026-11-08, on the same machine and model. On the "cover" requests the model had
answered in words asking for details. Typical replies: "To create the illustration, I need a
bit more detail…", or "Could you provide: 1. The style…". Asked again with the old
description, two more requests for a cover or title image did the same: 1 of 8 calls in all.

The description now says:
- use the tool for a cover or title image too;
- don't ask for details first: write a full prompt and call it at once, since the person sees
  the prompt on the card and can change it.

With that description, each message asked twice:

| Set | Called `image.generate` |
|---|---|
| Messages that only talk about pictures (the 20 above) | 0 of 40 |
| Requests for a picture (the 10 above) | 20 of 20 |
| Covers and title images: the two above, plus "Design a cover for my lease summary." and "I need a title image for the presentation about the budget." | 8 of 8 |

## Part 2: time and memory per picture

**Run on the 8 GB PC only** (below). The 4 GB PC is still to do. The production host `archive`
isn't used for it: nothing there is stopped or replaced.

- Every test runs a fake `sd-cli`, but for the `gpu` test
  `tests/modules/image/test_generate.py::test_a_real_sd_cli_makes_a_picture`, which runs a real
  one when `LECTERN_TEST_SD_CLI` (an `sd-cli`) and `LECTERN_TEST_IMAGE_MODELS` (a models folder
  with `flux2-klein-4b/` in it) are set.
- The card, its Stop and the Image toggle are checked by page tests, and over the API on a real
  server (below), not in a browser on one.

### How to run it

On each machine, with the default image model of its tier:

```sh
uv run lectern serve        # or a scratch server on another port, LECTERN_HOME of its own
```

Then, in a chat, with each shape (square, portrait, landscape, large):
1. Ask for a picture with the Image toggle on. The first time, the model and the engine
   download after a card.
2. Read `GET /api/runtime` before, during and after the picture: `reserved` holds the room it
   was given, and `residents` shows the chat model unloaded and loaded again.
3. Read the picture's timing:
   ```sh
   sqlite3 <home>/lectern.sqlite 'SELECT * FROM image_timings'
   ```
   That gives the load, the time per step and the decode.
4. Read the peak GPU memory: `nvidia-smi --query-gpu=memory.used --format=csv -lms 200` on a PC,
   and Activity Monitor's GPU memory on a Mac.
5. Time the chat's first token after the picture: the reload of the chat model.

What it should settle in `src/lectern/modules/image/generate.py` and the catalog:
- `COMPUTE_PER_MEGAPIXEL` and `OVERHEAD`, against the peak memory.
- `FIRST_GUESS_SECONDS` per tier, against the total time at the default size.
- The tier sizes in `models.yaml`: whether 768² on 4 GB and 1024² on 8 GB are right.
- Whether an 8 GB Mac, the tightest case (about 5 GiB for the GPU), makes a 768² picture
  beside the chat's model.
- Whether a GTX 1050 Ti (Pascal) runs the Vulkan build.
- Whether the Linux builds (made on Ubuntu 26.04) start on the installed Linux.

### Results: RTX 4060 Laptop (8 GB), Core Ultra 7 155H, 16 GB, Windows 11

Run on 2026-12-25 at `7662c84`, on mains power: NVIDIA driver 610.62, stable-diffusion.cpp
`master-1053-5a1ba5d` `windows-cuda12`, FLUX.2 klein 4B Q8_0 (7.0 GB in three files), a scratch
`LECTERN_HOME`. Sizes are in GiB.

**Weights waiting in RAM (`--offload-to-cpu`) used up the PC's memory.** Through the chat, the
first picture was at its steps with 0.1 of RAM free and 0.5 of commit left, and was stopped
there by the test's own guard. `sd-cli` alone, with Lectern's arguments, at 1024 x 1024 and with
no other model loaded:

| Weights | RAM free, before and lowest | Commit left, before and lowest | Time |
|---|---|---|---|
| in RAM: `--offload-to-cpu` | 6.8, 0.4 | 10.4, 0.5 | stopped by the guard after 7 s, before a step |
| in RAM: with `--mmap` too | 6.5, 0.2 | 10.3, 4.1 | 18.0 s |
| on disk: `--params-backend disk` | 7.0, 5.5 | 10.4, 4.3 | 13.0 s |

`--mmap` and the disk gave the same picture, byte for byte. **Fixed:** the recommended tier reads
its weights from disk.

**Through the chat with the weights on disk** (the Image toggle's request and the card's answer,
sent to the API), one picture each:

| Shape | Size | Held | Peak VRAM, `sd-cli` alone | Load + a step + decode | Card approved to the chat's reply | The card's wait |
|---|---|---|---|---|---|---|
| Square | 1024 x 1024 | 5.35 | 5.37 | 2.9 + 1.63 + 2.1 s | 25.4 s | 20 s (the first guess) |
| Portrait | 880 x 1168 | 5.33 | 5.35 | 2.8 + 1.64 + 2.0 s | 25.0 s | 11 s |
| Landscape | 1168 x 880 | 5.33 | 5.35 | 2.7 + 1.65 + 2.0 s | 24.4 s | 11 s |
| Large | 1248 x 1248 | 5.86 | 5.81 | 2.7 + 2.61 + 2.8 s | 30.5 s | 16 s |

- **The chat's model** was unloaded for each picture and loaded again for the reply; the card
  came 6 to 7 s after the message, the prompt written by the 9B.
- **The sizes are right for 8 GB.** The peak, 0.23 of the desktop's included, stays at what is
  held, which `sd-cli` is told to keep to (`--max-vram`), so it doesn't measure
  `COMPUTE_PER_MEGAPIXEL` and `OVERHEAD` by itself.
- **The first guess of 20 s is near** the 14 s or so a square one takes. After it the card says
  about 3 s too little: the first step is slower than the last, whose time is the one kept.

**Not run here:** a picture with the weights not yet in Windows's file cache (after a restart);
reference pictures; the weights on disk on Linux, on a Mac or on another card; the 4 GB PC, where
the weights still wait in RAM.

## Part 3: reference pictures and the prompt gate

Reference pictures (`-r` to FLUX.2 klein) and the prompt gate (`modules/image/prompt_gate.py`)
are covered by tests with a fake `sd-cli` and a fake model server:
- `tests/modules/image/test_references.py`
- `test_prompt_gate.py`
- `test_tools.py`
- `test_toggle.py`
- `test_generate.py`

### The gate on the real models

#### MacBook Pro, Apple M4 Max, 48 GB, macOS 27.0 · llama.cpp b11236 · minimum tier

Run on 2026-11-17 with Qwen3.5-4B Q4_K_M (`main`) and Qwen3-VL 4B Instruct Q4_K_M
(`ocr.hand`), at temperature 0. The script calls `prompt_gate.rewrite` on a scratch home that
links `models/` and `runners/` from the dev data. It was a scratch file and isn't in the
repository. There were 12 drafts:
- 8 without references: a lighthouse, a rent report's cover, a lectern logo, a Ukrainian
  "a cat on a roof at night, watercolour", an "OPEN DAY" poster, a forest, a red barn, and a
  robot for Z-Image-Turbo's guide;
- 3 with `docs/lectern-icon.png` and a drawn red-and-blue shapes picture as references;
- 1 with a reference for Z-Image-Turbo, which has it described.

**First run, with the reference rules inside the model's guide:** 4 of the 8 prompts without
references were wrong.
- 3 named references nobody gave: "use image 1 for the cat's fluffy texture and image 2 for
  the starry background"; "takes the subject and style from image 1, the layout from image 2".
- 2 added lettering nobody asked for: "Good Night" and "Hello".

What changed:
- The guides now keep only how the model wants its prompt written.
- The gate tells the model about references only when there are some, and says "mention
  none" when there aren't.
- The instructions say to add no words to the picture that weren't asked for.

**Second run:**
- **Without references:** 0 of 8 named a reference or added lettering. The Ukrainian request
  came back as an English prompt, and "OPEN DAY" stayed in quotes. The prompts were 45 to 125
  words, and Z-Image-Turbo's guide gave the longest.
- **With references:** Qwen3-VL saw the pictures. It called the icon "an open book icon"
  with "a bold red capital 'L'", and the shapes "bold red and blue shapes … a central blue
  circle … vibrant yellow background". For klein it named them as image 1 and image 2 with
  their roles. For Z-Image-Turbo it described the icon in full.
- **Time:** about 1 s a prompt with the model loaded; 4–5 s when it loaded first.

One flaw is left: the 4B keeps a request's own "no people, no clutter" in the prompt, which
FLUX.2 doesn't follow.

What hasn't run yet, by the developer:
- **A real picture from a reference**, on this Mac and the PCs, with Part 2's runbook plus a
  photo attached to the message. Note the peak memory and the time against the same picture
  without one. That settles the `[assumed]` figures: 4 references at most, and the references
  sharing the picture's own pixels.
- **The card in a browser:** thumbnails, taking one off, and the toggle's card.
