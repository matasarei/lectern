"""Numbers in text, read the ways people write them. The chat loop uses it to tell a number
a tool would write from one the person or a tool result gave; agent-check, to score answers."""

from __future__ import annotations

import re

# A comma, dot or apostrophe joins digits only when digits follow at once ("4,172.04");
# a space joins only a group of exactly three digits ("4 172,04"). So "300, 500 and 200"
# stays three numbers.
_NUMBER = re.compile("-?\\d+(?:[.,']\\d+|[ \u00a0\u202f]\\d{3}(?!\\d))*")


def numbers_in(text: str) -> list[float]:
    """Every number in `text`, read the ways people write them: 4,172.04 · 4 172,04 ·
    4172.04 · 62,50. A lone comma before exactly three digits is a thousands separator."""
    return [value for _, value in written_numbers(text)]


def written_numbers(text: str) -> list[tuple[str, float]]:
    """Each number in `text` as written, and its value (as numbers_in reads it)."""
    found: list[tuple[str, float]] = []
    for raw in _NUMBER.findall(text):
        token = re.sub("[\u00a0\u202f ']", "", raw)
        if "," in token and "." in token:
            decimal = "," if token.rfind(",") > token.rfind(".") else "."
            thousands = "." if decimal == "," else ","
            token = token.replace(thousands, "").replace(decimal, ".")
        elif "," in token:
            parts = token.split(",")
            if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
                token = token.replace(",", "")
            else:
                token = token.replace(",", ".")
        elif token.count(".") > 1:
            token = token.replace(".", "")
        try:
            found.append((raw, float(token)))
        except ValueError:
            continue
    return found


# --- numbers that look worked out (docs/agent.md, "Exact answers") ----------------------------

