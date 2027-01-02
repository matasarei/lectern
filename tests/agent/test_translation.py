"""A plain request for a translation is translated by Lectern (docs/agent.md, "Translating"):
the model writes only `translate`'s arguments, held to their schema, and the tool's translation
is the answer. Anything else goes to the model as before, with no extra call."""

from __future__ import annotations

import asyncio
import json

import pytest

from lectern.agent.core_tools import CORE_TOOLS
from lectern.agent.prompts import TRANSLATE_ARGUMENTS
from lectern.agent.tools import AgentTool, Registry, ToolError, ToolResult
from lectern.agent.translation import asks_to_translate
from lectern.agent.turns import TurnManager
from lectern.core.auth import LOCAL_USER
from lectern.modules.translate.tools import TranslateParams

from .fake_model import FakeHandle, make_runtime, text_reply, tool_reply
from .test_exact_check import transcript, turn


@pytest.mark.parametrize(
    "message",
    [
        "Translate into German: The lease ends in May.",
        "translate this to English: Добрий день",
        "Please translate the text below into Ukrainian.\n\nGood morning.",
        "Can you translate lease.md into English?",
        "Could you please translate 'bank' into Polish",
        "Переклади на англійську: Договір закінчується у травні.",
        "Будь ласка, переклади цей текст українською.",
        "Переведи на русский, пожалуйста: good morning",
        "  \n Translate to French 'house'",
    ],
)
def test_a_plain_request_for_a_translation_is_one(message):
    assert asks_to_translate(message)


@pytest.mark.parametrize(
    "message",
    [
        "What does Vorsprung mean?",
        "What does 'Vorsprung' mean in English?",
        "How do you say thanks in German?",
        "Як буде 'дякую' англійською?",
        "Why is translating poetry into English so hard?",
        "Translate",  # names no language: the model asks which
        "Translate this for me",
        "I need the lease translated into German",  # not its own sentence: the model decides
        "Summarise lease.md in English",
        "Що означає слово «переклад»?",
        "",
    ],
)
def test_a_question_or_an_unclear_ask_is_not(message):
    assert not asks_to_translate(message)


RAN: list[TranslateParams] = []


def _translate(fail: str | None = None, answer: bool = True) -> AgentTool:
    def run(ctx, params):  # noqa: ANN001, ANN202, ARG001
        RAN.append(params)
        if fail:
            raise ToolError(fail)
        return ToolResult(
            "Translated.", answer="Das Mietverhältnis endet im Mai." if answer else None
        )

    return AgentTool(name="translate", description="Translate.", params=TranslateParams, run=run)


def _arguments(**given: object) -> bytes:
    """The model's `translate` arguments, as llama-server answers a request held to a schema."""
    content = json.dumps({"source": "en", "target": "de", **given})
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def _manager(store, replies, tool=None):  # noqa: ANN001, ANN202
    RAN.clear()
    handle = FakeHandle(replies)
    registry = Registry([*CORE_TOOLS, tool or _translate()])
    manager = TurnManager(make_runtime(handle), store, registry)
    return manager, store.create(LOCAL_USER, "Words"), handle


ASK = "Translate into German: The lease ends in May."


