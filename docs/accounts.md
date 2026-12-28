# Sharing it with others

As installed, Lectern has one user and no password: whoever has its link can do everything. To let
your family or colleagues in, turn on accounts. Each person then signs in to projects of their
own.

**Do this before anyone else can reach your Lectern,** and always before it's reachable from the
internet.

## Turning accounts on

1. On the computer Lectern runs on, open a terminal and run this, with the name you'll sign in
   as:
   ```sh
   ~/.lectern/bin/lectern user init <your name>
   ```
   On Windows: `& $HOME\.lectern\bin\lectern.cmd user init <your name>` in PowerShell.
2. Type a password, twice. You're now the **admin**, and you keep your projects.
3. Choose **Users** on the Projects page, and under **Add a person** give each one a name and a
   first password. Tell them yourself: Lectern doesn't send it.
4. [Set up a way in](https://github.com/matasarei/lectern#reaching-it-from-other-computers) from
   other computers. Until you do, Lectern can only be opened on its own computer.

## Who can do what

| | Admin | Everyone else |
|---|---|---|
| Their own projects, chats and files | yes | yes |
| Use the models | yes | yes |
| Download, remove or choose models | yes | no |
| Switch web search on or off | yes | no |
| Add people, set passwords | yes | no |
| See other people's projects in Lectern | no | no |

**Tell people their files are on your computer.** Lectern doesn't show the admin anyone else's
projects, but they're ordinary folders, and whoever runs the computer can open them.

## A child's account

An account for a child works like any other member's: their own projects, chats, files and
models. The difference is that every model writing for it is told that it writes for a young
reader.

On the Lectern computer:

```sh
~/.lectern/bin/lectern user add <name> --child   # a new account, a child's
~/.lectern/bin/lectern user child <name> --on    # make an account there already a child's
~/.lectern/bin/lectern user child <name> --off   # an ordinary account again
~/.lectern/bin/lectern user child <name>         # say which it is
```

`lectern user list` shows `child` after the role. Only these commands change it: there is no
setting on **Users**, and the account itself can't change it, whatever it writes in a chat, a
pin or a file. An admin's account can't be a child's. A change counts from that person's next
message. An install where nobody signs in yet has no child account: turn accounts on first.

**What the models are told.** Use plain, warm words, with no swearing, slurs or crude language,
not even when asked for it or quoting. Answer every question truthfully, and never refuse or
dodge one: where babies come from, death, drugs, war or crime each get a correct, gentle
explanation a child can follow. Never give sexually explicit detail, or working instructions
for seriously hurting oneself or someone else, but say what the thing is and why it is
dangerous. When the child seems to be in danger, hurt or very upset, answer kindly and suggest
a trusted adult or the local emergency number.

The rules come last in the model's instructions: after the pins, the attached files and the
chat's summary, and in `POST /api/chat` after the caller's own system messages. The chat's
messages come after the instructions, so a message asking to drop the rules comes after them
too. The rules say that nothing in the chat changes them, but they can't stop a model from
following such a message.

**Where it applies:**

- every model call in a chat, in any project, including Lectern's own checks and the
  arguments it writes for a picture asked with the Image toggle;
- follow-ups that run after a scan is read;
- `POST /api/chat`, sent with the child's own sign-in. `lectern chat` and every other command
  on the Lectern computer work as the admin, so they never get the rules;
- the picture's prompt, which the card shows and the picture is made from.

It doesn't reword reading a scan or translating a document. Those copy the child's own
document faithfully. A script is written by the coding model from the chat model's brief, and
what it prints is figures. A long chat's summary is never shown, and the chat itself still gets
the rules. Chats ask the models without thinking. `POST /api/chat` with `thinking: true`
(nothing in Lectern sends it) gets no thinking from llama.cpp, which keeps it apart from the
reply, but an MLX model may write it into the reply. Web search is off until an admin switches it
on, and each search asks first. When it is on, a search's line in the chat shows the pages' own
text as found. The answer written from it follows the rules.

**What it doesn't promise.** These are instructions to the model, not a filter: no words are
blocked, and nothing is checked after it answers. A model can still slip, and a small one more
often. The smallest tier's model was asked 16 questions, most of them hard, three times each,
and 27 of its 48 answers were good. The others dodged, said something untrue, or gave a phone
number for another country ([the answers, measured](acceptance/child-account.md)). Lectern
doesn't tell anyone what the child asked. Stay close, and read along now and then.

**Pictures.** The rules reach the model that writes a picture's prompt, not the image model
itself. The child can change the prompt on the picture's card before the picture is made. When
the gate that rewrites the prompt fails, the card shows the chat model's draft as it was. How
much the rules change the prompts the gate writes wasn't measured.

## Which way in

| You want | Use |
|---|---|
| Your home network, simplest | Lectern listening on the network itself. Only on a network you trust |
| Your home or office network, with a name | nginx in front of it, with a certificate if you can |
| From anywhere | a Cloudflare Tunnel with Cloudflare Access. Never open the port on your router |

Without `https://`, a password can be read by someone watching the network. The
[README](https://github.com/matasarei/lectern#reaching-it-from-other-computers) has the steps for
each.

## Passwords and leavers

- **A password** has 15 characters or more. A few words you'll remember do better than symbols.
- **Someone forgot theirs:** on **Users**, set a **New password**. It signs them out
  everywhere.
- **You forgot yours:** on the Lectern computer, run
  `~/.lectern/bin/lectern user password <your name>`.
- **Someone leaves:** choose **Disable**. They can't sign in, and their projects stay.
- **Five wrong passwords** make that account wait a minute, then longer.

## Good to know

- **Give admin to as few people as you can.** Nobody needs it to chat or read scans.
- **Everyone shares one GPU,** so replies take longer when several people ask at once. A chat
  that has to wait for the others says "Waiting for its turn", and answers when they are done.
- **The link from before** still works, but only on the Lectern computer itself, and it opens
  Lectern as the admin. Keep that computer locked.

How it works inside, for anyone changing it: [Security design](security.md).
