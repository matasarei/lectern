"""Numbers written out in words before a voice reads them.

espeak-ng, which turns text into what a Piper voice says, reads Russian digits only in the
nominative and runs some together: «до 15 июня» comes out «до пятнадцать июня», «3 мая 2027
года» «три мая … двадцать семь года», «56» one word. So a Russian sentence has its numbers
written out first, in the case and gender the sentence needs: dates, years, money, decimals,
percentages, times, and a number before a noun. What isn't recognised is left as it is, for
espeak to read as before. Other languages pass through unchanged until they get a rule.

The words are built here from small tables; pymorphy3 inflects them and reads the case
and gender of the noun after a number.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pymorphy3
    import pymorphy3.analyzer


def normalize(language: str, text: str) -> str:
    """The text with its numbers in words, for the languages that have a rule."""
    rule = _RULES.get(language)
    return rule(text) if rule else text


# --- Russian number words -------------------------------------------------------------------

_UNITS = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_TEENS = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",
          "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]  # fmt: skip
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят",
         "восемьдесят", "девяносто"]  # fmt: skip
_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот",
             "восемьсот", "девятьсот"]  # fmt: skip
_UNITS_ORD = ["", "первый", "второй", "третий", "четвёртый", "пятый", "шестой", "седьмой",
              "восьмой", "девятый"]  # fmt: skip
_TEENS_ORD = ["десятый", "одиннадцатый", "двенадцатый", "тринадцатый", "четырнадцатый",
              "пятнадцатый", "шестнадцатый", "семнадцатый", "восемнадцатый",
              "девятнадцатый"]  # fmt: skip
_TENS_ORD = ["", "", "двадцатый", "тридцатый", "сороковой", "пятидесятый", "шестидесятый",
             "семидесятый", "восьмидесятый", "девяностый"]  # fmt: skip
_HUNDREDS_ORD = ["", "сотый", "двухсотый", "трёхсотый", "четырёхсотый", "пятисотый",
                 "шестисотый", "семисотый", "восьмисотый", "девятисотый"]  # fmt: skip
# The first part of "двухтысячный": the count of thousands in the genitive.
_THOUSANDS_ORD = ["", "", "двух", "трёх", "четырёх", "пяти", "шести", "семи", "восьми", "девяти"]
_SCALES = [(10**9, "миллиард"), (10**6, "миллион"), (10**3, "тысяча")]
_LARGEST = 10**12 - 1  # anything larger is left as digits


def _is_code(digits: str) -> bool:
    """Leading zeros ("007", "05") make a code, not a count."""
    return len(digits) > 1 and digits.startswith("0")


def _too_long(digits: str) -> bool:
    """More digits than the largest number read in words. Checked before `int()`, which
    refuses strings of over 4,300 digits."""
    return len(digits.lstrip("0")) > len(str(_LARGEST))


_MONTHS = "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"

# The case a preposition gives the number after it. `с`, `в`, `на` are settled by the noun.
_GENITIVE = {"до", "от", "из", "без", "для", "около", "после", "у", "кроме", "против", "вокруг",
             "возле", "среди", "свыше", "более", "менее", "вместо", "с", "со"}  # fmt: skip
_DATIVE = {"к", "ко", "согласно", "благодаря"}
_PREPOSITIONAL = {"о", "об", "обо", "при"}
_INSTRUMENTAL = {"над", "под", "перед", "между"}
_ACCUSATIVE = {"за", "через", "про", "по", "сквозь"}
_SETTLED_BY_THE_NOUN = {"в", "во", "на"}
_PREPOSITIONS = (
    _GENITIVE | _DATIVE | _PREPOSITIONAL | _INSTRUMENTAL | _ACCUSATIVE | _SETTLED_BY_THE_NOUN
)

# A number standing alone: not part of a word, a version, a range, a phone number or "№5".
# Not a noun counted by the number before it: a preposition, a conjunction, a month or an
# abbreviation of money or years is left for the other rules, or for espeak.
_MONTH_NAMES = frozenset(_MONTHS.split("|"))
_NOT_COUNTED = _PREPOSITIONS | _MONTH_NAMES | {"и", "или", "либо", "а", "но"} | {
    "г", "гг", "коп", "руб", "р",
}  # fmt: skip
# «год», «года», «лет» after a count: the form the count asks for. Any other form after a number
# («27 года», «в 90 годах») is a year or a decade, which isn't read unless it is year-like.
_YEAR_WORDS = frozenset({"год", "года", "году", "годах", "годам", "годом", "годы", "годов", "лет"})
_CURRENCY_LEMMAS = frozenset({
    "рубль", "копейка", "доллар", "евро", "цент", "гривна", "фунт", "иена", "юань", "тенге",
})  # fmt: skip
# Prepositions that are also a unit or an abbreviation («с» seconds, «к» copecks, «у.е.», «в»
# volts): after a decimal they can't be told from it, so the digits stay.
_UNIT_LETTERS = frozenset({"с", "к", "у", "в", "о"})
# «5%-ный», «10 %-я»: an ending or a suffix stuck to the percent sign by a hyphen (also U+2010
# and U+2011), a grammar not guessed. A dash and a digit, «5%-30%», is a range read by halves.
_AFTER_PERCENT = r"(?:[-\u2010\u2011][^\W\d_]|[-\u2010\u2011–—−]\d)"
_BEFORE = r"(?<![\w.,:/№#+\-–—−])(?<![\-–—−]\s)"
_PREP = rf"(?:(?<![\w-])(?P<prep>{'|'.join(sorted(_PREPOSITIONS, key=len, reverse=True))})\s+)?"


@cache
def _morph() -> pymorphy3.MorphAnalyzer:
    # Imported here, not at the top: a missing pymorphy3 or dictionary then costs the Russian
    # numbers (the caller reads the digits instead), not the whole voice module.
    import pymorphy3

    return pymorphy3.MorphAnalyzer(lang="ru")


def _inflect(word: str, tags: set[str], pos: str) -> str:
    """The word in these grammemes, from its nominative parse of this part of speech; the word
    itself when pymorphy3 has no such form."""
    parses = [p for p in _morph().parse(word) if pos in p.tag and p.word == word]
    base = next((p for p in parses if p.tag.case == "nomn"), parses[0] if parses else None)
    form = base.inflect(tags) if base is not None else None
    return form.word if form is not None else word


def _triad(n: int, gender: str) -> list[str]:
    """1–999 in the nominative; one and two take the gender."""
    words = [_HUNDREDS[n // 100]]
    rest = n % 100
    if 10 <= rest < 20:
        words.append(_TEENS[rest - 10])
    else:
        words.append(_TENS[rest // 10])
        unit = rest % 10
        if unit in (1, 2) and gender != "masc":
            words.append({(1, "femn"): "одна", (1, "neut"): "одно", (2, "femn"): "две",
                          (2, "neut"): "два"}[(unit, gender)])  # fmt: skip
        else:
            words.append(_UNITS[unit])
    return [w for w in words if w]


def _groups(n: int) -> list[tuple[int, str | None]]:
    """The number as (count, scale word) groups, largest first: 2027 → [(2, тысяча), (27, None)]."""
    groups = []
    for size, name in _SCALES:
        if n >= size:
            groups.append((n // size, name))
            n %= size
    if n:
        groups.append((n, None))
    return groups


def _cardinal(n: int, case: str = "nomn", gender: str = "masc") -> list[str]:
    """A whole number in words, in this case; the gender for its one and two."""
    if n == 0:
        # «ноль», but «до нуля», «к нулю»: the oblique cases come from «нуль», as people say them.
        return ["ноль"] if case in ("nomn", "accs") else [_inflect("нуль", {case}, "NOUN")]
    words: list[str] = []
    for i, (count, scale) in enumerate(_groups(n)):
        own_gender = "femn" if scale == "тысяча" else "masc" if scale else gender
        # "тысяча", "миллион", not "одна тысяча", when the number starts with it.
        part = [] if (count == 1 and scale and i == 0) else _triad(count, own_gender)
        words += [_numeral(w, case, own_gender) for w in part]
        if scale:
            words.append(_scale_word(scale, count, case))
    return words


def _numeral(word: str, case: str, gender: str) -> str:
    if case == "nomn":
        return word
    if word in ("один", "одна", "одно"):
        tags = {case, gender} if case != "accs" or gender == "femn" else {"nomn", gender}
        return _inflect("один", tags, "ADJF")
    if case == "accs":
        return word  # an inanimate count in the accusative reads as the nominative
    if word in ("два", "две"):
        return _inflect("два", {case}, "NUMR")
    return _inflect(word, {case}, "NUMR")


def _scale_word(scale: str, count: int, case: str) -> str:
    """The word for a scale agreeing with its count: "тысяча", "две тысячи", "пяти тысяч"."""
    noun = next(p for p in _morph().parse(scale) if "NOUN" in p.tag and p.tag.case == "nomn")
    if case in ("nomn", "accs"):
        if count % 10 == 1 and count % 100 != 11:
            return noun.inflect({case}).word
        return noun.make_agree_with_number(count).word
    number = "sing" if count % 10 == 1 and count % 100 != 11 else "plur"
    return noun.inflect({case, number}).word


def _ordinal(n: int, case: str, gender: str) -> list[str]:
    """An ordinal in words: all but its last word as a cardinal, the last an adjective in this
    case and gender. 2027 → "две тысячи двадцать седьмой"; 2000 → "двухтысячный"."""
    tail = n % 1000
    if tail == 0:
        thousands = n // 1000
        if thousands >= 10 or n >= 10**6:
            return [str(n)]  # "двадцатитысячный" and up: rare, left as digits
        head: list[str] = []
        last = "тысячный" if thousands == 1 else f"{_THOUSANDS_ORD[thousands]}тысячный"
    else:
        head = _cardinal(n - tail) if n > tail else []
        hundreds, rest = divmod(tail, 100)
        if rest == 0:
            last = _HUNDREDS_ORD[hundreds]
        else:
            head += [_HUNDREDS[hundreds]] if hundreds else []
            if 10 <= rest < 20:
                last = _TEENS_ORD[rest - 10]
            elif rest % 10 == 0:
                last = _TENS_ORD[rest // 10]
            else:
                head += [_TENS[rest // 10]] if rest >= 20 else []
                last = _UNITS_ORD[rest % 10]
    return [*head, _inflect(last, {case, gender, "sing"}, "ADJF")]


# --- reading the sentence ---------------------------------------------------------------------


def _nouns(word: str) -> list[pymorphy3.analyzer.Parse]:
    """The word's parses as a noun, likeliest first: none unless it is a full noun the
    dictionary knows. A word with an abbreviation reading («кг», «мин», «ч», «тыс») or a guess
    by the analyzer (an unknown word) is not one."""
    parses = _morph().parse(word)
    if any("Abbr" in p.tag for p in parses):
        return []
    return [p for p in parses if "NOUN" in p.tag and p.is_known]


def _abbreviation_follows(m: re.Match[str], group: str = "word") -> bool:
    """The word is cut by a full stop that doesn't end the sentence («3 обл. центра»): an
    abbreviation, not a noun to count. A full stop at the end of the text, or before a capital,
    a digit or a quotation, is the sentence's own."""
    rest = m.string[m.end(group) :]
    if rest.startswith("/"):
        return True  # «уд/мин»
    return rest.startswith(".") and not re.match(r"\.(?:\s*$|\.|\s+(?-i:[А-ЯЁA-Z\d«\"(]))", rest)


