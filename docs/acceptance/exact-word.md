# Word, as scanned: the exact copy

Run on 2026-12-24 on the developer's Mac (Apple Silicon, macOS), minimum tier: PaddleOCR-VL reads,
Qwen3.5 4B cleans. Each file went through a whole OCR session on a scratch install; its Word file
was then made with the defaults and printed to PDF by LibreOffice in a container, by
`uv run python -m lectern.dev.layout_check <session's folder>`. The check compares where each line's
letters are in the PDF with where the line is on the scan.

**Verdict: the pages come out as they were, line for line, within 3 mm for every line. Opened
in OnlyOffice by a person too, who found what the check couldn't (below); not in Microsoft Word.**

## The files

None is anyone's own document.

| File | What it is | What it tests |
|---|---|---|
| invoice | a sample invoice, 1500 × 2122 px, its file wrongly says 300 dpi | a table with merged cells and shading, bold labels, a signature, the page's size told from its shape |
| lease | a generated Ukrainian lease, 3 pages, a little askew, grey paper | Cyrillic, running headers, a table and a hyphenated word over two pages, a smudged digit |
| sample-12 | 4 pages three times over, 12 in all: the invoice, two designed ones, a scanner's test chart | letter-spaced fonts Word doesn't have, logos, text up the page, many small pictures |

## Results

| File | Pages scanned / printed | Lines within 3 mm | Median distance | Session |
|---|---|---|---|---|
| invoice | 1 / 1 | 45 of 45 | 0.2 mm | 13 s |
| lease | 3 / 3 | 34 of 34 | 0.3 to 0.4 mm | 21 s |
| sample-12 | 12 / 12 | 396 of 396 | 0.2 to 0.8 mm | 123 s |

- The invoice's body text is 10 pt and its total 14 pt, as on the scan. Its headings and labels are
  bold and its dates and amounts aren't, but for *Ship To*, which came out regular (on sample-12's
  larger copy *Bill To* too): their strokes are as thin as the text's.
- Assembling the pages of sessions made before places were added gave the same blocks and the same
  question ids; the lease's question is a comment on its word.
- Letter-spaced lines first came out half a point small, and three of sample-12's lines 3.3 mm off.
  After that was fixed, and after the review, the saved readings of these sessions were assembled,
  exported and compared again: those are the figures above.
- Measuring a page takes 0.1 to 0.5 s.

## What a person found

Opened by the developer in OnlyOffice on 2026-12-24. Every page was in place; these were wrong and
are fixed:

- a table's columns were all the same width: OnlyOffice goes by each cell's own width, LibreOffice by
  the column's;
- a title over small print had its top cut off, and one over a picture its foot;
- "Орендодавець ______ Орендар ______" was a picture, and is text now;
- "стор. 3 з 3" was printed as OCR read it, "стор. 333";
- some dates, prices and account lines came out bold.

The files made after these fixes were opened there again: the invoice and the lease look fine, and so
do sample-12's pages seen again. Its pages were
of four sizes, from 152 × 197 to 287 × 406 mm, as its PDF, made from web pictures, has them. That
isn't what a work document looks like, so they are A4 now, and the one shaped like Letter is Letter.

## What was missing, and is copied now

Checked on 2026-12-25 on the same saved readings, with LibreOffice; every line is still within 3 mm.

- The signature on the designed invoice, and two patterns on the test chart.
- The coloured band down the side of a page, and its lilac lines: two on their own, and one in a
  table that was thin and grey.
- Pictures stood 9 pt (3 mm) too far right in LibreOffice, which the check, being of lines of text,
  couldn't see.

The lease and the small invoice have nothing left over, and gained nothing. Text on a gradient was
checked on a drawn page only: none of the files has any.

## What isn't copied

Seen on these pages:

- a pale grey strip on the test chart, hardly darker than its paper;
- handwriting fonts: *Invoice* and *Thank you!* are printed in Arial;
- dark grey text comes out black.

## Not covered

- Microsoft Word: no file has been opened in it.
- Pictures behind the text in OnlyOffice: these files haven't been opened in it since.
- Punch holes, and photographs as backgrounds.
- Photographed pages, and scans more than a little askew: text is always set level.
- A computer without Arial, Times New Roman or Liberation (a test covers the sizes only).
