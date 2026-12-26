# Changing and filling PDFs

Change a date, a name or an amount in a PDF, or fill in its form, by asking in the chat. The
fonts and the layout stay, and so does your original: the result is a new file, named like
`service-agreement (edited).pdf`.

![A chat asked to change 14 days to 21 in an agreement, and the name of the changed
file](assets/screenshots/pdfs-chat.png)

## Changing text

Say what's there now and what it should be:

> In service-agreement.pdf, change the 14 calendar days to 21 calendar days.

- **In several places:** "change it everywhere".
- **When the same words appear more than once:** give the page, or a few words around them.
- **When a total depends on it:** ask for the total too, "and recalculate the total".
  [A script](calculations.md) works it out.

If the new text is too long for its place, a card asks before anything is saved. If one of
several changes can't be made, none is, and the chat says why.

## Filling in a form

1. Ask "what fields does application.pdf have?"
2. Give the values: "fill in the name Eleanor Whitfield and the date 1 April 2026, and tick
   the consent box".

It fills in text fields, checkboxes, choices and lists. It can't sign for you, or change
fields the form has locked.

## What it can't do

| You want | Instead |
|---|---|
| Change a scan | [read it](scans.md), then [export it to Word](exporting.md) and change it there |
| Add a paragraph, or move things around | ask for a Word file from the PDF |
| Fill in a form that's only lines on paper | the same: it has no fields to fill |

## Good to know

- **Open the result and look at it** before you send it.
- **Keep the new text about as long as the old.** It's then sure to fit.
- **"I can't find that text"** usually means the words are split over two lines. Give a shorter
  piece from one line.
- **It may refuse because of the font:** the PDF holds only the letters it uses, and the font
  isn't on your computer to take the missing ones from.

How it works inside, for anyone changing it: [PDF editing](agent.md#pdf-editing).
