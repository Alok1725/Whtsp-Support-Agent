"""The comparison of 4.3 without a network or database: asking, sharing, choosing, deciding."""

import asyncio
import csv
import json
from dataclasses import replace

import pytest

from app.llm.base import LLMError
from app.rag.retrieval import Passage
from evaluation import searches
from evaluation.answers import OtherExperiment, file_name
from evaluation.compare import Missing
from evaluation.grading import AnswerQuestion
from evaluation.human import load_grades
from evaluation.judge import GROQ
from evaluation.judging import CRITERIA
from evaluation.metrics import sign_test, wilson
from evaluation.searches import (
    REPORT, REVIEW_FILE, VERSIONS, Pace, Shared, Summary, answers_file, ask, decide, different_replies,
    fill, final_grades, is_wrong, load_answers, order, question_wins, summarise, tables, to_review,
    verdicts, write_csv,
)
from tests.fakes import FakeLLM

pytestmark = [pytest.mark.unit, pytest.mark.anyio]

GOOD = dict.fromkeys(CRITERIA, True)
BAD = GOOD | {"correct": False}
GATES = Passage("hostel_rules", "Hostel Rules", 2, "Gates close at 10 PM.", 0.8)
MESS = Passage("mess_rules", "Mess Rules", 0, "Lunch is served at noon.", 0.5)
FEES = Passage("fee_structure", "Fee Structure", 0, "Fees are due in July.", 0.6)
QUESTIONS = [
    AnswerQuestion("direct-1", "direct", "test", "When do the gates close?", ("answer",), "", ("10",), (),
                   (("hostel_rules", "close at 10 PM"),)),
    AnswerQuestion("wants_human-1", "wants_human", "test", "I want to talk to a human", ("human",), "", (), (), ()),
]


class Finder:
    def __init__(self, llm, passages):
        self.llm, self.passages = llm, passages

    async def find(self, question, earlier=()):
        await self.llm.embed_queries([question])
        return self.passages


class CountingLLM(FakeLLM):
    questions = 0

    async def embed_queries(self, questions):
        self.questions += 1
        return await super().embed_queries(questions)


FOUND = {"vector-5": [GATES, FEES], "hybrid-5": [GATES, FEES], "keyword-5": [GATES, MESS], "vector-3": [GATES]}


async def collect(llm, folder, *, run=1, questions=QUESTIONS, found=FOUND, setup="s"):
    return await ask(
        llm, questions, run, lambda version, shared: Finder(shared, found[version.name]),
        {v.name: folder / f"{v.name}-{run}.json" for v in VERSIONS},
        {v.name: {"search": v.search, "x": setup} for v in VERSIONS}, pace=Pace(0),
    )


# --- Asking ----------------------------------------------------------------------


def test_the_four_versions_and_their_files() -> None:
    assert [(v.name, v.search, v.passages) for v in VERSIONS] == [
        ("vector-5", "vector", 5), ("hybrid-5", "hybrid", 5), ("keyword-5", "keyword", 5), ("vector-3", "vector", 3)]
    assert answers_file(VERSIONS[0], 2).name == file_name("test", 2, None, 5)
    assert answers_file(VERSIONS[3], 1).name == file_name("test", 1, None, 3)
    assert len({answers_file(v, run) for v in VERSIONS for run in (1, 2)}) == 8


def test_every_version_is_first_equally_often() -> None:
    firsts = [order(place, 1)[0].name for place in range(8)]
    assert sorted(firsts) == sorted([v.name for v in VERSIONS] * 2)
    assert all(set(order(place, 2)) == set(VERSIONS) for place in range(4))
    assert order(0, 1) != order(0, 2)


async def test_the_same_passages_cost_one_call_for_all_versions(tmp_path) -> None:
    llm = CountingLLM()
    rows = await collect(llm, tmp_path)
    assert len(llm.prompts) == 3 and llm.questions == 1  # Four versions, two with the same prompt.
    assert [rows[v.name][0]["grade"] for v in VERSIONS] == ["correct"] * 4
    assert sorted(rows[v.name][0]["shared"] for v in VERSIONS) == [False, False, False, True]
    assert rows["vector-5"][0]["passages"] == ["hostel_rules#2", "fee_structure#0"]
    assert rows["vector-3"][1]["grade"] == "correct" and rows["vector-3"][1]["attempts"] == 0
    # The next run asks again: the model doesn't always say the same.
    await collect(llm, tmp_path, run=2)
    assert len(llm.prompts) == 6 and llm.questions == 2


