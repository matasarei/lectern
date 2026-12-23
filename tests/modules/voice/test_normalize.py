"""Numbers written out before a voice reads them: in words, and for Russian in the case and
gender the sentence needs, since espeak-ng reads Russian digits only in the nominative."""

from __future__ import annotations

import pytest

from lectern.modules.voice.normalize import normalize


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        # Dates: the day an ordinal in the genitive, or in the case its preposition asks for.
        ("Срок оплаты до 15 июня.", "Срок оплаты до пятнадцатого июня."),
        (
            "Договор заканчивается 3 мая 2027 года.",
            "Договор заканчивается третьего мая две тысячи двадцать седьмого года.",
        ),
        ("Отчёт нужен к 3 мая.", "Отчёт нужен к третьему мая."),
        ("Встреча перенесена на 1 декабря.", "Встреча перенесена на первое декабря."),
        (
            "Это было 22 июня 1941 года.",
            "Это было двадцать второго июня тысяча девятьсот сорок первого года.",
        ),
        # Years.
        ("Закон принят в 2027 году.", "Закон принят в две тысячи двадцать седьмом году."),
        ("Отчёт за 2000 год готов.", "Отчёт за двухтысячный год готов."),
        # Money.
        (
            "Сумма составляет 1234 рубля 56 копеек.",
            "Сумма составляет тысяча двести тридцать четыре рубля пятьдесят шесть копеек.",
        ),
        ("Сумма: 1 234 рубля.", "Сумма: тысяча двести тридцать четыре рубля."),
        ("Цена 5 ₽.", "Цена пять рублей."),
        ("Цена 100 руб.", "Цена сто рублей."),
        ("Сдача 21 копейка.", "Сдача двадцать одна копейка."),
        ("Осталось 2 копейки.", "Осталось две копейки."),
        # A number before a noun: the noun's gender, the preposition's case.
        ("Пришло 15 участников.", "Пришло пятнадцать участников."),
        ("Ответы пришли из 15 участников.", "Ответы пришли из пятнадцати участников."),
        ("В комнате 2 двери.", "В комнате две двери."),
        ("Прошло 1 000 000 лет.", "Прошло миллион лет."),
        # Decimals and percentages.
        ("Рост на 1,5 %.", "Рост на полтора процента."),
        ("Ставка 7 % годовых.", "Ставка семь процентов годовых."),
        ("Коэффициент 2,75.", "Коэффициент две целых семьдесят пять сотых."),
        # Times.
        ("Позвоните в 21:30.", "Позвоните в двадцать один тридцать."),
        ("Начало в 9:05.", "Начало в девять ноль пять."),
        ("Начало в 9:00.", "Начало в девять ноль ноль."),
    ],
)
def test_russian_numbers_are_read_in_words_in_the_right_case(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "Привет, как дела?",
        "",
        # What it doesn't recognise is left for espeak as it is, never mangled.
        "Выплаты с 12-15 мая.",
        "Пункт №5 договора.",
        "Значение 1e6.",
        "Звоните +7 912 345-67-89.",
        "Версия v2.3 вышла.",
        "Число 42.",
    ],
)
def test_what_it_doesnt_recognise_is_left_as_it_is(text):
    assert normalize("ru", text) == text


@pytest.mark.parametrize("language", ["en", "uk", "de", "xx"])
def test_other_languages_are_left_as_they_are(language):
    text = "Срок до 15 июня, 1234 рубля."
    assert normalize(language, text) == text


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Итого 1 000,50 руб.", "Итого тысяча рублей пятьдесят копеек."),
        (
            "Итого 1234,56 ₽ к оплате.",
            "Итого тысяча двести тридцать четыре рубля пятьдесят шесть копеек к оплате.",
        ),
    ],
)
def test_rubles_with_kopecks_after_a_comma_are_read_as_both(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "Рост 6356088243948 % за год.",
        "Значение 98765432109876,5 у нас.",
        "Итого 99999999999999 руб.",
    ],
)
def test_a_number_too_large_to_read_is_left_as_digits(text):
    assert normalize("ru", text) == text


