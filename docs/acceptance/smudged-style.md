# Smudged lines: how they look in the exact Word copy (#228)

Run on 2026-12-27 on the developer's Mac (Apple M4 Max). No model ran: the pages read for #226
(see [smudged-words.md](smudged-words.md)) were measured again from their saved reading, once
with the code before this change and once with it. The Word copy of the smudged lease was then
assembled from each and printed by LibreOffice, by `lectern.dev.layout_check`'s container.

**Verdict: the issue's three lines look like their neighbours now. On the clean pages no line
changed its size, weight, slant or colour but three lines of the clean lease that were already
wrong, and are now right; two lines of the Ukrainian lease moved their letter spacing, by 0.02 pt at
most. In a table, a bold column of labels and a bold total row keep their bold when one of their
cells is smudged; a bold label alone among plain ones doesn't.**

## What it was

Measured on the lease's page 1 (`lease-w7`, the heaviest smudge), how well each line matches the
page's font (median 0.87):

- clean lines read right: 0.73 to 0.96 (on this page; the clean lease has two read right at
  0.58 and 0.59, below);
- lines under a large smudge: 0.29 to 0.58, all odd (0.25 under the median);
- "2.3. The deposit is returned within ~~14 days~~…", under a small smudge: 0.86, so it isn't odd,
  and its look was right already;
- "1880.00", the clean cell "1,880.00" read without its comma: 0.53. A clean line that was read
  wrong is odd too. On the clean lease two lines read right are odd as well (0.58, 0.59, for a
  reason not looked into). All three looked wrong before (italic, 10 pt, bold) and look like
  their neighbours now; none looks worse.

| Line on the page | Before | Why |
|---|---|---|
| "This agreement is made between ~~Harbour~~ Lettings…" and the next line, a smudged name in each | bold | the smudge thickens the strokes; the bold font matched the second line better, and the first, unsure, took its edge's vote |
| "1.1. … to 31 ~~March 2027.~~" | 9.5 pt | the smudged end is too faint to be ink, so the line is shorter, and its width says a smaller size |
| "~~Water and heating~~" in the table, and "115.50" beside it | grey A8A8A8 and bold; the amount bold | the blurred letters are lighter and thicker; "115.50", unsure, took its row's vote, tied 1 to 1, bold first |

## Before and after, line by line

1,253 lines on 49 pages: the clean lease (two runs), both pages of the lease smudged at 8 strengths
(12 saved sessions), the Ukrainian lease, the service agreement, the invoice, sample4 and sample-12.
57 lines changed in size, weight, slant or colour, every one on page 1 of a lease. The distinct ones
are below. Five sessions were saved in two projects and count twice: the clean lease (3 lines), v6
(3), w5.5 (3), w6.2 (6) and w7 (7), 44 in all; v5, v6.5 and vblot add 3 each, and lost60 4, which
makes 57.

| Page | Line | Before | After |
|---|---|---|---|
| clean lease, and v5, v6, v6.5, vblot (the same lines unsmudged) | "Eleanor Whitfield (the Tenant)…" (0.59) | 10 pt | 11 pt |
| | "1.1. The lease runs…" (0.58) | bold | regular |
| | "1880.00", the cell "1,880.00" read without its comma (0.53) | italic | regular |
| w5.5 | "Eleanor Whitefield…" | 10 pt | 11 pt |
| | "1.1. The lease runs…" | 9 pt | 11 pt |
| | "1880.00" | italic | regular |
| w6.2 | "This agreement…", "Eleanor Whitefield…" | bold (the second 10 pt) | regular, 11 pt |
| | "1.1. The lease runs…" | 9 pt | 11 pt |
| | "Water and heating", "115.50" | bold, grey A4A4A4; bold | regular, black |
| | "1880.00" | italic | regular |
| w7 | "This agreement…", "Eleanor White…" | bold | regular |
| | "1.1. The lease runs…" | 9.5 pt | 11 pt |
| | "Water and heating", "115.50" | bold, grey A8A8A8; bold | regular, black |
| | "1880.00" | italic | regular |
| | "page 1 of 2" | 9.5 pt | 9 pt, as on the clean lease: 9.5 was a size of the page only by the smudged line |
| lost60 | "Eleanor Whitfield…", "1880.00" | as on the clean lease | as on the clean lease |
| | "1. The lease runs…", "1.2. Either side…" (0.40, 0.43) | bold | regular |

