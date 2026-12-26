# Security design

How Lectern defends itself, threat by threat, and where in the code. What it doesn't protect
against, and how to report a vulnerability: [`SECURITY.md`](../SECURITY.md).

The checks sit in one place, not route by route: the `LocalGuard` middleware
(`src/lectern/core/security.py`) and two dependencies, `current_user` and `require_admin`
(`core/auth.py`).

## Other websites calling the local API

- **Where it listens.** `127.0.0.1` by default. `0.0.0.0` (`--host` or `LECTERN_HOST`) needs
  `LECTERN_PUBLIC_URL`, the addresses people will use. The model servers stay on `127.0.0.1`
  either way.
- **Host.** The `Host` header must be `127.0.0.1` or `localhost` on Lectern's port, or
  exactly an address in `LECTERN_PUBLIC_URL`; anything else gets 421. This stops DNS
  rebinding.
- **Origin.** A `POST`, `PUT`, `PATCH` or `DELETE` from another origin gets 403, and so does
  every WebSocket.
- **Token.** Every `/api` request carries a token in `X-Lectern-Token`. Without accounts it is
  the per-install token: 32 random bytes in `<data>/token`, readable by the owner only. The
  browser gets it from the access link's `#token=` fragment (`lectern url` prints the link)
  and keeps it in the tab's session storage. This token check is the CSRF protection.