# --- findings from the review of 2026-11-16 ---------------------------------------------------


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Открыто с 9 до 18 часов.", "Открыто с девяти до восемнадцати часов."),
        ("Цена от 5 до 10 рублей.", "Цена от пяти до десяти рублей."),
    ],
)
def test_a_range_keeps_the_preposition_of_its_second_number(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize("text", ["Звоните 8 800 555 35 35.", "Звоните +380 50 123 45 67."])
def test_a_phone_number_keeps_its_spacing(text):
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Из 15 участников пришли все.", "Из пятнадцати участников пришли все."),
        ("До 15 участников.", "До пятнадцати участников."),
        ("От 5 % дохода.", "От пяти процентов дохода."),
    ],
)
def test_a_preposition_starting_the_sentence_still_counts(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        (
            "Это было в 2027 г. Потом всё.",
            "Это было в две тысячи двадцать седьмом году. Потом всё.",
        ),
        (
            "Это было 3 мая 2027 г. Потом всё.",
            "Это было третьего мая две тысячи двадцать седьмого года. Потом всё.",
        ),
        (
            "Это было в 2027 г., потом всё.",
            "Это было в две тысячи двадцать седьмом году, потом всё.",
        ),
        ("Это было в 2027 г. и потом.", "Это было в две тысячи двадцать седьмом году и потом."),
    ],
)
def test_the_full_stop_after_g_ends_the_sentence_too(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("До 1 % роста.", "До одного процента роста."),
        ("до 2 % роста", "до двух процентов роста"),
        ("к 21 % роста", "к двадцати одному проценту роста"),
        ("до 2 ₽", "до двух рублей"),
        ("от 21 коп.", "от двадцати одной копейки."),
        ("с 5 руб. до 7 руб.", "с пяти рублей до семи рублей."),
    ],
)
def test_the_noun_after_a_number_takes_the_prepositions_case_too(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("до 2,5 %", "до двух целых пяти десятых процента"),
        ("до 1,5 %", "до полутора процентов"),
        ("к 1,5 %", "к полутора процентам"),
        ("на 1,5 %", "на полтора процента"),
        ("до 0,5 %", "до нуля целых пяти десятых процента"),
        ("Это 1,25 метра.", "Это одна целая двадцать пять сотых метра."),
    ],
)
def test_a_decimal_takes_its_prepositions_case(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Купил 1 книгу.", "Купил одну книгу."),
        ("Осталась 1 дверь.", "Осталась одна дверь."),  # «дверь» could be either: nominative
        ("Нашёл 2 ошибки.", "Нашёл две ошибки."),
    ],
)
def test_a_number_before_an_accusative_noun_takes_the_accusative(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize("text", ["9" * 5000 + " рублей", "Рост " + "9" * 5000 + " %"])
def test_a_number_too_long_for_python_is_left_as_digits(text):
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("в 0000 году", "в 0000 году"),
        ("3 мая 0000 г.", "третьего мая 0000 г."),
        ("Агент 007 вернулся.", "Агент 007 вернулся."),
    ],
)
def test_year_zero_and_numbers_with_leading_zeros_are_left_as_digits(text, spoken):
    assert normalize("ru", text) == spoken


def test_a_minus_sign_keeps_its_number_as_written():
    assert normalize("ru", "Было −5 градусов.") == "Было −5 градусов."


