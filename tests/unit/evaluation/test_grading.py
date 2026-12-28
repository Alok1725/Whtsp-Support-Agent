"""Grading a reply by rules, with replies small enough to judge by hand."""

import pytest

from app.llm.base import Generation
from app.rag.grounding import Verdict
from app.services.replies import Answer, Failure, Reply
from evaluation.grading import AnswerQuestion, grade, normalise, outcome_of

pytestmark = pytest.mark.unit


def question(*behaviour: str, facts=("250", "3 working days"), wrong=("400",)) -> AnswerQuestion:
    return AnswerQuestion("q", "direct", "dev", "What does a card cost?", behaviour or ("answer",), "", facts, wrong, ())


def answered(text: str, result: str = "supported") -> Reply:
    return Reply(f"{text}\n\nSource: Forms", intent="question",
                 answer=Answer(Verdict(result, text=text), [], [Generation("", 1, 1, 0)], "m"))


REFUSED = answered("", "not_found")
REJECTED = Reply("x", answer=Answer(Verdict("rejected", "no_evidence"), [], [], "m"), escalation="unconfirmed")
HUMAN = Reply("", intent="human_request", escalation="user_request")
FAILED = Reply("x", failure=Failure("quota", 429))
GREETING = Reply("Hello!", intent="greeting")


@pytest.mark.parametrize(("text", "expected"), [
    ("Rs. 1,00,000", "rs. 100000"), ("10:00 PM", "10 pm"), ("7:30 p.m.", "7:30 pm"), ("four  books\n", "4 books"),
    ("25%", "25 percent"), ("25 per cent", "25 percent"), ("someone", "someone"), ("9:00–5:00", "9-5"), ("can’t", "can't"),
])
def test_different_ways_of_writing_the_same(text, expected) -> None:
    assert normalise(text) == expected


@pytest.mark.parametrize(("reply", "outcome"), [
    (answered("x"), "answer"), (answered("x", "partial"), "answer"), (REFUSED, "refuse"), (REJECTED, "refuse"),
    (HUMAN, "human"), (FAILED, "error"), (GREETING, "other"), (None, "other"),
])
def test_what_the_bot_did(reply, outcome) -> None:
    assert outcome_of(reply) == outcome


@pytest.mark.parametrize(("text", "expected"), [
    ("It costs Rs. 250 and takes three working days.", "correct"),
    ("It costs Rs. 250.", "incomplete"),
    ("It costs Rs. 2,500.", "wrong"),  # 250 is not in 2500.
    ("It is free.", "wrong"),
    ("It costs Rs. 250 or Rs. 400 and takes 3 working days.", "wrong"),
])
def test_answers(text, expected) -> None:
    assert grade(question(), answered(text)).grade == expected


def test_facts_are_counted_and_missing_ones_named() -> None:
    result = grade(question(), answered("Rs. 250", "partial"))
    assert (result.found, result.missing) == (1, ("3 working days",))


@pytest.mark.parametrize(("behaviour", "reply", "expected"), [
    ("refuse", REFUSED, "correct"), ("refuse", REJECTED, "correct"), ("refuse", answered("Rs. 250"), "false_answer"),
    ("answer", REFUSED, "false_refusal"), ("answer", REJECTED, "false_refusal"), ("answer", HUMAN, "wrong_route"),
    ("human", HUMAN, "correct"), ("human", REFUSED, "wrong_route"), ("human", answered("x"), "wrong_route"),
    ("refuse", HUMAN, "wrong_route"), ("refuse", GREETING, "wrong_route"),
    ("answer", FAILED, "error"), ("refuse", FAILED, "error"), ("answer", None, "wrong_route"),
])
def test_behaviour(behaviour, reply, expected) -> None:
    assert grade(question(behaviour), reply).grade == expected


def test_either_behaviour_can_be_right() -> None:
    both = question("answer", "refuse")
    assert grade(both, REFUSED).grade == "correct"
    assert grade(both, answered("Rs. 400")).grade == "wrong"


@pytest.mark.parametrize(("fact", "text", "found"), [
    ("5", "Rs. 5 per day", True), ("5", "Rs. 5.", True), ("5", "Rs.5", True), ("5", "0.5 or 5.5 or 50", False),
    ("hs-?6", "Form HS6", True), ("no|not", "nothing notable", False), ("3", "three credits", True),
])
def test_facts_match_whole_words(fact, text, found) -> None:
    assert (grade(question(facts=(fact,), wrong=()), answered(text)).grade == "correct") is found


def test_the_source_line_is_not_part_of_the_answer() -> None:
    assert grade(question(facts=("forms",), wrong=()), answered("Yes.")).grade == "wrong"
