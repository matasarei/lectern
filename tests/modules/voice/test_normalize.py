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
        ("Это 1,25 всего.", "Это одна целая двадцать пять сотых всего."),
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
        ("До 1,5 минуты.", "До полутора минуты."),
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
