"""What in a reply looks worked out (`numbers.worked_out`): the chat loop starts a calculation
for it (docs/agent.md, "Exact answers"). Both directions: what must start one, and what must
not. No sandbox and no model: it reads text only."""

from __future__ import annotations

import time
from datetime import date

import pytest

from lectern.agent.numbers import asks_to_work_out, numbers_in, worked_out


def _found(draft: str, asked: str, said: str = "") -> list[str]:
    return worked_out(draft, set(numbers_in(f"{asked} {said}")), asked, said)


@pytest.mark.parametrize(
    ("asked", "draft", "found"),
    [
        ("Add these: 1284.50, 377.25, 99.99 and 2410.30.", "That's 4172.03.", ["4172.03"]),
        (
            "Add these: 1284.50, 377.25, 99.99 and 2410.30.",
            "1284.50 + 377.25 + 99.99 + 2410.30 = 4172.04",
            ["4172.04"],
        ),
        ("A price went from 480 to 552. By what percentage?", "It rose by 15%.", ["15"]),
        ("What day of the week was 24 August 1991?", "It was a **Saturday**.", ["Saturday"]),
        ("Який день тижня був 24 серпня 1991?", "24 серпня 1991 року була субота.", ["субота"]),
        ("Скільки буде 23% від 3718,40 грн?", "Сума: 855,232 грн", ["855,232"]),
        ("Сколько раз встречается буква «е»?", "Буква «е» встречается 19 раз.", ["19"]),
        ("How many r's are in strawberry?", "There are 3 r's.", ["3"]),  # a count, however small
        ("What is the median of 13, 27, 8, 41, 19 and 33?", "The median is 20.5.", ["20.5"]),
    ],
)
def test_a_number_worked_out_from_the_question_is_found(asked, draft, found):
    assert _found(draft, asked) == found


def test_a_total_from_a_file_is_found_when_the_question_asks_for_one():
    memo = "Amounts: 250.00, 312.50, 750.75"
    asked = "What is the total of the amounts in payments.csv?"
    assert _found("It comes to 1,313.25.", asked, memo) == ["1,313.25"]


def test_what_a_file_read_gave_is_not_found():
    """On the 4B (job w89, tools set): "Summarise memo.md" was answered with the memo's
    "Thursday", and the calculation Lectern started was a script that printed the memo. A
    weekday or a number the file gave is given; a new one is found, and since the question
    asks for none, the model says whether it was worked out."""
    memo = "The printer is broken; a technician comes on Thursday."
    assert _found("A technician comes on Thursday.", "Summarise memo.md.", memo) == []
    outline = "#c2 1. Сторони #c3 2. Предмет #c5 5. Строк дії"
    asked = "What sections does the lease have?"
    assert _found('There is no section "4".', asked, outline) == ["4"]
    assert not asks_to_work_out(asked)


def test_a_weekday_a_file_gave_is_not_found():
    memo = "The meeting moved to Thursday."
    asked = "How many days until the meeting in memo.md, from Monday 4 January?"
    assert _found("It is on Thursday, in 3 days.", asked, memo) == ["3"]


@pytest.mark.parametrize(
    ("asked", "draft"),
    [
        # numbers the person gave, as written or in another notation
        ("Remind me: rent 250.00 UAH, due on the 10th.", "Rent: 250 UAH, due on the 10th."),
        ("Is 4 172,04 the total of my list?", "Yes, 4,172.04 is what you wrote."),
        # dates and times the person gave
        ("Meeting at 15:00 on 3 May, sum it up", "The meeting is at 15:00 on 3 May."),
        # list markers, names with numbers in them, ordinals, quoted code
        ("Plan my day, 3 things", "1. Work\n2. Gym\n3. Rest"),
        ("Compare 2 models", "Qwen3.5 and MP3, COVID-19 and x86."),
        ("What does `x = 2 + 2` print, 1 word?", "Nothing: `print(x)` would show `4`."),
    ],
)
def test_given_numbers_dates_names_and_lists_are_not_found(asked, draft):
    assert _found(draft, asked) == []


@pytest.mark.parametrize(
    ("asked", "draft"),
    [
        # plain talk: no number in the reply that nobody gave
        ("Hi!", "Hello! How can I help?"),
        ("Привіт!", "Привіт! Чим можу допомогти?"),
    ],
)
def test_general_knowledge_and_plain_talk_are_not_found(asked, draft):
    assert _found(draft, asked) == []


