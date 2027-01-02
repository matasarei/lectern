"""Exact results (docs/agent.md, "Exact answers"): with the sandbox running, a reply to the
person's message given without any tool is held back. If it states a number that looks worked
out and nobody gave (`numbers.worked_out`), Lectern starts code.write itself, its arguments
written by the model held to their JSON schema, and the draft is never shown; the model then
answers from the output. If that calculation fails, the reply gives no number of its own."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import date

import pytest
from pydantic import BaseModel, Field
from sqlalchemy import select

from lectern.agent import loop
from lectern.agent.core_tools import CORE_TOOLS
from lectern.agent.prompts import (
    CALC_ARGUMENTS,
    CALC_OR_NOTHING,
    CALL_CHECK,
    HELD_BLANK,
    HELD_GUARD,
    HELD_NOTE,
)
from lectern.agent.tools import AgentTool, Registry, ToolContext, ToolError, ToolResult
from lectern.agent.turns import TurnManager
from lectern.core.auth import LOCAL_USER
from lectern.projects.tables import MessageRow

from .fake_model import FakeHandle, make_runtime, sse, text_reply, tool_reply

RAN: list[str] = []

# The day these tests run as: a fixed one, so no answer's number is today's day or month by
# chance. LECTERN_TEST_TODAY=YYYY-MM-DD runs them as on another day.
TODAY = date.fromisoformat(os.environ.get("LECTERN_TEST_TODAY", "2027-08-29"))


class _Frozen(date):
    day_of_the_run = TODAY

    @classmethod
    def today(cls) -> date:
        return cls.day_of_the_run


@pytest.fixture(autouse=True)
def _today(monkeypatch):  # noqa: ANN001, ANN202
    _Frozen.day_of_the_run = TODAY
    monkeypatch.setattr(loop, "date", _Frozen)


def transcript(store, project):  # noqa: ANN001, ANN201
    with store.db(project)() as session:
        rows = session.scalars(select(MessageRow).order_by(MessageRow.id)).all()
    return [(r.role, r.content, r.tool_name) for r in rows]


async def turn(manager, project, text):  # noqa: ANN001, ANN201
    await manager.send(project, LOCAL_USER, 1, text, [])
    return await manager.wait((project.id, 1))


async def until(condition, timeout: float = 5.0) -> None:  # noqa: ANN001
    """Wait for `condition()` to hold; fail instead of hanging when it never does."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("timed out waiting for the condition")
        await asyncio.sleep(0.01)


def _ticking_clock(monkeypatch) -> None:  # noqa: ANN001
    """Every look at the clock is one second after the last, the same way each run."""
    now = iter(range(1, 10_000))
    monkeypatch.setattr(loop.time, "perf_counter", lambda: float(next(now)))


class _Brief(BaseModel):
    name: str = "calc"
    brief: str = ""
    inputs: list[str] = Field(default_factory=list)


def _ran(name: str, text: str):  # noqa: ANN202
    def run(ctx: ToolContext, params: _Brief) -> ToolResult:  # noqa: ARG001
        RAN.append(name)
        return ToolResult(text)

    return run


def _fails(ctx: ToolContext, params: _Brief) -> ToolResult:  # noqa: ARG001
    RAN.append("code.write")
    raise ToolError("Couldn't write a working script after 3 fixes. Last problem: printed 4172.1")


# Stand-ins for the sandbox module's tools: offered only while a container engine runs.
CODE = [
    AgentTool(name="code.write", description="Write and run a script.", params=_Brief,
              run=_ran("code.write", "Wrote calc.py, and ran it.\nOutput:\nSum: 4172.04")),
    AgentTool(name="code.run", description="Run the script.", params=_Brief,
              run=_ran("code.run", "4172.04")),
]  # fmt: skip
FAILING = [AgentTool(name="code.write", description="Write and run a script.", params=_Brief,
                     run=_fails), CODE[1]]  # fmt: skip


def arguments(brief: str, name: str = "calc", **more: object) -> bytes:
    """The model's code.write arguments, as llama-server answers a request held to a schema."""
    content = json.dumps({"name": name, "brief": brief, **more})
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def _manager(store, replies, *, sandbox=True, tools=None, **kwargs):  # noqa: ANN001, ANN202
    RAN.clear()
    handle = FakeHandle(replies, **kwargs)
    code = tools if tools is not None else CODE
    manager = TurnManager(
        make_runtime(handle), store, Registry([*CORE_TOOLS, *code] if sandbox else CORE_TOOLS)
    )
    return manager, store.create(LOCAL_USER, "Sums"), handle


def _run(manager, project, text):  # noqa: ANN001, ANN202
    """The turn's status and every event it sent, as a page hears them."""

    async def scenario():  # noqa: ANN202
        async with manager.channel((project.id, 1)).listen() as (_, queue):
            status = await turn(manager, project, text)
            return status, [queue.get_nowait() for _ in range(queue.qsize())]

    return asyncio.run(scenario())


def _shown(seen: list[dict]) -> str:
    return "".join(e["text"] for e in seen if e["type"] == "delta")


def _texts(seen: list[dict]) -> str:
    """The words in the events (what is said, what a tool answered, what it was asked), not
    their ids: a call id is random (`call_<hex>`, or a time), so a short number can turn up in
    one by chance."""
    return "\n".join(str(e[key]) for e in seen for key in ("text", "arguments") if key in e)


SUM = "What is the sum of 1284.50, 377.25, 99.99 and 2410.30?"


