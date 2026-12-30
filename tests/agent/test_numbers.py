"""What in a reply looks worked out (`numbers.worked_out`): the chat loop starts a calculation
for it (docs/agent.md, "Exact answers"). Both directions: what must start one, and what must
not. No sandbox and no model: it reads text only."""

from __future__ import annotations

import pytest

from lectern.agent.numbers import numbers_in, worked_out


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


def test_reading_a_file_alone_starts_nothing():
    """On the 4B (job w89, tools set): "Summarise memo.md" was answered with the memo's
    "Thursday", and "What sections does the lease have?" with "no section 4": a file read
    opened the gate, and the calculation Lectern started was a script that printed the
    memo. A question with nothing to work out from opens nothing, whatever was read."""
    memo = "The printer is broken; a technician comes on Thursday."
    assert _found("A technician comes on Thursday.", "Summarise memo.md.", memo) == []
    outline = "#c2 1. Сторони #c3 2. Предмет #c5 5. Строк дії"
    assert _found('There is no section "4".', "What sections does the lease have?", outline) == []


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
        # dates, times and years
        ("Meeting at 15:00 on 3 May, sum it up", "The meeting is at 15:00 on 3 May."),
        ("When was the treaty of 1648 signed?", "It was signed on 24 October 1648."),
        ("What happened in 2001?", "In 2001, on September 11, ... and in 2002 ..."),
        ("Коли була подія 1991 року?", "24 серпня 1991 року, і далі 2004 рік."),
        ("Summarise 01.03.2027 to 2027-03-31", "From 01.03.2027 to 31.03.2027, 2027-03-31."),
        # list markers, names with numbers in them, ordinals, quoted code
        ("Plan my day, 3 things", "1. Work\n2. Gym\n3. Rest"),
        ("Compare 2 models", "Qwen3.5 and the 4B, MP3, COVID-19, the 21st century."),
        ("What does `x = 2 + 2` print, 1 word?", "Nothing: `print(x)` would show `4`."),
    ],
)
def test_given_numbers_dates_names_and_lists_are_not_found(asked, draft):
    assert _found(draft, asked) == []


@pytest.mark.parametrize(
    ("asked", "draft"),
    [
        # general knowledge: nothing in the question to work a number out from
        ("When did the Second World War end?", "The war ended in 1945."),
        ("How tall is Mount Everest?", "Mount Everest is 8,849 m high."),
        ("What is the boiling point of water?", "Water boils at 100 °C at sea level."),
        ("Who won the 2018 FIFA World Cup?", "France won it, 4-2 against Croatia."),
        ("Когда закончилась Вторая мировая война?", "2 сентября 1945 года, через 6 лет."),
        # plain talk
        ("Give me tips for sleeping well.", "Here are 3 tips: go to bed by 11, no coffee."),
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
    ("asked", "draft"),
    [
        # a question with nothing to work out keeps years and dates as years and dates
        ("In 3 bullet points: why is Python 3 popular?", "Python 3 came out in 2008 (3.0)."),
        ("In 3 bullet points: why is Python 3 popular?", "Python 3 (2008) is popular."),
        ("In 2 sentences: what was the Peace of Westphalia?", "Signed 24 October 1648."),
        ("Що таке стандарт ISO 9001? Коротко.", "ISO 9001 — стандарт 1987 року."),
        ("В 2 словах: Вторая мировая?", "Война 1939–1945 годов."),
        ("A birthday message for my sister, 30 on 12 June.", "Happy 30th, 12 June!"),
    ],
)
def test_years_and_dates_by_their_context_are_not_found(asked, draft):
    assert _found(draft, asked) == []
