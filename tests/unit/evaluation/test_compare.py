"""Rules and judge together, for replies made with different prompts."""

import json

import pytest

from evaluation.compare import (
    FEWEST_UNFLAGGED, Missing, all_answers, decide, final_verdicts, is_bad_reply, known_verdicts,
    main, new_cases, summary, to_review,
)
from evaluation.judge import CLOUDFLARE, GROQ, NVIDIA
from evaluation.judging import CRITERIA

pytestmark = pytest.mark.unit

GOOD = dict.fromkeys(CRITERIA, True)


def row(question="condition-1", reply="Yes.", grade="correct", outcome="answer", **more):
    return {"id": question, "type": "condition", "reply": reply, "grade": grade, "outcome": outcome,
            "behaviour": ["answer"], "passages": ["placement_policy#0"], "attempts": 1,
            "input_tokens": 500, "output_tokens": 100, "duration_ms": 1000, "quotes": ["q"]} | more


def key(item):
    return (item["id"], item["reply"], tuple(item["passages"]))


def save(folder, name, *rows):
    path = folder / name
    path.write_text(json.dumps({"setup": {}, "results": list(rows)}), encoding="utf-8")
    return path


def test_a_reply_is_bad_if_the_rules_or_the_judge_say_so() -> None:
    item = row()
    assert not is_bad_reply(item, {key(item): GOOD})
    assert is_bad_reply(item, {key(item): GOOD | {"correct": False}})
    assert is_bad_reply(row(grade="incomplete"), {key(item): GOOD})


def test_a_refusal_needs_no_judge() -> None:
    assert not is_bad_reply(row(reply=None, outcome="refuse"), {})
    assert is_bad_reply(row(reply=None, outcome="refuse", grade="false_refusal"), {})


def test_an_answer_without_a_verdict_is_not_counted_as_good() -> None:
    with pytest.raises(Missing):
        is_bad_reply(row(), {})


def test_each_different_answer_is_judged_once_and_known_ones_not_again(tmp_path) -> None:
    first = save(tmp_path, "a.json", row(), row("condition-2", "No."), row("condition-3", None, "false_refusal", "refuse"))
    second = save(tmp_path, "b.json", row(), row("condition-2", "Only once."))
    cases = new_cases([first, second], known={key(row()): GOOD})
    assert [(case.question.id, case.reply) for case in cases] == [("condition-2", "No."), ("condition-2", "Only once.")]
    assert len({case.id for case in cases}) == 2
    # The id must stay the same when more files are added later: it finds the saved verdict.
    assert new_cases([second], known={key(row()): GOOD})[0].id == cases[1].id


def test_the_verdicts_of_4_2_are_reused() -> None:
    verdicts = known_verdicts()
    [found] = [value for (question, reply, _), value in verdicts.items()
               if question == "misleading-1" and "so you cannot come back at 11:30 PM on a Monday" in reply]
    assert found["correct"] is False


def test_the_summary_counts_what_the_decision_needs() -> None:
    rows = [row(), row("condition-2", "No.", attempts=2, input_tokens=1000),
            row("condition-3", None, "false_refusal", "refuse")]
    verdicts = {key(rows[0]): GOOD, key(rows[1]): GOOD | {"grounded": False}}
    result = summary(rows, verdicts)
    assert (result.questions, result.bad, result.correct) == (3, ["condition-2", "condition-3"], 2)
    assert (result.false_refusals, result.false_answers, result.second_attempts) == (1, 0, 1)
    assert result.tokens == pytest.approx((600 + 1100 + 600) / 3)


def test_questions_for_a_person_are_left_out() -> None:
    """They never reach the search, and the rules for them were improved in between."""
    rows = [row(), row("wants_human-3", None, "wrong_route", "refuse", behaviour=["human"])]
    result = summary(rows, {key(rows[0]): GOOD})
    assert result.bad == [] and (result.questions, result.correct) == (2, 1)


def result(bad=0, questions=24, **more):
    from evaluation.compare import Summary
    values = {"correct": questions, "false_refusals": 0, "false_answers": 0, "second_attempts": 0, "tokens": 600.0}
    return Summary(questions=questions, bad=[f"q{i}" for i in range(bad)], **(values | more))


def dev(bad=0, **more):
    return result(bad, 40, **({"correct": 39} | more))


THREE = [result(3, false_refusals=1), result(2, false_refusals=1), dev(1), dev(1)]