def _pair_follows(m: re.Match[str]) -> bool:
    """This number is the first of a pair, «1,5 до 2,5 тыс.», «1,5–2,5 часа»: its second is
    left as written, so it must be too."""
    return re.match(r"\s*(?:[-–—−]|(?:до|по|и|или|либо)\s)\s*\d", m.string[m.end() :]) is not None


def _is_abbreviation(unit: re.Match[str]) -> bool:
    """The word before a number is a unit or abbreviation: marked so, or cut by a full stop."""
    return bool(unit[2]) or any("Abbr" in p.tag for p in _morph().parse(unit[1]))


def _count_of_years_agrees(n: int, word: str, prep: str | None) -> bool:
    """«101 год», «2 года», «до 21 года», «5 лет»: the word is the form that a count of years
    takes. «3 мая 21 года» has no preposition: a year, whose digits stay."""
    if n % 10 == 1 and n % 100 != 11:
        return word == "год" or (word == "года" and prep is not None)
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return word == "года"
    return word == "лет"


def _second_of_a_pair(m: re.Match[str], prep: str | None) -> bool:
    """This number follows another, digits, with «до», «по», «и» or «или» between: «5 или 10
    часов», «с 5 по 10 класс». Reading only the second would be half a reading, so a pair that
    no range rule read stays as written."""
    before = m.string[: m.start()]
    unit = re.search(r"\d\s+([^\W\d_]+)(\.?)\s+$", before)
    if (
        unit
        and not _nouns(unit[1])
        and unit[1].lower() not in _NOT_COUNTED
        and _is_abbreviation(unit)
    ):
        return True  # «5 тыс. 200 рублей»: the first quantity stays as written, so does this
    if prep and prep.lower() in ("до", "по", "из"):
        return re.search(r"\d\s+$", before) is not None
    return re.search(r"\d\s+(?:и|или|либо)\s+$", before) is not None