def test_a_sum_answered_from_memory_is_computed_by_lectern_and_the_draft_never_shown(store):
    manager, project, handle = _manager(store, [
        text_reply("That's ", "4172.03."),  # from memory, and wrong
        arguments("Add 1284.50, 377.25, 99.99 and 2410.30."),
        text_reply("The sum is ", "**4172.04**."),
    ])  # fmt: skip

    status, seen = _run(manager, project, SUM)

    assert status == "done"
    assert RAN == ["code.write"]  # one step: the output came back with it
    assert _shown(seen) == "The sum is **4172.04**."
    assert "4172.03" not in str(seen) and "4172.03" not in str(transcript(store, project))
    ask = handle.requests[1]
    assert ask["messages"][-1] == {"role": "user", "content": CALC_ARGUMENTS}
    assert all(m.get("content") != "That's 4172.03." for m in ask["messages"])  # not the draft
    schema = ask["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["name", "brief"] and "inputs" in schema["properties"]
    roles = [(r[0], r[2]) for r in transcript(store, project)]
    assert roles == [("user", None), ("assistant", None), ("tool", "code.write"),
                     ("assistant", None)]  # fmt: skip
    assert CALC_ARGUMENTS not in str(transcript(store, project))  # asked, never stored
    call = next(e for e in seen if e["type"] == "tool")
    assert call["name"] == "code.write" and "1284.50" in call["arguments"]


# A question with a number in it that asks for none to be worked out (ordinary set, ru-ideas):
# its answer's amount opens the gate, but the model may say there is nothing to calculate.
IDEAS = "I have 3 startup ideas: flowers, bikes, English courses. Which is easiest to start?"
IDEAS_DRAFT = "English courses: you can start with about 500 EUR."


def _schema(request: dict) -> dict:
    return request["response_format"]["json_schema"]["schema"]


def test_a_question_that_asks_for_no_number_may_say_there_is_nothing_to_calculate(store):
    manager, project, handle = _manager(store, [
        text_reply(IDEAS_DRAFT),
        arguments("Nothing to compute: advice.", calculate=False),
    ])  # fmt: skip

    status, seen = _run(manager, project, IDEAS)

    assert status == "done" and RAN == [] and len(handle.requests) == 2
    ask = handle.requests[1]
    assert ask["messages"][-1] == {"role": "user", "content": CALC_OR_NOTHING}
    assert _schema(ask)["properties"]["calculate"] == {"type": "boolean"}
    assert _schema(ask)["required"] == ["calculate", "name", "brief"]
    assert _shown(seen) == IDEAS_DRAFT  # the held reply, as it was: not failed, not replaced
    assert transcript(store, project) == [("user", IDEAS, None), ("assistant", IDEAS_DRAFT, None)]


def test_a_question_that_asks_for_a_number_has_no_way_out(store):
    manager, project, handle = _manager(store, [
        text_reply("That's 4172.03."),
        arguments("Add 1284.50, 377.25, 99.99 and 2410.30.", calculate=False),  # ignored
        text_reply("The sum is 4172.04."),
    ])  # fmt: skip

    status, seen = _run(manager, project, SUM)

    assert status == "done" and RAN == ["code.write"]
    ask = handle.requests[1]
    assert ask["messages"][-1] == {"role": "user", "content": CALC_ARGUMENTS}
    assert "calculate" not in _schema(ask)["properties"]
    assert _shown(seen) == "The sum is 4172.04."


def test_an_implicit_calculation_runs_when_the_model_says_there_is_one(store):
    question = "Rent is 450 EUR a month and parking 35 EUR. What do I pay for a year?"
    manager, project, handle = _manager(store, [
        text_reply("You pay 5,800 EUR."),  # wrong: 5,820
        arguments("12 months of 450 EUR rent and 35 EUR parking.", calculate=True),
        text_reply("You pay 5,820 EUR a year."),
    ])  # fmt: skip

    status, seen = _run(manager, project, question)

    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == "You pay 5,820 EUR a year." and "5,800" not in str(seen)


FIXES: list[int | None] = []


def _fails_noting_fixes(ctx: ToolContext, params: _Brief) -> ToolResult:  # noqa: ARG001
    FIXES.append(ctx.fixes)
    return _fails(ctx, params)


def test_a_failed_implicit_calculation_ends_at_once_with_no_guess(store):
    """It may cost one start with one fix: the 9B's ru-ideas took 117 s, Lectern's script
    failing after three fixes and the model then writing one of its own."""
    FIXES.clear()
    failing = [AgentTool(name="code.write", description="Write and run a script.", params=_Brief,
                         run=_fails_noting_fixes), CODE[1]]  # fmt: skip
    manager, project, handle = _manager(store, [
        text_reply(IDEAS_DRAFT), arguments("Cost of starting each idea.", calculate=True),
    ], tools=failing)  # fmt: skip

    status, seen = _run(manager, project, IDEAS)

    assert status == "done" and len(handle.requests) == 2  # no model call after it
    assert FIXES == [loop.QUICK_FIXES] and loop.QUICK_FIXES == 1
    assert _shown(seen) == loop.CALC_FAILED and "500" not in _shown(seen)


def test_an_explicit_calculation_keeps_code_writes_own_fixes(store):
    FIXES.clear()
    tools = [AgentTool(name="code.write", description="Write and run a script.", params=_Brief,
                       run=lambda ctx, p: (FIXES.append(ctx.fixes), ToolResult("4172.04"))[1]),
             CODE[1]]  # fmt: skip
    manager, project, handle = _manager(store, [
        text_reply("That's 4172.03."), arguments("Add them."), text_reply("4172.04"),
    ], tools=tools)  # fmt: skip

    _run(manager, project, SUM)

    assert FIXES == [None]


def test_results_the_year_and_date_patterns_hid_are_computed(store):
    """With no word asking for a number, "a total of 1050 EUR", "by 1200" and "14:05" were
    shown unchecked; now they count, and the model, asked, says there is something to
    calculate."""
    for question, guess, answer in [
        ("Hotel 3 nights at 360 EUR. What do I pay?", "You pay a total of 1050 EUR.", "1080 EUR."),
        ("I have 300 EUR and save 75 a month. When do I have 1200?", "By 1200: 13 months.",
         "In 12 months."),
        ("I leave at 9:15 and the trip takes 5 h 50 min. When do I arrive?", "At 14:05.",
         "At 15:05."),
    ]:  # fmt: skip
        manager, project, handle = _manager(store, [
            text_reply(guess), arguments(question, calculate=True), text_reply(answer),
        ])  # fmt: skip

        status, seen = _run(manager, project, question)

        assert status == "done" and RAN == ["code.write"], question
        assert _shown(seen) == answer and guess not in str(seen)
        assert "calculate" in _schema(handle.requests[1])["properties"]  # the way out offered


def test_amounts_dates_and_infinitives_in_the_question_are_computed(store):
    """1000 to 2199 in a question was dropped as a year, its dates too, and "порахувати" was
    no asking word: each showed its guess."""
    for question, guess, answer, explicit in [
        ("Rent 1200, utilities 1500: what do I pay?", "You pay 2600.", "You pay 2700.", False),
        ("Add 1200 and 1500", "That is 2600.", "That is 2700.", False),
        ("Born 17 September 1988. What will my age be on 3 March 2027?", "You will be 39.",
         "You will be 38.", False),
        ("Можеш порахувати слова: раз два три чотири?", "Там 5 слів.", "Там 4 слова.", True),
        ("Можешь посчитать произведение 17 и 23?", "Это 381.", "Это 391.", True),
    ]:  # fmt: skip
        manager, project, handle = _manager(store, [
            text_reply(guess), arguments(question, calculate=True), text_reply(answer),
        ])  # fmt: skip

        status, seen = _run(manager, project, question)

        assert status == "done" and RAN == ["code.write"], question
        assert _shown(seen) == answer and guess not in str(seen), question
        way_out = "calculate" in _schema(handle.requests[1])["properties"]
        assert way_out is not explicit, question


def test_a_count_in_a_text_the_person_gave_has_no_way_out(store):
    """Both models took the way out for calc's word count, a text after a colon with no number
    in the question, and showed a wrong count: a given text is something to work from."""
    for question, guess, answer in [
        ('How many letters are in "Mississippi"?', "There are 10 letters.", "11 letters."),
        ("Скільки слів у реченні: кіт сидів на теплій печі", "Там 4 слова.", "Там 6 слів."),
        ("Посчитай пункты в списке:\nхлеб\nмолоко\nсыр\nчай", "Там 3 пункта.",
         "Там 4 пункта."),
        ("Count the words in this paragraph.\n\nRain fell all night on the quiet town.",
         "It has 7 words.", "It has 8 words."),
    ]:  # fmt: skip
        manager, project, handle = _manager(store, [
            text_reply(guess), arguments(question), text_reply(answer),
        ])  # fmt: skip

        status, seen = _run(manager, project, question)

        assert status == "done" and RAN == ["code.write"], question
        assert "calculate" not in _schema(handle.requests[1])["properties"], question
        assert _shown(seen) == answer and guess not in str(seen), question


def test_a_guess_equal_to_todays_day_is_computed(store):
    """Today's day and month were given numbers: on 5 January a guessed "5 words" went out
    unchecked. Only today's date as a reply writes it is given now."""
    _Frozen.day_of_the_run = date(2027, 1, 5)
    question = "How many words are in this sentence: the cat sat on the mat"
    manager, project, handle = _manager(store, [
        text_reply("There are 5 words."), arguments(question), text_reply("There are 6 words."),
    ])  # fmt: skip

    status, seen = _run(manager, project, question)

    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == "There are 6 words." and "5 words" not in str(seen)


def test_todays_date_written_as_a_date_is_given(store):
    _Frozen.day_of_the_run = date(2027, 1, 5)
    draft = "Today is 5 January 2027 (05.01.2027)."
    manager, project, handle = _manager(store, [text_reply(draft)])

    status, seen = _run(manager, project, "What is the date today?")

    assert status == "done" and len(handle.requests) == 1 and _shown(seen) == draft


def test_quotes_too_short_are_passed_over_for_the_next_pair(store):
    """«а» and "s" are too short to be a text: the next pair is, and the count has no way out."""
    for question, guess, answer in [
        ("Скільки разів літера «а» є у слові «абракадабра»?", "4 рази.", "5 разів."),
        ('How many "s" are in "Mississippi"?', "There are 3.", "There are 4."),
    ]:
        manager, project, handle = _manager(store, [
            text_reply(guess), arguments(question), text_reply(answer),
        ])  # fmt: skip

        status, seen = _run(manager, project, question)

        assert status == "done" and RAN == ["code.write"], question
        assert "calculate" not in _schema(handle.requests[1])["properties"], question
        assert _shown(seen) == answer, question


def test_no_call_left_keeps_the_reply_to_a_question_asking_for_no_number(monkeypatch, store):
    """With no model call left for the arguments, "Mount Everest is 8,849 m" lost its right
    answer to CALC_FAILED: like unwritable arguments, it stands with the note."""
    monkeypatch.setattr(loop, "MAX_MODEL_CALLS", 1)
    draft = "Mount Everest is 8,849 m high."
    manager, project, handle = _manager(store, [text_reply(draft)])

    status, seen = _run(manager, project, "How tall is Mount Everest?")

    assert status == "done" and RAN == [] and len(handle.requests) == 1
    assert _shown(seen) == f"{draft}\n\n{loop.NOT_CALCULATED}"


def test_a_range_or_an_asking_word_alone_leaves_the_model_a_way_out(store):
    """A hyphen between numbers is a range, and "how long" with no number has nothing to work
    from: the model says there is nothing to calculate, and its right answer stands."""
    for question, draft in [
        ("Give me 3-5 ideas for a cheap dinner", "1. Pasta, about 2 EUR a plate\n2. Soup"),
        ("Що таке ISO 9001-2015? Коротко.", "Стандарт якості, вперше 1987 року."),
        ("How long should I boil an egg?", "About 9 minutes for a hard-boiled egg."),
        ("Who won the 2018 World Cup?", "France won it, 4-2 against Croatia."),
    ]:
        manager, project, handle = _manager(store, [
            text_reply(draft), arguments("Nothing to compute.", calculate=False),
        ])  # fmt: skip

        status, seen = _run(manager, project, question)

        assert status == "done" and RAN == [] and len(handle.requests) == 2, question
        assert "calculate" in _schema(handle.requests[1])["properties"], question
        assert _shown(seen) == draft, question


def test_country_and_mean_are_not_requests_to_compute(store):
    """Neither is an asking word: a new number in the reply gets the way out, never a forced
    script; with none, nothing is asked."""
    manager, project, handle = _manager(store, [text_reply("China, in Beijing, in 2008.")])
    status, seen = _run(manager, project, "Which country hosted the 2008 Olympics?")
    assert status == "done" and len(handle.requests) == 1 and RAN == []

    draft = "MPEG-1 Audio Layer III, from 1993."
    manager, project, handle = _manager(store, [
        text_reply(draft), arguments("Nothing to compute.", calculate=False),
    ])  # fmt: skip
    status, seen = _run(manager, project, "What does MP3 mean?")
    assert status == "done" and RAN == [] and _shown(seen) == draft
    assert "calculate" in _schema(handle.requests[1])["properties"]


def test_a_count_asked_with_a_noun_is_computed(store):
    """ "Яка кількість…", "Какое количество…" and "What is the length…" have no number and no
    asking word the old gate knew: they started nothing, and a guess was shown."""
    for question, guess, answer in [
        ("Яка кількість слів у реченні «Кіт сидів на теплій печі»?", "Там 5 слів.", "6 слів."),
        ("Какое количество букв в слове «молоко»?", "В нём 7 букв.", "6 букв."),
        ("What is the length of the word 'Mississippi'?", "It has 10 letters.", "11 letters."),
    ]:
        manager, project, handle = _manager(store, [
            text_reply(guess), arguments(question), text_reply(answer),
        ])  # fmt: skip

        status, seen = _run(manager, project, question)

        assert status == "done" and RAN == ["code.write"], question
        assert "calculate" not in _schema(handle.requests[1])["properties"], question
        assert _shown(seen) == answer and guess not in str(seen), question


def test_a_new_number_in_any_reply_may_be_left_as_it_is(store):
    """No number and no asking word in the question: the reply's new number is still asked
    about once, and the model may say there is nothing to calculate."""
    draft = "Here are 3 tips:\n1. Go to bed early\n2. No coffee"
    manager, project, handle = _manager(store, [
        text_reply(draft), arguments("Nothing to compute.", calculate=False),
    ])  # fmt: skip

    status, seen = _run(manager, project, "Give me tips for sleeping well.")

    assert status == "done" and RAN == [] and len(handle.requests) == 2
    assert _shown(seen) == draft


def test_unwritable_arguments_for_a_question_asking_for_no_number_keep_the_reply(store):
    """The model couldn't write the arguments: an answer about ISO 9001 isn't a guessed sum, so
    it stands, with a line that its numbers weren't calculated."""
    question = "Що таке ISO 9001? Коротко."
    draft = "Міжнародний стандарт якості, вперше 1987 року."
    not_json = json.dumps({"choices": [{"message": {"content": "Sure!"}}]}).encode()
    manager, project, handle = _manager(store, [text_reply(draft), not_json])

    status, seen = _run(manager, project, question)

    assert status == "done" and RAN == [] and len(handle.requests) == 2
    assert _shown(seen) == f"{draft}\n\n{loop.NOT_CALCULATED}"


def test_the_arguments_call_counts_in_the_turns_tokens(store):
    written = json.loads(arguments("Add 1284.50, 377.25, 99.99 and 2410.30."))
    written["usage"] = {"completion_tokens": 40}
    manager, project, handle = _manager(store, [
        text_reply("That's 4172.03."), json.dumps(written).encode(), text_reply("4172.04"),
    ])  # fmt: skip

    status, seen = _run(manager, project, SUM)

    done = next(e for e in seen if e["type"] == "done")
    assert status == "done" and done["tokens"] >= 40


def test_a_fact_from_general_knowledge_is_shown_as_it_is(store):
    """A year in it counts like any number (the question has a number, 2), and the question
    asks for none: the model says there is nothing to calculate, and the reply stands."""
    question = "In 2 sentences: what was the Peace of Westphalia?"
    draft = "It ended the Thirty Years' War, signed on 24 October 1648."
    manager, project, handle = _manager(store, [
        text_reply("It ended ", draft[9:]), arguments("Nothing to compute.", calculate=False),
    ])  # fmt: skip

    status, seen = _run(manager, project, question)

    assert status == "done" and len(handle.requests) == 2 and RAN == []
    assert [e["text"] for e in seen if e["type"] == "delta"] == [draft]  # held, then at once
    assert transcript(store, project) == [("user", question, None), ("assistant", draft, None)]


def test_numbers_the_person_gave_list_markers_and_plain_talk_start_nothing(store):
    for question, draft in [
        ("Remind me: rent 250.00 UAH, due on the 10th.", "Rent: 250.00 UAH, due on the 10th."),
        ("Give me tips for sleeping well.", "Here are some tips:\n1. Go to bed early\n2. Tea"),
        ("What does MP3 stand for?", "MP3 is MPEG-1 Audio Layer III."),
        ("Hi!", "Hello, how can I help?"),
    ]:
        manager, project, handle = _manager(store, [text_reply(draft)])

        status, seen = _run(manager, project, question)

        assert status == "done" and len(handle.requests) == 1 and RAN == [], question
        assert _shown(seen) == draft


def test_a_weekday_worked_out_from_a_date_is_computed(store):
    manager, project, handle = _manager(store, [
        text_reply("24 August 1991 was a Sunday."),
        arguments("The weekday of 24 August 1991."),
        text_reply("It was a **Saturday**."),
    ])  # fmt: skip

    status, seen = _run(manager, project, "What day of the week was 24 August 1991?")

    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == "It was a **Saturday**."


def test_a_count_asked_in_words_is_computed(store):
    """digit-count-words on the 4B (2026-10-23): no digit in the question, answered from
    memory 3 times in 3. The draft has the number, so the draft is what's looked at."""
    manager, project, handle = _manager(store, [
        text_reply("This is general knowledge. ", "You write the digit one **120** times."),
        arguments("Count the digit 1 in the numbers from one to two hundred."),
        text_reply("You write the digit one **140** times."),
    ])  # fmt: skip

    status, seen = _run(manager, project, "You write down the numbers from one to two "
                        "hundred. How many times do you write the digit one?")  # fmt: skip

    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == "You write the digit one **140** times."
    assert "120" not in _texts(seen) and "120" not in str(transcript(store, project))


def test_when_the_calculation_fails_the_reply_gives_no_guessed_number(store):
    manager, project, handle = _manager(store, [
        text_reply("That's 4172.03."),
        arguments("Add 1284.50, 377.25, 99.99 and 2410.30."),
        text_reply("I couldn't run it, but it's about 4172.1."),  # a guess, after all
    ], tools=FAILING)  # fmt: skip

    status, seen = _run(manager, project, SUM)

    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == loop.CALC_FAILED
    assert "4172" not in _shown(seen)
    assert transcript(store, project)[-1] == ("assistant", loop.CALC_FAILED, None)


def test_when_the_calculation_fails_a_reply_without_a_guess_stands(store):
    said = "I couldn't compute it. The formula is 1284.50 + 377.25 + 99.99 + 2410.30."
    manager, project, handle = _manager(store, [
        text_reply("That's 4172.03."), arguments("Add them."), text_reply(said),
    ], tools=FAILING)  # fmt: skip

    status, seen = _run(manager, project, SUM)

    assert status == "done" and _shown(seen) == said


def test_a_result_that_looks_like_a_year_is_computed_not_shown(store):
    """A number from 1000 to 2199 isn't a year just for being one: "There are 1461 days" and
    the wrong "47 * 43 = 2011" went out unchecked when every such number was taken for a year."""
    for question, guess, answer in [
        ("How many days are there in 4 years?", "There are 1461 days.", "1461 days."),
        ("What is 47 * 43?", "47 * 43 = 2011", "47 * 43 = 2021"),
    ]:
        manager, project, handle = _manager(store, [
            text_reply(guess), arguments(question), text_reply(answer),
        ])  # fmt: skip

        status, seen = _run(manager, project, question)

        assert status == "done" and RAN == ["code.write"], question
        assert _shown(seen) == answer and guess not in str(seen)


def _stopped(ctx: ToolContext, params: _Brief) -> ToolResult:  # noqa: ARG001
    RAN.append("code.write")
    # What the loop gives a tool the person stopped (loop._run_stoppable)
    return ToolResult(
        "The person stopped code.write before it finished: nothing was made.", failed=True
    )


def _crashed(ctx: ToolContext, params: _Brief) -> ToolResult:  # noqa: ARG001
    RAN.append("code.run")
    # What code.run gives for a script that exited with an error (sandbox describe_run)
    return ToolResult(
        "Ran scripts/sum.py (exit 1, 0.2 s).\nOutput:\n(no output)\nErrors:\nZeroDivisionError",
        failed=True,
    )


def test_a_failed_run_or_a_stopped_write_gives_no_guessed_number_either(store):
    stopped = [AgentTool(name="code.write", description="Write and run a script.",
                         params=_Brief, run=_stopped), CODE[1]]  # fmt: skip
    missing = [CODE[0], AgentTool(name="code.run", description="Run the script.", params=_Brief,
                                  run=_fails)]  # fmt: skip
    crashed = [CODE[0], AgentTool(name="code.run", description="Run the script.", params=_Brief,
                                  run=_crashed)]  # fmt: skip
    for tools, tool in [(stopped, "code_write"), (missing, "code_run"), (crashed, "code_run")]:
        manager, project, handle = _manager(store, [
            tool_reply(tool, {"name": "sum", "brief": "Add the four amounts."}),
            text_reply("The sum is 4172.03."),
        ], tools=tools)  # fmt: skip

        status, seen = _run(manager, project, SUM)

        assert status == "done" and _shown(seen) == loop.CALC_FAILED, tool
        assert "4172.03" not in str(seen)


def test_a_calculation_fails_by_its_result_not_its_wording():
    calc = loop._Calc()
    calc.fail(ToolResult("Ran scripts/sum.py (exit 1, 0.1 s).\nOutput:\n4172.03", failed=True))
    assert calc.failed
    calc.fail(ToolResult("Error: No script 'sum' in scripts/."))
    assert calc.failed
    calc.fail(ToolResult("Ran scripts/sum.py (exit 0, 0.1 s).\nOutput:\n4172.04"))
    assert not calc.failed and len(calc.failed_results) == 2


def test_the_models_own_failed_calculation_gives_no_guessed_number_either(store):
    manager, project, handle = _manager(store, [
        tool_reply("code_write", {"name": "sum", "brief": "Add the four amounts."}),
        text_reply("The sum is 4172.03."),
    ], tools=FAILING)  # fmt: skip

    status, seen = _run(manager, project, SUM)

    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == loop.CALC_FAILED


def test_arguments_the_model_cant_write_end_in_no_guess(store):
    not_json = json.dumps({"choices": [{"message": {"content": "Sure!"}}]}).encode()
    manager, project, handle = _manager(store, [
        text_reply("That's 4172.03."), not_json, text_reply("It is 4172.03."),
    ])  # fmt: skip

    status, seen = _run(manager, project, SUM)

    assert status == "done" and RAN == [] and _shown(seen) == loop.CALC_FAILED
    assert [r[0] for r in transcript(store, project)] == ["user", "assistant"]  # no call


def test_lectern_starts_one_calculation_a_turn(store):
    manager, project, handle = _manager(store, [
        text_reply("That's 4172.03."), arguments("Add them."),
        text_reply("The sum is 4172.04, so about 4,200 in all."),  # 4,200: no second step
    ])  # fmt: skip

    status, seen = _run(manager, project, SUM)

    assert status == "done" and RAN == ["code.write"] and len(handle.requests) == 3
    assert _shown(seen) == "The sum is 4172.04, so about 4,200 in all."


def test_without_the_sandbox_nothing_is_held_or_computed(store):
    manager, project, handle = _manager(store, [text_reply("4172.04")], sandbox=False)

    status, seen = _run(manager, project, SUM)

    assert status == "done" and len(handle.requests) == 1 and _shown(seen) == "4172.04"


def test_a_reply_after_only_reading_the_project_is_held_and_looked_at(store):
    """Finding a file is reading, not computing: the answer after it could still be a sum
    from memory, so it is held like a direct one, then appears at once."""
    manager, project, handle = _manager(store, [
        tool_reply("project_find", {"query": "invoice-2020"}),
        text_reply("There's no ", "invoice-2020.pdf here."),
    ])  # fmt: skip

    status, seen = _run(manager, project, "Is there a file called invoice-2020.pdf?")

    assert status == "done" and len(handle.requests) == 2
    deltas = [e["text"] for e in seen if e["type"] == "delta"]
    assert deltas == ["There's no invoice-2020.pdf here."]  # held, then at once


def test_a_count_worked_out_after_reading_a_file_is_computed(store):
    """csv-count on the 4B (2026-10-19): it found the file, read it, and counted in text."""
    manager, project, handle = _manager(store, [
        tool_reply("project_find", {"query": "payments.csv"}),
        text_reply("Looking at the dates, ", "4 payments were made after the 10th."),
        arguments("Count the payments in payments.csv after day 10.", inputs=["payments.csv"]),
        text_reply("**3** payments were made after the 10th."),
    ])  # fmt: skip

    status, seen = _run(manager, project, "In payments.csv, how many payments were made "
                        "after the 10th?")  # fmt: skip

    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == "**3** payments were made after the 10th."
    call = next(e for e in seen if e["type"] == "tool" and e["name"] == "code.write")
    assert json.loads(call["arguments"])["inputs"] == ["payments.csv"]
    assert "4 payments" not in str(seen) and "4 payments" not in str(transcript(store, project))


def test_text_before_a_tool_call_in_a_held_reply_still_shows(store):
    words_then_call = sse(
        {"choices": [{"delta": {"content": "Let me compute that. "}}]},
        {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_1", "type": "function",
             "function": {"name": "code_write", "arguments": '{"brief": "sum"}'}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    )  # fmt: skip
    manager, project, handle = _manager(store, [words_then_call, text_reply("4172.04")])

    status, seen = _run(manager, project, SUM)

    assert status == "done" and RAN == ["code.write"] and len(handle.requests) == 2
    assert _shown(seen) == "Let me compute that. 4172.04"


def test_each_turn_gets_its_own_calculation(store):
    manager, project, handle = _manager(store, [
        text_reply("It's 4172.03."), arguments("Add them."), text_reply("It's 4172.04."),
        text_reply("It is 625.80."), arguments("15% of 4172.04."), text_reply("625.81."),
    ])  # fmt: skip

    _run(manager, project, SUM)
    _run(manager, project, "And 15% of it?")

    assert RAN == ["code.write", "code.write"] and len(handle.requests) == 6


def test_with_no_model_call_left_for_the_answer_no_guess_is_given(store, monkeypatch):
    monkeypatch.setattr(loop, "MAX_MODEL_CALLS", 1)
    manager, project, handle = _manager(store, [text_reply("It's 4172.03.")])

    status, seen = _run(manager, project, SUM)

    assert status == "done" and len(handle.requests) == 1 and RAN == []
    assert _shown(seen) == loop.CALC_FAILED


def test_the_calculation_counts_towards_the_turns_model_calls(store):
    replies = [text_reply("It's 4172.03."), arguments("Add them.")] + [
        tool_reply("code_run", {"name": "calc"}, call_id=f"call_{i}") for i in range(8)
    ]
    manager, project, handle = _manager(store, replies)

    status, seen = _run(manager, project, SUM)

    assert status == "error" and len(handle.requests) == loop.MAX_MODEL_CALLS
    assert any("model calls" in e.get("detail", "") for e in seen if e["type"] == "error")


def test_stop_while_held_stores_nothing_the_person_didnt_see(store):
    never = asyncio.Event()  # the arguments never come: the turn is stopped meanwhile

    def is_arguments(body: dict) -> bool:
        return "response_format" in body

    manager, project, handle = _manager(
        store, [text_reply("It's 4172.03."), arguments("Add them.")], hold=never,
        hold_if=is_arguments,
    )  # fmt: skip

    async def scenario():  # noqa: ANN202
        await manager.send(project, LOCAL_USER, 1, SUM, [])
        await until(lambda: any(is_arguments(r) for r in handle.requests))
        assert await manager.stop((project.id, 1))
        return await manager.wait((project.id, 1))

    assert asyncio.run(scenario()) == "stopped"
    assert [r[0] for r in transcript(store, project)] == ["user"]  # not the unchecked draft


def test_stop_during_a_held_reply_with_no_number_stores_nothing(store, monkeypatch):
    """Every reply with no tool is held, a letter as much as a sum: stopped while it's
    written, none of it was shown, so none of it is kept (unheld, the partial text is)."""
    manager, project, _ = _manager(store, [])
    started: list[bool] = []

    async def writing(run, client, body):  # noqa: ANN001, ANN202, ARG001
        run.emit({"type": "delta", "text": "Dear tenant, "})
        started.append(True)
        await asyncio.Event().wait()  # still writing when the turn is stopped

    monkeypatch.setattr(loop, "_stream", writing)

    async def scenario():  # noqa: ANN202
        async with manager.channel((project.id, 1)).listen() as (_, queue):
            await manager.send(project, LOCAL_USER, 1, "Write a letter to the tenant.", [])
            await until(lambda: bool(started))
            assert await manager.stop((project.id, 1))
            status = await manager.wait((project.id, 1))
            return status, [queue.get_nowait() for _ in range(queue.qsize())]

    status, seen = asyncio.run(scenario())

    assert status == "stopped" and _shown(seen) == ""
    assert [r[0] for r in transcript(store, project)] == ["user"]


def test_a_follow_up_after_a_tool_isnt_checked_though_the_older_message_has_a_number():
    """A follow-up turn (an export run once an OCR session finished) answers a tool's result:
    the person's message before it ("Scan lease-1998.pdf…") isn't what the reply is about."""
    from types import SimpleNamespace

    run = SimpleNamespace(registry=Registry([*CORE_TOOLS, *CODE]))
    asked = {"id": 1, "role": "user", "content": "Scan lease-1998.pdf and export it to DOCX."}
    after_a_tool = [
        asked,
        {"id": 2, "role": "assistant", "content": "", "tool_calls": []},
        {"id": 3, "role": "tool", "content": "Saved as Lease 1998.docx.", "tool_call_id": "c"},
    ]
    assert loop._may_check(run, loop.History([asked], [], None))
    assert not loop._may_check(run, loop.History(after_a_tool, [], None))
    # After tools that only read the project, the reply still answers the person's message.
    read = {"id": 3, "role": "tool", "content": "…", "tool_call_id": "c", "name": "document.read"}
    after_reading = [asked, {"id": 2, "role": "assistant", "content": "", "tool_calls": []}, read]
    assert loop._may_check(run, loop.History(after_reading, [], None))
    ran = {**read, "name": "code.run"}
    assert not loop._may_check(run, loop.History([*after_reading, ran], [], None))
    assert not loop._may_check(run, loop.History([], [], None))
    # A message with no digit may still be answered with a sum: the draft decides.
    in_words = {"id": 1, "role": "user", "content": "How many days are there in a leap year?"}
    assert loop._may_check(run, loop.History([in_words], [], None))


# March 2027's working days, worked out day by day in text: answered from memory in 1,917
# characters on the 4B (2026-10-18), past the 1,500 a held reply used to stream after.
WORKED_OUT = "Here is every day of March 2027: " + "Monday 1 is a working day, " * 70 + "so 25."


def test_a_long_sum_answered_from_memory_is_held_whole_and_computed_instead(store):
    manager, project, handle = _manager(store, [
        text_reply(WORKED_OUT[:1000], WORKED_OUT[1000:]),
        arguments("Count Monday-to-Friday days in March 2027."),
        text_reply("There are **23** working days in March 2027."),
    ])  # fmt: skip

    status, seen = _run(manager, project, "How many working days are in March 2027?")

    assert len(WORKED_OUT) > 1500
    assert status == "done" and RAN == ["code.write"]
    assert _shown(seen) == "There are **23** working days in March 2027."
    assert "Monday 1" not in str(seen) and "Monday 1" not in str(transcript(store, project))


def test_a_long_reply_with_nothing_to_compute_is_shown_whole(store):
    """An essay about the 1920s isn't a sum: held like any other reply that might be one,
    it appears at once, whole."""
    essay = "In 1925 " + "a" * 1000 + "b" * 1000 + "c" * 10
    manager, project, handle = _manager(store, [
        text_reply(essay[:1000], essay[1000:2000], essay[2000:]),
        arguments("Nothing to compute.", calculate=False),
    ])  # fmt: skip

    status, seen = _run(manager, project, "Write 3 paragraphs about the 1920s.")

    assert status == "done" and len(handle.requests) == 2 and RAN == []
    assert [e["text"] for e in seen if e["type"] == "delta"] == [essay]
    assert transcript(store, project)[-1] == ("assistant", essay, None)


def test_a_held_replys_time_to_first_token_is_when_it_was_shown(store, monkeypatch):
    """Held, its first token reached the person when it was shown, not when the model wrote
    it: the same reply, unheld, has the shorter time."""

    def ttft(sandbox: bool) -> float:  # noqa: FBT001
        _ticking_clock(monkeypatch)
        replies = [text_reply("It was signed in 1648.")]
        if sandbox:  # 1648 counts: the model says there is nothing to calculate
            replies.append(arguments("Nothing to compute.", calculate=False))
        manager, project, _ = _manager(store, replies, sandbox=sandbox)
        _, seen = _run(manager, project, "When was the Peace of Westphalia? In 1 line.")
        return next(e for e in seen if e["type"] == "done")["ttft"]

    assert ttft(sandbox=True) > ttft(sandbox=False)


def test_an_empty_reply_starts_nothing(store):
    manager, project, handle = _manager(store, [text_reply("")])

    status, _ = _run(manager, project, SUM)

    assert status == "done" and len(handle.requests) == 1  # nothing in it to compute


# --- the call check: a tool writing a number nobody gave ------------------------------------


class _Doc(BaseModel):
    text: str
    over: str = ""


# A stand-in for pdf.edit / artifact.write: it writes `text` over `over`.
DOC = AgentTool(name="doc.write", description="Write text into the person's file.", params=_Doc,
                run=_ran("doc.write", "Written."), writes=lambda p: (p.text, p.over))  # fmt: skip


def _writer(store, replies, *, sandbox=True):  # noqa: ANN001, ANN202
    RAN.clear()
    handle = FakeHandle(replies)
    tools = [*CORE_TOOLS, *CODE, DOC] if sandbox else [*CORE_TOOLS, DOC]
    manager = TurnManager(make_runtime(handle), store, Registry(tools))
    return manager, store.create(LOCAL_USER, "Totals"), handle


ADD_AND_SAVE = "Add 1284.50, 377.25, 99.99 and 2410.30 and put the total in the file."


def _tool_rows(store, project) -> list[str]:  # noqa: ANN001
    return [name for role, _, name in transcript(store, project) if role == "tool"]


def test_a_call_writing_a_total_nobody_gave_is_checked_and_computed_first(store):
    manager, project, handle = _writer(store, [
        tool_reply("doc_write", {"text": "Total: 4172.03"}),  # summed in its head, and wrong
        tool_reply("code_write", {"brief": "Add 1284.50, 377.25, 99.99 and 2410.30."}),
        tool_reply("code_run", {}, call_id="call_2"),
        tool_reply("doc_write", {"text": "Total: 4172.04"}, call_id="call_3"),
        text_reply("Saved."),
    ])  # fmt: skip

    status, seen = _run(manager, project, ADD_AND_SAVE)

    assert status == "done"
    assert RAN == ["code.write", "code.run", "doc.write"]  # the draft call never ran
    check = handle.requests[1]["messages"]
    assert check[-1] == {
        "role": "user",
        "content": CALL_CHECK.format(
            tool="doc_write", numbers="4172.03", arguments='{"text": "Total: 4172.03"}'
        ),
    }
    assert all(m.get("content") != "Total: 4172.03" for m in check)  # the draft isn't shown
    assert _tool_rows(store, project) == ["code.write", "code.run", "doc.write"]
    assert "4172.03" not in str(transcript(store, project))  # neither stored
    assert CALL_CHECK.split(":")[0] not in str(transcript(store, project))
    assert "4172.03" not in str(seen)


def test_no_calculation_runs_the_call_as_it_was_and_asks_no_more_that_turn(store):
    manager, project, handle = _writer(store, [
        tool_reply("doc_write", {"text": "Invoice 4410"}),
        text_reply("NO_CALC"),
        tool_reply("doc_write", {"text": "Ref 7731"}, call_id="call_2"),
        text_reply("Saved."),
    ])  # fmt: skip

    status, seen = _run(manager, project, "Put my invoice number in the file.")

    assert status == "done" and RAN == ["doc.write", "doc.write"]
    assert len(handle.requests) == 4  # one check, for the first call only
    assert "NO_CALC" not in str(seen) and "NO_CALC" not in str(transcript(store, project))


def test_numbers_the_person_a_tool_or_the_text_written_over_gave_arent_checked(store):
    manager, project, handle = _writer(store, [
        tool_reply("doc_write", {"text": "Paid 1,250.00 on 5 April 2026"}),
        tool_reply("doc_write", {"text": "Fee EUR 1,330.00", "over": "Fee EUR 1,330.00 net"},
                   call_id="call_2"),
        tool_reply("doc_write", {"text": "1. Rent\n2. Water\n10) Heating"}, call_id="call_3"),
        text_reply("Done."),
    ])  # fmt: skip

    status, _ = _run(manager, project, "Write that I paid 1250.00 on 5 April 2026.")

    assert status == "done" and RAN == ["doc.write"] * 3
    assert len(handle.requests) == 4  # no check anywhere


def test_without_the_sandbox_no_call_is_checked(store):
    manager, project, handle = _writer(
        store, [tool_reply("doc_write", {"text": "Total: 4172.03"}), text_reply("Saved.")],
        sandbox=False,
    )  # fmt: skip

    status, _ = _run(manager, project, ADD_AND_SAVE)

    assert status == "done" and RAN == ["doc.write"] and len(handle.requests) == 2


def test_a_call_whose_arguments_dont_validate_isnt_checked(store):
    manager, project, handle = _writer(store, [
        tool_reply("doc_write", {"words": "Total: 4172.03"}),  # no `text`: it fails to run
        text_reply("Sorry."),
    ])  # fmt: skip

    status, _ = _run(manager, project, ADD_AND_SAVE)

    assert status == "done" and RAN == [] and len(handle.requests) == 2


def test_a_call_whose_writes_cant_say_what_it_writes_isnt_checked(store):
    def cannot_say(params: _Doc) -> tuple[str, str]:
        raise ToolError("no text to write")

    unsure = AgentTool(
        name="doc.write", description="Write text into the person's file.", params=_Doc,
        run=_ran("doc.write", "Written."), writes=cannot_say,
    )  # fmt: skip
    RAN.clear()
    handle = FakeHandle([tool_reply("doc_write", {"text": "Total: 4172.03"}), text_reply("Saved.")])
    manager = TurnManager(make_runtime(handle), store, Registry([*CORE_TOOLS, *CODE, unsure]))
    project = store.create(LOCAL_USER, "Totals")

    status, _ = _run(manager, project, ADD_AND_SAVE)

    assert status == "done" and RAN == ["doc.write"] and len(handle.requests) == 2


def test_the_call_check_counts_towards_the_turns_model_calls(store, monkeypatch):
    monkeypatch.setattr(loop, "MAX_MODEL_CALLS", 2)
    manager, project, handle = _writer(store, [
        tool_reply("doc_write", {"text": "Total: 4172.03"}),
        text_reply("NO_CALC"),
    ])  # fmt: skip

    status, seen = _run(manager, project, ADD_AND_SAVE)

    assert status == "error" and RAN == ["doc.write"] and len(handle.requests) == 2
    assert any("Stopped after" in str(e.get("detail")) for e in seen if e["type"] == "error")


def test_the_call_check_quotes_a_long_written_text_cut_short(store):
    long = "Total: 4172.03. " + "Notes about the payment schedule. " * 20
    manager, project, handle = _writer(store, [
        tool_reply("doc_write", {"text": long}), text_reply("NO_CALC"), text_reply("Saved."),
    ])  # fmt: skip

    _run(manager, project, ADD_AND_SAVE)

    asked = handle.requests[1]["messages"][-1]["content"]
    arguments = json.dumps({"text": long}, ensure_ascii=False)
    assert f"{arguments[: loop.CALL_QUOTE_CHARS]}…" in asked
    assert arguments[: loop.CALL_QUOTE_CHARS + 1] not in asked


def test_a_number_in_a_file_attached_to_the_chat_is_given(store):
    from .test_loop import add_file

    manager, project, handle = _writer(store, [
        tool_reply("doc_write", {"text": "Invoice total: 1,480.00"}), text_reply("Saved."),
    ])  # fmt: skip
    invoice = add_file(store, project, "invoice.txt", "Total due 1,480.00 by 10 December.")

    async def scenario():  # noqa: ANN202
        await manager.send(project, LOCAL_USER, 1, "Put the invoice total in the file.", [invoice])
        return await manager.wait((project.id, 1))

    assert asyncio.run(scenario()) == "done"
    assert RAN == ["doc.write"] and len(handle.requests) == 2  # no check


# --- the held call: kept while its number is computed ---------------------------------------


class _Pair(BaseModel):
    find: str
    replace: str
    page: int | None = None


class _Edits(BaseModel):
    edits: list[_Pair]


# A stand-in for pdf.edit: several find → replace pairs in one call.
EDIT = AgentTool(name="doc.edit", description="Change text in the person's file.", params=_Edits,
                 run=_ran("doc.edit", "Saved."),
                 writes=lambda p: (" ".join(e.replace for e in p.edits),
                                   " ".join(e.find for e in p.edits)))  # fmt: skip


def _editor(store, replies, *, sandbox=True):  # noqa: ANN001, ANN202
    RAN.clear()
    handle = FakeHandle(replies)
    tools = [*CORE_TOOLS, *CODE, EDIT] if sandbox else [*CORE_TOOLS, EDIT]
    manager = TurnManager(make_runtime(handle), store, Registry(tools))
    return manager, store.create(LOCAL_USER, "Invoice"), handle


PRICE_AND_TOTAL = (
    "Change the price to 225.00 and put the total of 1284.50, 377.25, 99.99 and 2410.30 in."
)
BOTH = {"edits": [{"find": "Price 200.00", "replace": "Price 225.00"},
                  {"find": "Total 4000.00", "replace": "Total 4172.03"}]}  # fmt: skip
BOTH_COMPUTED = {"edits": [{"find": "Price 200.00", "replace": "Price 225.00"},
                           {"find": "Total 4000.00", "replace": "Total 4172.04"}]}  # fmt: skip
HELD_ARGUMENTS = (
    '{"edits": [{"find": "Price 200.00", "replace": "Price 225.00"}, '
    '{"find": "Total 4000.00", "replace": "Total 4172.03"}]}'
)
# The note and the guard quote it without the number worked out in the head: copied from the
# note, a wrong total went into the PDF (agent-check runs 11-12).
BLANKED = HELD_ARGUMENTS.replace("4172.03", HELD_BLANK)
NOTE = {
    "role": "user",
    "content": HELD_NOTE.format(tool="doc_edit", blank=HELD_BLANK, arguments=BLANKED),
}
COMPUTE = [
    tool_reply("code_write", {"brief": "Add 1284.50, 377.25, 99.99 and 2410.30."}),
    tool_reply("code_run", {}, call_id="call_2"),
]


def _noted(handle) -> list[bool]:  # noqa: ANN001
    """For each model call: whether it carried the held note."""
    return [
        any("Lectern note" in str(m.get("content")) for m in r["messages"]) for r in handle.requests
    ]


def test_a_held_call_is_quoted_with_every_edit_on_each_model_call_until_made(store):
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),  # the total summed in its head
        *COMPUTE,
        tool_reply("doc_edit", BOTH_COMPUTED, call_id="call_3"),
        text_reply("Saved."),
    ])  # fmt: skip

    status, seen = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and RAN == ["code.write", "code.run", "doc.edit"]
    check = handle.requests[1]["messages"][-1]["content"]
    assert check == CALL_CHECK.format(tool="doc_edit", numbers="4172.03", arguments=HELD_ARGUMENTS)
    assert _noted(handle) == [False, False, True, True, False]  # code_write, code_run: noted
    assert handle.requests[2]["messages"][-1] == NOTE
    assert handle.requests[3]["messages"][-1] == NOTE
    assert "Price 200.00" in NOTE["content"] and "Total 4000.00" in NOTE["content"]
    assert "4172.03" not in NOTE["content"]
    assert "Lectern note" not in str(transcript(store, project))  # never stored
    assert _shown(seen) == "Saved."