def test_a_weekday_the_person_named_is_not_found():
    asked = "Is 24 August 1991 a Saturday?"
    assert _found("Yes, 24 August 1991 was a Saturday.", asked) == []


@pytest.mark.parametrize(
    ("asked", "draft", "found"),
    [
        # a result between 1000 and 2199 is a number, not a year, without a year's context
        ("How many days are there in 4 years?", "There are 1461 days.", ["1461"]),
        ("What is 47 * 43?", "47 * 43 = 2011", ["2011"]),  # wrong: 2021
        ("Скільки буде 47 помножити на 43?", "Буде 2011.", ["2011"]),
        ("Сколько будет 1200 плюс 845?", "Получится 2045.", ["2045"]),
        # asked to work out, a time, a fraction, a date or a size is a result like any other
        ("What time is it 3 hours 47 minutes after 11:18?", "It will be 15:05.", ["15", "05"]),
        ("Котра година буде через 3 години 47 хвилин після 11:18?", "Буде 15:05.", ["15", "05"]),
        ("What is 0.75 as a fraction?", "0.75 is 3/4.", ["3", "4"]),
        ("What date is 90 days after 12 May 1998?", "It is 10 August 1998.", ["10"]),
        ("Какая дата будет через 90 дней после 12 мая 1998?", "Это 10 августа 1998.", ["10"]),
        ("How many MB are in 5 GB?", "That is 5120MB.", ["5120"]),
    ],
)
def test_a_result_that_looks_like_a_year_a_date_or_a_size_is_found(asked, draft, found):
    assert _found(draft, asked) == found


@pytest.mark.parametrize(
    ("asked", "draft", "found"),
    [
        # once the question has a number, a year, a date, a time or a word-glued number in the
        # reply counts like any other: whether it was worked out is the model's to say
        ("In 3 bullet points: why is Python 3 popular?", "It came out in 2008.", ["2008"]),
        ("In 2 sentences: the Peace of Westphalia?", "Signed 24 October 1648.", ["24", "1648"]),
        ("Що таке ISO 9001? Коротко.", "Стандарт 1987 року.", ["1987"]),
        ("В 2 словах: Вторая мировая?", "Война 1939–1945 годов.", ["1939", "1945"]),
        ("Compare 2 models", "The 4B is from the 21st century.", ["4", "21"]),
        # with no word asking for a number, results the old year and date patterns hid
        ("Hotel 3 nights at 350 EUR. What do I pay?", "You pay a total of 1050 EUR.", ["1050"]),
        ("I have 300 EUR and save 75 a month. When can I buy it?", "By 1200 EUR.", ["1200"]),
        ("Відкладаю 300 грн щомісяця. Коли назбираю?", "До 1500 грн за 5 місяців.", ["1500", "5"]),
        ("Ціна 300 грн за 4 штуки. Що в мене вийде?", "По 1200 грн.", ["1200"]),
        ("Маю 3 рахунки по 367 грн. Що з них вийде?", "Разом з 1100 грн.", ["1100"]),
        (
            "I leave at 9:15 and the trip takes 5 h 50 min. When do I arrive?",
            "At 14:05.",
            ["14"],
        ),  # fmt: skip
    ],
)
def test_once_there_is_something_to_work_out_from_every_number_counts(asked, draft, found):
    assert _found(draft, asked) == found


@pytest.mark.parametrize(
    "asked",
    [
        "Which country hosted the 2008 Olympics?",
        "What does MP3 mean?",
        "Хто виграв чемпіонат світу 2018 року?",
        "Кто победил на чемпионате мира 2018 года?",
        "In 3 bullet points: why is Python 3 popular?",
        "Що таке ISO 9001? Коротко.",
        "Hotel 3 nights at 350 EUR. What do I pay?",
    ],
)
def test_a_question_that_asks_for_no_number_isnt_explicit(asked):
    assert not asks_to_work_out(asked)


