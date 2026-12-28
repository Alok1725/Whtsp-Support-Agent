"""One spelling for codes such as EC-302, however the user types them."""

import pytest

from app.rag.keywords import join_codes

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("typed", ["EC-302", "EC302", "EC 302", "ec 302", "ec-302"])
def test_every_spelling_of_a_code_becomes_one_word(typed) -> None:
    assert join_codes(f"credits of {typed}?").lower() == "credits of ec302?"


@pytest.mark.parametrize(("typed", "joined"), [("form ex 7", "form ex7"), ("Route R-3", "Route R3"),
                                              ("L 204 and L-305", "L204 and L305")])
def test_short_codes(typed, joined) -> None:
    assert join_codes(typed) == joined


@pytest.mark.parametrize("text", [
    "a fine of 500", "at 10 PM", "in 15 days", "Rs 500", "Is 40 enough?", "up to 3 books", "10:00 PM",
    "a 30 day loan", "fee 2026-27", "first 3 rows", "COVID-19", "EC-30255", "x",
])
def test_ordinary_words_before_a_number_stay_apart(text) -> None:
    assert join_codes(text) == text