def _noun(word: str) -> pymorphy3.analyzer.Parse | None:
    """The word's likeliest parse as a noun, if it can be one."""
    return next(iter(_nouns(word)), None)


# What each pattern does with each preposition: an explicit table of the case it asks for. A
# preposition that is not in a pattern's table, or any other word the dictionary knows as a
# preposition, leaves the digits: there is no default case to fall back on.
_NUMBER_CASES: dict[str, str] = {
    **dict.fromkeys(
        ("до", "от", "из", "без", "для", "около", "после", "у", "кроме", "против", "вокруг",
         "возле", "среди", "свыше", "более", "менее", "вместо", "с", "со"), "gent"),
    **dict.fromkeys(("к", "ко", "согласно", "благодаря"), "datv"),
    **dict.fromkeys(("о", "об", "обо", "при"), "loct"),
    **dict.fromkeys(("над", "перед", "между"), "ablt"),
    **dict.fromkeys(("за", "через", "про", "сквозь"), "accs"),
}  # fmt: skip
_DATE_CASES: dict[str, str] = {
    **dict.fromkeys(("до", "от", "из", "без", "для", "около", "после", "с", "со"), "gent"),
    **dict.fromkeys(("к", "ко"), "datv"),
    **dict.fromkeys(("на", "за", "через", "про", "по"), "accs"),
    "перед": "ablt",
}
_YEAR_CASES: dict[str, str] = {
    **dict.fromkeys(("до", "от", "из", "без", "для", "около", "после", "с", "со"), "gent"),
    **dict.fromkeys(("к", "ко"), "datv"),
    **dict.fromkeys(("в", "во", "о", "об", "обо", "при"), "loct"),
    **dict.fromkeys(("на", "за", "через", "про", "по"), "accs"),
    "перед": "ablt",
}


