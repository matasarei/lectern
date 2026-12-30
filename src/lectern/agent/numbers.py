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
# A number that is part of a name: MP3, x86, Qwen3.5, COVID-19; but not an amount after its
# currency's code (EUR1050), which is set apart first.
_NAMED = re.compile(r"[^\W\d_]-?\d[\d.,]*")
_CURRENCY = re.compile(r"\b(?:EUR|USD|UAH|GBP|RUB|PLN|CHF)(?=\d)")
# Arithmetic between numbers, or a percentage: "47 * 43", "3 + 4", "120 - 75", "17.5%". A
# hyphen or slash with no spaces is a range or a code ("3-5 ideas", "ISO 9001-2015", "24/7").
_ARITHMETIC = re.compile(r"\d\s*[+*×÷^]\s*\d|\d\s+[-−/]\s+\d|\d\s*%")
_WEEKDAYS = re.compile(
    r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
    r"|понеділ\w*|вівтор\w*|серед[аиу]|четвер|четверга|п['’]ятниц\w*|субот\w*|неділ\w*"
    r"|понедельник\w*|вторник\w*|сред[аыу]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*)\b",
    re.IGNORECASE,
)
# Words that ask for a number to be worked out, in English, Ukrainian and Russian, in their
# usual forms ("count", "counting", not "country"; "mean of", not "What does MP3 mean?").
# They decide only whether a calculation has a way out (`asks_to_work_out`): a word missing
# here costs a short model call, not a guess (lectern.agent.loop). Not meant to grow.
_ASKS_TO_WORK_OUT = re.compile(
    r"\b(?:how (?:many|much|long|old|far)|count|counts|counting|counted|number of|total"
    r"|length|кількість|кількості|количество|количества"
    r"|sum|add up|add these|average|mean of|the mean|median|standard deviation|variance"
    r"|day of the week|weekday|what (?:time|date|day)|which (?:date|day)|percent|percentage"
    r"|calculate|calculating|calculation|compute|computing|work out|convert|converting"
    r"|fraction|plus|minus|multiply|multiplied|divide|divided|subtract|what is \d+|what's \d+"
    r"|скільки|порахуй|порахуйте|порахувати|підрахуй|підрахуйте|підрахувати|обчисли"
    r"|обчисліть|обчислити|розрахуй|розрахуйте|розрахувати|сума|суму|суми|додай|додайте"
    r"|додати|відніми|відняти|помнож\w*|поділи|поділіть|поділити|середнє|середній|середня"
    r"|відсоток|відсотки|відсотків|відсотка|стандартне відхилення|день тижня|котра година"
    r"|о котрій годині|яка дата|яку дату|яке число|дріб|плюс|мінус"
    r"|сколько|посчитай|посчитайте|посчитать|подсчитай|подсчитайте|подсчитать|вычисли"
    r"|вычислите|вычислить|рассчитай|рассчитайте|рассчитать|сумма|сумму|суммы|итого|сложи"
    r"|сложите|сложить|вычти|вычесть|умножь|умножьте|умножить|раздели|разделите|разделить"
    r"|среднее|средний|средняя|процент|процента|процентов|стандартное отклонение"
    r"|день недели|который час|какая дата|какую дату|какое число|какого числа|дробь)\b",
    re.IGNORECASE,
)


def worked_out(draft: str, given: set[float], asked: str, said: str = "") -> list[str]:
    """What in `draft`, a reply to the person's message `asked`, looks worked out rather than
    given: each number none of `given` is (what the person, a file or a tool said), as written,
    but a list's markers, quoted code and names (MP3, Qwen3.5); and a weekday that neither
    `asked` nor `said` (the other given text) names. A year, a date, a time or a size counts
    like any other number. Whether they were worked out, the question decides when it asks for
    a number from what it gives (`asks_to_work_out`), and the model otherwise
    (lectern.agent.loop)."""
    found = [raw for raw, value in written_numbers(_bare(draft)) if value not in given]
    named = {m.casefold() for m in _WEEKDAYS.findall(f"{asked}\n{said}")}
    found += [m for m in _WEEKDAYS.findall(draft) if m.casefold() not in named]
    return list(dict.fromkeys(raw.strip() for raw in found))


def asks_to_work_out(asked: str) -> bool:
    """Whether the question itself asks for a number worked out from what it gives: a word
    asking for one or arithmetic, and something to work from, a number (a year or a date too)
    or a text given in the message (`_gives_text`). Such a question gets its calculation with no
    way out (lectern.agent.loop); "How long should I boil an egg?" and "Give me 3-5 ideas"
    don't."""
    asks = _ASKS_TO_WORK_OUT.search(asked) or _ARITHMETIC.search(asked)
    return bool(asks and (_question_numbers(asked) or _gives_text(asked, asks.start())))


# A passage given in quotes or as code: "…", “…”, «…», „…“, ```…```, and '…' (bounded: an
# apostrophe isn't a quote).
_QUOTES = (('"', '"'), ("“", "”"), ("«", "»"), ("„", "“”"), ("```", "```"))
_APOSTROPHES = re.compile(r"(?<!\w)'[^'\n]{2,200}'(?!\w)")


def _quoted(text: str) -> bool:
    """Whether `text` has a passage in quotes: an opening quote and its closing one with at least
    two characters between. One scan for each kind, so a message of unclosed quotes costs no
    more than reading it (a regex took 1.5 s over 20,000 of them, holding up the server)."""
    for opening, closings in _QUOTES:
        start = text.find(opening)
        if start == -1:
            continue
        start += len(opening)
        ends = [end for end in (text.find(c, start) for c in closings) if end != -1]
        if ends and min(ends) - start >= 2:
            return True
    return bool(_APOSTROPHES.search(text))


def _gives_text(asked: str, start: int) -> bool:
    """Whether the message gives a text to work from, by its shape rather than its words: a
    quoted passage, text after a colon that follows the request (`start`), or lines after the
    first."""
    after = asked[start:]
    return bool(
        _quoted(asked)
        or re.search(r":\s*\S+\s+\S+", after)
        or len([line for line in asked.splitlines() if line.strip()]) > 1
    )


def _bare(text: str) -> str:
    """`text` without what isn't a number anyone stated: quoted code, a list's markers, names."""
    text = _CURRENCY.sub(" ", LIST_MARKER.sub(" ", _CODE.sub(" ", text)))
    return _NAMED.sub(" ", text)


def _question_numbers(asked: str) -> list[float]:
    return numbers_in(_bare(asked))
