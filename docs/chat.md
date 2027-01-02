# Chatting with your files

Ask a question, and the chat finds, reads and quotes the files in your project, writes new
ones, and hands special work to the right tool. It runs on a model on your own computer.

![A chat asked how to end a lease early, with the document attached, and the reply quoting the
clause](assets/screenshots/chat-quote.png)

## Asking about a file

1. Attach it: the paper clip brings in a file from your computer, **@** picks one that's
   already in the project. You can also type `@` and the start of its name.
2. Ask, and press **Enter**. **Shift+Enter** starts a new line.

You don't have to attach anything: "what does the lease say about repairs?" makes the chat
look for it. Attaching is surer, and quicker.

A long file is read in parts, and the chat says so. For a long one, ask about a section, "what
does section 4 say about notice?", rather than "summarise everything".

## What you can ask for

| Ask | What happens |
|---|---|
| "Quote what the lease says about notice" | it reads the file and quotes it |
| "Save that as a note" | a new file in the project |
| "How much did we spend by category?" | [a script does the sums](calculations.md) |
| "Read this scan and give me a Word file" | [an OCR session](scans.md), then [an export](exporting.md) |
| "Change 14 days to 21 in the agreement" | [a changed copy of the PDF](pdfs.md) |
| "Translate this into Spanish" | [a translation](translating.md) |
| "Draw a purple elephant" | [a picture](pictures.md) |
| "What's the latest version of…?" | [a web search](web-search.md), when it's switched on |

## Seeing what it did

The grey lines in a reply are the steps it took: the files it read, the scripts it ran. Click
one to see all of it.

When a step needs your word, a card asks, with **Run** and **Cancel**. Deleting a file,
starting an OCR session, making a picture, downloading a model and going to the web always
ask.

**Stop**, the square button, ends a reply and keeps what's written so far. You can also close
the tab: the reply carries on without it.

## Making it remember

Tell the chat what to stick to: "remember for this chat: answer in two sentences", or "the
payment day is the 15th". It pins that above the message box, under **Pinned**, and keeps to it
for the rest of the chat. The × removes it.

A pin matters most in a long chat. Older messages are summarised to make room for new ones, but
pins are kept word for word. The line under the message box shows how full the chat's memory
is, for example `Context 6.4k of 15k`.

## Good to know

- **Start a new chat for a new subject.** It's faster, and the old one can't confuse it. The
  files are shared by all the project's chats; pins and messages aren't.
- **Ask for the quote.** "Quote the clause" lets you check the answer against the file.
- **It can be wrong,** most of all when it answers from what it knows instead of from your
  files. A smaller model is wrong more often.
- **Say when you want a file.** Otherwise the answer stays in the chat.
- **It can't see pictures.** Attach one to [make a picture from it](pictures.md), or
  [read the text on it](scans.md).
- **If a reply comes back empty or stops halfway,** ask again in simpler words, with the file
  attached.

How it works inside, for anyone changing it: [The chat](agent.md).