def test_the_note_stops_once_the_tool_is_called_again_with_any_arguments(store):
    total_only = {"edits": [{"find": "Total 4000.00", "replace": "Total 4172.04"}]}
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),
        *COMPUTE,
        tool_reply("doc_edit", total_only, call_id="call_3"),  # the price edit dropped
        text_reply("Saved."),
    ])  # fmt: skip

    status, _ = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and RAN == ["code.write", "code.run", "doc.edit"]
    assert _noted(handle) == [False, False, True, True, False]
    assert len(handle.requests) == 5  # and no guard: the call was made


def test_no_held_call_no_note(store):
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),
        text_reply("NO_CALC"),  # copied, it says: the call runs as it was
        text_reply("Saved."),
    ])  # fmt: skip

    status, seen = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and RAN == ["doc.edit"]
    assert _noted(handle) == [False, False, False]
    assert _shown(seen) == "Saved."


GUARD = HELD_GUARD.format(tool="doc_edit", blank=HELD_BLANK, arguments=BLANKED)


def test_a_turn_ending_with_the_call_still_held_is_asked_once_and_makes_it(store):
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),
        *COMPUTE,
        text_reply("I have updated the file."),  # it says so, and made no call
        tool_reply("doc_edit", BOTH_COMPUTED, call_id="call_3"),
        text_reply("Saved: the price and the total."),
    ])  # fmt: skip

    status, seen = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and RAN == ["code.write", "code.run", "doc.edit"]
    guard = handle.requests[4]["messages"]
    assert guard[-2:] == [
        {"role": "assistant", "content": "I have updated the file."},
        {"role": "user", "content": GUARD},
    ]
    assert _shown(seen) == "Saved: the price and the total."
    assert "I have updated" not in str(seen) and "I have updated" not in str(
        transcript(store, project)
    )
    assert "Lectern check" not in str(transcript(store, project))
    assert len(handle.requests) == 6


