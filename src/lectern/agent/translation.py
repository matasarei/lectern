"""A clear request for a translation, told from the person's message alone (docs/agent.md,
"Translating"). A prompt doesn't make every model call `translate`: Qwen3.6 35B translated by
itself (docs/acceptance/qwen36-chat.md). For a request this plain, Lectern starts the tool
itself, as for a calculation (lectern.agent.loop). The test is words, no model call, so every
other message costs nothing.

Clear means the message opens with the ask (after a politeness) and names a language.
"What does Vorsprung mean?", "How do you say thanks in German?" and "Why is translating poetry
hard?" are questions, not that ask, and go to the model as before."""

from __future__ import annotations

import re

from lectern.catalog.languages import LANGUAGE_NAMES

# The ask at the start of the message: the command ("Translate …", "Переклади …") or the
# request for it ("Can you translate …", "Будь ласка, переклади …").
_POLITE = (
    r"(?:please|pls|kindly|can you|could you|would you|will you|can u|hey|hi"
    r"|будь ласка|будь-ласка|прошу|можеш|можете|допоможи|допоможіть|пожалуйста|можешь|можете"
    r"|помоги|помогите)"
)
_VERB = (
    r"(?:translate|переклади|перекладіть|перекласти|переклади-но|переведи|переведите"
    r"|перевести|перевод\w*)"
)
_ASK = re.compile(rf"^\W*(?:{_POLITE}[\s,:;.!-]+)*{_VERB}\b", re.IGNORECASE)

# Ukrainian and Russian names of the languages people ask for, by their stems
# ("англійськ" for англійська, англійською, англійську).
_STEMS = (
    "англійськ|англійск|англ|английск|українськ|украинск|російськ|русск|росій|польськ|польск"
    "|німецьк|немецк|французьк|французск|іспанськ|испанск|італійськ|итальянск|чеськ|чешск"
    "|японськ|японск|китайськ|китайск|турецьк|турецк|португальськ|португальск|нідерландськ"
    "|голландск|арабськ|арабск|корейськ|корейск|грецьк|греческ|болгарськ|болгарск"
)
_LANGUAGE = re.compile(
    rf"\b(?:{'|'.join(re.escape(n) for n in LANGUAGE_NAMES.values())}|{_STEMS})",
    re.IGNORECASE,
)


def asks_to_translate(message: str) -> bool:
    """The message asks for a translation plainly: it opens with the ask and names a language."""
    message = message.strip()
    return bool(_ASK.match(message) and _LANGUAGE.search(message))