async def test_a_shared_reply_is_charged_with_the_time_of_the_first() -> None:
    class Slow(FakeLLM):
        async def generate(self, *args, **kwargs):
            await asyncio.sleep(0.05)
            return await super().generate(*args, **kwargs)

    shared = Shared(Slow())
    first = await shared.generate("s", "p", schema={})
    assert (shared.calls, shared.saved_ms) == (1, 0)
    shared.start()
    assert await shared.generate("s", "p", schema={}) == first
    assert shared.calls == 0 and shared.saved_ms >= 45
    shared.start()
    await shared.generate("s", "other", schema={})
    assert (shared.calls, shared.saved_ms) == (1, 0)


async def test_the_saved_time_is_part_of_the_row(tmp_path) -> None:
    class Slow(FakeLLM):
        async def generate(self, *args, **kwargs):
            await asyncio.sleep(0.1)
            return await super().generate(*args, **kwargs)

        async def embed_queries(self, questions):
            await asyncio.sleep(0.1)
            return await super().embed_queries(questions)

    rows = await collect(Slow(), tmp_path)
    for version in VERSIONS:  # As long as if each had asked by itself.
        assert rows[version.name][0]["duration_ms"] >= 190
        assert 90 <= rows[version.name][0]["search_ms"] < 180


async def test_a_failed_call_is_not_shared() -> None:
    llm = FakeLLM(generate_error=LLMError("x", code=503))
    shared = Shared(llm)
    for _ in range(2):
        with pytest.raises(LLMError):
            await shared.generate("s", "p", schema={})
    assert len(llm.prompts) == 2


async def test_a_stopped_run_continues_and_other_settings_are_refused(tmp_path) -> None:
    llm = FakeLLM(generate_error=LLMError("quota", code=429))
    rows = await collect(llm, tmp_path)
    assert len(llm.prompts) == 1  # Stops at once.
    assert [row["id"] for found in rows.values() for row in found if row["grade"] == "error"] == ["direct-1"]
    llm = FakeLLM()
    rows = await collect(llm, tmp_path)
    assert all([row["id"] for row in rows[v.name]] == ["direct-1", "wants_human-1"] for v in VERSIONS)
    assert sorted(rows[v.name][0]["errors"] for v in VERSIONS) == [0, 0, 0, 1]
    before = len(llm.prompts)
    await collect(llm, tmp_path)
    assert len(llm.prompts) == before
    with pytest.raises(OtherExperiment):
        await collect(llm, tmp_path, setup="other")


async def test_the_pace_counts_real_calls() -> None:
    now, slept = 0.0, []

    async def sleep(seconds):
        nonlocal now
        slept.append(seconds)
        now += seconds

    pace = Pace(4.0, sleep=sleep, clock=lambda: now)
    await pace.turn()
    pace.used(2)  # A second attempt: two calls.
    await pace.turn()
    pace.used(0)  # Shared: the next one needn't wait again.
    await pace.turn()
    assert slept == [0, 8.0, 0]


# --- Judging and choosing ----------------------------------------------------------


def row(question="direct-1", reply="At 10 PM.", grade="correct", outcome="answer", **more):
    return {"id": question, "type": "direct", "question": "When?", "behaviour": ["answer"], "reply": reply, "grade": grade,
            "outcome": outcome, "passages": ["hostel_rules#2"], "attempts": 1, "input_tokens": 500,
            "output_tokens": 100, "duration_ms": 1000, "search_ms": 400, "evidence_ranks": [2], "facts": 1,
            "facts_found": 1, "sources_ok": True, "errors": 0, "shared": False} | more


def every(rows):
    """The same rows for all versions and runs."""
    return {(v.name, run): list(rows) for v in VERSIONS for run in (1, 2)}


@pytest.fixture
def known(monkeypatch):
    questions = {f"direct-{n}": replace(QUESTIONS[0], id=f"direct-{n}") for n in range(100)}
    monkeypatch.setattr(searches, "questions_by_id", lambda: questions)
    monkeypatch.setattr(searches, "rules_find", lambda case: "rejected" in case.reply)


def test_the_same_words_are_judged_once_whatever_the_passages(known) -> None:
    answers = every([row(), row("direct-2", None, outcome="refuse")])
    answers["hybrid-5", 1] = [row(passages=["fee_structure#0"]), row("direct-2")]
    answers["vector-3", 2] = [row(passages=["mess_rules#0"])]
    cases = different_replies(answers)
    assert [(case.question.id, case.reply) for case in cases] == [("direct-1", "At 10 PM."), ("direct-2", "At 10 PM.")]
    assert cases[0].passages == ("hostel_rules#2",)
    assert len({case.id for case in cases}) == 2


def many(prefix, count, start=0):
    return [row(f"direct-{n}", f"{prefix} {n}") for n in range(start, start + count)]


