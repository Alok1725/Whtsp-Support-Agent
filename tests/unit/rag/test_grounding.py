"""Is the draft supported by the passages it was made from?"""

import json

import pytest

from app.rag.grounding import check
from app.rag.retrieval import Passage
from tests.fakes import draft

pytestmark = pytest.mark.unit

HOSTEL = Passage("hostel_rules", "Hostel Rules", 0, "The hostel gates close at 10:00 PM\nfrom Monday to Friday. "
                 "Three late entries lead to a meeting. Electric irons are not allowed.", 0.8)
FEES = Passage("fee_structure", "Fee Structure 2026-27", 2, "A late charge of Rs. 100 per day applies, up to Rs. 3,000. "
               "Fees & fines are \u201cnot refundable\u201d.", 0.6)
PASSAGES = [HOSTEL, FEES]
GATES = ("S1", "The hostel gates close at 10:00 PM from Monday to Friday.")
CHARGE = ("S2", "A late charge of Rs. 100 per day applies, up to Rs. 3,000.")


def result(raw: str, question: str = "q") -> tuple[str, str | None]:
    verdict = check(raw, question, PASSAGES)
    return verdict.result, verdict.problem


# --- Accepted --------------------------------------------------------------------


def test_a_supported_answer_brings_its_sources_and_evidence() -> None:
    verdict = check(draft("At 10 PM. Late fees cost Rs. 100 a day.", [CHARGE, GATES, CHARGE]), "q", PASSAGES)
    assert (verdict.result, verdict.problem) == ("supported", None)
    assert verdict.text == "At 10 PM. Late fees cost Rs. 100 a day."
    assert verdict.sources == ["Fee Structure 2026-27", "Hostel Rules"]  # Once each, in order of use.
    assert verdict.evidence[0] == {"source": "fee_structure", "chunk": 2, "quote": CHARGE[1]}


def test_a_partial_answer_is_marked() -> None:
    assert result(draft("They close at 10 PM.", [GATES], coverage="partial")) == ("partial", None)


@pytest.mark.parametrize("raw", [draft("", [], coverage="none"), draft("I do not know.", [GATES], coverage="none")])
def test_not_found(raw: str) -> None:
    verdict = check(raw, "q", PASSAGES)
    assert (verdict.result, verdict.problem, verdict.sources, verdict.evidence) == ("not_found", None, [], [])


@pytest.mark.parametrize(
    "quote",
    [
        "the hostel gates close at 10:00 pm from monday to friday",  # Case, line break, full stop.
        "  gates   close at 10:00 PM ",  # Part of a sentence.
        "The hostel gates close at 10:00 PM from Monday to Friday. Three late entries lead to a meeting.",
    ],
)
def test_harmless_differences_in_a_quote_are_accepted(quote: str) -> None:
    assert result(draft("They close at 10 PM.", [("S1", quote)])) == ("supported", None)


@pytest.mark.parametrize("quote", ['Fees & fines are "not refundable"', "Fees &amp; fines are \u201cnot refundable\u201d"])
def test_quotation_marks_and_escaped_characters_are_accepted(quote: str) -> None:
    # The prompt shows the model "&amp;", so it may copy that.
    assert result(draft("They are not refundable.", [("S2", quote)])) == ("supported", None)


@pytest.mark.parametrize(
    ("answer", "evidence", "question"),
    [
        ("It costs Rs. 3000 at most.", [CHARGE], "q"),  # 3,000
        ("They close at 10 PM.", [GATES], "q"),  # 10:00
        ("3 late entries lead to a meeting.", [("S1", "Three late entries lead to a meeting.")], "q"),
        ("For CS-302, the gates close at 10:00 PM.", [GATES], "What about CS-302?"),  # From the question.
        ("In 2026-27 it is Rs. 100 per day.", [CHARGE], "q"),  # From the title of the cited document.
    ],
)
def test_numbers_may_be_written_differently_or_come_from_the_question(answer, evidence, question) -> None:
    assert result(draft(answer, evidence), question) == ("supported", None)


# --- Rejected --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ("They close at 10 PM.", "invalid_format"),
        (draft("They close at 10 PM.", [GATES])[:-20], "invalid_format"),  # Cut off by the token limit.
        (json.dumps({"answer": "x", "coverage": "maybe", "evidence": []}), "invalid_format"),
        (draft("They close at 10 PM.", []), "no_evidence"),
        (draft("  ", [GATES]), "no_evidence"),
        (draft("They close at 10 PM.", [("S9", GATES[1])]), "unknown_source"),
        (draft("They close at 10 PM.", [("Hostel Rules", GATES[1])]), "unknown_source"),
        (draft("Irons are allowed.", [("S1", "Electric irons are allowed.")]), "quote_not_found"),  # "not" left out.
        (draft("They close at 11 PM.", [("S1", "The hostel gates close at 11:00 PM")]), "quote_not_found"),
        (draft("They close at 10 PM.", [("S2", GATES[1])]), "quote_not_found"),  # Real, but in the other source.
        (draft("They close at 10 PM.", [GATES, ("S1", "Guests may stay overnight.")]), "quote_not_found"),
        (draft("They close at 10 PM.", [("S1", "gates close")]), "quote_too_short"),
        (draft("They close at 10 PM.", [("S1", "...")]), "quote_too_short"),
        (draft("They close at 11 PM.", [GATES]), "number_not_in_evidence"),
        (draft("The charge is Rs. 100 per day, up to Rs. 5,000.", [CHARGE]), "number_not_in_evidence"),
        (draft("It is Rs. 100 per day.", [GATES]), "number_not_in_evidence"),  # In S2, which isn't quoted.
        (draft("They close at 10:30 PM.", [GATES]), "number_not_in_evidence"),
    ],
)
def test_unsupported_answers_are_rejected(raw: str, problem: str) -> None:
    verdict = check(raw, "q", PASSAGES)
    assert (verdict.result, verdict.problem) == ("rejected", problem)
    assert (verdict.text, verdict.sources) == ("", [])  # Nothing that could be sent by mistake.