def _case_after(
    prep: str | None, noun_case: str | None, *, distributive: bool = False
) -> str | None:
    """The case of a number after this preposition, before a noun in `noun_case`; None when the
    preposition is not one it can be read after. «по» is read only where it is distributive
    («по 5 рублей»)."""
    prep = prep.lower() if prep else None
    if noun_case == "loc2":
        noun_case = "loct"
    if prep is None:
        # No preposition: a plural noun in an oblique case shows the case ("15 участникам").
        return noun_case if noun_case in ("datv", "ablt", "loct") else "nomn"
    if prep in ("с", "со"):
        return "ablt" if noun_case == "ablt" else "gent"
    if prep in ("в", "во", "на"):
        return "loct" if noun_case == "loct" else "accs"
    if prep == "по":
        return "accs" if distributive else None
    return _NUMBER_CASES.get(prep)


def _date_case(prep: str | None) -> str | None:
    """A date's case: the genitive of "when" («пятнадцатого июня»), or its preposition's."""
    return _DATE_CASES.get(prep.lower()) if prep else "gent"


def _after_another_preposition(m: re.Match[str]) -> bool:
    """The word before the number is a preposition no table here reads a number after
    («ради 5 мая», «мимо 5 ₽»): the dictionary says so, whatever the pattern."""
    if m["prep"]:
        return False
    before = re.search(r"([^\W\d_]+)\s+$", m.string[: m.start()])
    parses = _morph().parse(before[1].lower()) if before else []
    return any(p.tag.POS == "PREP" and p.is_known for p in parses)


# After an abbreviation ("руб.", "г."): the end of the text, or a capital starting the next
# sentence, so the abbreviation's full stop ends the sentence too. The capital is matched
# case-sensitively (`(?-i:`) inside patterns that ignore case for their prepositions.
_SENTENCE_ENDS = r"(?P<next>(?=\s*$|\s+(?-i:[А-ЯЁA-Z])))?"


def _full_stop(m: re.Match[str]) -> str:
    """The full stop an abbreviation took with it, when it also ended the sentence."""
    groups = m.groupdict()
    unit = groups.get("unit") or groups.get("noun") or ""
    return "." if unit.endswith(".") and m["next"] is not None else ""


