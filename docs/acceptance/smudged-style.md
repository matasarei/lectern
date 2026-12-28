# Smudged lines: how they look in the exact Word copy (#228)

Run on 2026-12-27 on the developer's Mac (Apple M4 Max). No model ran: the pages read for #226
(see [smudged-words.md](smudged-words.md)) were measured again from their saved reading, once
with the code before this change and once with it. The Word copy of the smudged lease was then
assembled from each and printed by LibreOffice, by `lectern.dev.layout_check`'s container.

**Verdict: the issue's three lines look like their neighbours now. On the clean pages no line
changed its size, weight, slant or colour but three lines of the clean lease that were already
wrong, and are now right, and (since 2026-12-28, below) three lines of the invoice that took a
size only one other line had; two lines of the Ukrainian lease changed their letter spacing, by
0.02 pt at most. In a table, a bold column of labels and a bold total row keep their bold when one
of their cells is smudged; a bold label alone among plain ones doesn't.**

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
makes 57. Measured again on 2026-12-28 with the two rules added for GitHub's runners, 60: these
57 and the 3 lines of the invoice under [On GitHub's runners](#on-githubs-runners), each a line
that had taken a size only one other line had.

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
lease "Приміщення площєю…" (as read) on page 1 (from 0.09 to 0.11 pt) and "3.2. Орендна плата…" on
page 2 (from 0.09 to 0.10 pt): 0.02 pt at most.

## Tables

A smudged line in a table takes what the other clean lines of its own cell agree on, and for each
property they don't settle, what the other cells of its row and of its column agree on (each cell
a vote for what its clean lines all have), keeping what was measured where those differ. Drawn
Times tables, a cell smudged or misread, measured on the Mac with the code before this change and
with it. All but one of them smudge the whole line, as the lease's label is (measured again on
2026-12-28 so: the smudge had covered about two thirds of it, from a quarter in to a tenth from
its end, which on GitHub's Linux runner didn't make every such line odd or bold, below). The
exception, the bold label over two lines among plain ones, still has its first line smudged that
way:

| Table | Before | Now |
|---|---|---|
| bold labels, plain values; a label smudged (0.51) or misread (0.51) | bold (smudged: grey 939393) | bold, black |
| plain labels and one bold one, plain values; the bold label smudged or misread | bold | **plain** |
| bold total row under plain rows; its label (0.48) or its amount (0.53) smudged | bold and grey (the amount 12.5 pt) | bold, black, 11.5 pt as its row |
| bold header row; a header cell smudged (0.49) | bold, grey 878787 | bold, black |
| the lease's row: "Water and heating" smudged, "monthly", "115.50" | bold and grey, 10.5 pt | plain, black, 11.5 pt |
| one row: a bold label and two plain values, a value smudged (0.47) | bold, grey B2B2B2 | the same: its column has no other cell, so it keeps what was measured |
| one column: a bold or a plain cell smudged | bold and grey (the plain one 10.5 pt) | the same, as measured |
| labels: one bold, the smudged one bold, one plain over two lines | bold | bold (the column ties, cell by cell) |
| plain labels and one bold one over two lines, its first line smudged | both lines bold | both lines bold, as its own cell |
| bold labels and one plain one over two lines, its first line smudged whole (measured bold) | the smudged line bold | both lines plain, as its own cell |
| one row; a plain cell over two lines, its first line smudged whole (measured bold) | the smudged line bold | both lines plain, as its own cell |

The one-line bold label alone among plain ones is the price of the rule: it has no other line of
its own, its row (a plain value) and its column (plain labels) agree on plain, and its
measurement looks the same as "Water and heating"'s.

## On GitHub's runners

Added 2026-12-28. The tests passed on the Mac, but on GitHub's Linux runner (Liberation 2.1.5,
Ubuntu 24.04's) four of them failed, and on its Windows runner (Arial and Times New Roman from
`C:\Windows\Fonts`) one did. Pillow lays text out differently there: on that Linux runner with
HarfBuzz (raqm, as libfribidi is installed), on the Mac with FreeType's own layout, whose letter
widths are rounded at each size; Windows, by the sizes it measured, is laid out as on the Mac
(inferred, not checked).

