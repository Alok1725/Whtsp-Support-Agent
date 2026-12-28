"""The cases, the measures of agreement and the person's grading, without a network."""

import json
from collections import Counter

import pytest

from app.rag.documents import load_documents
from evaluation.grading import load_answer_questions
from evaluation.human import NotFinished, ask_person, load_grades
from evaluation.judging import CRITERIA, agreement, is_bad, load_cases, passage_texts, rules_find
from scripts.ingest import DOCUMENTS

pytestmark = pytest.mark.unit

CASES = load_cases()
MIXED = [case for case in CASES if case.half != "rest"]
GOOD = dict.fromkeys(CRITERIA, True)
BAD = GOOD | {"correct": False}


def test_the_mix_of_real_and_broken_replies() -> None:
    assert Counter((case.half, case.kind == "real") for case in MIXED) == {
        (half, real): 10 for half in ("tune", "test") for real in (True, False)
    }
    assert Counter(case.half == "rest" for case in CASES) == {False: 40, True: 18}
    assert all(case.kind == "real" for case in CASES if case.half == "rest")


def test_every_reply_is_there_once_and_ids_dont_tell_which_are_broken() -> None:
    assert len({case.id for case in CASES}) == len({(c.question.id, c.reply) for c in CASES}) == 58
    assert [case.id for case in MIXED] == [f"c{number:02}" for number in range(1, 41)]


def test_a_question_is_in_one_half_only_and_never_from_the_held_back_ones() -> None:
    halves = {(case.question.id, case.half) for case in MIXED}
    assert len(halves) == len({question for question, _ in halves})
    assert {case.question.split for case in CASES} == {"dev"}


def test_real_replies_are_exactly_what_the_bot_said() -> None:
    said = set()
    for number in (1, 2):
        path = DOCUMENTS.parents[1] / f"evaluation/results/answers-vector-dev-{number}.json"
        for row in json.loads(path.read_text(encoding="utf-8"))["results"]:
            if row["outcome"] == "answer":
                said.add((row["id"], row["reply"], tuple(row["passages"])))
    assert {(c.question.id, c.reply, c.passages) for c in CASES if c.kind == "real"} == said
    broken = [case for case in CASES if case.kind != "real"]
    assert not {(case.question.id, case.reply) for case in broken} & {row[:2] for row in said}
    # The same passages as for the real reply to that question.
    assert {(case.question.id, case.passages) for case in broken} <= {(a, c) for a, _, c in said}


def test_the_evidence_is_among_the_passages_shown() -> None:
    texts = passage_texts(load_documents(DOCUMENTS))
    for case in MIXED:
        if case.question.type == "ambiguous":
            continue
        shown = " ".join(" ".join(texts[name].split()) for name in case.passages)
        assert all(" ".join(words.split()) in shown for _, words in case.question.evidence), case.id


def test_one_no_makes_a_reply_bad() -> None:
    assert not is_bad(GOOD)
    assert all(is_bad(GOOD | {name: False}) for name in CRITERIA)


def test_the_rules_see_missing_facts_but_not_wrong_conclusions() -> None:
    from dataclasses import replace
    case = next(case for case in CASES if case.question.id == "multi_part-1")  # Four books, 14 days.
    assert not rules_find(replace(case, reply="Four books for 14 days."))
    assert rules_find(replace(case, reply="Four books."))
    assert not rules_find(replace(case, reply="Four books for 14 days, so never return them."))


def test_agreement_counts_and_kappa() -> None:
    # 4 caught, 1 missed, 1 false alarm, 4 rightly passed.
    person = [True] * 5 + [False] * 5
    judge = [True] * 4 + [False] + [True] + [False] * 4
    result = agreement(person, judge)
    assert (result.caught, result.missed, result.false_alarms, result.passed) == (4, 1, 1, 4)
    assert result.kappa == pytest.approx(0.6)  # (0.8 - 0.5) / (1 - 0.5)


def test_a_judge_that_always_says_fine_has_kappa_zero() -> None:
    result = agreement([True] + [False] * 19, [False] * 20)
    assert (result.passed + result.caught) / 20 == 0.95 and result.kappa == 0


def test_kappa_is_undefined_if_both_only_ever_say_one_thing() -> None:
    assert agreement([False] * 3, [False] * 3).kappa is None


def test_agreement_needs_pairs() -> None:
    with pytest.raises(ValueError):
        agreement([True], [])


# --- The person's grading ---


def person(*keys: str):
    answers = iter(keys)
    return lambda prompt: next(answers)


def grading(cases, path, *keys):
    shown: list[str] = []
    ask_person(cases, path, {name: "text of " + name for c in CASES for name in c.passages},
               read=person(*keys), show=shown.append)
    return " ".join(" ".join(shown).split())  # Without the line wrapping.


def test_three_answers_per_reply_are_saved(tmp_path) -> None:
    path = tmp_path / "h.json"
    text = grading(MIXED[:2], path, "y", "n", "y", "Y", "yes", " n ")
    assert load_grades(path, MIXED[:2]) == {
        "c01": GOOD | {"correct": False}, "c02": GOOD | {"complete": False}}
    assert MIXED[0].reply in text and MIXED[0].question.question in text
    assert MIXED[0].question.expected in text


def test_the_person_is_not_told_what_was_broken(tmp_path) -> None:
    broken = next(case for case in MIXED if case.kind != "real")
    text = grading([broken], tmp_path / "h.json", "y", "y", "y")
    assert broken.kind not in text and "broken" not in text and broken.half not in text.split()


def test_stopping_keeps_finished_replies_and_continues_there(tmp_path) -> None:
    path = tmp_path / "h.json"
    grading(MIXED[:2], path, "y", "y", "y", "y", "q")  # Stops inside the second reply.
    with pytest.raises(NotFinished, match="1 of 2"):
        load_grades(path, MIXED[:2])
    text = grading(MIXED[:2], path, "n", "n", "n")
    assert MIXED[0].reply not in text
    assert load_grades(path, MIXED[:2])["c02"] == dict.fromkeys(CRITERIA, False)


def test_other_keys_ask_again_and_b_goes_back(tmp_path) -> None:
    path = tmp_path / "h.json"
    #                                 c01 wrong grade | c02: back to c01 | c01 again      | c02
    grading(MIXED[:2], path, "?", "", "n", "y", "y", "y", "b", "y", "y", "y", "y", "y", "n")
    assert load_grades(path, MIXED[:2]) == {"c01": GOOD, "c02": GOOD | {"complete": False}}


def test_grades_of_a_changed_reply_are_not_used(tmp_path) -> None:
    path = tmp_path / "h.json"
    grading(MIXED[:1], path, "y", "y", "y")
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved[0]["reply"] = "something else"
    path.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(NotFinished):
        load_grades(path, MIXED[:1])


def test_all_questions_exist() -> None:
    assert {case.question.id for case in CASES} <= {q.id for q in load_answer_questions()}