def test_without_pymorphy3_the_module_still_imports_and_other_languages_pass(monkeypatch):
    # A broken install must cost the Russian numbers only, not the whole voice module.
    import importlib
    import sys

    from lectern.modules.voice import normalize as module

    monkeypatch.setitem(sys.modules, "pymorphy3", None)  # `import pymorphy3` now fails
    try:
        reloaded = importlib.reload(module)
        assert reloaded.normalize("en", "Due on 15 June.") == "Due on 15 June."
        with pytest.raises(ImportError):
            reloaded.normalize("ru", "до 15 июня")
    finally:
        monkeypatch.undo()
        importlib.reload(module)


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        # «г.» is grams as often as a year: a year only with a year-like value and evidence.
        ("Возьмите 250 г. сахара.", "Возьмите 250 г. сахара."),
        ("Добавьте 1500 г. муки.", "Добавьте 1500 г. муки."),
        ("До 1500 г. муки.", "До 1500 г. муки."),
        (
            "В 2024 г. выросли цены.",
            "В две тысячи двадцать четвёртом году выросли цены.",
        ),
        ("Это было в 1999 г.", "Это было в тысяча девятьсот девяносто девятом году."),
        # Money: kopecks in the number's case, and kopecks alone are not a rouble amount.
        (
            "Цена от 21,50 ₽.",
            "Цена от двадцати одного рубля пятидесяти копеек.",
        ),
        ("Итого 21,50 ₽.", "Итого двадцать один рубль пятьдесят копеек."),
        ("Сдача 5,05 ₽.", "Сдача пять рублей пять копеек."),
        ("Сдача 5,50 коп.", "Сдача 5,50 коп."),
        # A noun after one, in the case it stands in.
        ("Нет 1 книги.", "Нет одной книги."),
        ("Купил 1 книгу.", "Купил одну книгу."),
        ("Позвал за 1 человека.", "Позвал за одного человека."),
        ("Остался 1 стол.", "Остался один стол."),
        # A number before a singular noun in the dative, instrumental or prepositional is often
        # an ordinal («на втором этаже»): left as written.
        ("Лифт на 2 этаже.", "Лифт на 2 этаже."),
        ("Живёт на 1 этаже.", "Живёт на 1 этаже."),
        ("Читаю в 5 классе.", "Читаю в 5 классе."),
        # «полторы» before a feminine noun.
        ("Ждите 1,5 минуты.", "Ждите полторы минуты."),
        ("Ждите 1,5 часа.", "Ждите полтора часа."),
        ("До 1,5 минут.", "До полутора минут."),
        # Leading zeros make a code, not a count.
        ("Скидка 05 %.", "Скидка 05 %."),
        ("Номер 007 ₽.", "Номер 007 ₽."),
        ("Дата 05 мая.", "Дата пятого мая."),
        # A file name is not a date, and half of a range is not read alone.
        ("Откройте файл 5 мая.docx.", "Откройте файл 5 мая.docx."),
        ("Работаем с 12 - 15 часов.", "Работаем с 12 - 15 часов."),
        ("Работаем с 12 — 15 часов.", "Работаем с 12 — 15 часов."),
    ],
)
def test_the_reviewed_readings(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Детям от 3 до 5 лет.", "Детям от трёх до пяти лет."),
        ("Работаем с 9 до 18 часов.", "Работаем с девяти до восемнадцати часов."),
        ("Принимаем от 1 до 2 человек.", "Принимаем от одного до двух человек."),
    ],
)
def test_a_range_with_its_preposition_is_read_whole(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "Разогрейте 1 мин.",
        "Через 1 ч 20 мин.",
        "Нужно 2 кг картошки и 500 г сыра.",
        "Выпейте 1 ст. ложку.",
        "Скорость 60 км/ч.",
    ],
)
def test_a_unit_abbreviation_is_not_guessed_a_noun_to_count(text):
    # pymorphy3 guesses a gender for «мин» or «ч»: the digits are left rather than a wrong word.
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    "text",
    [
        "Занятие 1,5 ч.",
        "Груз 1,5 т.",
        "Площадь 1,5 кв. м.",
        "Заплатил 1 тыс. рублей.",
        "Заплатил 2,5 тыс. рублей.",
        "Файл 3 Гб, 12 стр., 6 мес.",
        "Взял 1,5 млн.",
        "Принято 3 обл. центра.",  # an unknown abbreviation: a full stop, then no new sentence
    ],
)
def test_a_number_before_an_abbreviation_is_left_as_written(text):
    # Whole or decimal: only a full noun the dictionary knows is counted.
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Купил 5 книг.", "Купил пять книг."),
        ("Прошло 1,5 часа. Потом тихо.", "Прошло полтора часа. Потом тихо."),
        ("Было 2 дня", "Было два дня"),
    ],
)
def test_a_full_stop_ending_the_sentence_after_a_noun_is_not_an_abbreviation(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Отпуск с 5 до 10 мая.", "Отпуск с пятого до десятого мая."),
        ("С 5 по 10 мая.", "С пятого по десятое мая."),
        ("С 1 по 31 декабря.", "С первого по тридцать первое декабря."),
        ("Открыто от 5 до 10 мая.", "Открыто от пятого до десятого мая."),
        ("Принимаем с 9 до 18 часов.", "Принимаем с девяти до восемнадцати часов."),
        ("Принимаем от 1 до 2 минут.", "Принимаем от одной до двух минут."),
        # Not a whole range the rules can read: every number of it stays as written.
        ("С 5 по 10 класс.", "С 5 по 10 класс."),
        ("С 9 до 18 ч.", "С 9 до 18 ч."),
        ("Цена от 5 до 10 ₽.", "Цена от 5 до 10 ₽."),
        ("Скидка от 5 до 10 %.", "Скидка от 5 до 10 %."),
        ("С 5 до 10.", "С 5 до 10."),
        ("Нужно 5 или 10 часов.", "Нужно 5 или 10 часов."),
        ("Нужно 5 и 10 штук.", "Нужно 5 и 10 штук."),
        ("С 5 по 40 мая.", "С 5 по 40 мая."),
        ("С 5 мая по 10 июня.", "С пятого мая по десятое июня."),
    ],
)
def test_a_range_is_read_whole_or_left_whole(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Работаем с 9:00 до 18:00.", "Работаем с 9:00 до 18:00."),
        ("Приходите после 18:30.", "Приходите после 18:30."),
        ("Приходите к 18:30.", "Приходите к 18:30."),
        ("Начало в 9:00.", "Начало в девять ноль ноль."),
        ("Начало 9:00.", "Начало девять ноль ноль."),
    ],
)
def test_a_time_after_a_preposition_is_read_only_where_the_nominative_is_right(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        # A decimal is half of a range just like a whole number.
        ("Цены от 1,5 до 2,5 тыс. ₽.", "Цены от 1,5 до 2,5 тыс. ₽."),
        ("Занятие 1,5–2,5 часа.", "Занятие 1,5–2,5 часа."),
        ("Раз в 1,5-кратном размере.", "Раз в 1,5-кратном размере."),
        # Two dates joined by a dash or a bare «по»: whole or not at all.
        ("Срок 5 мая – 10 июня.", "Срок 5 мая – 10 июня."),
        ("Срок с 5 мая по 10.", "Срок с 5 мая по 10."),
        ("Срок с 5 мая по 10 июня.", "Срок с пятого мая по десятое июня."),
        # A number that reads as an age, not a year, and a singular noun that can't be counted.
        ("Родился 3 мая 27 года.", "Родился третьего мая 27 года."),
        ("Ему 101 год.", "Ему сто один год."),
        ("Это было до 21 года.", "Это было до двадцати одного года."),
        (
            "Версия 2.0 вышла 5 мая 2025 года.",
            "Версия 2.0 вышла пятого мая две тысячи двадцать пятого года.",
        ),
        ("Родился 3 мая 21 года.", "Родился третьего мая 21 года."),
        ("Читаем 2 раздел.", "Читаем 2 раздел."),
        ("Это по 2 людям.", "Это по 2 людям."),
        ("Это по 5 рублей.", "Это по пять рублей."),
        # A word that is not Cyrillic text, or a compound unit, is no noun to count.
        ("Размер 1,5 px.", "Размер 1,5 px."),
        ("Размер 1,5 В.", "Размер 1,5 В."),
        ("Пульс 72 уд/мин.", "Пульс 72 уд/мин."),
        # A noun in common gender can't tell «один» from «одна».
        ("Позвал 1 коллегу.", "Позвал 1 коллегу."),
        ("Прочитал 1 главу.", "Прочитал одну главу."),
        ("Позвал 5 коллег.", "Позвал пять коллег."),
    ],
)
def test_the_second_review_readings(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "Это было в 90 годах.",
        "Это было в 20 году.",
        "Прошло 27 года.",
        "Платёж 5,5 ₽.",
        "Курс 1,5 $.",
        "Курс 2,5 €.",
        "Получил 21,50 рублей.",
        "Получил 2,5 доллара.",
        "Срок 5 мая 2027 года – 10 июня.",
        "Срок 5–10 мая 2027 года.",
        "Срок 5 и 10 мая 2027 года.",
        "Заплатил 5 тыс. 200 рублей.",
    ],
)
def test_what_could_be_read_wrongly_or_by_halves_keeps_its_digits(text):
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Ему 101 год.", "Ему сто один год."),
        ("Ей 21 год.", "Ей двадцать один год."),
        ("Прошло 2 года.", "Прошло два года."),
        ("Прошло 22 года.", "Прошло двадцать два года."),
        ("Прошло 27 лет.", "Прошло двадцать семь лет."),
        ("Детям от 3 до 5 лет.", "Детям от трёх до пяти лет."),
        ("Срок 5 мая 2027 года.", "Срок пятого мая две тысячи двадцать седьмого года."),
        ("Срок 3 мая и 10 июня.", "Срок третьего мая и десятого июня."),
    ],
)
def test_a_count_of_years_that_is_right_is_still_read(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        ("Было это перед 1 мая.", "Было это перед первым мая."),
        ("Было это о 1 мая.", "Было это о 1 мая."),
        ("Было это в 1 мая.", "Было это в 1 мая."),
        ("Так перед 2027 г. было.", "Так перед две тысячи двадцать седьмым годом было."),
        ("Так о 2027 г. было.", "Так о две тысячи двадцать седьмом году было."),
        (
            "С 2020 г. по 2027 г. было.",
            "С две тысячи двадцатого года по две тысячи двадцать седьмой год было.",
        ),
        ("Родился 3 мая 24 года.", "Родился третьего мая 24 года."),
        ("Родился с 1 мая 24 года.", "Родился с первого мая 24 года."),
        ("Ждали 12 мая 24 года.", "Ждали двенадцатого мая 24 года."),
        ("Живёт из-за 5 мая.", "Живёт из-за 5 мая."),
    ],
)
def test_the_reviewed_cases_take_their_prepositions_case_or_keep_their_digits(text, spoken):
    assert normalize("ru", text) == spoken