def test_a_plain_request_is_translated_by_lectern_with_the_model_only_writing_arguments(store):
    manager, project, handle = _manager(store, [_arguments(text="The lease ends in May.")])

    assert asyncio.run(turn(manager, project, ASK)) == "done"

    assert len(handle.requests) == 1  # the arguments; the model never translated or replied
    ask = handle.requests[0]
    assert ask["messages"][-1] == {"role": "user", "content": TRANSLATE_ARGUMENTS}
    schema = ask["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["source", "target"]
    assert set(schema["properties"]) == {"source", "target", "text", "file"}
    assert [p.model_dump(exclude_none=True) for p in RAN] == [
        {"source": "en", "target": "de", "text": "The lease ends in May."}
    ]
    assert [(r[0], r[2]) for r in transcript(store, project)] == [
        ("user", None), ("assistant", None), ("tool", "translate"), ("assistant", None),
    ]  # fmt: skip
    assert transcript(store, project)[-1][1] == "Das Mietverhältnis endet im Mai."
    assert TRANSLATE_ARGUMENTS not in str(transcript(store, project))  # asked, never stored


def test_a_question_about_a_word_costs_no_extra_call(store):
    manager, project, handle = _manager(store, [text_reply("It means advantage.")])

    assert asyncio.run(turn(manager, project, "What does Vorsprung mean?")) == "done"

    assert len(handle.requests) == 1 and RAN == []
    assert "response_format" not in handle.requests[0]
    assert transcript(store, project)[-1][1] == "It means advantage."


def test_without_the_tool_the_model_answers_as_it_would(store):
    RAN.clear()
    handle = FakeHandle([text_reply("Das Mietverhältnis endet im Mai.")])
    manager = TurnManager(make_runtime(handle), store, Registry(CORE_TOOLS))
    project = store.create(LOCAL_USER, "Words")

    assert asyncio.run(turn(manager, project, ASK)) == "done"
    assert len(handle.requests) == 1 and "response_format" not in handle.requests[0]


def test_arguments_the_model_cant_write_leave_the_turn_to_it(store):
    bad = json.dumps({"choices": [{"message": {"content": "not json"}}]}).encode()
    manager, project, _ = _manager(store, [bad, text_reply("Which language?")])

    assert asyncio.run(turn(manager, project, ASK)) == "done"
    assert RAN == []
    assert transcript(store, project)[-1][1] == "Which language?"


def test_a_translation_that_failed_is_told_to_the_model_which_answers(store):
    tool = _translate(fail="The text is already in German.")
    manager, project, handle = _manager(
        store, [_arguments(text="Das Haus."), text_reply("That is German already.")], tool
    )

    assert asyncio.run(turn(manager, project, "Translate into German: Das Haus.")) == "done"

    rows = transcript(store, project)
    assert rows[2][2] == "translate" and "already in German" in rows[2][1]
    assert rows[-1][1] == "That is German already."
    assert len(handle.requests) == 2


def test_both_text_and_a_file_is_an_invalid_call_not_a_translation(store):
    manager, project, _ = _manager(
        store, [_arguments(text="The lease ends in May.", file="a.md"), text_reply("Which one?")]
    )

    assert asyncio.run(turn(manager, project, ASK)) == "done"
    assert RAN == []
    assert "give either text or file" in transcript(store, project)[2][1]


def test_a_file_translation_has_no_answer_of_its_own_so_the_model_tells_of_it(store):
    tool = _translate(answer=False)
    manager, project, _ = _manager(
        store, [_arguments(file="lease.md"), text_reply("Saved as lease.de.md.")], tool
    )

    assert asyncio.run(turn(manager, project, "Translate lease.md into German")) == "done"
    assert transcript(store, project)[-1][1] == "Saved as lease.de.md."


def test_a_model_that_calls_the_tool_itself_after_a_follow_up_is_left_alone(store):
    # Not a plain ask as the latest message: the model's own call runs as before.
    manager, project, handle = _manager(
        store, [tool_reply("translate", {"source": "en", "target": "de", "text": "Hi"})]
    )

    assert asyncio.run(turn(manager, project, "Hi, I'd like some German")) == "done"
    assert len(RAN) == 1 and "response_format" not in handle.requests[0]


def test_text_the_model_wrote_in_its_own_words_is_never_translated(store):
    # The 4B's arguments for "Переклади німецькою цей лист": the letter already in German.
    reworded = _arguments(source="de", target="uk", text="Sehr geehrter Herr Schmidt, danke.")
    manager, project, _ = _manager(store, [reworded, text_reply("Ось переклад.")])

    message = "Переклади німецькою цей лист:\n\nШановний пане Шмідт,\nдякуємо."
    assert asyncio.run(turn(manager, project, message)) == "done"
    assert RAN == []  # the tool never ran: the model answered, as it would without this
    assert [r[2] for r in transcript(store, project)] == [None, None]


def test_text_copied_over_two_lines_is_the_text_given(store):
    manager, project, _ = _manager(
        store, [_arguments(source="uk", target="de", text="Шановний пане,\nдякуємо.")]
    )

    message = "Переклади німецькою цей лист:\n\nШановний   пане,\n\nдякуємо."
    assert asyncio.run(turn(manager, project, message)) == "done"
    assert len(RAN) == 1  # whitespace aside, it is what the person wrote


def test_the_request_itself_copied_as_the_text_is_never_translated(store):
    # The 4B's arguments for "Translate notes.md into Ukrainian": the sentence, not the file.
    message = "Translate notes.md into Ukrainian."
    manager, project, _ = _manager(
        store, [_arguments(target="uk", text=message), text_reply("Which notes.md?")]
    )

    assert asyncio.run(turn(manager, project, message)) == "done"
    assert RAN == []
