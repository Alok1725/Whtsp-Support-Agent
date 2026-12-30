"""The versions of the system instruction that are compared in 4.2b."""

import pytest

from app.rag.prompt import SYSTEM_INSTRUCTION
from evaluation.answers import file_name, prompt_label
from evaluation.prompts import OLD, VERSIONS, WithInstruction

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


def test_the_bot_uses_one_of_the_measured_versions() -> None:
    assert SYSTEM_INSTRUCTION in VERSIONS.values()


def test_a_and_b_each_change_one_thing_and_ab_both() -> None:
    assert list(VERSIONS) == ["old", "a", "b", "ab"] and VERSIONS["old"] == OLD
    lines = {name: set(text.split("\n")) for name, text in VERSIONS.items()}
    assert len(set(VERSIONS.values())) == 4
    assert lines["ab"] - lines["old"] == (lines["a"] - lines["old"]) | (lines["b"] - lines["old"])
    # Nothing that protects the bot gets lost.
    assert all(lines["old"] <= lines[name] for name in VERSIONS)


async def test_only_the_instruction_is_replaced() -> None:
    class LLM:
        chat_model, embedding_model = "chat", "embedding"

        async def generate(self, system_instruction, prompt, *, schema):
            return system_instruction, prompt, schema

        async def embed_queries(self, questions):
            return questions

    llm = WithInstruction(LLM(), "NEW")
    assert await llm.generate("OLD", "p", schema={"x": 1}) == ("NEW", "p", {"x": 1})
    assert await llm.embed_queries(["q"]) == ["q"]
    assert (llm.chat_model, llm.embedding_model) == ("chat", "embedding")


def test_results_say_which_prompt_made_them() -> None:
    assert prompt_label(OLD) != prompt_label(VERSIONS["a"]) and len(prompt_label(OLD)) == 12
    assert file_name("dev", 1, None) == "answers-vector-dev-1.json"  # As in 4.1.
    assert file_name("check", 2, "ab") == "answers-vector-check-prompt-ab-2.json"
    assert file_name("check", 2, None, 5) == "answers-vector-check-top5-2.json"
    assert file_name("check", 2, None, 3) == "answers-vector-check-2.json"
    assert file_name("dev", 1, None, 5, "hybrid") == "answers-hybrid-dev-top5-1.json"  # The bot since 4.3.


def test_the_results_of_4_1_belong_to_the_old_prompt() -> None:
    import json
    from evaluation.answers import RESULTS
    for run in (1, 2):
        saved = json.loads((RESULTS / f"answers-vector-dev-{run}.json").read_text(encoding="utf-8"))
        assert saved["setup"]["prompt"] == prompt_label(OLD)