# Prepositions the dictionary knows (checked below), crossed with one example of each pattern.
_PREPOSITIONS_KNOWN = (
    "без",
    "безо",
    "близ",
    "в",
    "во",
    "вместо",
    "вне",
    "для",
    "до",
    "за",
    "из",
    "изо",
    "из-за",
    "из-под",
    "к",
    "ко",
    "кроме",
    "между",
    "меж",
    "на",
    "над",
    "надо",
    "о",
    "об",
    "обо",
    "от",
    "ото",
    "перед",
    "передо",
    "пред",
    "при",
    "про",
    "против",
    "ради",
    "с",
    "со",
    "сквозь",
    "среди",
    "у",
    "через",
    "чрез",
    "по",
    "под",
    "подо",
    "после",
    "около",
    "вокруг",
    "возле",
    "мимо",
    "вдоль",
    "внутри",
    "насчёт",
    "ввиду",
    "согласно",
    "благодаря",
    "вопреки",
    "посреди",
    "поверх",
    "подле",
    "спустя",
    "свыше",
    "касательно",
    "относительно",
    "помимо",
    "посредством",
    "вследствие",
    "вроде",
    "наподобие",
    "сверх",
    "напротив",
    "позади",
    "впереди",
    "сзади",
    "снаружи",
    "ниже",
    "выше",
)