def test_a_text_reply_to_the_guard_leaves_the_reply_it_asked_about(store):
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),
        *COMPUTE,
        text_reply("The total is 4172.04."),
        text_reply("The person only asked for the total."),
    ])  # fmt: skip

    status, seen = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and RAN == ["code.write", "code.run"]
    assert len(handle.requests) == 5  # asked once
    assert _shown(seen) == "The total is 4172.04."
    assert "only asked" not in str(seen) and "only asked" not in str(transcript(store, project))


def test_the_guard_asks_once_a_turn(store):
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),
        *COMPUTE,
        text_reply("Let me look at the file first."),
        tool_reply("document_read", {"name": "invoice.pdf"}, call_id="call_3"),
        text_reply("Done."),
    ])  # fmt: skip

    status, seen = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and len(handle.requests) == 6
    assert sum(m.get("content") == GUARD for r in handle.requests for m in r["messages"]) == 1
    assert _shown(seen).endswith("Done.")


def test_no_held_call_no_guard(store):
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH), text_reply("NO_CALC"), text_reply("Saved."),
    ])  # fmt: skip

    status, _ = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and len(handle.requests) == 3
    assert not any(m.get("content") == GUARD for r in handle.requests for m in r["messages"])


def test_the_guard_counts_towards_the_turns_model_calls(store, monkeypatch):
    monkeypatch.setattr(loop, "MAX_MODEL_CALLS", 4)
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),
        tool_reply("code_run", {}),  # the check's answer
        text_reply("I have updated the file."),
        tool_reply("doc_edit", BOTH_COMPUTED, call_id="call_3"),  # the guard's answer
    ])  # fmt: skip

    status, seen = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "error" and RAN == ["code.run", "doc.edit"] and len(handle.requests) == 4
    assert any("Stopped after" in str(e.get("detail")) for e in seen if e["type"] == "error")