Reproduced: Liberation 2.1.5 taken from an Ubuntu 24.04 container, the tests run in a Linux
container (Python 3.12, Pillow 13.0.0, with libfribidi): the same four failures, the same numbers.
Not reproduced: Windows' own Arial and Times New Roman, which aren't on the Mac, and are still
untested here. Nearest to it, Liberation on the Mac with FreeType's layout, where the same test
failed the same way.

| Failure on Linux | Cause | Changed |
|---|---|---|
| "Landlord", a clean bold label among bold labels beside plain values, plain | bold matched it only 0.064 better than regular: as near bold as not, so it took its row's weight, the plain value's. Older than #228; on the Mac "Landlord name" measures so too | the rule: a table whose cells look alike down its columns more than across its rows takes such a line's weight from its column, else from its row as before |
| the smudged "Total amount due" plain (two tests) | the smudge over about two thirds of it left it as near bold as not (0.002 to bold), so it took its row's weight; the tests took for granted that the smudge measures bold | the tests: the smudge covers the whole line, as on the lease; it measures bold and odd on every setup below |
| the smudged "$154.06" not odd, its look right (bold) | its match, 0.612, is the Mac's too, but clean short lines matched worse (0.69 to 0.77 for "Subtotal", "145.00", "Sales tax"; median 0.834 against 0.872), so it was 0.028 over odd; the test took for granted that the line is odd | the same change to the tests |

Windows: in the clean lease the header came out 11.5, 11.5 and 10 pt for 11 pt and "page 1 of
2" 10 pt for 9.5; smudged, 11.5, 10.5, 10.5 and 9.5. A page's sizes are those of its lines that
match well, and a line takes the nearest of them when it is near (6 %). Liberation with
FreeType's layout showed how a smudge moves clean lines: the smudged "Eleanor White…" matches
0.651, 0.024 above odd (the page's median is 0.877), so it keeps the bold and the 10.5 pt the
smudge gave it. It is the only line at 10.5, which became one of the page's sizes: the clean
"When" went from 11 to 10.5 pt and "Rent" from 11.5 to 10.5, against the clean page.

Changed: **a size only one line has is that line's alone.** The page's sizes are gathered as
before: sizes within 6 % of each other are one, read off two ways, and their lines are counted
together, each with the size of the most letters near it. A size that, so counted, only one line
has stays that line's, and no other line takes it. A size the page really has once, as a title,
a heading or "page 1 of 2", stays that line's. With this the test passes on that setup too.
"When" and "Rent", measured 10.81 and 10.90, are within 6 % of both the body text's 11.5 and the
smudged line's 10.5; they count with 11.5, which has more letters, so 10.5 stays the smudged
line's alone. Whether this is what failed on Windows is not confirmed.

It wasn't what failed there: with these two rules (6c640ce, and df5ef5c after it) GitHub's Windows
runner failed the same test with the same sizes as at 4604d10. Against the sizes the lease is
drawn at, 11 pt for the header and 9.5 for "page 1 of 2", it is the clean page that is further
off on Windows: "When", "Amount, EUR" and "page 1 of 2" read 11.5, 10 and 10 pt clean (0.5, 1
and 0.5 off) and 10.5, 10.5 and 9.5 smudged (0.5, 0.5 and 0 off). The title (18), the heading
(12.5 for 13) and "Payment" (11.5) were alike on both. Why Windows reads the clean page so isn't
measured: nothing in its log gives the sizes before they were rounded. On the Mac, from the Mac's
own readings, the clean page gives the same sizes as Windows if "Eleanor Whitfield…" (drawn at 11,
read 10.48 here) reads 0.3 to 0.5 pt lower, and the header and "page 1 of 2" as here or up
to 0.2 pt higher (8 of 385 such shifts tried): on the clean page it is not odd, its 10 pt becomes a
size of the page, and "Amount, EUR" and "page 1 of 2" take it; on the smudged page it is odd and
has no vote. That shows it can happen so; it doesn't show that it does.

So the test now compares each kept line's size with the size it was drawn at, not with the clean
page's: smudged, it may be no further off than the clean page reads it, or else half a point at
most, one step in Word. Bold, slant and colour are still compared with the clean page, exactly.
The Windows sizes above pass that comparison; a header cell or "page 1 of 2" a full point further
off than the clean page reads it fails it (both are tests of their own), and so does the test with
what keeps a title's, a heading's or "page 1 of 2"'s size switched off, both of its parts: a size
only one line has is that line's, and a line takes a size of the page only when it is near (the
title then comes out 11.5 pt). With either part alone switched off the test passes on the Mac. When the test fails it prints, for both pages, each line's size before it was rounded
and the page's sizes with their lines, so that the next Windows log says why. The new test has
not run on Windows yet.