# Code is quoted, not stated: `print(2 + 2)` and a fenced block say nothing about a result.
_CODE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`", re.DOTALL)
# A numbered list's markers ("1. ", "2) ") at the start of a line: not numbers anyone wrote.
LIST_MARKER = re.compile(r"(?m)^\s*\d{1,3}[.)]\s")
_MONTHS = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
    r"|січ\w*|лют\w*|берез\w*|квіт\w*|трав\w*|черв\w*|лип\w*|серп\w*|верес\w*|жовт\w*"
    r"|листопад\w*|груд\w*"
    r"|январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя]|июн\w*|июл\w*|август\w*|сентябр\w*"
    r"|октябр\w*|ноябр\w*|декабр\w*)"
)
# A date or a time as people write them: its parts are a date, not a result. Days next to a
# month's name, with its year ("24 August 1991", "August 24th", "24 серпня"); 24.08.1991,
# 1991-08-24, 24/08; 15:00.
_DATES = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th|-?(?:го|е|я|й))?\s+(?:of\s+)?{_MONTHS}\b(?:,?\s+\d{{4}}\b)?"
    rf"|\b{_MONTHS}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}}\b)?"
    r"|\b\d{1,4}[./-]\d{1,2}[./-]\d{1,4}\b|\b\d{1,2}/\d{1,2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b"
)
# A number that is part of a name: MP3, x86, Qwen3.5, COVID-19.
_NAMED = re.compile(r"[^\W\d_]-?\d[\d.,]*")
# In a question, a number glued to a word after it (4B, 8GB, 1st, 10-го) or one that could be
# a year ("the 2018 World Cup") gives nothing to work out from.
_GLUED = re.compile(r"\d[\d.,]*(?:[A-Z]+\b|st\b|nd\b|rd\b|th\b|-?(?:го|й|я|е|ї|ий|ого)\b)")
_ANY_YEAR = re.compile(r"(?<![\d.,])(?:1[0-9]{3}|20[0-9]{2}|21[0-9]{2})(?:s|-?х)?(?![\d.,]\d|%)")
# Arithmetic between numbers, or a percentage: "47 * 43", "3 + 4", "17.5%".
_ARITHMETIC = re.compile(r"\d\s*[-+*/×÷^]\s*\d|\d\s*%")
_WEEKDAYS = re.compile(
    r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
    r"|понеділ\w*|вівтор\w*|серед[аиу]|четвер|четверга|п['’]ятниц\w*|субот\w*|неділ\w*"
    r"|понедельник\w*|вторник\w*|сред[аыу]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*)\b",
    re.IGNORECASE,
)


# Words that ask for a number to be worked out, in English, Ukrainian and Russian, as whole
# words ("count", not "country"; "mean of", not "What does MP3 mean?"). A question with one of
# them, or with arithmetic or a percentage, gets its calculation with no way out; any other is
# left to the model (lectern.agent.loop), so a wording missing here costs a model call, not a
# guess.
_ASKS_TO_WORK_OUT = re.compile(
    r"\b(?:how (?:many|much|long|old|far)|count|count up|number of|total|sum|add up|add these"
    r"|average|mean of|the mean|median|standard deviation|variance|day of the week|weekday"
    r"|what (?:time|date|day)|which (?:date|day)|percent|percentage|calculate|calculation"
    r"|compute|work out|convert|fraction|plus|minus|multiply|multiplied|divide|divided"
    r"|subtract|what is \d|what's \d|\d+ times \d"
    r"|скільки|порахуй|підрахуй|обчисли|розрахуй|сума|суму|суми|додай|відніми|помнож\w*"
    r"|поділи|поділити|середнє|середній|середня|відсоток|відсотки|відсотків|відсотка"
    r"|стандартне відхилення|день тижня|котра година|о котрій годині|яка дата|яку дату"
    r"|яке число|дріб|плюс|мінус"
    r"|сколько|посчитай|подсчитай|вычисли|рассчитай|сумма|сумму|суммы|итого|сложи|вычти"
    r"|умножь|умножить|раздели|разделить|среднее|средний|средняя|процент|процента|процентов"
    r"|стандартное отклонение|день недели|который час|какая дата|какую дату|какое число"
    r"|какого числа|дробь)\b",
    re.IGNORECASE,
)


def worked_out(draft: str, given: set[float], asked: str, said: str = "") -> list[str]:
    """What in `draft`, a reply to the person's message `asked`, looks worked out rather than
    given: each number none of `given` is (what the person, a file or a tool said), as written,
    but a list's markers, quoted code and names (MP3, Qwen3.5); and a weekday that neither
    `asked` nor `said` (the other given text) names. A year, a date, a time or a size counts
    like any other number: "1461 days", "by 1200", "14:05", "5120MB" may each be a result.

    Only when the question has something to work out from: a number that isn't a date or a
    year, or a word asking for one ("how many", "скільки", "сколько"). So "How tall is
    Everest?", "Who won the 2018 World Cup?" and "Summarise memo.md" start nothing. Whether
    the numbers found were worked out, when the question asks for none, the model says
    (lectern.agent.loop), not a pattern here."""
    if not (numbers_in(_question_numbers(asked)) or _ASKS_TO_WORK_OUT.search(asked)):
        return []
    text = _NAMED.sub(" ", LIST_MARKER.sub(" ", _CODE.sub(" ", draft)))
    found = [raw for raw, value in written_numbers(text) if value not in given]
    named = {m.casefold() for m in _WEEKDAYS.findall(f"{asked}\n{said}")}
    found += [m for m in _WEEKDAYS.findall(text) if m.casefold() not in named]
    return list(dict.fromkeys(raw.strip() for raw in found))


def asks_to_work_out(asked: str) -> bool:
    """Whether the question itself asks for a number to be worked out: a word asking for one
    ("how many", "скільки", "what time"), arithmetic between numbers, or a percentage. Such a
    question gets its calculation with no way out (lectern.agent.loop)."""
    return bool(_ASKS_TO_WORK_OUT.search(asked) or _ARITHMETIC.search(_DATES.sub(" ", asked)))


def _question_numbers(text: str) -> str:
    """A question without the numbers that give nothing to work out from: quoted code, a list's
    markers, dates and times, anything that could be a year, and numbers in names or words."""
    text = LIST_MARKER.sub(" ", _CODE.sub(" ", text))
    for pattern in (_DATES, _NAMED, _GLUED, _ANY_YEAR):
        text = pattern.sub(" ", text)
    return text
