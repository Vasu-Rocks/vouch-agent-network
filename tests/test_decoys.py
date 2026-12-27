from random import Random

import pytest
from pydantic import ValidationError

from vouch.decoys import make_decoy
from vouch.work import Condition, Work


def work(text, *values):
    claims = [{"id": f"c{i}", "file": "a.csv", "measure": "count", "value": v} for i, v in enumerate(values, 1)]
    return Work.model_validate({"text": text, "claims": claims})


@pytest.mark.parametrize("value", [0, 1, 5, 200, -3, 0.0, 3.4, 0.05, 10**9, 3.3333333333333335, 1e9])
def test_a_decoy_has_exactly_one_different_number(value):
    original = work("Some text.", value, 77)
    for seed in range(200):
        decoy, planted = make_decoy(original, Random(seed))
        changed = [
            new.id
            for old, new in zip(original.claims, decoy.claims, strict=True)
            if old.value != new.value
        ]
        assert changed == [planted]
        assert [type(c.value) for c in decoy.claims] == [type(c.value) for c in original.claims]


def test_the_number_in_the_text_changes_too():
    original = work("Rated 3.4. Of 13.45 and 3.41, only 3.4 counts.", 3.4)
    decoy, _ = make_decoy(original, Random(1))
    new = decoy.claims[0].value
    assert decoy.text == f"Rated {new}. Of 13.45 and 3.41, only {new} counts."


def test_citations_never_change():
    decoy, _ = make_decoy(work("Sold 1. [c1]", 1), Random(1))
    assert decoy.text == f"Sold {decoy.claims[0].value}. [c1]"


@pytest.mark.parametrize("quote", ["Return it within 30 days.", "It is free", "Free", "no no no"])
def test_a_planted_quote_is_always_different(quote):
    original = Work.model_validate(
        {"text": f"It says {quote} [q1]", "quotes": [{"id": "q1", "file": "a.md", "quote": quote}]}
    )
    for seed in range(100):
        decoy, planted = make_decoy(original, Random(seed))
        assert planted == "q1"
        assert decoy.quotes[0].quote.split() != quote.split()
        assert decoy.quotes[0].quote in decoy.text


def test_shared_numbers_are_avoided():
    """Changing a number used by two claims would give the decoy away."""
    original = work("5 and 5 and 9.", 5, 5, 9)
    assert {make_decoy(original, Random(seed))[1] for seed in range(50)} == {"c3"}


def test_numbers_that_are_also_names_are_avoided():
    """Changing "Lamp 3" to "Lamp 4" in the text would give the decoy away."""
    original = work("Lamp 3 sold 3. Lamp 5 sold 9.", 3, 9)
    original.claims[0].where = [Condition(column="product", test="is", values=["Lamp 3"])]
    assert {make_decoy(original, Random(seed))[1] for seed in range(50)} == {"c2"}


@pytest.mark.parametrize("value", ["3", True, None, float("nan"), float("inf"), 1e15])
def test_claims_must_be_ordinary_numbers(value):
    with pytest.raises(ValidationError):
        work("Text.", value)


def test_claim_ids_must_be_unique():
    claim = {"id": "c1", "file": "a.csv", "measure": "count", "value": 1}
    with pytest.raises(ValidationError):
        Work.model_validate({"text": "Text.", "claims": [claim, claim]})
