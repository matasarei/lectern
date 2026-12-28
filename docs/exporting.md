# Exporting to Word and other formats

Turn a scan you've [read](scans.md), or a file in your project, into a Word document (DOCX), an
OpenDocument text (ODT) or Markdown (MD). A scan exported to Word keeps its look: every line,
table, signature and stamp where it was, with text you can select and change.

![The end of a lease: the scan, and the Word file made from it, with the signatures in
place](assets/screenshots/exporting-exact-copy.png)

## Exporting a scan

1. Answer the open questions in the OCR session.
2. Beside **Export:**, choose the format. For DOCX, pick the layout first.
3. The new file opens in a tab: choose **Download**.

Or ask in the chat: "export the lease to Word".

## Which one to choose

| You want | Choose |
|---|---|
| A copy that looks like the original, with small corrections | **DOCX**, **Exact copy** |
| Text to rewrite, shorten or reuse | **DOCX**, **Editable text** |
| A file for LibreOffice or another OpenDocument editor | **ODT** |
| Plain text for notes, a website or another program | **MD** |

In an **exact copy** each line stays where it was on the page. Change a word or a date and it
looks right; add a sentence and the line grows longer instead of moving the text below. For
that, use **Editable text**, where the text flows but the page no longer looks like the scan.

If a format would lose something, such as comments in Markdown, Lectern says what and waits for
**Export anyway**.

## Exporting other files

Ask in the chat: "make a Word file from moving-notes.md". It works for Markdown and plain text,
a DOCX, an ODT, and a PDF that has text. A PDF's tables come out as plain lines this way: to keep
them, ask to "read it with OCR to keep the layout", and export that.

## Good to know

- **Questions you left open are marked,** as comments in Word and ODT and in the text in
  Markdown. Lectern never picks an answer for you.
- **Compare it with the scan before you send it,** the amounts first. In our tests a number was
  sometimes printed twice, and some words came out bold that weren't. A line with a smudge on it
  takes the look of the lines around it, so a smudged bold line alone in its paragraph comes out
  plain.
- **Fonts become Arial or Times New Roman,** whichever is nearer. Decorative and handwritten
  fonts aren't copied.
- **Signatures, stamps and logos are pictures,** cut out of the scan. A very pale mark can be
  missed.
- **Pages read before exact copies existed** need reading again: open the session and choose
  **Re-run page**.
- **What it was tested with:** OnlyOffice and LibreOffice. It hasn't been opened in Microsoft
  Word yet.

How it works inside, for anyone changing it: [Exports](ocr.md#exports) and
[An exact copy in Word](ocr.md#an-exact-copy-in-word).