def _spoken(prep: str | None, words: list[str]) -> str:
    return f"{prep} {' '.join(words)}" if prep else " ".join(words)


def _join_thousands(text: str) -> str:
    """Digit groups joined, "1 234 567" → "1234567", unless they are a phone number's: more
    groups before or after them ("8 800 555 35 35") leave them as they are. A decimal part
    may follow: "1 000,50"."""
    gap = r"[ \u00a0\u202f]"
    pattern = rf"{_BEFORE}(?<!\d{gap})\d{{1,3}}(?:{gap}\d{{3}})+(?![\w:/\-–]|{gap}\d)"
    return re.sub(pattern, lambda m: re.sub(r"\s", "", m.group()), text)


def _times(text: str) -> str:
    def spoken(m: re.Match[str]) -> str:
        hours, minutes = int(m["h"]), m["m"]
        if hours > 23 or int(minutes) > 59:
            return m.group()
        if _after_another_preposition(m) or (
            m["prep"] and m["prep"].lower() not in ("в", "во", "на")
        ):
            return m.group()  # «с 9:00 до 18:00»: the hours would need a case; digits stay
        tail = ["ноль", "ноль"] if minutes == "00" else (
            ["ноль", _UNITS[int(minutes)]] if minutes[0] == "0" else _cardinal(int(minutes))
        )  # fmt: skip
        return _spoken(m["prep"], [*_cardinal(hours), *tail])

    pattern = rf"{_PREP}(?<![\w.:])(?P<h>\d{{1,2}}):(?P<m>\d{{2}})(?![\w:])"
    return re.sub(pattern, spoken, text, flags=re.IGNORECASE)


def _ranges(text: str) -> str:
    """«с 5 по 10 мая», «с 5 до 10 мая», «с 9 до 18 часов», «от 3 до 5 лет», read whole. A range
    that is none of these is left to the rules for one number, which leave its pair as written."""

    def spoken(m: re.Match[str]) -> str:
        first, last, tail = m["a"], m["b"], m["tail"]
        if _too_long(first) or _too_long(last) or _is_code(first) or _is_code(last):
            return m.group()
        a, b, until = int(first), int(last), m["mid"].lower() == "до"
        if tail.lower() in _MONTH_NAMES:
            if not (1 <= a <= 31 and 1 <= b <= 31):
                return m.group()
            numbers = [
                *_ordinal(a, "gent", "neut"),
                m["mid"],
                *_ordinal(b, "gent" if until else "accs", "neut"),
            ]
            return f"{m['prep']} {' '.join(numbers)} {tail}"
        nouns = _nouns(tail)
        if (
            not until
            or not nouns
            or tail.lower() in _NOT_COUNTED
            or _abbreviation_follows(m, "tail")
        ):
            return m.group()
        gender = nouns[0].normalized.tag.gender or "masc"
        numbers = [*_cardinal(a, "gent", gender), m["mid"], *_cardinal(b, "gent", gender)]
        return f"{m['prep']} {' '.join(numbers)} {tail}"

    pattern = (
        r"(?<![\w.,:/№#+\-–—−])(?P<prep>с|со|от)\s+(?P<a>\d+)\s+(?P<mid>до|по)\s+(?P<b>\d+)"
        r"\s+(?P<tail>[А-Яа-яЁё]+)(?!\.\w)(?!\w)"
    )
    return re.sub(pattern, spoken, text, flags=re.IGNORECASE)


def _date_range_follows(m: re.Match[str]) -> bool:
    """A date joined to another by a dash, or by «по»/«до» and a bare number: «5 мая – 10 июня»,
    «с 5 мая по 10». Reading one of them would be half a reading."""
    return (
        re.match(rf"\s*[-–—−]\s*\d|\s+(?:по|до)\s+\d+(?!\d|\s+(?:{_MONTHS}))", m.string[m.end() :])
        is not None
    )