@pytest.mark.parametrize(
    "asked",
    [
        "Add these: 12.40, 7.15, 3.99",
        "What is the population standard deviation of 2, 4, 4, 4, 5, 5, 7, 9?",
        "Calculate the area of a 3 by 4 room.",
        "Work out 15 percent of 80.",
        "Додай 12,40 і 7,15.",
        "Обчисли середнє з 2, 4 і 9.",
        "Скільки днів до 1 травня?",
        "Сложи 12,40 и 7,15.",
        "Вычисли среднее 2, 4 и 9.",
        "Сколько будет 2 340 минус 297?",
        "What is 47 * 43?",
    ],
)
def test_a_plain_request_to_compute_is_explicit(asked):
    assert asks_to_work_out(asked)


@pytest.mark.parametrize(
    ("asked", "draft"),
    [
        # a year or a date in the question is a number like any other: the reply's new numbers
        # are found, and since the question asks for none, the model says if they were worked out
        ("When was the treaty of 1648 signed?", "It was signed on 24 October 1648."),
        ("What happened in 2001?", "In 2001, on September 11, ... and in 2002 ..."),
        ("Коли була подія 1991 року?", "24 серпня 1991 року, і далі 2004 рік."),
        ("Who won the 2018 FIFA World Cup?", "France won it, 4-2 against Croatia."),
        ("Give me 3-5 ideas for a cheap dinner", "1. Pasta, about 2 EUR a plate"),
        ("Що таке ISO 9001-2015?", "Стандарт, перша версія 1987 року."),
    ],
)
def test_a_question_with_a_year_a_date_or_a_range_leaves_it_to_the_model(asked, draft):
    assert _found(draft, asked) and not asks_to_work_out(asked)


@pytest.mark.parametrize(
    ("asked", "draft", "found"),
    [
        # amounts from 1000 to 2199 and dates in the question are numbers to work from
        ("Rent 1200, utilities 1500: what do I pay?", "You pay 2600.", ["2600"]),
        ("Add 1200 and 1500", "That is 2600.", ["2600"]),
        (
            "Born 17 September 1988. What will my age be on 3 March 2027?",
            "You will be 39.",
            ["39"],
        ),  # fmt: skip
        ("You pay what for 3 nights?", "You pay EUR1050.", ["1050"]),  # a currency's code
    ],
)
def test_amounts_and_dates_in_the_question_are_numbers_to_work_from(asked, draft, found):
    assert _found(draft, asked) == found


@pytest.mark.parametrize(
    "asked",
    [
        "Можеш порахувати слова в notes.md, їх 3?",
        "Можешь посчитать, сколько слов в 2 файлах?",
        "Можете обчислити 15 відсотків від 80?",
        "Could you calculate 12 by 7?",
        "What is 120 - 75?",
        "Born 17 September 1988. How old will I be on 3 March 2027?",
    ],
)
def test_infinitives_and_dates_make_a_request_explicit(asked):
    assert asks_to_work_out(asked)


@pytest.mark.parametrize(
    "asked",
    [
        "How long should I boil an egg?",  # an asking word, nothing to work from
        "Count the words in notes.md.",
        "Give me 3-5 ideas for a cheap dinner",  # a range, not a minus
        "Що таке ISO 9001-2015?",
        "Is it open 24/7?",
    ],
)
def test_an_asking_word_or_a_range_alone_leaves_a_way_out(asked):
    assert not asks_to_work_out(asked)


@pytest.mark.parametrize(
    "asked",
    [
        'How many letters are in "Mississippi"?',  # quoted
        "How many words are in this sentence: the cat sat on the mat",  # after a colon
        "Count the words:\n\nThe quick brown fox jumps over the lazy dog.",  # pasted below
        "Скільки слів у реченні «Мама мила раму»?",
        "Скільки пунктів у списку: хліб, молоко, сир",
        "Сколько пунктов в списке:\nхлеб\nмолоко\nсыр",
        "Посчитай буквы в слове «молоко».",
    ],
)
def test_a_text_given_to_count_in_is_something_to_work_from(asked):
    assert asks_to_work_out(asked)


@pytest.mark.parametrize(
    "asked",
    [
        "How many moons does Jupiter have?",
        "Quick question: how many moons does Jupiter have?",  # the colon comes before the ask
        "Скільки треба варити яйце?",
        "Сколько живут кошки?",
    ],
)
def test_an_asking_word_with_nothing_given_keeps_the_way_out(asked):
    assert not asks_to_work_out(asked)