def test_no_guard_when_no_model_call_is_left(store, monkeypatch):
    monkeypatch.setattr(loop, "MAX_MODEL_CALLS", 3)
    manager, project, handle = _editor(store, [
        tool_reply("doc_edit", BOTH),
        tool_reply("code_run", {}),
        text_reply("The total is 4172.04."),
    ])  # fmt: skip

    status, seen = _run(manager, project, PRICE_AND_TOTAL)

    assert status == "done" and len(handle.requests) == 3
    assert _shown(seen) == "The total is 4172.04."


def test_only_the_unchecked_number_itself_is_blanked():
    params = _Edits(edits=[
        {"find": "Fee 150.00", "replace": "Fee 5", "page": 5},
        {"find": "Item 5.50", "replace": "Item 5.50 x 5"},
    ])  # fmt: skip
    held = loop._Held("doc_edit", params, ["5"])

    assert held.quoted(blank=True) == (
        f'{{"edits": [{{"find": "Fee 150.00", "replace": "Fee {HELD_BLANK}", "page": 5}}, '
        f'{{"find": "Item 5.50", "replace": "Item 5.50 x {HELD_BLANK}"}}]}}'
    )
    assert held.quoted(blank=False) == json.dumps(
        params.model_dump(exclude_defaults=True), ensure_ascii=False
    )