def _dates(text: str) -> str:
    def spoken(m: re.Match[str]) -> str:
        day = int(m["day"])
        case = _date_case(m["prep"])
        if not 1 <= day <= 31 or _second_of_a_pair(m, m["prep"]) or _date_range_follows(m):
            return m.group()
        if case is None or _after_another_preposition(m):
            return m.group()
        words = [*_ordinal(day, case, "neut"), m["month"]]
        if m["year"] and int(m["year"]) == 0:  # «0000 г.»: no year to read, left as written
            return _spoken(m["prep"], words) + m.group()[m.end("month") - m.start() :]
        if m["year"]:
            words += [*_ordinal(int(m["year"]), "gent", "masc"), "года"]
        return _spoken(m["prep"], words) + _full_stop(m)

    pattern = (
        rf"{_PREP}{_BEFORE}(?P<day>\d{{1,2}})\s+(?P<month>{_MONTHS})"
        rf"(?:\s+(?P<year>\d{{4}})\s*(?P<unit>года|г\.))?{_SENTENCE_ENDS}"
        r"(?=[\s,;:!?)»]|\.(?!\w)|$)"  # not «5 мая.docx»
    )
    return re.sub(pattern, spoken, text, flags=re.IGNORECASE)


def _is_a_year_abbreviated(m: re.Match[str], prep: str | None, noun: str) -> bool:
    """A year, not an age («101 год») or grams («250 г.»): the value is year-like (1000–2999),
    and for «г.» the sentence says so too: after a preposition, with no noun in the genitive
    after it («до 1500 г. муки»), or at the end of the sentence."""
    if not 1000 <= int(m["year"]) <= 2999:
        return False
    if noun != "г.":
        return True
    if m["next"] is not None and not m.string[m.end() :].strip():
        return True
    if not prep:
        return m["next"] is not None
    word = re.match(r"\s*([А-Яа-яЁё]+)", m.string[m.end() :])
    noun = _noun(word[1]) if word else None
    return not (noun is not None and noun.tag.case == "gent")


def _years(text: str) -> str:
    def spoken(m: re.Match[str]) -> str:
        unread_date = re.search(rf"\d\s+(?:{_MONTHS})\s+$", m.string[: m.start()], re.IGNORECASE)
        if m["year"].startswith("0") or _second_of_a_pair(m, m["prep"]) or unread_date:
            return m.group()  # «0000 году», «0999 г.»: a code, not a year
        noun = m["noun"].lower()
        prep = m["prep"].lower() if m["prep"] else None
        if not _is_a_year_abbreviated(m, prep, noun):
            return m.group()  # «250 г. сахара» is grams, «101 год» an age
        if _after_another_preposition(m):
            return m.group()
        # The case of the year: its preposition's, which the word's form must agree with; with
        # none, only «год» (nominative) and «года» (genitive) say it.
        forms = {"год": ("nomn", "accs"), "года": ("gent",), "году": ("loct", "datv")}
        if prep:
            case = _YEAR_CASES.get(prep)
            if case is None or (noun != "г." and case not in forms[noun]):
                return m.group()
        elif noun in ("год", "года"):
            case = forms[noun][0]
        else:
            return m.group()  # «2027 г.», «2027 году» with no preposition: which case?
        if noun == "г.":
            noun = {"loct": "году", "datv": "году", "accs": "год", "gent": "года", "ablt": "годом"}[
                case
            ]
        words = [*_ordinal(int(m["year"]), case, "masc"), noun]
        return _spoken(m["prep"], words) + _full_stop(m)

    pattern = (
        rf"{_PREP}{_BEFORE}(?P<year>\d{{3,4}})\s*(?P<noun>году|года|год|г\.)(?![\w])"
        rf"{_SENTENCE_ENDS}"
    )
    return re.sub(pattern, spoken, text, flags=re.IGNORECASE)


def _currency(text: str) -> str:
    """Currency signs and abbreviations, "5 ₽", "100 руб.", "56 коп.", written out to agree
    with the number; kopecks after a comma, "1234,56 ₽", read as kopecks."""

    def spoken(m: re.Match[str]) -> str:
        rubles = m["unit"].lower().startswith(("₽", "р"))
        if _too_long(m["n"]) or _is_code(m["n"]) or (m["kop"] and not rubles):
            return m.group()
        if _second_of_a_pair(m, m["prep"]):
            return m.group()
        n = int(m["n"])
        case = _case_after(m["prep"], None, distributive=True)
        if case is None or _after_another_preposition(m):
            return m.group()
        gender = "masc" if rubles else "femn"
        lemma = "рубль" if rubles else "копейка"
        words = [*_cardinal(n, case, gender), _counted_noun(lemma, n, case)]
        if m["kop"]:
            kop = int(m["kop"])
            words += [*_cardinal(kop, case, "femn"), _counted_noun("копейка", kop, case)]
        return _spoken(m["prep"], words) + _full_stop(m)

    pattern = (
        rf"{_PREP}{_BEFORE}(?P<n>\d+)(?:,(?P<kop>\d{{2}}))?\s*(?P<unit>₽|руб\.|коп\.)"
        rf"{_SENTENCE_ENDS}"
    )
    return re.sub(pattern, spoken, text, flags=re.IGNORECASE)


