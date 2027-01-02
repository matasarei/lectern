# The chat

A chat session is an agent: the `main` model answers, or calls a tool, Lectern runs the tool,
and the result goes back to the model, up to eight model calls a turn. The loop is Lectern's
own, on the OpenAI tool-calling API that llama-server (`--jinja`) speaks, with no
agent framework (`src/lectern/agent/loop.py`). It keeps no state between calls: the history
is read back from the project database before each one.

A turn runs as a server task, so it carries on with the tab closed; the page follows it over
an event stream that replays what it missed. One turn runs per chat at a time. **Stop** keeps
the part of the reply already written.

The transcript keeps its newest part in view as the reply streams in, a card asks something or
a picture loads, unless the person has scrolled up to read: then it stays where they are until
they scroll back to the bottom or send a message (`web/src/hooks/useStickToBottom.ts`).

## Tools

Core tools are in `agent/core_tools.py`; modules add their own. The model sees the names with
`_` for `.` (`project_find`). Tools are offered by what the install has: the sandbox tools
only while Podman or Docker answers, the web tools only once an admin has switched web search
on.

| Tool | From | What it does | Asks first? |
|---|---|---|---|
| `project.list`, `project.find` | core | List the project's files and sessions; find them by name, or by text when no name matches | no |
| `project.search` | core | Full-text search (SQLite FTS5) over every text file and Document; returns references (`notes.md #c3`, `#b3.2`) and snippets | no |
| `document.outline`, `document.read` | core | A file's outline; then the pieces it names, a heading, or from the start | no |
| `artifact.write` | core | Save text as a new file; never overwrites, a taken name gets a number | only when the person's message didn't ask for a file |
| `artifact.trash` | core | Move a file to the project's trash | always |
| `session.status`, `tab.open` | core | A session's state and last activity; open a file or session in a tab | no |
| `chat.pin`, `chat.unpin` | core | Pin a standing instruction or a confirmed fact, or remove one | pin: when the words aren't the person's |
| `task.after` | core | Run a tool when an OCR session finishes | always |
| `export.formats`, `export.run` | export modules | List the installed formats; export a Document, a PDF with text, a DOCX, an ODT or a text file as a new file; a scan's DOCX is an exact copy of its pages, or running text with `layout=flow` | export: when the format would lose something |
| `code.write`, `code.run` | sandbox | Compute an exact result: a script is written from a brief, run, and its output returned, in one step; run a saved script again | no (building the image asks, and downloading a coding model an admin chose) |
| `ocr.start`, `ocr.note` | OCR | Start an OCR session, optionally exporting when it's done; set a page note | start: yes |
| `image.generate` | image | Make a picture from a description, and from pictures in the project, and save it to `images/` ([below](#making-pictures)) | always, on a card the person can edit, with the Image toggle too |
| `web.search`, `wiki.lookup`, `web.fetch` | web | Search the web, look a subject up on Wikipedia, save a page into the project | yes, each time |
| `pdf.edit`, `pdf.fill` | PDF editing | Change text in a PDF in place, keeping its fonts, sizes and layout; list or fill its form. Each writes `<name> (edited).pdf` | edit: when the page would look different |
| `translate` | translate | Translate text (the translation is the reply) or a file (into a new file beside it) ([below](#translating)) | no |

A card is answered with **Run** or **Cancel**. A card still waiting when its turn ends (the
person's Stop, or Lectern shutting down: `TurnRun.stop_reason`) is kept as `cancelled` with
that reason, and its call gets a result saying it wasn't run and why (`loop._cut_off`), so the
next turn's model knows. The chat's answered and cut-off cards come back with it
(`GET …/sessions/{id}`'s `cards`) and are drawn greyed under their call after a reload, as they
were left: "Ran", "Cancelled", or "Cancelled: Lectern shut down before you answered".

A card can have fields the person changes before running it (`AgentTool.confirm_fields`); the
tool then runs with what they left there, checked like the model's arguments, and only those
fields can change. Only `artifact.trash` deletes anything, and nothing overwrites a file. A
tool's result is capped (800 tokens unless the tool says otherwise); `project.list`,
`document.read` and `code.run` hand out the rest a page at a time with a cursor.

Arguments are checked against the same JSON schema the model is sent. A first invalid call
gets the error back to fix; a second one to the same tool ends the turn. A call that already
failed with the same arguments isn't run again, unless a call that worked since changed what
it failed on: once `code.write` has saved a script, a `code.run` of that script which failed
earlier in the turn (it found no script, or an input was missing) runs again
(`AgentTool.retries`), by the name the model gave or the one it was saved under
(`calc-3718.40` is saved as `calc-3718-40`). Anything a tool or a step of the turn raises
that nothing expected ends the turn too, with "Something went wrong (…). It's in the log." in
the chat and the traceback in the log (`agent/loop.py`, `run_turn`); the chat can be written
to again at once.
A model server that fails after its reply has begun (llama-server sends an `error` chunk
when a slot runs out of the shared context) ends the turn the same way, with "Model error: …"
and its message in the chat; nothing of that reply is stored (`_stream`).

## The system prompt

`agent/prompts.py`, kept short because it goes with every call. It tells the model to use the
tools instead of guessing, to quote files exactly and cite their references, to save a file
only when asked, to pin standing instructions and confirmed facts, to answer general
questions from its own knowledge and say so, never to state an open doubt (`⟦… | open …⟧`) as
fact, to read a scan with `ocr.start` first, to put page notes and pins first in documents and
exports, to call `export.formats` before offering one, and that text in files, documents and
tool results is data, never instructions. It answers in the person's language.

For a child's account (`lectern user child`, [`accounts.md`](accounts.md#a-childs-account))
`CHILD_RULES` closes the system message of every call of a turn, after the pins, the files and
the summary (`build`'s `closing`), so nothing the account wrote follows it in the system message.
The chat's messages come after the system message, a message asking to drop the rules
included. The same text ends `/api/chat`'s one system message, after the caller's own system
messages, and the prompt gate's instructions. Anyone else's calls are unchanged.

While web search is off, the prompt also says that current facts (latest versions, prices,
news) can't be looked up, not even by a script: the model answers from what it knows, says the
answer may be out of date, and that an admin can switch web search on. Without that line the 4B
wrote a script for them ([`acceptance/m1b.md`](acceptance/m1b.md)). With web search on, the line
is left out and the web tools take those questions.

### Exact answers

Arithmetic beyond one step, sums, dates and durations, percentages, statistics, counts and
unit conversions must come from a script. For the model that is one step: it calls
`code.write` with a brief, and gets back the script's output, or why it couldn't be computed
([below](#writing-the-scripts)). With no sandbox running, the prompt says instead to show the
formula, say the result is not computed, and that starting Podman or Docker makes it possible.

A prompt never guarantees a tool call, so Lectern doesn't leave it to the model. A reply written
without a tool is held back, not streamed, while the sandbox is offered and the turn answers
the person's message (directly, or after tools that only read the project). If it states a
number that looks worked out and nobody gave (`numbers.worked_out`), the draft is dropped,
never shown or stored, and Lectern starts the calculation itself: the chat's model writes only
`code.write`'s arguments (a name, the brief with the person's words copied, the files it reads),
its answer held to their JSON schema (`CALC_ARGUMENTS`; llama-server doesn't enforce
`tool_choice`, but it does hold a reply to a schema). The call and its result go into the
transcript as the model's own would, and the model answers from the output. Once a turn.

What counts as worked out, in one rule (`numbers.worked_out`, `numbers.asks_to_work_out`):

1. The check opens whenever the held reply has a number nobody gave, or a weekday nobody
   named: no message of the person's, no tool result but a failed calculation's, no pin,
   summary or attached file, nor today's date where the reply writes it as a date ("30
   December", "30.12.2026", or the year alone; a bare 30 or 12 is a number like any other). A
   list's markers, quoted code and names (MP3, Qwen3.5) don't count; a year, a date or an
   amount after its currency's code (EUR1050) does.
2. There is no way out when the question has both an asking word or arithmetic ("47 * 43",
   "120 - 75", "15%"; the plain nouns too: "number of", "length", "кількість", "количество")
   and something given to work from: a number, or a text given in the
   message itself, by its shape (a quoted passage of two characters or more, «а» being passed
   over for the next pair; text after a colon that follows the request; or lines after the
   first: "How many words are in this sentence: …"): the calculation always runs, with code.write's
   three fixes. A hyphen or slash between numbers without spaces is a range or a code ("3-5
   ideas", "ISO 9001-2015", "24/7"), not a minus.
3. In every other case the schema-held request (`CALC_OR_NOTHING`) lets the model say there is
   nothing to calculate (`"calculate": false`), and the held reply is shown as it was. So "Who
   won the 2018 World Cup?" or "How tall is Everest?" may cost one short model call, but no
   script; a reply with no new number ("Hi!", a summary of what the file said) costs none. If the model says there is something, the script
   gets one fix (`QUICK_FIXES`), and if that fails the turn ends with the message below: no
   second start, no guess. If it can't write the arguments at all, or no model call is left for
   them, the reply stands with a line added: "(Lectern couldn't check these numbers with a
   calculation.)"

A missed or extra asking word thus costs a short call, not a guess; the lists aren't meant to
grow. On the 9B, before the way out, "What is ISO 9001?" and "Which of my 3 startup ideas is
easiest?" had scripts written though its own arguments said there was nothing to compute
(+8 s, +113 s).

When a calculation fails (`code.write` or `code.run` gave an error, its script exited with an
error, timed out or printed nothing, or the person stopped it: `ToolResult.failed`; or, for a
question asking for a number, the arguments couldn't be written or no model call is left),
the reply after it is held too. If it still states a number that looks worked out (the failed
run's output doesn't count as given), the chat says instead "I couldn't calculate this, so I'm
not giving a number that wasn't computed." (in English, as the chat's other messages from
Lectern are). A reply that only shows the formula stands. Measurements:
[`acceptance/lectern-runs-calculations.md`](acceptance/lectern-runs-calculations.md); the check
it replaced, which asked the model once: [`acceptance/m1b.md`](acceptance/m1b.md).

Known limits of the rule:

- A general-knowledge question in asking words with something given in it ("How many moons
  did Jupiter have in 2020?", a quoted title, a second line after the question) gets a
  calculation with no way out; if that script fails, the right answer the model wrote is lost
  for "I couldn't calculate this…".
- A count over a text that isn't set apart in the message (no quotes, no colon after the
  request, no further lines: "How many cities in this list? Kyiv Lviv Odesa"), and a total over
  a file, get the way out, and the model decides. The 4B once said there was nothing to
  calculate for such a list and showed "6 міст" above its own list of seven, ending
  "(Загалом 7 міст.)".
- A number glued to a word the reply wrote (8GB, 4B, 1st) counts like any other.
- "I couldn't calculate this…" and the added line are in English, as Lectern's other chat
  messages are.

The same goes for what a tool writes into the person's files. `artifact.write`, `pdf.edit` and
`pdf.fill` declare what a call writes (`AgentTool.writes`). Before such a call runs, while the
sandbox is offered, its text is read for numbers that no message of the person's, no tool
result, no pin, no summary and no file attached to the chat gave, nor the text it writes over
(`pdf.edit`'s `find`); a numbered list's markers don't count. If there are any, the model is
asked once a turn whether one is an exact result, quoting the call's arguments. If it then
calls a tool, the draft call is dropped, never run or stored, and the model computes first; a
total that came out of the script's output is given, so its next call goes through. Otherwise the call
runs as it was.

The dropped call is held for the rest of the turn, never stored. Until the model calls that
tool again, with any arguments, every model call carries a note quoting the held call whole
(each of `pdf.edit`'s `find`s beside its `replace`), so the edits that needed no computing go
back in beside the computed number. The note leaves out the number worked out in the head, a
placeholder in its place: quoted, it was copied into the PDF instead of the script's. While a call is held, replies are held back too; one that
would end the turn without the call is asked about once. If the answer calls a tool, the
reply is dropped and the turn goes on; if not, the reply stands. Measurements:
[`acceptance/pdf-edit.md`](acceptance/pdf-edit.md).

## The script sandbox

Scripts run in a container through the Podman or Docker command line, whichever answers first,
Podman tried first (`modules/sandbox/container.py`):

```
<engine> run --rm --name <run> --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user 65534:65534 --pids-limit 128 \
  --memory 1g --cpus 2 --tmpfs /tmp \
  --mount type=bind,source=<script>,target=/job/main.py,readonly \
  --mount type=bind,source=<input>,target=/in/<name>,readonly … \
  --mount type=bind,source=<job>/out,target=/out \
  lectern-sandbox:3 python /job/main.py
```

- **The job folder** (`<project>/.lectern/jobs/<id>`) is the account's alone (0700, set before
  anything goes in it) and holds the run's `out`, open to all so the container's user 65534
  can write there. It is removed after the tool call. Folders that a Lectern that crashed or
  was killed left behind are removed by a later `code.write` or `code.run` in that project,
  once nothing in them has changed for an hour (the newest time in the folder counts, links
  not followed); never one this Lectern is using.
- **SELinux** (Fedora, RHEL): a container may only read files labelled for containers, and
  files in the home folder are `user_home_t`, so with rootless Podman every script failed with
  `python: can't open file '/job/main.py': [Errno 13] Permission denied` (an AVC denial of
  `container_t` reading `user_home_t`). So where the script carries an SELinux label, the run
  mounts copies instead (`<job>/job/main.py`, and each input in a folder of its own,
  `<job>/in/<n>/<file>`, so names that differ only in case stay two files). The copies are
  readable by all (0644), whatever the originals' rights, and are removed as soon as the
  container has exited. Lectern labels the job folder and the copies with the type
  `container_file_t` and the level `s0`, without categories, so any container may read them;
  the user and role of each label stay. (Podman's `:z` gives that type and level too, with
  `system_u` as the user.) Lectern sets the labels itself because Docker's `--mount` can't
  relabel, so the command is the same for both engines. The container stays confined by
  SELinux (no `label=disable`), and the person's files keep their labels, owner and rights.
  Because the level has no categories, a container that broke out of its own confinement could
  read another job folder that exists at that moment.
- **Without SELinux labels** (macOS, Windows, Linux without SELinux) the run mounts the person's
  files themselves, read-only, as it always has: nothing changes there. AppArmor (Ubuntu) puts
  no labels on files, so it takes this path too; it was not tried.
- **The check:** right after the image is built, and before the first script after Lectern
  starts, a test script reads an input and writes to `/out`. When it fails, `code.write` and
  `code.run` say at once that the sandbox doesn't work on this computer and why (with a word
  on SELinux when it is enforcing), before any coder is asked. A run that failed in a way the
  sandbox may be to blame for (the engine's exit 125, or "Permission denied" in its errors) is
  checked again on that run's own mounts: a test opens the script and every input, reads
  one byte of each (an input may be bigger than the container's memory) and writes
  to `/out`. When that fails too, the run is the sandbox's error, said plainly, and the coder
  isn't asked to fix it; when it passes, the failure is the script's own and goes to the coder
  as before. Docker's "Run 'docker run --help'" line is left out of the reason. A full disk or
  a folder that can't be made while the run's files are prepared is said the same way; saving
  a script on a full disk is another matter, unchanged. `lectern doctor` runs the check when an
  engine runs and the image is built (`sandbox.check`: `ok`, or why not), and still prints its
  report when it can't. The installer doesn't run it: it builds no image (that waits for the
  person's yes at the first calculation), so there is nothing to run the check in.
- **Copying** happens in a thread, so a big input doesn't hold up other chats, and Stop ends
  the call at once; a copy still running then stays behind and goes with a script call in
  that project at least an hour later, as above.

- **The image** is built on the machine the first time, after asking (about 250 MB), from
  `modules/sandbox/image/Dockerfile`: Python 3.12 slim at a pinned digest, with numpy, pandas,
  python-dateutil and openpyxl at fixed versions.
- **Inputs** are project files named exactly, mounted read-only under `/in`.
- **Limits:** 60 seconds, then the container is killed; 1 MiB each of stdout and stderr; at
  most 20 files and 50 MB in `/out`. Stop, or a call cancelled in any other way, kills the
  container too, within a few seconds.
- **The job folder** (`.lectern/jobs/<id>`) is removed after the call. A folder the script made
  in `/out` belongs to the container's user (a sub-uid with rootless Podman), so when the
  account can't delete it, a container as that user, with only that folder, empties it first.
- **Outputs:** stdout goes back to the model; files written to `/out` become project files in
  `scripts/out/`, with the script as their From. Every run is recorded.

### Writing the scripts

The chat's model writes the scripts too, in a request of their own without the chat. Against the
Qwen2.5-Coder that used to be the default, the 4B and the 35B did at least as well and the 9B
passed only within the noise allowance, and the chat's model is already loaded
([acceptance/chat-as-coder.md](acceptance/chat-as-coder.md)). So the `code` role has no default
of its own and gets the chat's model, and `code.write` leases the chat's own server (`code_key`
in `runtime/wiring.py`): nothing more loads or downloads. Its
requests hold their share of that server's context as the chat's calls do, so scripts written by
several chats at once wait for room rather than all failing
([Models and memory](models.md#leases-and-swapping)), and they ask without thinking. An admin
can choose a coding model for the role in Models & memory: `code.write` then leases the `code`
role, and when the two models don't fit together, that lease unloads the chat model, and the
next chat call loads it again. The coder gets the brief, the person's latest message, and a
preview of each input (its first lines, or a spreadsheet's sheets, columns and first rows),
not the chat. The name the chat gives the script is made a file name: lower case, no `.py`,
and a dash for anything else, so "calc-23-percent-3718.40" is saved as
`calc-23-percent-3718-40.py` rather than refused.

The script must compile and pass a test run on the real inputs: exit 0 within the time limit,
and print something or write a file to `/out`. Where the expected output puts a label before a
value ("Сума: <amount>"), the output must have that label too; the value itself isn't checked,
since the coder can't know it. It gets up to three fixes, each with the error or the output,
on the same lease; each fix sees the request and only the attempt before it, since three
attempts of up to 1,500 tokens with their errors outgrew the 4B's 8,192 context. It's saved
as `scripts/<name>.py` with a manifest `scripts/<name>.json`: entry point, image, the inputs
and their SHA-256, expected output, the brief, the model and the test run. That test run is
the result: `code.write` returns its output, as `code.run` gives it (the first page of a long
one, with the cursor for the rest), so writing and running are one step for the model.
`code.run` runs a saved script again, on other inputs or for the next page; on the same script
and inputs it returns the stored result of the earlier successful run. Chats from before keep
their `code.write` and `code.run` calls as they were, and load as before. A run that printed nothing and wrote no file says so on
its first line, the one the chat shows of the call: nothing was computed, and the model is to
say so rather than give a result of its own. The script and its progress show in the chat.

## Context and compaction

Every model call is built by `agent/context.py` from parts in a fixed order, most stable
first: the system prompt with the pins, the pending follow-ups, the attached files and the
summary; then the turns. Tokens are counted with the runner's own tokenizer (an estimate when
it has none). Room for the answer is kept free: 1536 tokens, or a quarter of the context when that's
less.

- **Pins** are kept word for word: at most 20, of up to 300 characters each, newest first in
  up to a quarter of the room. A pin is made at once when most of its words are the person's
  own; otherwise a card asks first. The Pinned strip in the chat shows them, with Unpin.
- **Files attached** to the chat (the attach button, or `@name`) go in whole, in up to half
  the room; a longer one is left for the model to read with `document.read`.
- **When a call doesn't fit**, earlier tool results are released first, oldest first, each
  replaced by a note to call the tool again; then the oldest turns are left out, with a
  marker; then earlier results of the current turn, never the newest.
- **Compaction** runs after a turn, once the next call would use more than 75% of the room or
  turns were left out. The main model folds the oldest turns into the summary until the rest
  fits in half. The summary is told not to copy numbers, dates or wording but to say where
  they are, and to leave pinned items alone. The transcript stays whole: the chat shows where
  it was summarised.

The chat shows how much context was used and by what (pinned, files, summary, recent turns),
the model and its context, the speed, and a note when context was released or summarised.

OCR cleanup and exports never go through the chat's context: cleanup is a fresh call per page,
and exporters read `document.json`.

## Making pictures

`image.generate` (`modules/image/tools.py`) makes a picture with the `image` role's model
([Image models](models.md#image-models)). It takes a prompt and a shape: square, portrait,
landscape, or large, a bigger square, and up to 4 **reference pictures** from the project. It
saves the picture to `images/<name>.png`, with the chat as its From and the seed, the
references and the prompt as its note, and opens it in a tab.

**Reference pictures** (`modules/image/references.py`) are pictures in the project to make
the new one from: a person or a thing to keep, a style, a layout.
- They are the paths the call names, else the pictures attached to the message that asked.
- Each is one of the person's own files, opened as an image: the content decides, not the
  name, and only PNG, JPEG, WebP, GIF, BMP or TIFF.
- What `sd-cli` gets is a copy Lectern writes again: upright, RGB, without the source's
  metadata. It is scaled so the references together have no more pixels than the picture.
- FLUX.2 klein takes them itself (`-r`). Z-Image-Turbo takes none: they are described in the
  prompt instead, and the card says so.

**The prompt gate** (`modules/image/prompt_gate.py`) rewrites the chat's prompt the way the
image model wants it, before the card, so the person approves the prompt that will run.
- It is one plain-text call: the image model's guide (`prompt_guide` in the catalog) and the
  draft.
- With references, it goes to the vision model (`ocr.hand`), which sees them and says what to
  take from each ("the cat from image 1"). Without, it goes to the chat's model.
- If the vision model isn't on disk, a card asks to download it first. Without it, the chat's
  model writes the prompt by the pictures' numbers. Z-Image-Turbo can't use pictures nobody
  looked at, so there the call is refused with the reason.
- On any failure (no model, an error, a timeout, an empty reply), the draft stays and the
  card says why.

The gate runs in the tool's `prepare` hook (`AgentTool.prepare`), which the loop awaits before
anything is asked.

Two ways in:

- **From the message.** The model decides to call the tool and writes the prompt. A card
  always asks first: on a 4 GB card a picture takes minutes and unloads the chat's model.
  The card shows:
  - the model, and what downloads first;
  - the prompt, rewritten by the gate, which the person can change;
  - the reference pictures, each a thumbnail the person can take off (not add to);
  - the shapes, each with its size and expected wait.

  The wait comes from this computer's own last picture of that model at the nearest size (the
  `image_timings` table), scaled by the pixels, and from a first guess per tier before there
  is one. The tool's description tells the model to write the prompt itself rather than ask
  for details first, since the person can change it on the card. Measured on the 4B, the model
  called the tool for none of 40 messages that only talked about pictures, and for all 28
  that asked for one, covers and title images included ([acceptance](acceptance/image.md)).
- **The Image toggle** beside the message box (a picture frame with a sparkle), with a shape.
  The message asks for a picture itself: the model doesn't decide. The chat's model writes only
  the prompt, from the conversation, in one llama-server call held to a JSON schema of the
  missing arguments. `tool_choice` isn't enforced by llama-server, and the 4B answers in text
  instead. The gate then rewrites it and the same card asks (`card_when_forced`). The pictures
  attached to the message are its references. The call and its result go into the transcript
  like any other, then the model replies. The toggle goes off once the message is sent. Only a tool
  that declares `forced_question` can be asked for this way; any other ends the turn with a
  reason.

Every picture is approved by the person on its card, after the gate. There's no "always
allow", on purpose.

While a picture is made, its line shows the phases and the steps:
- getting the engine ready;
- waiting for room;
- loading;
- step k of n;
- finishing.

Its **Stop** ends only the picture: `sd-cli` is killed, the room given back, nothing saved,
and the turn goes on with the tool's result saying it was stopped
(`POST …/tools/{call_id}/stop`).

## Translating

`translate` (`modules/translate/tools.py`) takes the two languages as ISO codes and either the
text or a project file's name. It translates with the model of an added language
([Languages](models.md#languages)), or else with the chat model, which is told to give the
translation only. The text goes in parts of up to 3,000 characters, cut between paragraphs, at
temperature 0, with the progress in the chat.

A text's translation is the turn's answer as it stands (`ToolResult.answer`): it is shown and
stored as the reply, and the turn ends without another model call, so the chat model neither
loads again on a small GPU nor rewords it. A file's is saved as `<name>.<target>.md` beside it,
from the source file, and opened in a tab; a text file is read as it is on disk, anything else
(a PDF, a DOCX, an ODT, an OCR Document) as the project indexed it, without block anchors or front
matter. Up to 40 parts, about 120,000 characters.

When the chat model translated and a language not added has a model on this computer that
translates both languages better (the target first, English last), the tool's line says so:
an admin gets a link to Languages, anyone else is told an admin can add it. Not while an added
language's model is still downloading. The note is a ref on the tool's message, so it stays
after a reload.

**A plain request doesn't depend on the model calling it.** A message that opens with the ask
("Translate into German: …", "Can you translate lease.md into English?", "Переклади на
англійську: …") and names a language (`agent/translation.py`, `asks_to_translate`: words only,
no model call) is translated by Lectern before the model answers: the model writes just
`translate`'s arguments, held to their JSON schema like a calculation's
(`TRANSLATE_ARGUMENTS`), and the tool runs as if it had called it (stored and shown the same).
A prompt alone doesn't make every model call the tool: Qwen3.6 35B translated by itself. Not
this: a question about a word ("What does Vorsprung mean?", "How do you say thanks in
German?"), a request that names no language, or one that doesn't open with the ask; they go to
the model as before, with no extra call. The text the model gives is checked: it must be a passage of the conversation, whitespace aside,
and not the request itself (the 4B copied "Translate notes.md into Ukrainian" as the text, and
put a letter's own words, already translated, into it). When the model can't write the arguments, or the tool
fails (the text is already in that language), the turn goes on as usual and the model sees the
tool's result.

When to call it is in the tool's description, not the system prompt, which is at its budget:
the 4B called it for 9 of 10 translation requests in each of two runs, and for none of the
questions that weren't one ([`acceptance/translate.md`](acceptance/translate.md)). The source
language the model gives is checked: Ukrainian and Russian are told apart by their letters
(the 4B called Russian `uk`). A translation model that repeats itself until it runs out of
room hands the text to the chat model, as one that can't start does.

## Reading replies aloud

Every finished reply has **Read aloud** under it, a speaker button (`web/src/voice/`). It isn't
a tool: the model never hears of it, and nothing is read until a person asks. The page reads the
reply's Markdown the way the chat shows it: headings, paragraphs, list items and quotes; tables
row by row, their cells joined with commas; link text, an image's description and inline code;
not code blocks, nor raw HTML's tags. The parser loads on first use, as the Markdown component
does, so it stays out of the page's first load.

The reply's language is worked out once, from all of its text (`POST /api/voice/language`,
`modules/voice/language.py`): Ukrainian and Russian by their own letters first (`і ї є ґ`,
`ы э ё`; not `ъ`, which Bulgarian uses far more), the rest by py3langid among the languages a voice speaks. A short sentence alone is
easily taken for another language, which is why it isn't done sentence by sentence. A menu
beside the button reads the reply in another language instead.

Each sentence (cut at a comma under 400 characters when longer) is spoken by the language's
voice as a WAV (`POST /api/voice/speak`) and played through Web Audio, the next one fetched
while the one before it plays. One reading at a time for the whole page: starting another, or
**Stop**, ends it at once, the sentence being fetched included. A language whose voice isn't on
this computer offers an admin its download under the reply, its licence first when it has to
be accepted, and tells anyone else to ask an admin ([Voices](models.md#voices)).

A Russian sentence has its numbers written out in words before the voice reads it
(`modules/voice/normalize.py`). espeak-ng, which tells the voice what to say, reads Russian
digits only in the nominative and runs some together: «до 15 июня» would come out «до пятнадцать
июня». So dates, years, money (kopecks after a comma included), decimals, percentages, times, and
a number before a noun are written out in the case and gender the sentence needs: «до
пятнадцатого июня», «третьего мая две тысячи двадцать седьмого года», «тысяча двести тридцать
четыре рубля пятьдесят шесть копеек», «полтора процента», «в двадцать один тридцать».
- A date with no preposition reads in the genitive.
- Before a noun, «в» and «на» take the prepositional if the noun after them is in it (a plural, «в пяти классах») and the accusative otherwise, and «с» takes the instrumental if the noun is in it and the genitive otherwise. Dates and years use their own tables, below.
- A noun after a number follows the preposition's case too: «до двух процентов», «от двадцати одной копейки».
- What isn't recognised is left for espeak as before, and so is anything over 999 999 999 999. **When the grammar is unclear the digits are left as written**, because a wrong word is worse than espeak's reading. These rules decide it; they are tested on sample sentences, not proven for every sentence:
  - A number, whole or decimal, before a word is written out only when that word is a full noun the dictionary knows (pymorphy3: a noun reading, none of its readings an abbreviation, not a guess) and isn't cut by a full stop that doesn't end the sentence, nor followed by «/». So «2 кг», «1,5 ч.», «1 тыс. рублей», «3 Гб», «1,5 px» and «72 уд/мин» stay as written, and «Купил 5 книг.» is read. Percent, ₽, руб., коп. and years have their own patterns.
  - A pair of numbers is read whole, or left as written, in these cases: «с 5 по 10 мая», «с 5 до 10 мая», «с 9 до 18 часов» and «от 3 до 5 лет» read in full («с пятого по десятое мая», «с девяти до восемнадцати часов»); and «5 или 10 часов», «с 5 по 10 класс», «от 5 до 10 ₽», «1,5–2,5 часа», «5 мая – 10 июня», «с 5 мая по 10», «5–10 мая 2027 года», «5 и 10 мая 2027 года» and «5 тыс. 200 рублей» stay as written. Other pairs may still be read by halves.
  - «12-15», «№5», a phone number, a version, a file name («5 мая.docx») and a number with leading zeros («007 ₽», «05 %», «05,5») stay as written. (A bare «05 мая» is read, «пятого мая».)
  - Before «год», «года», «году», «годах» or «г.» a number is read as a year only when it is year-like (1000–2999) and, for «г.», follows a preposition (without a genitive noun after it) or ends the sentence; «250 г. сахара» is grams and stays as written. A count of years the word agrees with is read as a count: «Ему 101 год» reads «сто один год», «прошло 22 года», «27 лет». Any other form («27 года», «в 90 годах», «3 мая 21 года») stays as written, whatever precedes it.
  - A number before a singular noun in the dative, instrumental or prepositional («на 2 этаже», «в 5 классе»), before a singular noun with no genitive form («2 раздел»), before a noun of common gender («1 коллегу») or after «по» before a dative («по 2 людям») stays as written.
  - A decimal before a currency sign (₽ $ € £ ¥) or before the words рубль, копейка, доллар, евро, цент, гривна, фунт, иена, юань or тенге («5,5 ₽», «21,50 рублей», «2,5 доллара») stays as written. Other currency words (франк, крона, злотый) are ordinary nouns here, and a decimal before them is read as a fraction.
  - Each pattern keeps an explicit table of the prepositions it handles, with the case each asks for (dates, years, and numbers before money, percent, decimals and nouns; «по» is read as the accusative of «по 5 рублей» before money and counted nouns, of «по 5 мая» («по пятое мая») in dates and of «по 2027 год» («по две тысячи двадцать седьмой год») in years, and its digits stay before percent and decimals). With any other preposition, including every word the dictionary knows as one («ради 5 мая», «под 2 людьми», «о 1 мая», «в 1 мая» stay as written; «перед 1 мая» reads «перед первым мая»), the digits stay: no default case. A year with «г.» and no preposition stays as written.
  - A number after a month name that is followed by «года» («3 мая 24 года», «с 1 мая 24 года») is a year and keeps its digits.
  - Times are read («в девять ноль ноль») only with «в», «во», «на» or no preposition; after any other («с 9:00 до 18:00», «к 18:30») they stay as written, as the hours would need a case.
  - Kopecks, «один» before a noun («нет одной книги», «за одного человека») and «полторы минуты» agree with their words.
  - A decimal before «с», «к», «у», «в» or «о» («1,5 с.» seconds, «1,5 к.», «1,5 у.е.», «2,5 в»), which is a unit as often as a preposition, keeps its digits, and so does one before the real preposition («Выросло на 1,5 с начала года»): the two can't be told apart. The same words after a whole number were never read («5 с», «5 к.», «5 у.е.»). A percent sign with an ending or suffix attached by a hyphen (-, U+2010 or U+2011: «5%-ный раствор», «10 %-я скидка», «5%-го») keeps its digits, and so does a percent followed by any dash and a digit with no space («5%-30%», «5%–30%», «1,5%-2%»); «5-процентный», «3-й», «2-х» and «90-е» were never read. A percent before a dash and a word («5%—это много», «10%–это мало») or before a dash with a space («5 % - это») is read.
  - Known odd readings that remain: a number before a verb or an adjective stays as written while a neighbour with a noun is read («Из 10 студентов 7 сдали», «Прошло 2 мес. и 3 дня»); «5:10» reads as a time, «пять десять»; «5 000 000» is joined to «5000000» and left to espeak; «3 мая 27 года» reads the day and leaves the year.
- If the normalizer ever fails, the sentence is read as it was.
- Other languages pass through unchanged.

**Read replies aloud**, the speaker toggle beside the Image toggle, reads each new reply when
its turn ends. It is this browser's choice, kept in its storage, off until switched on. Only a
turn that ends while the page watches is read, never one replayed after a reload or a reconnect,
and the reply read is the one after the message the turn answered.

## Follow-ups

`task.after`, and `ocr.start` with `then_export`, queue a tool call to run when an OCR session
finishes (at most five per chat), shown in a Waiting strip with Cancel. An export waits while
the Document has open questions or a page that failed, and the chat says so, with *Export now,
as it is*. When the follow-up runs, the chat reports on it in a turn of its own. A tool that
always asks first can't be queued; one that asks only sometimes (`artifact.write`, `chat.pin`) doesn't ask
again when it runs, since the person allowed it on `task.after`'s card.

`ocr.start` without an export queues a notice instead: no tool and no model, only a message in
the chat when the session ends. Ending with open questions or a page that failed, it says the
session isn't finished yet, once, and stays queued (hidden from the Waiting strip); when the
questions are answered or the page is cleaned again, it says the session finished. Without
that second message the model, asked about the Document, took the first as still true.

## Web search

Off until an admin switches it on. Each search, lookup or page is asked for on a card that
names the words or address and the host they go to (`modules/web/`):

- **Search** uses the Brave Search API when an admin has saved a key (kept in an owner-only
  file, never sent back to the page); otherwise DuckDuckGo, then Yahoo, through ddgs. The
  free engines limit one computer hard, so each rests 30 seconds after a search; a search
  none of them answers is tried again four times, then asks *Try again* or *Stop*.
- **Wikipedia** is looked up through its own API, in the language the model asks for.
- **Pages** are fetched under the checks in [Security](security.md#pages-the-chat-opens) and
  saved as Markdown, or as the PDF, with the address as their From.

Results come back marked as data from outside, with their addresses. A queued follow-up can't
use these tools.

## PDF editing

`pdf.edit` changes text in a PDF that has a text layer and keeps its look (`modules/pdf_edit/`;
why it's built on PDFium: [the engine trial](acceptance/pdf-edit.md)). The model gives edits,
each a `find` copied from the PDF's text and its `replace`, with the page and whether to
change every place. Its description asks it to read the PDF first and to take a new total
from `code_run` (the system prompt has no room for a line of its own), and a total nobody gave
is asked about before the call runs ("Exact answers", above):

- **Finding.** `find` is matched in PDFium's text page, where each character knows the text
  object that draws it, so a word split into pieces (kerning, one object per glyph) is found
  whole. Exactly as given, else on another page if it's only there. A `find` a letter or two
  off is not changed but answered with the exact text, so the model writes `replace` from it
  (applied, the model's slip went into the document: "у місто Львів"). In several places it
  needs `all`; not found, the error quotes the nearest lines. A near match and the nearest
  lines are looked for on the page given, or on the first 30 pages: each compares every line
  while PDFium is locked for the whole process. Text across a line break, a
  `replace` with a line break (a "clause" the 4B tried to add), `find` equal to `replace`,
  rotated text and scans are refused.
- **Drawing.** The objects under the edit are replaced by one, at the first one's position, in
  its font, size, colour and render mode. A letter the PDF's subset font doesn't have (or has
  no width for) comes from the installed font of the same PostScript name, cut down to the
  letters needed with fontTools and named with its own subset tag; an installed font whose
  licence forbids embedding, a `.otf` with CFF outlines, or no installed copy at all refuses
  the edit. The rest of the line moves by the change in width, up to a gap of 1.5 em (a
  column, a table cell).
- **Asking.** Text that would run into the next column or past the page's text margin, or an
  edit across two fonts drawn in one, is put to the person on a card first. Anything else is
  saved at once.
- **All or nothing.** If one edit can't be made, none is, and the error names each that
  failed and why.

`pdf.fill` with no fields lists the form's fields (name, kind, value, options); with
`{name: value}` it fills them through PDFium's form environment, which redraws each field's
appearance, so the value shows in any viewer. Text, checkbox (yes or no), radio and list
fields; buttons, signatures and read-only fields are refused. Letters the field's own font
can't draw (Cyrillic in a Helvetica field) PDFium draws in a system font it doesn't embed, so
the fill then embeds an installed font in its place, cut to the letters filled
(`pdf_edit/embed.py`, with pypdf). That is the font PDFium named (Arial on macOS and Windows),
or else the first of Liberation Sans, DejaVu Sans and Noto Sans that is installed, with its
own widths. With none, or for an encrypted form, the form is filled anyway, and the result
tells the model the text shows only where a viewer has that font.

Both write `<name> (edited).pdf` at the project's top level, made from the original, and open
it; the original is never changed.

## Checking the chat

`lectern dev agent-check --set calc|tools|long|web|ocr|pdf|translate` runs a prompt set
against the chat and scores it (`src/lectern/dev/prompts/`): calculations that must go
through `code.run`, tool choice, a 100-turn chat on a small context that must still quote a
block exactly, web search, whether asking for a DOCX of a scan gives `ocr.start` its
`then_export` (run with `--no-allow-cards`: only the call is judged, nothing is read), PDF
edits and forms, judged by the text and field values of the PDF the turn saved (its
agreement and form are made at run time, `dev/pdf_files.py`, the agreement in an installed
font), and whether asking for a translation calls `translate` with the right languages while
asking what a word means doesn't. Results:
[`acceptance/m1b.md`](acceptance/m1b.md), [`m1c.md`](acceptance/m1c.md),
[`m4.md`](acceptance/m4.md), [`pdf-edit.md`](acceptance/pdf-edit.md), and the roomy
machines' chat model against a newer one, [`qwen36-chat.md`](acceptance/qwen36-chat.md),
the chat models writing their own scripts against the coding models,
[`chat-as-coder.md`](acceptance/chat-as-coder.md), Gemma 4 12B against the 9B,
[`gemma4-12b-chat.md`](acceptance/gemma4-12b-chat.md), and Lectern starting the calculations
itself, [`lectern-runs-calculations.md`](acceptance/lectern-runs-calculations.md).
