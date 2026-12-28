"""The runner and the report, without a network or database."""

import json

import pytest

from app.llm.base import Generation
from app.rag.grounding import Verdict
from app.rag.retrieval import Passage
from app.services.replies import Answer, Failure, Reply
from evaluation.answers import OtherExperiment, TimedRetriever, differences, report, run_questions
from evaluation.grading import AnswerQuestion

pytestmark = [pytest.mark.unit, pytest.mark.anyio]

QUESTIONS = [
    AnswerQuestion("a", "direct", "dev", "Card cost?", ("answer",), "", ("250",), (), (("forms", "costs Rs. 250"),)),
    AnswerQuestion("b", "no_answer", "dev", "Pool?", ("refuse",), "", (), (), ()),
]
PASSAGE = Passage("forms", "Forms", 0, "A new card costs Rs. 250.", 0.7)
INFO = {"search": "vector"}


class Bot:
    def __init__(self, *replies: Reply) -> None:
        self.replies, self.asked = list(replies), []

    async def reply(self, message_type, text, context=None):
        self.asked.append(text)
        return self.replies.pop(0)


def said(result: str, text: str = "", passages=(PASSAGE,)) -> Reply:
    generation = Generation("", input_tokens=100, output_tokens=20, thought_tokens=5)
    return Reply(text, intent="question", duration_ms=1500,
                 answer=Answer(Verdict(result, text=text, sources=["Forms"]), list(passages), [generation], "m"))


async def run(bot, path, **options):
    return await run_questions(bot, QUESTIONS, path, INFO, seconds_per_call=0, **options)


async def test_each_reply_is_graded_and_saved(tmp_path) -> None:
    path = tmp_path / "r.json"
    rows = await run(Bot(said("supported", "Rs. 250"), said("not_found")), path)
    assert [row["grade"] for row in rows] == ["correct", "correct"]
    assert rows[0] | {"reply": "Rs. 250", "evidence_ranks": [1], "duration_ms": 1500, "input_tokens": 100,
                      "output_tokens": 25, "attempts": 1, "sources_ok": True} == rows[0]
    assert json.loads(path.read_text(encoding="utf-8"))["results"] == rows


async def test_a_stopped_run_continues_where_it_was(tmp_path) -> None:
    path = tmp_path / "r.json"
    first = Bot(said("supported", "Rs. 250"), Reply("x", failure=Failure("quota", 429)))
    assert [row["grade"] for row in await run(first, path)] == ["correct", "error"]
    second = Bot(said("not_found"))
    rows = await run(second, path)
    assert second.asked == ["Pool?"]  # Only the failed one again.
    assert [(row["id"], row["grade"], row["errors"]) for row in rows] == [("a", "correct", 0), ("b", "correct", 1)]


async def test_a_used_up_quota_stops_the_run(tmp_path) -> None:
    bot = Bot(Reply("x", failure=Failure("quota", 429)), said("not_found"))
    rows = await run(bot, tmp_path / "r.json")
    assert bot.asked == ["Card cost?"] and len(rows) == 1


async def test_results_of_another_setup_are_not_mixed(tmp_path) -> None:
    path = tmp_path / "r.json"
    await run(Bot(said("supported", "Rs. 250"), said("not_found")), path)
    with pytest.raises(OtherExperiment):
        await run_questions(Bot(), QUESTIONS, path, {"search": "hybrid"}, seconds_per_call=0)


async def test_missing_evidence_is_blamed_on_the_search(tmp_path) -> None:
    other = Passage("x", "X", 0, "nothing", 0.5)
    rows = await run(Bot(said("not_found", passages=[other]), said("not_found")), tmp_path / "r.json")
    assert rows[0]["grade"] == "false_refusal" and rows[0]["evidence_ranks"] == [None]
    assert "search" in report(rows)


async def test_the_report_counts_by_type(tmp_path) -> None:
    rows = await run(Bot(said("supported", "Rs. 900"), said("supported", "Yes")), tmp_path / "r.json")
    text = report(rows)
    assert "0 of 2 correct" in text
    assert "false answers: 1 of 1" in text and "false refusals: 0 of 1" in text
    assert "Card cost?" in text and "Rs. 900" in text


async def test_the_search_time_is_measured() -> None:
    class Finder:
        async def find(self, question, earlier=()):
            return [PASSAGE]

    timed = TimedRetriever(Finder())
    assert await timed.find("x") == [PASSAGE]
    assert timed.last_ms >= 0


async def test_two_runs_are_compared() -> None:
    first = [{"id": "a", "grade": "correct"}, {"id": "b", "grade": "wrong"}]
    second = [{"id": "a", "grade": "correct"}, {"id": "b", "grade": "correct"}, {"id": "c", "grade": "wrong"}]
    assert differences(first, second) == ["b: wrong -> correct"]


async def test_every_needed_document_must_be_named(tmp_path) -> None:
    both = AnswerQuestion("c", "two_documents", "dev", "Costs?", ("answer",), "", ("250",), (),
                          (("forms", "costs Rs. 250"), ("fees", "is Rs. 9")))
    passages = [PASSAGE, Passage("fees", "Fees", 0, "It is Rs. 9.", 0.6)]
    bot = Bot(said("supported", "Rs. 250", passages))  # Names only "Forms".
    [row] = await run_questions(bot, [both], tmp_path / "r.json", INFO, seconds_per_call=0)
    assert row["sources_ok"] is False
