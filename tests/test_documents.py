"""Quotes must be whole sentences, because part of one can say the opposite."""

import pytest

from vouch.documents import sentences, whole_sentences

POLICY = """# Returns
We cannot
accept returns of gifts. The fee is Rs. 500, e.g. for a lamp! Is it free? "No." Ask us.

- Lamps are free
- Fans are not
1. Call us
"""


def test_sentences():
    assert sentences(POLICY) == [
        "# Returns",
        "We cannot accept returns of gifts.",
        "The fee is Rs. 500, e.g. for a lamp!",
        "Is it free?",
        '"No."',
        "Ask us.",
        "- Lamps are free",
        "- Fans are not",
        "1. Call us",
    ]


def test_hindi_sentences():
    assert len(sentences("\u0926\u0941\u0915\u093e\u0928 \u0964 \u0918\u0930 \u0964")) == 2


def test_long_lists_without_full_stops_are_split_into_lines():
    lines = [f"Item number {n}" for n in range(100)]
    assert sentences("\n".join(lines)) == lines


@pytest.mark.parametrize(
    "quote, whole",
    [
        ("accept returns of gifts.", "We cannot accept returns of gifts."),
        ("We cannot\n  accept returns of gifts.", "We cannot accept returns of gifts."),
        ("gifts. The fee", "We cannot accept returns of gifts. The fee is Rs. 500, e.g. for a lamp!"),
        ("Is it free?", "Is it free?"),
        ("ree?", None),
        ("We accept returns", None),
        ("  ", None),
    ],
)
def test_whole_sentences(quote, whole):
    assert whole_sentences(POLICY, quote) == whole


def test_a_sentence_that_also_appears_inside_another_is_still_whole():
    assert whole_sentences("Do not say Yes. Yes.", "Yes.") == "Yes."
