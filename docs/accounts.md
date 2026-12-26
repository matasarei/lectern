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
- **Everyone shares one GPU,** so replies take longer when several people ask at once. Known
  problem: when three or more ask at the same moment, their replies can stop with "Model
  error: Context size has been exceeded." Send the message again.
- **The link from before** still works, but only on the Lectern computer itself, and it opens
  Lectern as the admin. Keep that computer locked.

How it works inside, for anyone changing it: [Security design](security.md).
