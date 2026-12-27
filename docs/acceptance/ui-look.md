# The interface's look: light and dark themes, depth, the sheet

Run on 2026-12-27 on the developer's Mac (Apple Silicon, macOS), for the branch that gave the
web interface its current look: the colours in one table, a dark theme beside the light one,
calmer chat and project screens, the light behind the page with shadows by height ("depth"),
and the sheet a conversation lies on.

Every run used a new data folder made for it, made-up projects and files, a free port and a
stand-in model server that answers like llama-server (fixed replies, streamed). No real model,
no sandbox container and none of the developer's own data were used.

## Browsers

| Browser | How | What was looked at |
|---|---|---|
| Chromium (Playwright 1.60, build 1223) | driven, 1280 and 390 px wide, light and dark | every screen below |
| WebKit (Playwright's build 2311, already on the machine) | driven, 1280 px, light and dark, on the finished branch (with the sheet) | Projects, files, a chat, the OCR questions: alike. The sheet checks below hold there too. (An earlier look, before the sheet, was dark only.) |
| Safari, Firefox | not checked | Safari needs a setting changed to be driven; Firefox is not installed |

## Screens

Each in light and dark, at 1280 and 390 px: Projects, removing a project, a project's files,
the OCR questions, a document, a picture, a chat (plain, with code, with tool lines folded and
open, waiting on a card, a picture card, an error, waiting for the model), Models & memory,
Languages, the password page, the sign-in page and its error, Users, and first run.

## Checks

| What | Result |
|---|---|
| The theme follows the device | System in a light device: paper `#f6f8f7`; in a dark one `#141816` |
| The choice is kept, and the page does not flash at reload | Dark chosen, reloaded: the first paint is already dark (`web/public/theme.js` runs before the CSS) |
| Other tabs follow | Dark chosen in Models & memory: a tab on Projects and a tab in a chat turn dark without a reload; System chosen, and the site's storage cleared, both turn back. (Before the fix in this branch only a tab showing the Appearance card followed.) |
| Text contrast, both themes | `web/src/theme-contrast.test.ts`: the text pairs in use (found in the components' classes, hover fills and the main button under the pointer included) at least 4.5:1, edges and icons 3:1, on the sheet and the message box too |
| Contrast over the light behind the page | The painted background's worst pixel, light and dark, 1280 and 390 px: muted text 4.90 (light) and 5.82 (dark), field edges 3.45 and 3.84 |
| Contrast on an empty page's light | Under the open book and its line: ink 14.4 or more (light) and 11.8 or more (dark); the book 5.5 and 7.6 |
| A long reply streams | It sticks to the bottom (gap 0 px while following); scrolled up, it stays put; scrolled back down, it follows again. As before the change |
| The light while a reply streams | The background beside the column is the same, pixel for pixel, two seconds apart |
| The first message | Sending it moves neither the tabs nor the bottom of the message box; the light fades out |
| The sheet under a conversation | Fades in once at the first message (opacity only rises, frame by frame), keeps one box (832 × 713 px wide, the whole window narrow) and stays the same element; its edge is the same, pixel for pixel, two seconds apart while a long reply streams |
| A turn that ends at once | The empty page does not come back (watched for every change of the page, a failing first turn and a normal one) |
| Long code in a narrow window | The code block scrolls in itself; the reply's text wraps inside the window |
| Dropping files on the Files tab | Taken in the card, on its edge and in the margin round it, at 1280 and 390 px; the page stays where it is |
| What stands straight on the strong light | Projects with 0, 1 and 3 projects, signed in and with this computer's link, and an empty chat; at 320×256 (also scrolled to the bottom), 390×800 and 1280×800; light and dark. Only page titles, the empty page's line (ink) and the book (accent) stand on it; the account line and every muted text lie on cards. Under each, where it is: ink 4.94 or more, the book 3.31 or more (dark; light is higher). Against the brightest point anywhere in the window: ink 4.61, the book 2.96 (decorative, hidden from screen readers) |
| More contrast, the system's own colours, printing | The light, shadows and glow are off (CSS rules, tested in `web/src/theme-contrast.test.ts`) |

Not covered: Windows and Linux browsers, a high-contrast or forced-colours mode seen on screen
(only the rules were tested), a screen reader.