_GENITIVE_DATES = ("до", "от", "из", "без", "для", "около", "после", "с", "со")
_GENITIVE_NUMBERS = (*_GENITIVE_DATES, "у", "кроме", "против", "вокруг", "возле", "среди",
                     "свыше", "вместо", "более", "менее")  # fmt: skip
_ACCUSATIVE_DATES = ("на", "за", "через", "про", "по")

# pattern → (text with {p}, {preposition: the whole reading}); a preposition not in a pattern's
# table must leave the text as it is.
_EXPECTED: dict[str, tuple[str, dict[str, str]]] = {
    "date": (
        "Так {p} 5 мая было.",
        {
            **dict.fromkeys(_GENITIVE_DATES, "Так {p} пятого мая было."),
            **dict.fromkeys(("к", "ко"), "Так {p} пятому мая было."),
            **dict.fromkeys(_ACCUSATIVE_DATES, "Так {p} пятое мая было."),
            "перед": "Так перед пятым мая было.",
        },
    ),
    "year": (
        "Так {p} 2027 г. было.",
        {
            **dict.fromkeys(_GENITIVE_DATES, "Так {p} две тысячи двадцать седьмого года было."),
            **dict.fromkeys(("к", "ко"), "Так {p} две тысячи двадцать седьмому году было."),
            **dict.fromkeys(
                ("в", "во", "о", "об", "обо", "при"),
                "Так {p} две тысячи двадцать седьмом году было.",
            ),
            **dict.fromkeys(_ACCUSATIVE_DATES, "Так {p} две тысячи двадцать седьмой год было."),
            "перед": "Так перед две тысячи двадцать седьмым годом было.",
        },
    ),
    "money": (
        "Так {p} 5 ₽ было.",
        {
            **dict.fromkeys(_GENITIVE_NUMBERS, "Так {p} пяти рублей было."),
            **dict.fromkeys(("к", "ко", "согласно", "благодаря"), "Так {p} пяти рублям было."),
            **dict.fromkeys(("о", "об", "обо", "при"), "Так {p} пяти рублях было."),
            **dict.fromkeys(("над", "перед", "между"), "Так {p} пятью рублями было."),
            **dict.fromkeys(("за", "через", "про", "по", "на", "в", "во", "сквозь"),
                            "Так {p} пять рублей было."),
        },
    ),
    "percent": (
        "Так {p} 5 % было.",
        {
            **dict.fromkeys(_GENITIVE_NUMBERS, "Так {p} пяти процентов было."),
            **dict.fromkeys(("к", "ко", "согласно", "благодаря"), "Так {p} пяти процентам было."),
            **dict.fromkeys(("о", "об", "обо", "при"), "Так {p} пяти процентах было."),
            **dict.fromkeys(("над", "перед", "между"), "Так {p} пятью процентами было."),
            **dict.fromkeys(("за", "через", "про", "на", "в", "во", "сквозь"),
                            "Так {p} пять процентов было."),
        },
    ),
    "decimal": (
        "Так {p} 2,5 метра было.",
        {
            **dict.fromkeys(_GENITIVE_NUMBERS, "Так {p} двух целых пяти десятых метра было."),
            **dict.fromkeys(("к", "ко", "согласно", "благодаря"),
                            "Так {p} двум целым пяти десятым метра было."),
            **dict.fromkeys(("о", "об", "обо", "при"),
                            "Так {p} двух целых пяти десятых метра было."),
            **dict.fromkeys(("над", "перед", "между"),
                            "Так {p} двумя целыми пятью десятыми метра было."),
            **dict.fromkeys(("за", "через", "про", "на", "в", "во", "сквозь"),
                            "Так {p} две целых пять десятых метра было."),
        },
    ),
    "noun": (
        "Так {p} 5 дней было.",
        {
            **dict.fromkeys(_GENITIVE_NUMBERS, "Так {p} пяти дней было."),
            **dict.fromkeys(("к", "ко", "согласно", "благодаря"), "Так {p} пяти дней было."),
            **dict.fromkeys(("о", "об", "обо", "при"), "Так {p} пяти дней было."),
            **dict.fromkeys(("над", "перед", "между"), "Так {p} пятью дней было."),
            **dict.fromkeys(("за", "через", "про", "по", "на", "в", "во", "сквозь"),
                            "Так {p} пять дней было."),
        },
    ),
    "time": (
        "Так {p} 9:00 было.",
        dict.fromkeys(("в", "во", "на"), "Так {p} девять ноль ноль было."),
    ),
}  # fmt: skip