def _decimals(text: str) -> str:
    def spoken(m: re.Match[str]) -> str:
        whole, frac = m["whole"], m["frac"]
        if _too_long(whole):
            return m.group()
        if _is_code(whole):
            return m.group()  # «05,5»
        word = m["word"]
        if word and not m["percent"] and word.lower() in _UNIT_LETTERS:
            return m.group()  # «1,5 с.» (seconds), «1,5 к.», «1,5 у.е.»: a unit as often as a word
        counted = word and not m["percent"] and word not in _PREPOSITIONS
        # Only a full noun is counted: «1,5 ч.», «2,5 тыс.», «5,50 коп.» stay as written.
        if counted and (
            not _nouns(word) or _abbreviation_follows(m) or word.lower() in _NOT_COUNTED
        ):
            return m.group()
        if _second_of_a_pair(m, m["prep"]) or _pair_follows(m):
            return m.group()
        if re.match(r"\s*[₽$€£¥]", m.string[m.end() :]):
            return m.group()  # «5,5 ₽»: money its own pattern didn't take
        if word and any(p.normal_form in _CURRENCY_LEMMAS for p in _nouns(word)):
            return m.group()  # «21,50 рублей»
        case = _case_after(m["prep"], None)
        if case is None or _after_another_preposition(m):
            return m.group()
        oblique = case not in ("nomn", "accs")
        if whole == "1" and frac == "5":
            # «полтора процента», «полторы минуты», but «до полутора процентов».
            after = _noun(word) if word and word.lower() not in _PREPOSITIONS else None
            feminine = after is not None and after.normalized.tag.gender == "femn"
            words = ["полутора" if oblique else "полторы" if feminine else "полтора"]
            if m["percent"]:
                words.append(_inflect("процент", {case, "plur"}, "NOUN") if oblique else "процента")
            return _spoken(m["prep"], words)
        if len(frac) > 3:
            return m.group()
        part = {1: "десятая", 2: "сотая", 3: "тысячная"}[len(frac)]
        words = [*_cardinal(int(whole), case, "femn"), _fraction_word("целая", int(whole), case)]
        words += [*_cardinal(int(frac), case, "femn"), _fraction_word(part, int(frac), case)]
        if m["percent"]:
            words.append("процента")  # a fraction of a percent: «пяти десятых процента»
        return _spoken(m["prep"], words)

    pattern = (
        rf"{_PREP}{_BEFORE}(?P<whole>\d+),(?P<frac>\d+)(?!\s*%{_AFTER_PERCENT})(?P<percent>\s*%)?(?![\w,.]\d|\d)"
        r"(?![-–—−]\w)(?=\s+(?P<word>[^\W\d_]+))?"
    )
    return re.sub(pattern, spoken, text, flags=re.IGNORECASE)


def _fraction_word(word: str, n: int, case: str = "nomn") -> str:
    """A decimal's part read after a count: "одна целая", but "две целых", "пять сотых" —
    the genitive plural after any count but one. After a preposition it takes the case:
    "до двух целых", "к двум целым"."""
    one = n % 10 == 1 and n % 100 != 11
    if case in ("nomn", "accs"):
        if one:
            return _inflect(word, {"accs", "sing", "femn"}, "ADJF") if case == "accs" else word
        return _inflect(word, {"gent", "plur"}, "ADJF")
    return _inflect(word, {case, "sing", "femn"} if one else {case, "plur"}, "ADJF")


def _counted_noun(lemma: str, n: int, case: str) -> str:
    """A noun counted by `n`, in the number's case: "два рубля", "пять рублей", but "до двух
    рублей", "к двадцати одному рублю" — after a preposition it follows the number's case."""
    noun = next(p for p in _morph().parse(lemma) if "NOUN" in p.tag and p.tag.case == "nomn")
    if case in ("nomn", "accs"):
        return noun.make_agree_with_number(n).word
    number = "sing" if n % 10 == 1 and n % 100 != 11 else "plur"
    return noun.inflect({case, number}).word