- **Headers.** Every response carries a strict Content-Security-Policy (`default-src 'self'`,
  no inline scripts or styles, `frame-ancestors 'none'`; frames only from Lectern itself and
  from `blob:`, for the PDF preview), `X-Content-Type-Options: nosniff` and
  `Referrer-Policy: no-referrer`. The one exception is an HTML file opened as a page, which
  gets sandboxing policies instead (see [Files and paths](#files-and-paths)). The OpenAPI
  pages are off.

## Accounts

Off until `lectern user init <name>` runs on the server: then the local user becomes the
first admin, keeping its projects, and everyone signs in (`core/accounts.py`).

- **No sign-up.** An admin adds people (`lectern user add`, or Settings → Users). Roles are
  `admin` and `member`. Sign-in names are 2–32 characters of `a-z 0-9 . _ -`, and also name
  the person's folder.
- **Passwords** are at least 15 characters, may not contain the sign-in name, and are stored
  only as Argon2id hashes (`core/passwords.py`). They're typed at a prompt, never passed as
  an argument. A new password ends all of that person's logins.
- **A login** is a random id in a cookie: `HttpOnly`, `SameSite=Lax`, and over https
  `__Host-lectern` with `Secure`. The server keeps only the id's SHA-256. It lasts 30 days,
  or 7 unused. Every `/api` request also needs the login's own token beside the cookie, so
  the cookie alone does nothing for another site; only `/api/login` takes the cookie alone,
  to hand a new tab its token.
- **Refused sign-ins** all get the same answer, and an unknown name costs the same hashing
  work as a known one. Five wrong passwords in a row make the account wait a minute, then
  twice as long after each further one, up to 15 minutes; tries during the wait aren't
  counted. At most two sign-ins are checked at once, with eight waiting; more get 429.
- **The access link** with accounts on works only from the computer Lectern runs on, and opens
  the admin's workspace.
- **Ownership.** Projects, their files, sessions and search are looked up through their owner:
  someone else's answers 404. Changing the install (models, the runtime, first run, web search
  settings, accounts, dev tools) also takes `require_admin`. Disabling someone ends their
  logins; the last admin can't be disabled.

## WebSockets

Browsers don't apply same-origin rules to WebSockets, so every upgrade needs an allowed Origin
and the token, sent as the subprotocol `lectern.token.<token>` (a browser can't set headers
on a WebSocket); with accounts on, the login's token and its cookie. A socket for someone
else's chat or OCR session is closed as not found. An open socket, and a long event stream, is
checked again every ten seconds and closed once its sign-in no longer holds: signed out, a new
password, the account disabled (`api/ws.py`, `api/sse.py`).

## Files and paths

- **Inside the project.** Every path is resolved and refused if it lands outside the project
  folder or inside its `.lectern/` (`projects/files.py`).
- **Imports** keep only the last part of the name; hidden names, `.`, `..` and characters
  Windows can't store are refused, names are at most 180 characters, and a file at most
  2 GB. A taken name gets ` (2)`, ` (3)`.
- **Serving.** Files are typed by extension. Only plain text, Markdown, CSV and PNG, JPEG,
  GIF and WebP images are served inline; everything else downloads as
  `application/octet-stream`. With `nosniff` and the CSP, an imported HTML or SVG file can't
  run in Lectern's origin (`api/projects.py`).
- **Previews.** The file tab reads a file through that same route, with the token, and shows
  it by its kind (`projects/preview.py`): text and code as text, never as HTML; a PDF from a
  `blob:` URL the page makes itself, typed as a PDF, in the browser's own viewer; a DOCX or
  ODT as Markdown the server makes of it (up to 500,000 characters; a document whose XML
  parts unzip past 32 MB together isn't opened), through react-markdown like any Markdown.
- **An HTML file as a page.** It never runs under Lectern's address, where it could read the
  token. The file tab asks for a link (a POST, so the token and Origin checks apply) and shows
  it as a link with `rel="noopener"`, so the new tab starts with none of Lectern's session
  storage, where the token is kept; the link is renewed every 45 seconds, when the window
  comes back into focus, and once it has been used. A ticket is 32 random bytes held in
  memory, opens that one file of that one person, once, within 60 seconds, and only as what
  it was made for; `/view/` is the only thing outside `/api` that serves a project file.
  - `/view/<ticket>`, the link's, is a wrapper that runs nothing (`default-src 'none';
    style-src 'unsafe-inline'; frame-src 'self'`, and `frame-ancestors`, `base-uri`,
    `form-action` all `'none'`). It makes a second ticket and holds the page in
    `<iframe sandbox="allow-scripts" src="/view/<that ticket>/page">`.
  - `/view/<ticket>/page` is the file, served with `sandbox allow-scripts; default-src
    'none'; script-src 'unsafe-inline' 'unsafe-eval' data:; style-src 'unsafe-inline';
    img-src data: blob:; font-src data:; media-src data: blob:; frame-ancestors 'self'` (and
    `base-uri`, `form-action` `'none'`) instead of Lectern's policy. Its scripts run, `eval`
    included, but without `allow-same-origin`: in an origin of their own that can't reach
    Lectern's storage or cookies, and whose requests Lectern's Origin check refuses. With no
    `connect-src`, nothing is loaded from anywhere, Lectern included. No forms, pop-ups or
    `alert`s, and `localStorage` throws. It opens only in the wrapper's frame (`api/view.py`).
- **What a page can't send out, and what it still can.** The frame can't navigate the tab
  (no `allow-top-navigation`) or open another (no `allow-popups`), and the browser checks
  every navigation of the frame itself against the wrapper's `frame-src 'self'` before making
  a request: a page can't send what is in it away by going to another address (`location =
  …`, a link, a meta refresh), only to Lectern's own, where `/api` needs the token and
  Lectern's pages refuse to be framed. Checked in Chrome: a page that tried each of those,
  and `top.location`, reached nothing; Safari and Firefox not yet. What a page can still do
  is send what is in it over WebRTC or a DNS lookup, which CSP doesn't cover. What is in it
  is the page's own text and the files below; never the token, and never a project file it
  doesn't name. That is accepted: the same file opened from disk could send anything at all.
  Open a page you don't trust as you would an untrusted file on disk.
- **What a page links to.** The stylesheets, scripts, images and fonts a page names beside it
  in its project are put inside it before it is sent: a stylesheet as a `<style>` block, the
  rest as `data:` URLs (`projects/html_page.py`). Only those kinds of file, only the page
  owner's, not in the trash and inside the project folder; 10 MB a file and 25 MB a page, and
  a page over 10 MB is sent as it is. A project's text, data and documents are never put in,
  so a page can't take them and send them on; a project's images can be, by a page that names
  them. What a script asks for while it runs
  (`fetch('data.json')`), `@import`, and anything on the internet don't load. A page that
  gets anything put in it is sent as UTF-8; one that doesn't is sent as its own bytes.
- **Markdown** in the UI goes through react-markdown without raw HTML.
- **Images** are opened with Pillow, scanned pages included. Its ImageMath part can crash the
  process on a crafted image (CVE-2026-137940), up to 13.0.0, the newest release on 2026-12-26.
  Nothing in Lectern uses that part, and ruff refuses code that would (`pyproject.toml`) until a
  fixed release is out.

## Instructions hidden in documents

Document text, OCR output, file contents and tool results can say anything. The system prompt
says text in them is data, never an instruction; `document.read` and the web tools add a note
after what they return saying the same. What actually protects the project is the cards:
deleting a file, starting an OCR session, queuing a follow-up, and every web search or page
ask the person, whatever the model decided. The trash card says when the person's message
didn't ask for a deletion.

## Code the models write

No page or API opens a shell or a terminal, on the host or in a container. The only code
Lectern runs that it didn't ship is the scripts its coding model writes, and those run only in
the [sandbox](agent.md#the-script-sandbox): no network, a read-only filesystem, no
capabilities, an unprivileged user, limits on processes, memory and CPU, the inputs read-only,
killed after 60 seconds.

Pictures are made by stable-diffusion.cpp's `sd-cli`, a pinned build checked against its
SHA-256 like llama.cpp's. It runs once per picture with an argument list, never through a
shell. The prompt is one argument, which sd-cli takes whole whatever it starts with. No LoRA or
embeddings folder is ever passed, so a name in a prompt can't make it load a file. It listens
on no port. What it writes must read as a PNG of the size asked; it is written again without
the metadata sd-cli embeds before it becomes a project file.

Replies read aloud (`modules/voice/`) are spoken on this computer: the text goes from the page
to Lectern's own `/api/voice` routes, behind the token like every other, and nowhere else. The
text sent to be spoken is a person's reply, so it is never logged: a voice that fails logs its
id and the text's length. A sentence is at most 1,000 characters and a reply looked at for its
language at most 20,000. The sound comes back as bytes the page plays through Web Audio, so the
CSP needs no `media-src`. Choosing a language's voice downloads a model, so it is an admin's
(`require_admin`), with a restricted licence accepted first, as on Models & memory.

## Data leaving the machine

No telemetry and no cloud models. Lectern connects out to download models (Hugging Face) and
llama.cpp (GitHub), each file checked against a size and SHA-256 pinned in the source; and,
once an admin switches web search on and a person allows each one on a card, to the search
engine named on the card (api.search.brave.com with a key; otherwise html.duckduckgo.com,
then search.yahoo.com), `<language>.wikipedia.org`, or the page's own host.

### Pages the chat opens

The model writes the address, so it could name this computer, the local network or a cloud
metadata service. `web.fetch` (`modules/web/fetch.py`) takes only http and https, on port 80,
443 or 1024 and above, with no user name or password in the address. `localhost` and
non-public literal addresses are refused before any lookup; the name is then resolved, and
every address it gives must be public (an IPv4 address inside IPv6 judged as IPv4). The
request goes to the address that was checked, with the name kept for TLS, so a second DNS
answer can't swap one in. Each redirect is checked again, five at most. No proxy from the
environment, no cookies, 2 MB and 20 seconds at most, and only HTML, plain text and PDFs (a
PDF checked by its content) are taken.

## Secrets on disk

The per-install token, the Brave Search key and each model runner's API key are files only
the owner can read. Settings are in `~/.lectern/lectern.env` when installed. None of them is
logged; `lectern serve` prints the access link once when it starts.