def test_the_prepositions_crossed_are_ones_the_dictionary_knows():
    from lectern.modules.voice import normalize as module

    morph = module._morph()
    unknown = [
        p for p in _PREPOSITIONS_KNOWN
        if not any(x.tag.POS == "PREP" and x.is_known for x in morph.parse(p))
    ]  # fmt: skip
    assert unknown == []


@pytest.mark.parametrize("pattern", sorted(_EXPECTED))
def test_every_preposition_gives_its_pattern_the_expected_reading_or_leaves_the_digits(pattern):
    template, table = _EXPECTED[pattern]
    assert set(table) <= set(_PREPOSITIONS_KNOWN) | {"более", "менее"}, (
        "an expectation for no preposition"
    )
    wrong = {}
    for prep in [*_PREPOSITIONS_KNOWN, "более", "менее"]:
        text = template.format(p=prep)
        expected = table[prep].format(p=prep) if prep in table else text
        spoken = normalize("ru", text)
        if spoken != expected:
            wrong[prep] = (spoken, expected)
    assert wrong == {}


@pytest.mark.parametrize(
    "text",
    [
        # A decimal before a unit spelled like a preposition: seconds, copecks, a conventional unit.
        "Прошло 1,5 с.",
        "Прошло 2,5 с и всё.",
        "Весит 1,5 к.",
        "Стоит 1,5 у.е.",
        "Ток 2,5 в сети.",
        "Стоит 2,5 о.",
        # A real preposition after a decimal can't be told from the unit: the digits stay.
        "Выросло на 1,5 с начала года.",
        # The same words after a whole number were never read.
        "Прошло 5 с.",
        "Весит 5 к.",
        "Стоит 5 у.е.",
        "Ток 5 в.",
        "Стоит 5 о.",
    ],
)
def test_a_number_before_a_unit_spelled_like_a_preposition_keeps_its_digits(text):
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    "text",
    [
        # A percent sign with an ending or a suffix: the grammar of the whole word is unknown.
        "Нужен 5%-ный раствор.",
        "Нужен 5 %-ный раствор.",
        "Дали 10 %-ю скидку.",
        "Дали 10 %-я скидка.",
        "Дали 5%-го раствора.",
        "Нужен 1,5%-ный раствор.",
        "Дали 2,5 %-ю скидку.",
        # Other numbers with an ending or a hyphen were never read.
        "Нужен 5-процентный раствор.",
        "Это 3-й этап, 2-х человек, 90-е годы.",
    ],
)
def test_a_percent_sign_with_an_ending_keeps_its_digits(text):
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        # A percent before a dash or a range is still read.
        ("Рост 5% — это много.", "Рост пять процентов — это много."),
        ("Рост 5 % - это много.", "Рост пять процентов - это много."),
        ("Рост 5%.", "Рост пять процентов."),
        ("Прошло 1,5 часа.", "Прошло полтора часа."),
    ],
)
def test_a_percent_without_an_ending_is_still_read(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        # A dash with no hyphen's grammar after the percent sign: the percent is read.
        ("Рост 5%—это много.", "Рост пять процентов—это много."),
        ("Скидка 10%–это мало.", "Скидка десять процентов–это мало."),
    ],
)
def test_a_percent_before_a_dash_and_a_word_is_still_read(text, spoken):
    assert normalize("ru", text) == spoken


@pytest.mark.parametrize(
    "text",
    [
        # Only a hyphen attaches an ending, the non-breaking one (U+2011) and U+2010 included.
        "Нужен 5%\u2011ный раствор.",
        "Нужен 5%\u2010ный раствор.",
        "Нужен 1,5%\u2011ный раствор.",
    ],
)
def test_a_percent_with_a_non_breaking_hyphen_ending_keeps_its_digits(text):
    assert normalize("ru", text) == text


@pytest.mark.parametrize(
    "text",
    [
        # A percent range with a dash and no spaces would be half read: its digits stay.
        "Скидка 5%-30%.",
        "Скидка 5%–30%.",
        "Рост 1,5%-2%.",
        "Рост 1,5%–2%.",
        "Скидка 5 %-30 %.",
    ],
)
def test_a_percent_range_with_a_dash_keeps_its_digits(text):
    assert normalize("ru", text) == text