A first version counted the lines of each half point apart: clean lines of one size read off a
little apart (11.0, 11.3, 10.7) each kept their own, not rounded. Drawn clean pages of two and
three lines, 672 of them (7 texts, 6 sizes, Arial and Times), measured on the Mac: on main, no page
in mixed sizes; with that version, 27; now none, and every line as on main.

Still failing on that setup: the paragraph with two smudged words. "Eleanor White…" itself is the
smudge too small to be caught: it stays bold at 10.5 pt, and the odd line above takes its look
from it. Its match can't tell it from clean lines there: on the clean lease, measured the same
way, the clean "1.1. The lease runs…" matches 0.563 and is odd. Taking a line that holds a size
alone in body text for smudged too was tried on the 49 saved pages: on a page in a font Lectern
has, it would also take the service agreement's clean "Contact: office@…" (9 pt, 0.807), so it
wasn't done. This is the smudge too small to spoil the match (below, Not caught). On Windows' own
fonts the paragraph test passed at 4604d10, the commit before these rules, and with them.

| Setup | `tests/modules/ocr/test_style.py` |
|---|---|
| Mac: Arial and Times New Roman 5.01, FreeType's layout | 53 passed |
| Linux container: Liberation 2.1.5, HarfBuzz (as GitHub's Linux runner) | 53 passed |
| Linux container: the Mac's Arial and Times New Roman, HarfBuzz | 53 passed |
| Mac: Liberation 2.1.5, FreeType's layout (nearest to Windows) | 52 passed; the paragraph test fails, as above |
| GitHub's Windows runner, its own fonts, at 4604d10 and with these two rules (df5ef5c) | 1 failed: only the title, heading, header row and small print test, comparing with the clean page; the paragraph test passed |
| GitHub's Windows runner, the test comparing with the drawn sizes | not run yet |

53 is 44 and the 9 added with the comparison by drawn sizes (the Windows sizes, and the sizes a
point further off). Measured on 2026-12-28; the 44 before them are as they were.

The 49 saved pages, measured on the Mac with these two rules and without them: 3 lines changed
their size, all on the invoice, whose body text is 10 pt. Each had snapped to 11 pt, a size only
the lone digit "3" had (measured 11.14).

| Line | Before | After |
|---|---|---|
| "1", "2" in the QTY column (measured 10.74) | 11 pt | 10 pt |
| "Ship To" (measured 10.68) | 11 pt | 10.5 pt |

"Ship To" also moved its letter spacing by 0.28 pt and its baseline by 0.25 px with its size.
The table rule changed no line: the invoice's "UNIT PRICE" is as near bold as not in its bold
header row and takes its row's bold as before. A rule that let a disagreeing column override the
row made it plain, and was dropped.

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

- A smudge too small to spoil a line's match. How small depends on the fonts and on how Pillow
  lays text out: on the Mac with Liberation's fonts, a smudged line matching 0.651 against a
  median of 0.877 isn't odd, and keeps its smudged look; an odd line beside it takes that look.
  No other line takes its size, if no other line has that size.
- A page in a font Lectern doesn't have: there its lines match loosely.
- A smudged bold, small or coloured line alone in its paragraph: it becomes body text. A smudged
  title or heading keeps what was measured, as does a line much taller or shorter than the body
  text (a signature).
- A smudged line with no other clean line in its cell keeps what was measured when its row or its
  column has no clean cell (a one-row or one-column table), when they disagree, or when the cell
  spans more than one.
- A smudged or misread one-line bold label whose other labels are plain becomes plain.
- A clean line read wrong is odd too, and loses a look of its own the same way.
