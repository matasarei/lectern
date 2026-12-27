# Reading scanned pages

A scan is a picture of a page: you can't search it, copy from it or ask about it. An **OCR
session** reads it, printed or handwritten, asks you about the words it isn't sure of, and
makes a **Document** you can search, chat about and [export to Word](exporting.md).

![An OCR session: the scan on the left, the text on the right, and a question about a smudged
date](assets/screenshots/scans-review.png)

## Starting one

- **From the file:** in Overview, choose **Open as OCR session** beside a PDF or an image.
- **From the chat:** "read lease-scan.pdf and give me a Word file". The card says how many
  pages there are and about how long it will take. The export then runs by itself once your
  questions are answered.

It reads PDF, PNG, JPEG, TIFF and WebP, up to 1,000 pages. The first time, it needs the
model that reads pages (about 2 GB). The chat downloads it after asking you; started from the
file, Lectern tells you to download it in **Models & memory** first.

## While it runs

The line at the top shows where it is: **Reading**, **Cleaning**, **Your questions**, **Done**.
Cleaning is a second pass that puts right what was misread and marks what's doubtful.

Lectern counts on about 15 seconds a page; a slow computer takes longer. You can go on working,
or close the page. **Pause** and **Resume** stop it and carry on. On a small GPU the reader and
the chat take turns, so replies may wait; if the session is the one waiting, **Start now** puts
it first.

## Answering its questions

Each question shows what was read, what it might be, and why Lectern doubts it. Look at the
scan, then choose:

| | Key | When |
|---|---|---|
| **Accept** | Enter | the suggestion is what the page says |
| **Keep** | K | it was read correctly |
| **Edit** | E | neither is right: type what the page says |
| **Later** | Tab | come back to it |
| **Remove** | | the words aren't on the page at all |

A question may have no suggestion: on a smudge, only the scan can say what's there, so choose
**Edit** or **Keep**.

If the same misreading is in other places, Lectern offers to answer them all the same way. To
change an answer, choose **Reopen**.

**Check the scan, not only the suggestion.** In the picture above, the page says *10th*. It was
read as *2020*, and the suggestion is *20th*. Both are wrong, and the right answer is **Edit**.

## When a page came out badly

Open the page in the list on the left, then:

- **It's handwritten:** tick **Handwritten**, then **Re-run page**. A different model reads it.
- **It needs a hint:** write it under **Note for this page**, such as "keep the table as it
  is", save it, and choose **Clean this page again with this note**.
- **It says "cut off" or "repeats itself":** choose **Re-run page**.

**Split** shows the scan beside the text, and **Raw OCR** shows what was read before cleaning.

## Good to know

- **Check names, dates and amounts yourself.** Lectern asks about a word the OCR model wasn't
  sure of, and about a picture symbol, such as 🚗, read where a smudged word was. But it asks at
  most three of the less sure words on a page, the least sure first, and a misreading the model
  was sure of gets no question. When a word was lost altogether, the question is on the word
  beside it: look at what stands next to it on the scan.
- **A better scan beats any fix.** 300 dpi, straight, flat, no shadow. Scan a smudged page
  again if you can. A page photographed at an angle is read worse, and its Word copy won't line
  up.
- **A PDF that already has text needs no OCR.** Ask the chat about it directly. Read it with OCR
  only to keep its tables: "read this PDF with OCR to keep the layout".
- **Answer the questions before you use the text.** Until then the chat treats those words as
  unsure, and an export marks them.

How it works inside, for anyone changing it: [OCR sessions and Documents](ocr.md).