def test_a_person_gets_all_flagged_replies_and_others_from_every_version(known) -> None:
    answers = {(v.name, run): many(v.name, 20) for v in VERSIONS for run in (1, 2)}
    cases = different_replies(answers)
    flagged = {case.id for case in cases if case.reply in ("vector-5 1", "vector-5 2", "hybrid-5 7", "rejected")}
    chosen = to_review(answers, {case.id: BAD if case.id in flagged else GOOD for case in cases})
    assert flagged <= {case.id for case in chosen} and len(chosen) == 3 + 10
    others = [case.reply.split()[0] for case in chosen if case.id not in flagged]
    assert {others.count(v.name) for v in VERSIONS} <= {2, 3}
    assert [case.id for case in chosen[:3]] != sorted(flagged)


@pytest.mark.parametrize("flags, others", [(4, 10), (12, 12), (30, 15)])
def test_how_many_others(known, flags, others) -> None:
    answers = every(many("x", 80))
    cases = different_replies(answers)
    judged = {case.id: BAD if place < flags else GOOD for place, case in enumerate(cases)}
    assert len(to_review(answers, judged)) == flags + others


def test_a_reply_the_rules_reject_needs_no_person(known) -> None:
    answers = every([row(reply="rejected", grade="wrong"), row("direct-2")])
    judged = {case.id: BAD for case in different_replies(answers)}
    assert [case.reply for case in to_review(answers, judged)] == ["At 10 PM."]
    with pytest.raises(Missing):
        to_review(answers, {})


def test_the_person_has_the_last_word(known) -> None:
    answers = every([row(), row("direct-2"), row("direct-3", "rejected", grade="wrong")])
    one, two, three = different_replies(answers)
    grades = final_grades(answers, {one.id: BAD, two.id: GOOD, three.id: BAD}, {one.id: GOOD, two.id: BAD})
    assert not is_wrong(row(), grades)
    assert is_wrong(row("direct-2"), grades)
    assert is_wrong(row("direct-3", "rejected", grade="wrong"), grades)
    with pytest.raises(Missing):  # Flagged, but nobody looked at it.
        is_wrong(row(), final_grades(answers, {one.id: BAD, two.id: GOOD, three.id: BAD}, {}))
    assert is_wrong(row(outcome="refuse", reply="", grade="false_refusal"), {})
    assert not is_wrong(row(outcome="refuse", reply="", grade="correct"), {})


# --- The decision ------------------------------------------------------------------


def result(first, second, **more):
    values = {"false_answers": 0, "false_refusals": 1} | more
    return Summary(wrong=([f"q{n}" for n in range(first)], [f"q{n}" for n in range(second)]), **values)


@pytest.mark.parametrize("other, better", [
    (result(3, 4), True),  # Three fewer than five and five.
    (result(4, 4), False),  # Only two fewer.
    (result(1, 5), False),  # Four fewer, but not in both runs.
    (result(5, 1), False),
    (result(2, 2, false_answers=1), False),
    (result(2, 2, false_refusals=2), False),
    (result(2, 2, false_refusals=0), True),
    (result(7, 7), False),
])
def test_only_clear_evidence_changes_the_bot(other, better) -> None:
    changed, against = decide(result(5, 5), other)
    assert changed is better and bool(against) is not better


def test_the_statistics() -> None:
    assert wilson(38, 40) == pytest.approx((0.835, 0.986), abs=0.001)
    assert wilson(0, 10)[0] == 0 and wilson(10, 10)[1] == 1
    assert sign_test(5, 0) == pytest.approx(0.0625)
    assert sign_test(3, 1) == sign_test(1, 3) == pytest.approx(0.625)
    assert sign_test(0, 0) == 1


# --- The report --------------------------------------------------------------------


def test_the_summary(known) -> None:
    rows = [row(), row("direct-2", "No.", evidence_ranks=[None], duration_ms=25000, input_tokens=900),
            row("direct-3", "", "false_refusal", "refuse", facts_found=0, evidence_ranks=[None]),
            row("direct-4", "", "correct", "human", attempts=0, evidence_ranks=[], behaviour=["human"], search_ms=None)]
    answers = every(rows)
    one, two = different_replies(answers)
    s = summarise(rows, rows, final_grades(answers, {one.id: GOOD, two.id: GOOD | {"complete": False}}, {two.id: GOOD | {"complete": False}}), 5)
    assert s.wrong == (["direct-2", "direct-3"], ["direct-2", "direct-3"])
    assert (s.correct_by_rules, s.false_refusals, s.false_answers) == ((3, 3), 2, 0)
    assert s.right_twice == 2 and s.questions == 4
    assert (s.hit, s.recall, s.reciprocal_rank) == pytest.approx((1 / 3, 1 / 3, 1 / 6))
    assert (s.replies, s.grounded, s.correct, s.complete) == (4, 4, 4, 2)
    assert s.over_20_s == 2 and s.median_s == 1.0 and s.tokens == pytest.approx((600 + 1000 + 600) / 3)
    assert (s.escalated, s.should_escalate) == (2, 2)


