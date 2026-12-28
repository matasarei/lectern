# Translating

Translate a message or a whole file on your own computer: nothing is sent to a translation
service.

![A chat asked to translate a message into Spanish, and the
translation](assets/screenshots/translating-chat.png)

## Asking

- **Text:** "Translate into Spanish: …" The translation is the reply.
- **A file:** "Translate the lease into English." The translation is saved as a new file beside
  it, such as `lease.en.md`, and opens in a tab.

Files can be text, DOCX, ODT, a PDF with text, or a [scan you've read](scans.md). The
translation is Markdown: headings and paragraphs, not the original's look. Ask to
[export it to Word](exporting.md) if you need that.

## Better translations

The chat's own model translates unless you add something better. For some languages there's a
model made for translating, and the reply says so when there is one.

An admin adds it in **Models & memory** → **Languages**: choose the language, then its model.
Each says how it scored against your chat model, higher being better.

| Marked | Choose it when |
|---|---|
| **open licence** | for work, or if you're not sure |
| **best results** | quality matters most. Read its licence first if it's marked restricted |

A language that isn't offered is one your chat model already handles as well, or one we haven't
measured yet. It still gets translated.

A language's model that isn't offered any more goes on translating it, and its row says why: a
newer version replaces it, which an admin can move the language to; the model is more than this
computer is meant for; or it isn't measured translating better than your chat model.

## Good to know

- **Have someone who knows the language read anything that matters.** A small model makes small
  mistakes: the picture above says "la contrato", and it's "el contrato".
- **Check names, numbers and dates** against the original.
- **Up to about 120,000 characters a file,** some fifty pages. Split a longer one.
- **To ask what a word means,** just ask. That's a question, not a translation.

How it works inside, for anyone changing it: [Translating](agent.md#translating) and
[Languages](models.md#languages).
