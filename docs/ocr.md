# OCR sessions and Documents

An OCR session turns a PDF or a page image into a **Document**: text the chat can search and
quote, and that exports to Markdown, DOCX or ODT. The code is in `src/lectern/modules/ocr/`
and `src/lectern/documents/`.

## Starting one

Choose **Open as OCR session** on a PDF or an image in Overview, or ask the chat
(`ocr.start`, which asks first with a card: the page count, about 15 seconds a page, any model
to download, and whether the chat's model is unloaded meanwhile). The session won't start
while its OCR or cleanup model isn't downloaded. A PDF that already has a text layer is
refused by `ocr.start` unless `keep_layout` is set: its text can be read directly.

A project runs one OCR job at a time; the others wait in line. A session can be paused,
resumed, or started ahead of the queue. After a restart it shows as paused ("Lectern
restarted"); Resume carries on from the first page that isn't done.

## How a session runs

The job goes through the whole document one phase at a time (`jobs.py`):

1. **Rasterise.** Every PDF page becomes a 300 dpi PNG through pypdfium2; a page over
   50 megapixels is rendered at a lower resolution. A document may have up to 1000 pages.
   An image is turned upright from its EXIF data, flattened to RGB or grey, and saved as a
   PNG; a multi-page TIFF gives a page per frame (`pages.py`). Each PNG keeps its resolution,
   which says how large the page is on paper: the PDF's, or an image's own. An image's is believed
   between 100 and 1200 dpi, and, when the image has the proportions of A4 or Letter, only if it
   comes out the size of a real sheet (A3 to A6, B5, Letter). Otherwise such an image is taken for
   A4 or Letter, and any other for 300 dpi. A PDF's page is treated likewise, since one put
   together from pictures has pages as large as their pixels make them: shaped like A4 or Letter
   but no real sheet's size (A0 to A6, B5, Letter, ANSI C and E), it is taken for A4 or Letter.
   Any other keeps the PDF's size.
2. **Recognise.** The `ocr` model reads one page image at a time, scaled to the model's
   `max_side`, and returns Markdown with HTML tables; PaddleOCR-VL reads a page with its
   layout ([below](#reading-a-page-with-its-layout)). A page marked **Handwritten** goes to
   `ocr.hand` instead. Where the runner returns token log-probabilities they are kept; a word
   with a token below −3.0 is marked unsure (`doubts.py`), and one below −0.8 but not −3.0 is
   *shaky*: not marked for cleanup, since a mark makes a small model echo right words as
   doubts. A reading that ran into the token limit is flagged *cut off*; one where a run of 12
   words appears twice is flagged *repeats itself* (`projects/text.py`).
3. **Clean.** The `main` model, or the one chosen for the `clean` role, gets the raw page,
   the page note, the person's confirmed readings (newest first, at most 30), the page, and
   after it, marked as context, 300 characters from each neighbouring page's edge (with them
   before the page, a small model answered for them instead). It answers in JSON held to a schema
   (`clean.py`): blocks (heading, paragraph, table, list, signature, stamp, figure), the
   fixes it made with the reason for each, and doubts with candidate readings and a reason.
   The schema holds each reason to 300 characters and the list of fixes to 30: a small model
   has reasoned aloud in a doubt's reason, and listed fixes that changed nothing, until its
   reply was cut off. An unsure OCR word that cleanup left unchanged becomes a doubt of its own. An invalid
   reply is retried once. Code then checks the reply: blocks copied from a neighbouring page
   are dropped (a word cleanup corrected counts as the page's own, and so does a number the neighbours don't have, so
   a heading it fixed, "4. Розділ 4", isn't taken for the next page's "5. Розділ 5"; half its
   words here and the rest there is a copy too, unless it's on the page word for word), and so
   is a one-word block that only repeats the end of the word before it
   ("луги." after "послуги.") and isn't a word of the page; lines left out are put back
   (not one at least 90% like a line cleanup wrote: that one was corrected), and so is a line
   of up to 100 characters holding a value the reply has fewer of than the page, as a date or
   an amount has too few letters to tell by its words,
   Latin and Cyrillic look-alike letters are restored, a doubt in the wrong block is moved,
   and a doubt whose only candidate is its own text (nothing to decide) is dropped. A doubt's
   text loses a "..." at either end, is cut to the words its candidates change (a clause
   given whole for one word becomes that word, unless the block holds that word twice), and
   is grown to whole words where it starts or ends inside one ("судовому п" becomes
   "судовому порядку"); its candidates change to match. A fix cleanup lists but doesn't
   make (the old word still in the blocks as whole words, the new one nowhere) becomes a
   doubt on the old word offering the new one, the text left as read, unless the word
   already has a doubt or the first place it appears in its block is inside another word;
   a fix of several words asks about the one it changes. A table
   cleanup built from a reading that listed it column by column is turned round: one of
   three rows and three columns or more, each row a run of the reading's lines, holding one
   kind of value past its label (text, numbers, dates) while every column mixes them. A
   table the OCR model read as a table keeps its rows, so a schedule printed across the
   page stays across. Each drop and each table turned is listed as a fix. When a cut-off reading ends in a loop,
   the loop is cut before cleanup and listed as a fix that suggests re-running the page.
4. **Assemble.** Code only, no model (`assemble.py`). A short line (under 100 characters) at
   the top or bottom of three pages or more is a running header or footer and is dropped,
   along with bare page numbers at a page's top or bottom, whatever cleanup typed them as: a
   figure with a number for its text, or named "Page number" in its text or label, goes too.
   So does a last row holding only the page's own number, on a table that ends the page. A
   real figure stays. Lines are counted, not blocks: where cleanup merged the
   header into the next line's block, that line is taken off and the rest kept, and a block
   of several lines is never dropped whole. Digits are set aside when comparing lines, except
   that sections numbered in turn ("4. Розділ 4", "5. Розділ 5") stay when any of them is
   typed as a heading. A word hyphenated across a page break is joined, a
   paragraph that runs onto the next page is joined, and a table that continues is merged,
   without its repeated header row. A page note saying "don't merge" (or "do not merge",
   "never merge", "не об'єднувати") keeps that page's first block apart.
   A short numbered line (60 characters or fewer) that matches commoner lines but for one word,
   one letter off, gets a question offering the commoner form: "4. Розділі 4" among
   "5. Розділ 5". The commoner form needs three lines or more and more lines than this one. It
   compares lines, not words anywhere: Ukrainian's endings make many words one letter off
   another that's right (плата, плати), so a lone misread word isn't asked about.
   Then two more questions, after every other so that no id moves. A word holding a picture
   symbol (U+1F000 to U+1FAFF, such as 🚗 read for a smudged "10th") is asked about with no
   suggestion, whatever the OCR model's confidence, outside figures and stamps: no page prints
   one in a sentence (a form's ☐ ✓ ★ aren't in that range). And the shaky words cleanup left as
   read are asked about, at most three on a page (`ASK_PER_PAGE`), the least sure first, so a
   poor scan doesn't bury the rest. Each goes only where no word beside it differs from the
   word read there, looked for over the whole page: "the" in "for the more", not in "uses the
   flat" or "for the flat", since that may be the "the" read right while cleanup corrected the
   unsure one. The edge of a block or a table's cell doesn't tell, as the reading runs on
   across it. Where nothing tells, it goes there only if no other place fits and the page has
   the word as often as the reading did: a "the" alone in a block of its own isn't asked about
   when cleanup changed another. But when cleanup corrected the word, or asks about it itself, a
   copy read right at the start or end of a block or cell can still get the question: one needless
   question of the page's three, with no text changed. In a table these two questions are in a cell,
   not in the text cleanup may give the table as well, which isn't shown. The question's reason says
   to look beside it too, as a lost word ("60 days'" read as "days'") leaves its neighbour less
   sure. Still not asked: a misreading the model was sure of; a word cleanup changed; a shaky word
   whose neighbour cleanup changed ("fix the more" for "for the more"); with nothing beside it to
   tell, a shaky word the page has more or fewer times than the reading did, also when its other
   copy is inside cleanup's own question. What these were measured on:
   [Smudged words](acceptance/smudged-words.md).
   Last, on pages read with their layout, the finished words are put
   [on the lines they were read on](#where-the-words-stand).

The model is leased a page at a time and given back between pages, so a chat can get the GPU
after the current page. Once the chat has been idle for two minutes the job takes it back.
On a card where the OCR model and the cleanup model don't fit together that still means one
swap per phase, not two per page ([Models and memory](models.md#leases-and-swapping)).

### Reading a page with its layout

An OCR model whose catalog entry has a `spotting` and a `table` prompt (PaddleOCR-VL) reads a
page in parts (`spotting.py`), so that what is where on it is known:

1. PP-DocLayoutV4 finds the page's tables, pictures and blocks of text (`layout.py`). It runs on
   the CPU inside the Lectern process, in a fraction of a second a page, and is let go when the
   pages are read. Its labels only choose how a region is read: they never drop text.
2. The OCR model gives each line of the page with its four corners.
3. Each table is cut out and read again, for its cells and the ones that span several columns or
   rows. Every line inside the table is then given to its cell. An amount is its cell's with or
   without its thousands marks ("1880.00" is the cell "1,880.00"), but not with its point
   elsewhere ("18.80" is not "1,880"). A line that is no cell's, because the table's reading
   missed it, is kept as text.

The page's text is written from these in reading order (columns one after another, things side by
side across), with tables as HTML, and goes to cleanup like any other reading. The lines, blocks
and cells with their places, in the page image's pixels, are saved beside it as
`pNNN.<model>.layout.json`.

How the page looks is measured on its image once it is read (`style.py`, no model, under half a
second a page):

- **Lines.** Each line's words are drawn again in Arial and Times New Roman (or Liberation's,
  which are as wide), regular, bold and italic, as wide as the line is on the scan, and laid over
  it. The best match gives the page's family and each line's size, weight, slant and letter
  spacing. A line too short to tell its weight, or as near bold as not, takes the weight of the
  rest of its paragraph, or in a table of the rest of its row; of its column instead where more
  cells look alike down a column than across a row (bold labels beside plain values, rather than
  a bold header or total row). A size near one that other lines of the page have is taken as
  that one; a size only one line has (counting the lines near it) is that line's alone, and no
  other line takes it. On a page in some other font, how thick the strokes are tells the weight.
  With none of these fonts installed, only the size is told, from the line's height.
- **Smudged lines.** A smudge is measured with the letters under it: it thickens them to bold,
  greys them, or hides the end of the line, which then looks smaller. On a page in a font Lectern
  has, a line that matches it 0.25 worse than the page's lines do (their median) has a smudge or
  words read wrong, smudged or not. It casts no vote for its row's or paragraph's weight, unless
  no other line there is sure of its own (then all of them vote, as before), and:
  - in a table, it takes what the other clean lines of its own cell agree on, and for each of
    size, weight, slant and colour they don't settle, what the other cells of its row and of its
    column agree on (each cell a vote for what its clean lines all have; a tie says nothing).
    Where row and column differ, or one has no clean cell, or the cell spans more than one, that
    property keeps what was measured: a bold label beside a plain value stays bold where the
    other labels are bold too, and so does a bold total row;
  - elsewhere, it takes the size, weight, slant and colour most of the well-matched lines of its
    paragraph (at its edge) have, by their letters. A line of body text with none of those takes
    the look of the page's body text, if its box is about as tall (within a quarter). Any other
    keeps what was measured: a title, a heading, a signature.

  With its neighbours' size it takes their letter spacing too. Not caught: a smudge too small to
  spoil the match (the line keeps its smudged look, and an odd line beside it may take it), a
  page in a font Lectern doesn't have, a smudged one-line cell in a one-column or one-row table
  or a merged one (it keeps what was measured), a smudged bold, small or coloured
  line alone in its paragraph, which becomes body text, and a smudged one-line bold label whose
  other labels are plain, which becomes plain: its row and its column agree on plain, as for a
  smudged plain label. A clean line read wrong is odd too, and loses a look of its own the same
  way.
- **Tables.** Column and row edges are the ruled lines between the cells, or the middle of the gap
  where there are none; each cell keeps which of its sides are ruled, and its shading.
- **Colours** of letters, and of a block's background when it isn't the page's.

A page is read with the model's plain prompt, without places, when the layout model isn't on disk
or fails, and when the reading with places failed, came back empty, ran out of context or had a
line without its place. A table that couldn't be read apart stays as its lines.
The layout model comes with the OCR model: `ocr.start`'s card names it, and a session starts even
if its download fails. Someone who can't download models isn't asked about it.

### Where the words stand

A Document's blocks have the words as cleanup put them right, but no places; the lines have
places, but the words as first read. `place.py` lays the two side by side word by word, for the
[exact copy](#an-exact-copy-in-word), and saves the result in each page's `placed`:

- A line takes its block's words, and a question's mark stands on the line its word was read on.
- What the blocks leave out (a running header, a page number) stays on the page as it was read,
  but for "стор. 1 з 3", which OCR reads as "стор. 133": it is put right when two pages or more
  have their own number, a 3 and the number of pages.
- A table or a paragraph joined over two pages is one block, and is apart on its pages.
- Pictures are cut out of the scan into `images/`: the regions the layout model calls pictures,
  signatures and stamps (words that look like no print), and words written up the page. What a
  picture says is its description. A picture over most of a page with text on it is that page's
  background, and is left out.
- A blank to fill in ("Tenant ______") is text, as long as on the page. A signed one doesn't look
  like print, and is cut out as a picture.
- A picture gives up a margin that a line of text stands on, so that it doesn't cover it.
- It runs after the blocks are finished and changes none of them, nor any question's id.

A word that looks like nothing on the page is placed by the words on both sides of it. One that
still finds no line stays in the blocks only; a question left without a line, or its answer, is
said in a comment at its page's top. A page whose cleanup failed is placed as it was read.

## Working on pages

The OCR tab has the page list on the left (30%) and the page on the right (70%), in four
views: Split, Scan, Text and Raw. A page in the list shows its flags: repeats itself, cut
off, handwritten, has a note.

- **Re-run** reads a page again, with its usual model or another OCR model (one not
  downloaded is shown greyed out). In a paused session only that page is read.
- **Clean again** cleans a page again without reading it.
- Either one asked for while a job runs is done before that job ends: the job goes round again
  if the page's phase has passed, and those waiting on the session hear after that.
- **Page notes** are free text, up to 5000 characters, written in the OCR tab or through the
  chat (`ocr.note`). A note goes into that page's cleanup prompt; saving one on a page that's
  already cleaned offers *Clean this page again with this note*. The system prompt tells the
  chat that notes come first when it builds documents and exports.

## Review

What cleanup and OCR weren't sure of becomes a question. Where a finished session's steps
say "N open questions", in the chat that started it and at the top of its OCR tab, the count
is a link to the first of them (the lowest page, then top to bottom), its card open, from
whichever view the page was in. The
question bar shows how many are open on the page and in the document, and moves to the next
page with questions; once every question is answered it says so, with *Back to the chat* to
the chat that started the session (`ocr.start` records it; a session started from the Files
tab has none), where what that chat queued, an export, goes on. In that chat, the message
that said where the session stood is kept as written, and the session's steps line, once in
a chat, under the newest message about the session, says where it stands now. Each
question card shows the reading, the suggestion (the first candidate that differs from the
raw text), the reason, and whether it came from cleanup or OCR. Its answers:

- **Accept** the suggestion, or click any other candidate to accept that one. There is no
  Accept when no candidate differs from the reading: it would change nothing.
- **Keep** the reading as it is, when it was right: recorded as kept, not as an edit.
- **Edit** it to what the page says.
- **Remove**, offered only when the question is all of its block (a fragment cleanup made up):
  the block stays in `document.json`, struck out in the review so the answer can be taken
  back, and is left out of `document.md`, the Document tab and the exports.
- **Later** moves on without answering: to the page's next open question, and after its last
  to the next page with questions. On the document's only open question it says so.

A misread repeated through a document is asked about in each place. After an Accept, a Keep
or an Edit, if other open questions are on exactly the same text (whatever their
candidates), the question bar says so and names their pages, with a button to **answer the
others the same way**: one new version, each of them answered on its own, so each keeps its
own Reopen. Ignored, it changes nothing; it goes on another page, on Reopen, and when the
next answer replaces it. A removal offers nothing, since it is about one block.

With focus in the review, **Enter** accepts the suggestion (or keeps the reading when there is
none), **K** keeps, **E** edits, **Tab** is Later, **A** answers the others the same way while
that is offered, and **Escape** cancels an edit. A resolved
question is shown underlined with the original as a tooltip, and its chip (*kept*, *removed*,
or the reading it became) reopens it.

Answers are stored apart from the Document (`ocr_decisions`) and applied every time it is
assembled, so they survive cleaning a page again. How an answer finds its question again depends
on the question it answered:

- **A shaky or picture-symbol question:** the answer keeps a fingerprint of its page
  (`review.answer_page`): everything the page's assembly gave, its blocks, table cells and
  every question's id, text, source, reason and candidates, but not the answers. It applies only
  while the page is the same, by its id and text. When the page comes out differently, it is
  unplaced and the question is asked again: after reading or cleaning the page again, or another
  page where that changes this one (a block running on from it, a line repeated across pages). A
  page can have several such questions on "the", and its text alone doesn't say which was answered.
  So **cleaning a page again can ask these questions again**: at most three a page, and the symbols.
  Answering, changing or taking back another answer on the page doesn't matter.
- **Any other question,** and every answer given before pages were kept: by its page, id and
  text; failing that, the first question on its page with the same text that no answer has
  taken. A word beside it that changed doesn't matter. Such an answer never applies to a shaky
  or picture-symbol question.

An answer that finds no question is shown as *unplaced*, because the page was cleaned
differently. Confirmed readings (not
removals) also go into later cleanups of the same session.

## The Document

A finished session publishes a folder at the project's top level, named after the source
file (made unique when that name is taken):

```
lease-1998-scan/
├── document.json          the Document: the source of truth
├── document.md            generated from it, for the chat to read
├── images/                pictures, signatures and stamps cut out of the scan
└── pages/
    ├── p001.png           the page image
    ├── p001.ocr.md        the reading in use
    ├── p001.<model>.ocr.md   each model's reading
    ├── p001.<model>.json  its tokens and log-probabilities, timings, cut-off
    ├── p001.<model>.layout.json   what is where on it, when it was read with its layout
    └── p001.clean.json    the page's cleanup
```

Every answer, reopened question or new assembly publishes a new version with the same block
ids, so earlier citations still point at the right place. Only the latest version is kept.

### document.json

Schema `lectern.document/1` (`documents/document.py`):

```json
{
  "schema": "lectern.document/1",
  "title": "lease-1998-scan",
  "version": 7,
  "source": {"artifact": "lease-1998-scan.pdf", "pages": 12},
  "pages": [
    {"n": 3, "image": "pages/p003.png", "size": [2480, 3508],
     "note": "Keep the payment table as it is.", "blocks": ["b3.1", "b3.2"], "failed": null,
     "dpi": 300.0,
     "placed": [
       {"kind": "text", "bbox": [223, 635, 2050, 765],
        "lines": [{"text": "3.2. Оплата … не пізніше {d3.1} числа", "bbox": [223, 635, 2050, 691],
                   "baseline": 682, "block": "b3.2",
                   "style": {"font": "sans", "size": 12.0, "bold": false, "italic": false,
                             "color": null, "spacing": 0.1}}]}
     ]}
  ],
  "blocks": [
    {"id": "b3.2", "type": "paragraph", "page": 3, "pages": null, "bbox": null,
     "level": null, "text": "Оплата здійснюється не пізніше {d3.1} числа …", "rows": null,
     "label": null,
     "doubts": [{"id": "d3.1", "raw": "1?", "status": "open", "candidates": ["10", "15"],
                 "reason": "…", "source": "clean", "value": null, "resolved_by": null}]}
  ]
}
```

- Block ids are `b<page>.<n>`, doubt ids `d<page>.<n>`; a doubt sits in its block's text as
  `{d3.1}`. A block that continues onto the next page lists every page in `pages`.
- A table's `rows` start with the header row. Headings have a `level` from 1 to 3; figures
  and stamps have a `label`.
- A page that couldn't be cleaned has the reason in `failed`.
- A page's `placed` is what stands where on it, in its image's pixels: text (lines), tables
  (`cells` with their spans, and the `columns` and `rows` edges) and pictures (`image`, `alt`). It
  is null for a page read without its layout. `GET …/document` leaves it out.
- A block's `bbox` is always null: a block may be on two pages, and its lines say where.

### document.md

What the chat reads. Every block starts (or, for a heading, ends) with an anchor it can cite:

```markdown
---
document: lease-1998-scan · version 7
source: lease-1998-scan.pdf · 12 pages
open_questions: 1
---
> Note for page 3 (from you): Keep the payment table as it is.

## 3. Орендна плата {#b3.1 p=3}

{#b3.2 p=3} Оплата здійснюється не пізніше ⟦1? | open | 10 · 15⟧ числа …

{#b3.3 p=3→4} …

{#b3.4 p=3 figure} [Image 1: stamp · no cut-out yet]
```

An open doubt is `⟦raw | open | candidates⟧`; a resolved one is just its value. Tables and
lists have their anchor on a line of its own (`{#b3.5 p=3 table}`), and a page that wasn't
cleaned reads `{#p3 p=3} [Page 3 wasn't cleaned: …]`. For search and reading, document.md is
cut into one piece per block and one per note (`#noteN`), so the chat loads only what it
needs (`document.outline`, `project.search`, `document.read`: see [The chat](agent.md)).

## Exports

Each format is a module in `src/lectern/modules/`, and each takes a Document:

| Module | Format | Built with | Capabilities |
|---|---|---|---|
| `export_md` | `md` | own code | tables |
| `export_docx` | `docx` | python-docx | tables, comments, layout |
| `export_odt` | `odt` | odfdo | tables, comments |

Options (`documents/export.py`):

- `open_doubts`: `comment` (the default where the format has comments) or `inline`, which
  prints `⟦raw → a · b⟧` in the text. Questions whose mark isn't printed follow their block as
  "Not shown above: …".
- `notes`: `omit` (the default) or `comment`. DOCX and ODT attach a page's note as a comment
  on its first block; Markdown prints it as a quote.
- `layout`: `exact`, [every page as it was printed](#an-exact-copy-in-word), or `flow`, running
  text. DOCX makes an exact copy unless told otherwise, where the document was read with its
  layout; the others always flow. The buttons have the choice beside DOCX (*Exact copy*,
  *Editable text*).

In running text a figure is always printed as `[Image N: label, page P]`. Before an export, Lectern works out
what the format would lose: the chat then asks with a card, and the Export buttons answer with
*Export anyway*. The exported file is always new, `<title>.<ext>` at the project's top level.

Other files export too: Markdown (headings, paragraphs, lists, pipe tables), plain text, a
PDF's text layer and DOCX are turned into a Document first (`documents/from_text.py`). For a
PDF with a text layer, the chat warns that tables come out as plain lines, and that an OCR
session with `keep_layout` keeps them.

Export buttons are on a finished OCR session, in the Document tab and under a chat reply. The
chat lists the installed formats with `export.formats` before offering one, and `ocr.start`
can take `then_export`: the export runs when the session finishes, and is held, with the chat
told, while questions are open or a page failed.

### An exact copy in Word

`export_docx/exact.py` makes each scanned page a Word page of the same size, with everything where
it was: text in frames, tables floating at their place with their column widths, merged cells,
borders and shading, and the cut-out pictures. It is all real text, to select, search and edit:
frames belong to the document's body, where text boxes don't. Open questions are comments on their
words, answers are text, and a removed block's lines are gone (from a line it shares with other
blocks, only its own words).

- Lines break where they broke on the page, so a longer edit makes a line longer and doesn't
  reflow the paragraph. *Editable text* is for rewriting.
- Fonts are Arial or Times New Roman, whichever is nearer.
- What is on the page and in none of the lines, tables and pictures found there (`ocr/leftovers.py`)
  is copied as a picture: a signature nobody recognised, a coloured line, words that weren't read.
  Specks under 3 mm, strips along the scan's edge and the paper's own tint aren't, and neither is
  something so pale that it is hard to tell from them.
- What has words or pictures standing on it, a coloured band say, is behind them, with the words that
  are written as text painted out of it (`ocr/repaint.py`). On a photograph that can leave a patch.
- A table's coloured and thick lines keep their colour and width; the others are thin and grey.
- A page read before leftovers were looked for has none until it is read again.
- A page read without its layout (by another OCR model, say) is running text on a page of its size.
  Of a paragraph or table that goes on from or to a printed page, it has only its own part
  (`export_docx/joined.py`).
- A page within 2% of A4 or Letter is exactly that, with everything on it where it was.
- A page larger than Word's 22 inches is made smaller, letters and all.

`uv run python -m lectern.dev.layout_check <session's folder>` exports a session, prints it with
LibreOffice in a container without a network, and says how far each line is from where the scan has
it. What it found: [Word, as scanned](acceptance/exact-word.md).

Every exporter passes the same test document (`tests/documents/fixtures.py`): a table across
two pages, open and resolved questions, notes, and a figure.