def test_a_quote_must_match_whole_words() -> None:
    passage = Passage("x", "X", 0, "Prefees are due today at noon", 0.5)
    assert check(draft("Yes.", [("S1", "fees are due today")]), "q", [passage]).problem == "quote_not_found"


def test_the_user_never_sees_escaped_characters() -> None:
    verdict = check(draft("Fees &amp; fines are not refundable.", [("S2", "Fees &amp; fines are")]), "q", PASSAGES)
    assert verdict.text == "Fees & fines are not refundable."


# --- Sentences cut at the border of a chunk ----------------------------------------

# Chunks overlap, so the model sees "Talks begin ... July" twice, once without its start.
CALENDAR = Passage("placement", "Placement Policy", 2, "Formal clothes are expected. The visit of company "
                   "ABC is on Monday. Pre-placement talks begin in the last week of July.", 0.7)
TESTS = Passage("placement", "Placement Policy", 3, "talks begin in the last week of July. Written tests take "
                "place from August to December in the main hall, and every student who has registered with the", 0.8)
OFFERS = Passage("placement", "Placement Policy", 4, "every student who has registered with the placement cell "
                 "may attend. The visit of company XYZ is on Friday.", 0.6)
TALKS = "Pre-placement talks begin in the last week of July."


def cut(source: str, quote: str, *passages: Passage, answer: str = "Yes."):
    return check(draft(answer, [(source, quote)]), "q", passages)


@pytest.mark.parametrize("passages", [(TESTS, CALENDAR), (TESTS, HOSTEL, CALENDAR)])
def test_a_sentence_may_be_complete_only_in_the_overlapping_neighbour(passages) -> None:
    verdict = cut("S1", TALKS, *passages, answer="In the last week of July.")
    assert (verdict.result, verdict.sources) == ("supported", ["Placement Policy"])
    assert verdict.evidence == [{"source": "placement", "chunk": 2, "quote": TALKS}]  # Where it really is.


def test_the_same_for_a_sentence_cut_at_the_end() -> None:
    quote = "every student who has registered with the placement cell may attend"
    assert cut("S1", quote, TESTS, OFFERS).evidence[0]["chunk"] == 4


def test_a_sentence_longer_than_the_overlap_is_complete_in_neither() -> None:
    quote = "in the main hall, and every student who has registered with the placement cell may attend."
    assert cut("S1", quote, TESTS, OFFERS).evidence[0]["chunk"] == 3
    assert cut("S2", quote, TESTS, OFFERS).evidence[0]["chunk"] == 4


def test_neighbours_are_no_way_around_the_check() -> None:
    other_document = Passage("transport", "Transport Rules", 2, CALENDAR.text, 0.7)
    far_away = Passage("placement", "Placement Policy", 1, CALENDAR.text, 0.7)
    no_overlap = Passage("placement", "Placement Policy", 2, TALKS + " Lunch is free.", 0.7)
    for passages in ([TESTS], [TESTS, other_document], [TESTS, far_away], [TESTS, no_overlap]):
        assert cut("S1", TALKS, *passages).problem == "quote_not_found"
    # The words are in the neighbour, but not at the border: perhaps about something else.
    assert cut("S1", "The visit of company ABC is on Monday.", TESTS, CALENDAR).problem == "quote_not_found"
    assert cut("S1", "The visit of company XYZ is on Friday.", TESTS, OFFERS).problem == "quote_not_found"
    # Changed words stay changed.
    assert cut("S1", "Pre-placement talks begin in the first week of July.", TESTS, CALENDAR).problem == "quote_not_found"
    assert cut("S1", TALKS, TESTS, CALENDAR, answer="On 5 July.").problem == "number_not_in_evidence"


def test_a_quote_that_ends_right_at_the_border_does_not_touch_the_passage() -> None:
    assert cut("S1", "The visit of company ABC is on Monday. Pre-placement", TESTS, CALENDAR).problem == "quote_not_found"
    assert cut("S1", "placement cell may attend.", TESTS, OFFERS).problem == "quote_not_found"


def test_neighbours_without_a_common_part_are_not_joined() -> None:
    # Something is missing between them, so "free on Sunday" is in no document.
    first = Passage("mess", "Mess Rules", 0, "Lunch on Friday is free", 0.7)
    second = Passage("mess", "Mess Rules", 1, "on Sunday the mess is closed", 0.7)
    assert cut("S1", "Friday is free on Sunday", first, second).problem == "quote_not_found"


def test_the_whole_common_part_counts_even_if_it_ends_as_it_begins() -> None:
    first = Passage("mess", "Mess Rules", 0, "Students come to the hall and to", 0.7)
    second = Passage("mess", "Mess Rules", 1, "to the hall and to eat lunch", 0.7)
    assert cut("S1", "Students come to the hall and to eat lunch", first, second).result == "supported"