@pytest.mark.parametrize("five, ok", [
    ([result(1), result(1), dev(1), dev(1)], True),
    ([result(3), result(2), dev(1), dev(1)], False),  # Seven, as before: not better.
    ([result(0), result(0), dev(4), dev(4)], False),  # Better here, worse there.
    ([result(0), result(0), dev(), dev(false_answers=1)], False),
    ([result(0, false_refusals=2), result(0), dev(), dev()], True),  # Two, as before.
    ([result(0, false_refusals=2), result(0), dev(false_refusals=1), dev()], False),
    ([result(0), result(0), dev(correct=37), dev()], False),
    ([result(0, tokens=960.0), result(0, tokens=960.0), dev(tokens=960.0), dev(tokens=960.0)], True),
    ([result(0, tokens=970.0), result(0, tokens=970.0), dev(tokens=970.0), dev(tokens=970.0)], False),
])
def test_the_rule_fixed_in_advance(five, ok) -> None:
    kept, against = decide(THREE, five)
    assert kept is ok and bool(against) is not ok


BAD = GOOD | {"complete": False}


def side(folder, name, count, passage):
    """Different answers to one question. The rules of 4.1 find nothing wrong with them."""
    rows = [row("condition-7", f"No, not below 65 percent, whatever the reason. {name} {i}",
                passages=[passage]) for i in range(count)]
    return save(folder, f"{name}.json", *rows), rows


@pytest.fixture
def sides(tmp_path, monkeypatch):
    monkeypatch.setattr("evaluation.compare.rules_find", lambda case: "rules" in case.reply)
    three, rows_three = side(tmp_path, "three", 30, "attendance_policy#0")
    five, rows_five = side(tmp_path, "five", 30, "attendance_policy#1")
    return three, rows_three, five, rows_five


def replies(cases):
    return {case.reply for case in cases}


def test_a_person_gets_all_flagged_replies_and_as_many_others_from_both_sides(sides) -> None:
    three, rows_three, five, rows_five = sides
    flagged = [*rows_three[:9], *rows_five[:3]]
    judged = {key(r): GOOD for r in rows_three + rows_five} | {key(r): BAD for r in flagged}
    cases = to_review([three], [five], judged, {})
    assert {r["reply"] for r in flagged} <= replies(cases)
    others = replies(cases) - {r["reply"] for r in flagged}
    assert len(cases) == len(replies(cases)) == 24
    assert sum("three" in reply for reply in others) == sum("five" in reply for reply in others) == 6
    # Always the same order, and not the flagged ones first.
    assert [c.id for c in cases] == [c.id for c in to_review([three], [five], judged, {})]
    assert not {r["reply"] for r in flagged} == replies(cases[:12])


def test_with_few_flags_there_are_still_enough_others(sides) -> None:
    three, rows_three, five, rows_five = sides
    judged = {key(r): GOOD for r in rows_three + rows_five} | {key(rows_five[0]): BAD}
    assert len(to_review([three], [five], judged, {})) == 1 + FEWEST_UNFLAGGED


def test_nobody_grades_a_reply_twice_or_one_the_rules_already_reject(tmp_path, sides) -> None:
    three, rows_three, five, rows_five = sides
    rejected = row("condition-7", "rules", "incomplete", passages=["attendance_policy#0"])
    more = save(tmp_path, "more.json", rejected)
    judged = {key(r): BAD for r in [rows_three[0], rows_three[1], rejected]}
    judged = {key(r): GOOD for r in rows_three + rows_five} | judged
    cases = to_review([three, more], [five], judged, {key(rows_three[0]): GOOD})
    assert rows_three[1]["reply"] in replies(cases)
    assert not {rows_three[0]["reply"], "rules"} & replies(cases)


def test_a_reply_without_a_verdict_stops_the_choice(sides) -> None:
    three, rows_three, five, _ = sides
    with pytest.raises(Missing):
        to_review([three], [five], {key(r): GOOD for r in rows_three}, {})


def test_only_the_judge_that_passed_decides_alone() -> None:
    assert (GROQ.decides, NVIDIA.decides, CLOUDFLARE.decides) == (True, False, False)
    one, two, three = (key(row(reply=text)) for text in ("a", "b", "c"))
    judged = {one: BAD, two: BAD, three: GOOD}
    assert final_verdicts(judged, {one: GOOD}, GROQ) == judged
    # Otherwise a flag only counts if the person agrees, and the person can add one.
    assert final_verdicts(judged, {one: GOOD, three: BAD}, CLOUDFLARE) == {one: GOOD, three: BAD}


def test_both_sides_are_judged_completely() -> None:
    names = {path.name for path in all_answers(3) + all_answers(5)}
    assert names == {f"answers-vector-{split}-{run}.json" for run in (1, 2) for split in (
        "practice-prompt-old", "check-prompt-old", "dev", "practice-top5", "check-top5", "dev-top5")}


def test_the_saved_results_still_lead_to_the_decision(capsys) -> None:
    """Fails if a document, a question or a saved reply changes after the person graded."""
    assert main("passages", CLOUDFLARE) == 0
    shown = capsys.readouterr().out
    assert "met, five passages" in shown and "NOT met" not in shown
