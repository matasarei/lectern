# Smudged words: what gets a question (#226)

Run on 2026-12-27 on the developer's Mac (Apple M4 Max), minimum tier: PaddleOCR-VL 1.6 reads
with its layout, Qwen3.5 4B cleans, both through llama.cpp. Each file went through a whole OCR
session on a scratch install. Every page was then assembled twice from the same saved reading
and cleanup, once with the code before this change and once with it, so the counts below differ
only by the change: no model ran again.

**Verdict: each of #226's five misreadings now gets a question, every time it is read, with the
limit at three a page. On plain pages nothing new is asked; on designed pages (script fonts, a
test chart) up to three a page, and half of those are real misreadings.**

## The files

None is anyone's own document.

| File | What it is |
|---|---|
| lease, smudged | the generated two-page English lease of #226, page 1 blurred, 8 strengths |
| lease, clean | the same lease, nothing blurred |
| Ukrainian lease | a generated Ukrainian lease, 3 pages, a little askew, grey paper |
| service agreement | a generated one-page agreement |
| invoice | a sample invoice photo, 1 page |
| sample4 | 4 designed pages: an invoice in a script font, two brochures, a test chart |
| sample-12 | sample4 three times over, read in an earlier session |

## The five misreadings

Each was read the same way on every run of the same file: two runs today of 4 strengths, one of
the other 4, and the 11 sessions saved when #226 was found, which hold the same readings.

| On the page | Read as | OCR model's sureness | Before | Now |
|---|---|---|---|---|
| no more than 3 people | the more than 3 people | −1.31 | no question | asked, on that "the" |
| 60 days' written notice | days' written notice | "days'" −0.91 | no question | asked, on "days" |
| the 10th day | the 🚗 day | −1.12 | no question | asked, no suggestion |
| Harbour Lettings | Hohoe, Lettings | −2.38 | no question | asked |
| Whitfield | Whitefield | −0.94 to −1.58 | no question | asked |

The question on "days" says to look beside it: the "60" left no word to ask about. On that
run "10th" was read as 🌞, which cleanup already asked about (offering "1st"), so no second
question is added. Before, a word was asked about only below −3.0; these sat between −0.9 and
−2.4. On the 8 plain pages below (page 2 of the smudged lease counted once), the only words under
−0.8 were in the Ukrainian lease's running header and footer, which assembly drops.

**Not caught:**

- A misreading the OCR model was sure of.
- A word cleanup changed, rightly or wrongly. When cleanup wrote "no" back into "for the more",
  the "the" read right in "for the flat" gets no question either.
  But a copy at the start or end of a block or cell can: in "The keys go to the Tenant for the
  term. Repairs are paid by the Tenant.", with the first "Tenant" shaky and corrected to
  "Tenants" (or asked about by cleanup), the last "Tenant" is asked about. That is one needless
  question of the page's three; no text changes.
- The heaviest strength has six words between −3.0 and −0.8 on page 1. "1." and "2023" are
  inside cleanup's own questions, and so are "White" and "for" in today's runs. That leaves
  "Letters" (for "Harbour Lettings") and "Year" (for "Water", in the table's cell). In the
  session saved for #226, whose cleanup differed, the three asked are "for", "Letters" and
  "White".
- A shaky word whose neighbour cleanup changed: in "fix the more", read "for the more", the
  "the" isn't asked about.
- A shaky word with nothing beside it to tell, when the page has it fewer or more times than
  the reading did: it may be the very word cleanup left wrong, but it isn't asked about. That
  includes a copy inside cleanup's own question, which the page doesn't count.

**An answer holds only on its page unchanged.** In the saved lease-w6.2, "the" was answered "no".
Then cleanup wrote "no" itself. Before this was fixed, that put the question, with the same id, on
"for the flat", and the answer made it "for no flat". Now an answer to a shaky or symbol question
keeps a fingerprint of its page; the page changed, so the answer is shown as unplaced and the
text stays as it is. The freed place under the limit goes to "Lettings". On every saved session,
answering all its new questions (51 on 25 pages), in either order, kept every page's fingerprint,
and all of them applied again to the page assembled anew. Answers to ordinary questions keep no
fingerprint, and apply as before when a word beside them changes.

**Checked live** on the scratch server, running an earlier version of this change, before the
page fingerprint. Page 1 of four smudged sessions was cleaned again (*Clean again*), and the
questions read from `GET …/document`:

| Session | Questions on page 1 |
|---|---|
| lease, lost "60" | "days" in "with {d1.2}' written notice"; cleanup's 🌞 |
| lease-w6.2 | "Hohoe", "Whitefield", "the" in "for {d1.5} more"; cleanup's "Tenant)" and "2020" |
| lease-v6 | 🚗 |
| lease-w7 | "Letters"; "Year" in its table cell; cleanup's three |

These are the same as the saved-page counts, which the final version leaves unchanged. On lease-w7,
"hearing" is also asked twice, once in the table's hidden text. That comes from the older check
of unsure words, which this change leaves alone.

## Clean pages, before and after

With the limit at three a page:

| File | Pages | Questions before | After | New ones that are real misreadings |
|---|---|---|---|---|
| lease, clean (two runs) | 2 | 0 | 0 | |
| smudged lease, page 2 (every run) | 1 | 0 | 0 | |
| Ukrainian lease | 3 | 1 | 1 | |
| service agreement | 1 | 0 | 0 | |
| invoice | 1 | 0 | 0 | |
| sample4 | 4 | 1 | 7 | 3 of 6 |
| sample-12 | 12 | 3 | 19 | 12 of 16 |

The new questions on sample4:

- **Invoice page:**
  - "ISSUED", in text up the page, and "Invoice", in a script font, were read right.
  - "me)" is a misreading of "me!)".
- **Test chart:**
  - "Banding" was read right.
  - "300" is a misreading of "Blue", whose first letter is cut off at the scan's edge.
  - "I11" is a misreading of the 6 pt glyph test "Il1".

On sample-12 the invoice page has "Feet" (for "Feel") in place of "ISSUED".

## The limit a page

Three questions on shaky words a page, decided by the developer. At two, "the" for "no" would go
unasked: it is the third least sure on its page.
