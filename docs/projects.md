# Projects and files

Everything in Lectern happens in a **project**: a folder with your chats, your files and
whatever Lectern makes from them. A chat sees the files of its own project and no others, so
keep one project for each piece of work: a flat, a client, a course.

![A project's Overview: chats, an OCR session and files in one list, with where each file came
from](assets/screenshots/project-overview.png)

## Starting a project

1. On the **Projects** page, choose **New project**. It opens on an empty chat.
2. Go to **Overview**, the first tab, and choose **Import files…**, or drop files anywhere on
   it.
3. Ask about them in a chat, or open one to look at it.

To rename a project, click its name at the top.

## Overview

Overview lists the project's chats, OCR sessions and files, newest first.

- **All, Sessions, Imported** and **Produced** narrow the list: Imported is what you brought
  in, Produced is what Lectern made.
- **Search this project…** looks inside the files, not only at their names.
- **From** says where a file came from: imported, written in a chat, or made from another
  file.
- Files Lectern makes together sit in a folder, such as `images/` or a scan's pages. Click it
  to open it.

Everything you open gets a tab of its own, and the tabs are still there when you come back.
Closing a tab deletes nothing.

## What Lectern can do with each kind of file

| File | Opens here | The chat can read it | Notes |
|---|---|---|---|
| Text, Markdown, CSV, JSON, code | yes | yes | |
| DOCX, ODT | yes, as text | yes | not its comments or footnotes |
| PDF with text | yes | yes | tables come out as plain lines |
| Scanned PDF | yes | after [reading it](scans.md) | choose **Open as OCR session** |
| PNG, JPEG, TIFF, WebP | most | after [reading it](scans.md) | also for [making pictures](pictures.md) from |
| Excel (XLSX) | no | only by [calculating](calculations.md) with a script | |
| Old Word (DOC), RTF | no | no | save it as DOCX first |

A file's **Details** say **readable by the chat and search** when the chat can read it, or
why it can't. Any file can be imported, up to 2 GB.

## Deleting

- **A file:** ask the chat, "delete moving-notes.md". It always asks you first.
- **A project:** choose **Remove** on the Projects page and type the project's name.

Neither is gone at once. A deleted file waits in the project's hidden `.lectern/trash/`
folder, and a removed project in the `trash` folder beside your projects, for 30 days. There's
no Restore button: copy what you need out of there.

## Good to know

- **Nothing is overwritten.** Lectern always writes a new file. If the name is taken, the new
  one ends in ` (2)`.
- **It's an ordinary folder.** You can back it up or copy it like any other. Bring new files in
  with **Import files…** rather than copying them into the folder, so Lectern knows about them.
- **Light or dark.** Lectern follows your device's light or dark mode. To choose one for this
  browser, open **Models & memory** and pick **Light** or **Dark** under **Appearance**;
  **System** follows the device again. Scanned pages and pictures keep their own colours. A
  soft light lies behind the pages, stronger on an empty chat and when you have only a few
  projects; it goes away when your system asks for more contrast, and when you print. A
  conversation, the file list, scanned pages, forms and the line saying who is signed in lie
  on a plain sheet or card over it. Some text stands on the light itself, among it page
  titles, the buttons beside them, an empty page's line and the first run's opening line; it
  is as readable there.
- **Give files clear names.** The chat finds them by name: "the March invoice" works better
  with `invoice-march.pdf` than with `scan0042.pdf`.

How it works inside, for anyone changing it: [Projects, sessions and files](concepts.md).