Unchanged in size, weight, slant and colour: every title and heading, the table's bold header rows,
the invoice's bold labels and its 14 pt total, the small print but "page 1 of 2" on w7 (above), the
service agreement, the Ukrainian lease (7 of its lines are odd), and the 16 pages of sample4 and
sample-12. Their designed pages are in fonts Lectern doesn't have, so no line there is odd; on their
invoice pages, as on the invoice, the signature "John Smith" is odd and keeps its look, its box
being far taller than the body text's. Of the 57 changed lines, 20 also moved their baseline, by
0.44 to 1.75 px: a baseline is set from the line's size, less what hangs below it. Besides these, 11
lines that are odd but whose look was already their neighbours' took their neighbours' letter
spacing, by 0.19 pt at most, and kept their baselines: "2.1. The rent is paid…" on v6 (twice), v6.5,
vblot and lost60; "3.1. The Tenant uses the flat…" on w6.2 and w7 (twice each); and on the Ukrainian
lease "Приміщення площєю…" (as read) on page 1 (0.09 to 0.11 pt) and "3.2. Орендна плата…" on page 2
(0.09 to 0.10 pt).

## Tables

A smudged line in a table takes what the other clean lines of its own cell agree on, and for each
property they don't settle, what the other cells of its row and of its column agree on (each cell
a vote for what its clean lines all have), keeping what was measured where those differ. Drawn
Times tables, a cell smudged or misread, measured with the code before this change and with it:

| Table | Before | Now |
|---|---|---|
| bold labels, plain values; a label smudged (0.55) or misread (0.51) | bold | bold |
| plain labels and one bold one, plain values; the bold label smudged or misread | bold | **plain** |
| bold total row under plain rows; its label (0.62) or its amount (0.61) smudged | bold | bold |
| bold header row; a header cell smudged (0.46) | bold, 9 pt | bold, 11.5 pt as its row |
| the lease's row: "Water and heating" smudged, "monthly", "115.50" | bold and grey, 10.5 pt | plain, black, 11.5 pt |
| one row: a bold label and two plain values, a value smudged | plain | plain |
| one column: a bold or a plain cell smudged | as measured | as measured |
| labels: one bold, the smudged one bold, one plain over two lines | bold | bold (the column ties, cell by cell) |
| plain labels and one bold one over two lines, its first line smudged | both lines bold | both lines bold, as its own cell |
| bold labels and one plain one over two lines, its first line smudged whole (measured bold) | the smudged line bold | both lines plain, as its own cell |
| one row; a plain cell over two lines, its first line smudged whole (measured bold) | the smudged line bold | both lines plain, as its own cell |

The one-line bold label alone among plain ones is the price of the rule: it has no other line of
its own, its row (a plain value) and its column (plain labels) agree on plain, and its
measurement looks the same as "Water and heating"'s.

## On the page

The Word copy of `lease-w7`, printed by LibreOffice before and after, was compared by eye with
the scan: before, the first paragraph was bold, the date line small, the label grey and the
amount bold; after, they are set as the lines around them. On page 1, 31 of 32 lines are within
3 mm of their place on the scan, before and after, but not the same one:

- before, "1.1. The lease runs…" was 8.54 mm off: at 9.5 pt it was shorter, so its middle moved;
- after, "This agreement is made between Letters Ltd.…" is 7.75 mm off. The OCR model read
  "Letters" for "Harbour Lettings", so the line has one word fewer than the print. It used to be
  stretched to the printed width by 0.42 pt between letters; now it has its paragraph's spacing,
  starts where it should and ends earlier. Before this change it was at most 1.1 mm off.

On the same print, "3.1. The Tenant uses the flat as a home, for 1. 3" went from -0.06 to 0.03 pt
between letters, which moves its "3" 2.3 pt right: it is now almost hidden under the picture of
the smudge pasted over that place, where half of it showed before; the overlap itself is older.

The clean lease, printed the same way, has all 31 lines of page 1 within 3 mm before and after;
its 10 pt "Eleanor Whitfield…" line and its bold "1.1." line are body text now, as on the scan.

## Not caught

- A smudge too small to spoil a line's match.
- A page in a font Lectern doesn't have: there its lines match loosely.
- A smudged bold, small or coloured line alone in its paragraph: it becomes body text. A smudged
  title or heading keeps what was measured, as does a line much taller or shorter than the body
  text (a signature).
- A smudged line with no other clean line in its cell keeps what was measured when its row or its
  column has no clean cell (a one-row or one-column table), when they disagree, or when the cell
  spans more than one.
- A smudged or misread one-line bold label whose other labels are plain becomes plain.
- A clean line read wrong is odd too, and loses a look of its own the same way.