@pytest.mark.parametrize(
    ("asked", "draft", "found"),
    [
        # a new number in any reply is found, whatever the question; when the question asks
        # for none, the model says whether it was worked out (a short call, no script)
        ("When did the Second World War end?", "The war ended in 1945.", ["1945"]),
        ("How tall is Mount Everest?", "Mount Everest is 8,849 m high.", ["8,849"]),
        ("Give me tips for sleeping well.", "3 tips: go to bed by 11, no coffee.", ["3", "11"]),
        # a count asked with no number and no asking word on the list: the old gate missed these
        ("Яка кількість слів у реченні «Мама мила раму»?", "Там 4 слова.", ["4"]),
        ("Какое количество букв в слове «молоко»?", "В нём 5 букв.", ["5"]),
        ("What is the length of the word 'Mississippi'?", "It has 11 letters.", ["11"]),
    ],
)
def test_any_new_number_in_a_reply_is_found(asked, draft, found):
    assert _found(draft, asked) == found


@pytest.mark.parametrize(
    "asked",
    [
        "Яка кількість слів у реченні «Мама мила раму»?",
        "Какое количество букв в слове «молоко»?",
        "What is the length of the word 'Mississippi'?",
        "What is 120-75?",
    ],
)
def test_length_and_count_nouns_and_what_is_a_number_are_explicit(asked):
    assert asks_to_work_out(asked)


def test_quotes_too_short_are_passed_over_for_the_next_pair():
    assert asks_to_work_out("Скільки разів літера «а» є у слові «абракадабра»?")
    assert asks_to_work_out('How many "s" are in "Mississippi"?')
    assert not asks_to_work_out("How many «а» «б» «в» are there?")


def test_todays_date_is_given_only_as_a_date():
    today = date(2027, 5, 20)
    assert worked_out("There are 20 words.", set(), "Count: a b", today=today) == ["20"]
    assert worked_out("There are 5 of them.", set(), "Count: a b", today=today) == ["5"]
    for written in ["20 May 2027", "May 20th", "20.05.2027", "2027-05-20", "20 травня", "20 мая"]:
        assert worked_out(f"Today is {written}.", set(), "What day is it?", today=today) == []
    assert worked_out("It is 2027.", set(), "Which year is it?", today=today) == []


@pytest.mark.parametrize(
    ("today", "draft", "found"),
    [
        # a word that only begins like the month's name is no date: its number counts
        (date(2027, 3, 5), "There are 5 marbles.", ["5"]),
        (date(2026, 12, 30), "You made 30 decisions.", ["30"]),
        (date(2027, 6, 5), "Там 5 червоних яблук.", ["5"]),
        # the month's name, a case form or an abbreviation next to today's day is the date
        (date(2027, 3, 5), "Today is 5 March, or 5 Mar.", []),
        (date(2026, 12, 30), "Сьогодні 30 грудня, у грудні.", []),
        (date(2027, 6, 5), "Сегодня 5 июня, 5 червня, June 5th, 5 Jun 2027.", []),
        (date(2027, 9, 5), "On 5 Sept and 5 вересня.", []),
    ],
)
def test_todays_date_is_known_by_whole_month_names(today, draft, found):
    assert worked_out(draft, set(), "Count: a b", today=today) == found


def test_long_runs_of_colons_blank_lines_and_quotes_take_no_time():
    """Each took a second or more at 20,000, growing with the square of the length."""
    started = time.perf_counter()
    for text in [":" * 100_000, "How many" + ": " * 100_000, "x" + "\n\n" * 100_000 + "1. a",
                 'How many ""' * 50_000, "How many «а»" * 50_000]:  # fmt: skip
        asks_to_work_out(text)
        worked_out(text, set(), text)
    assert time.perf_counter() - started < 5  # generous: well under a second here


def test_unclosed_quotes_are_read_in_one_scan():
    """20,000 unclosed quotes took a regex 1.5 s, holding up the server; 100,000 of each kind
    would have taken it minutes. One scan per kind reads them as fast as the text."""
    for quote in ["“", "«", "„"]:  # opening quotes that never close
        assert asks_to_work_out("How many " + f"{quote}x " * 100_000) is False
    for quote in ["```", '"', "'"]:  # each closes the one before: only how long it takes
        asks_to_work_out("How many " + f"{quote}x" * 100_000)
