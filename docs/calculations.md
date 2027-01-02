# Exact numbers

Language models are bad at arithmetic: they write a likely number, not the right one. So when a
question needs a sum, a count or a date worked out, the chat has a small Python script written,
runs it, and answers from what the script printed.

![A question about spending by category, the script's steps, and the totals in a
table](assets/screenshots/calculations-chat.png)

## What you need

**Podman or Docker**, installed and running. The script runs inside it, sealed off: no internet,
and only the files it was given. [How to install one](https://github.com/matasarei/lectern#the-script-sandbox-podman-or-docker).

Without it everything else works, and the chat marks such answers as not computed. The first
calculation also asks to download the script's surroundings (about 250 MB) and a model that
writes code (1 to 9 GB, depending on your computer).

## Asking

Name the file and say what you want: "How much did we spend on each category in
expenses-2026.csv, and in total?" It works with CSV and Excel files, with numbers in your
documents, and with ones you type in the message.

**An Excel file works by name too:** "What is the total amount in spend.xlsx for each
category?" The chat can't look inside one itself, but the file tells it that a script can. If it
reaches for something else, add "with a script".

It can also make files: "make a CSV with the totals by month". They're saved in the project's
`scripts/out/` folder.

## Checking the answer

- The steps in the reply end with `code.run`. Click it to see what the script printed.
- Open **The script** to read the code. It's kept in the project's `scripts/` folder.
- **No `code.run` in the reply means nothing was calculated.** Ask: "calculate it with a
  script".

## Good to know

- **Say what counts.** "Total for April to October, without repairs" leaves less to guess than
  "the total". The script does the sum correctly, but it may be the wrong sum.
- **Tidy tables work best:** one header row, one kind of thing in each column.
- **Numbers from a scan** are only as good as the reading. [Check them](scans.md) first.
- **A script has 60 seconds,** and can write up to 20 files, 50 MB in all.
- **On a small GPU** the chat's model makes room for the one that writes code, so the first
  answer takes longer.

How it works inside, for anyone changing it: [Exact answers](agent.md#exact-answers) and
[The script sandbox](agent.md#the-script-sandbox).
