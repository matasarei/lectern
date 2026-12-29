# Choosing models

Lectern uses a different model for each job, and picks them to suit your computer. You can leave
it at that. **Models & memory**, at the top right of any project, is where you see them and
change them.

![Models & memory: light or dark, the computer, the memory in use, and the model for each
job](assets/screenshots/choosing-models.png)

## Which model does what

| On the page | What it's for |
|---|---|
| `main` | the chat |
| `clean` | puts scanned pages right. The chat's own model, unless you choose another |
| `ocr` | reads printed pages |
| `layout` | finds the tables and pictures on them |
| `ocr.hand` | reads handwriting, and looks at your pictures when you [make one](pictures.md) |
| `code` | writes the scripts for [exact numbers](calculations.md). The chat's own model, unless you choose another |
| `image` | makes [pictures](pictures.md) |

Models for [translating](translating.md) are under **Languages**, and the ones that
[read aloud](reading-aloud.md) under **Voices**.

Setup downloads only the chat's model. The rest come the first time they're needed, or now if you
choose **Download**.

## What your computer can run

| Your computer | Its name in Lectern | Chat model | Download |
|---|---|---|---|
| 32 GB video card, or a Mac with 64 GB | Comfortable | Qwen3.5 35B | 22 GB |
| 16 GB video card, or a Mac with 32 GB | Comfortable | Qwen3.5 9B | 5.7 GB |
| 8 GB video card, or a Mac with 16 GB | Recommended | Qwen3.5 9B | 5.7 GB |
| 4 GB video card, or a Mac with 8 GB | Minimum | Qwen3.5 4B | 2.7 GB |
| No usable video card | Below minimum | Qwen3.5 4B, slowly | 2.7 GB |

A PC with less than 14 GB of memory counts as Minimum, whatever its card.

The 35B gives somewhat better answers, but it takes four times the memory of the 9B, loads and
switches more slowly, and keeps the computer busier. So it is recommended only where it fits
easily. With a 16 or 24 GB card, or a Mac with 32 or 48 GB, an admin can still choose it.

## Changing one

Choose it from the list beside its job. The next reply uses it.

- **Take the one marked "recommended"** unless you have a reason not to.
- **For better answers,** try a bigger chat model. If it's marked **more than this computer is
  meant for**, it may be slow or not load.
- **For faster answers,** try a smaller one. It makes more mistakes.
- **After a new video card,** the recommendation changes but your choice doesn't. Choose **Use
  it** to switch.
- **On a Mac,** MLX gives somewhat faster replies, but the chat makes more mistakes when it uses
  its tools. Stay with llama.cpp unless speed matters more.

## Memory

The bar shows which models are loaded now. When two don't fit together, Lectern takes turns:
it unloads one to load the other, and counts it as a **swap**. That's normal on a small GPU. The
first reply after a swap is slower.

If you mostly wait for swaps, finish reading your scans before you chat, or choose a smaller
model for `main`. A coding model chosen for `code` loads beside the chat's; the chat's own,
the default, loads nothing more.

## Disk space

**Installed models** lists what's downloaded and how big it is. **Remove** frees the space, and
the model can be downloaded again. A coding model that an older Lectern downloaded, and that
nothing uses now, says it isn't needed: the chat model writes the scripts. **Update** appears when a new Lectern comes with a newer
version. The old one works until the new one is ready.

## Good to know

- **Only an admin can change models.** Everyone else sees the page.
- **Some models have a restricted licence.** Lectern shows it before the download. Read it if
  you use Lectern for work. The recommended ones are free to use for anything.
- **If a model won't load,** close other programs that use the video card, then choose a smaller
  model.

How it works inside, for anyone changing it: [Models and memory](models.md).