def _percents(text: str) -> str:
    def spoken(m: re.Match[str]) -> str:
        if _too_long(m["n"]) or _is_code(m["n"]) or _second_of_a_pair(m, m["prep"]):
            return m.group()  # «05 %», «от 5 до 10 %»
        n = int(m["n"])
        case = _case_after(m["prep"], None)
        if case is None or _after_another_preposition(m):
            return m.group()
        return _spoken(m["prep"], [*_cardinal(n, case), _counted_noun("процент", n, case)])

    return re.sub(
        rf"{_PREP}{_BEFORE}(?P<n>\d+)\s*%(?!{_AFTER_PERCENT})", spoken, text, flags=re.IGNORECASE
    )


def _counted(text: str) -> str:
    """A number before a noun: in the noun's gender and the preposition's case."""

    def spoken(m: re.Match[str]) -> str:
        # "до" is a noun too (a note): a preposition after a number is the next number's.
        word = m["word"]
        nouns = [] if word.lower() in _NOT_COUNTED else _nouns(word)
        if not nouns or _is_code(m["n"]) or _too_long(m["n"]) or _abbreviation_follows(m):
            return m.group()
        if _second_of_a_pair(m, m["prep"]):
            return m.group()
        n = int(m["n"])
        one = n % 10 == 1 and n % 100 != 11
        nouns.sort(key=lambda p: "ms-f" in p.tag)  # a reading with one gender first
        # After a number ending in one the noun is singular: read its singular form.
        singulars = [p for p in nouns if p.tag.number == "sing"]
        noun = next((p for p in singulars if p.tag.case == "nomn"), None) if one else None
        noun = noun or (singulars[0] if one and singulars else nouns[0])
        if noun.tag.number == "sing" and noun.tag.case in ("datv", "ablt", "loct", "loc2"):
            return m.group()  # «на 2 этаже»: an ordinal as often as a count; not guessed
        if "ms-f" in noun.tag and n % 10 in (1, 2) and n % 100 not in (11, 12):
            return m.group()  # «1 судья»: «один» or «одна» can't be told
        if (m["prep"] or "").lower() == "по" and noun.tag.case in ("datv", "loct"):
            return m.group()  # «по 2 людям»: «по двум», not «по два»
        after_a_month = re.search(rf"(?:{_MONTHS})\s+$", m.string[: m.start()], re.IGNORECASE)
        if word.lower() in _YEAR_WORDS and after_a_month:
            return m.group()  # «3 мая 24 года»: a year, not a count
        if word.lower() in _YEAR_WORDS and not _count_of_years_agrees(n, word.lower(), m["prep"]):
            return m.group()  # «27 года», «в 90 годах»: a year or a decade, not a count
        no_genitive = not any(p.tag.case == "gent" for p in nouns)
        if (
            not one
            and noun.tag.number == "sing"
            and noun.tag.case in ("nomn", "accs")
            and no_genitive
        ):
            return m.group()  # «2 раздел»: an ordinal, not a count
        gender = noun.normalized.tag.gender or "masc"
        case = _case_after(m["prep"], noun.tag.case, distributive=True)
        if case is None or _after_another_preposition(m):
            return m.group()
        singular = noun.tag.number == "sing"
        if one and singular and not m["prep"] and noun.tag.case in ("gent", "accs"):
            case = noun.tag.case  # «Нет 1 книги» → «одной», «Купил 1 книгу» → «одну»
        people = all("anim" in p.tag for p in nouns if p.tag.case == "accs")
        if one and case == "accs" and gender == "masc" and people:
            case = "gent"  # «за 1 человека»: the accusative of a person is the genitive
        return _spoken(m["prep"], _cardinal(n, case, gender)) + m["space"]

    # The noun is looked at, not taken: a preposition there stays for the next number to find.
    pattern = rf"{_PREP}{_BEFORE}(?P<n>\d+)(?P<space>\s+)(?=(?P<word>[А-Яа-яЁё]+))"
    return re.sub(pattern, spoken, text, flags=re.IGNORECASE)


def _russian(text: str) -> str:
    if not re.search(r"\d", text):
        return text
    for step in _RUSSIAN_STEPS:
        text = step(text)
    return text


# In this order: digit groups joined first, and the specific patterns before a bare number
# before a noun, which would otherwise take their digits.
_RUSSIAN_STEPS = (
    _join_thousands,
    _times,
    _ranges,
    _dates,
    _years,
    _currency,
    _decimals,
    _percents,
    _counted,
)
_RULES: dict[str, Callable[[str], str]] = {"ru": _russian}
