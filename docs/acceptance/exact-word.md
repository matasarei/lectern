# Word, as scanned: the exact copy

Run on 2026-12-24 on the developer's Mac (Apple Silicon, macOS), minimum tier: PaddleOCR-VL reads,
Qwen3.5 4B cleans. Each file went through a whole OCR session on a scratch install; its Word file
was then made with the defaults and printed to PDF by LibreOffice in a container, by
`uv run python -m lectern.dev.layout_check <session's folder>`. The check compares where each line's
letters are in the PDF with where the line is on the scan.

**Verdict: the pages come out as they were, line for line, within 3 mm for every line. Not yet
opened in Microsoft Word itself.**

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
| lease | 3 / 3 | 33 of 33 | 0.3 to 0.4 mm | 21 s |
| sample-12 | 12 / 12 | 396 of 396 | 0.2 to 0.8 mm | 123 s |

- The invoice's body text is 10 pt and its total 14 pt, as on the scan. Its headings and labels are
  bold and its dates and amounts aren't, but for *Ship To* and *Due Date*, which came out regular:
  at this scan's size their strokes are as thin as the text's.
- Assembling the pages of sessions made before places were added gave the same blocks and the same
  question ids; the lease's question is a comment on its word.
- Letter-spaced lines first came out half a point small, and three of sample-12's lines 3.3 mm off.
  After that was fixed, and after the review, the saved readings of these sessions were assembled,
  exported and compared again: those are the figures above.
- Measuring a page takes 0.1 to 0.5 s.

## What isn't copied

Seen on these pages:

- a signature on one of the designed invoices, for which the OCR model gave no line and the layout
  model no region;
- coloured rules outside tables, and the coloured band down the side of a page;
- handwriting fonts: *Invoice* and *Thank you!* are printed in Arial;
- dark grey text comes out black.

## Not covered

- Microsoft Word. The file keeps to what Word documents for frames and floating tables, but only
  LibreOffice has printed it.
- Photographed pages, and scans more than a little askew: text is always set level.
- A computer without Arial, Times New Roman or Liberation (a test covers the sizes only).
