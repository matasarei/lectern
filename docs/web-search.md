# Searching the web

The chat knows only what its model learned and what's in your project. With web search on, it
can also look up something current: a price, a version, a rule. It's off until an admin
switches it on, and even then nothing leaves your computer until you allow it.

![A card asking to search the web, with the exact words it would send and
where](assets/screenshots/web-search-card.png)

## Switching it on

An admin opens **Models & memory**, finds **Web search**, and ticks **Let the chat search the web
and open pages**. It applies to everyone on this Lectern.

## What it can do

- **Search the web:** "search the web for how to protect a rental deposit in Ireland".
- **Look something up on Wikipedia:** "what does Wikipedia say about Kruskal's algorithm?"
- **Open a page:** give it the address. The page is saved in the project, where you can search
  it and ask about it later.

## The card: what you allow

Every time, a card shows exactly what would be sent and to whom. **Run** sends it. **Cancel**
sends nothing.

**Read the words before you choose Run.** The chat writes them, and it may use a name or a
number from your files. If it did, cancel and tell it what to search for.

## If searches are slow or fail

Without a key, searches go to DuckDuckGo and then Yahoo, which limit how often one computer can
ask. Lectern waits and tries again by itself, then asks you.

If you search often, get a key for the
[Brave Search API](https://brave.com/search/api/). An admin saves it on the same card. It stays on
your computer.

## Good to know

- **Ask for the source,** then open the page to check. A search result is only a few lines of
  it.
- **Some pages can't be read:** ones that need signing in, ones that only work in a browser, and
  ones over 2 MB.
- **Addresses on your own network are refused,** on purpose.
- **With web search off,** the chat still answers such questions from memory. Take that as out
  of date.

How it works inside, for anyone changing it: [Web search](agent.md#web-search) and
[Pages the chat opens](security.md#pages-the-chat-opens).