def test_a_question_must_be_right_in_both_runs(known) -> None:
    good, bad = row(), row(outcome="refuse", reply="", grade="false_refusal")
    other = row("direct-2", "", "false_refusal", "refuse")
    s = summarise([good, other], [bad, other | {"grade": "correct"}], {("direct-1", "At 10 PM."): GOOD}, 5)
    assert s.right_twice == 0 and s.total == 2


def test_vague_questions_have_no_single_right_evidence(known) -> None:
    rows = [row(evidence_ranks=[1]), row("direct-2", "", "correct", "refuse", type="ambiguous", evidence_ranks=[None])]
    assert summarise(rows, rows, {("direct-1", "At 10 PM."): GOOD}, 5).recall == 1


def test_wins_are_counted_by_question() -> None:
    today = Summary((["a", "b", "c"], ["a", "c"]), 0, 0)
    other = Summary((["c", "d"], ["a", "c"]), 0, 0)
    assert question_wins(today, other) == (2, 1)  # Better on a and b, worse on d, the same on c.


def test_each_column_shows_its_own_version() -> None:
    found = {v.name: replace(result(n, n), questions=40) for n, v in enumerate(VERSIONS, start=1)}
    [line] = [line for line in tables(found).split("\n") if "Wrong replies" in line]
    assert line == "| **Wrong replies, of 80** | **2** | **4** | **6** | **8** |"


def test_the_tables_and_the_csv_hold_every_version(known, tmp_path) -> None:
    answers = every([row(), row("direct-2", "", "false_refusal", "refuse")])
    grades = final_grades(answers, {case.id: GOOD for case in different_replies(answers)}, {})
    text = tables({v.name: summarise(answers[v.name, 1], answers[v.name, 2], grades, v.passages) for v in VERSIONS})
    assert all(v.label in text for v in VERSIONS) and "None" not in text and "nan" not in text
    write_csv(tmp_path / "r.csv", answers, grades, set())
    lines = list(csv.DictReader((tmp_path / "r.csv").open(encoding="utf-8-sig")))
    assert len(lines) == 16 and lines[0]["version"] == "vector-5" and lines[0]["wrong"] == "no"
    assert lines[1]["wrong"] == "yes" and lines[1]["graded_by"] == "rules" and lines[0]["graded_by"] == "judge"


def test_new_numbers_replace_the_old_ones_only() -> None:
    text = "Before\n<!-- numbers -->\nold\n<!-- /numbers -->\nAfter\n"
    assert fill(text, "new") == "Before\n<!-- numbers -->\nnew\n<!-- /numbers -->\nAfter\n"
    with pytest.raises(ValueError):
        fill("no marks", "new")


async def test_no_passages_at_all_end_in_a_refusal(tmp_path) -> None:
    """Only the full-text search can come back empty."""
    llm = FakeLLM(json.dumps({"coverage": "none", "evidence": [], "answer": ""}))
    rows = await collect(llm, tmp_path, found=FOUND | {"keyword-5": []})
    assert rows["keyword-5"][0]["outcome"] == "refuse"


def test_the_screen_says_what_is_no_mistake() -> None:
    from evaluation.human import HINT, ask_person
    from evaluation.judging import Case
    shown = []
    ask_person([Case("x", QUESTIONS[0], "At 10.", ("hostel_rules#2",), "real", "rest")], searches.REVIEW_FILE.with_name("none.json"),
               {"hostel_rules#2": "Gates close at 10 PM."}, read=lambda _: "q", show=shown.append)
    assert " ".join(HINT.split()) in " ".join(shown[0].split()) and "nobody asked for" in HINT


def test_the_saved_results_still_lead_to_the_decision_and_the_report() -> None:
    answers, judged = load_answers(), verdicts(GROQ)
    grades = final_grades(answers, judged, load_grades(REVIEW_FILE, to_review(answers, judged)))
    found = {v.name: summarise(answers[v.name, 1], answers[v.name, 2], grades, v.passages) for v in VERSIONS}
    assert {name: s.total for name, s in found.items()} == {
        "vector-5": 6, "hybrid-5": 2, "keyword-5": 8, "vector-3": 6}
    assert [name for name, s in found.items() if decide(found["vector-5"], s)[0]] == ["hybrid-5"]
    assert tables(found) in REPORT.read_text(encoding="utf-8")
