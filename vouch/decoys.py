"""Planted mistakes, used to test whether a checker is really checking.

The idea comes from airport security, where fake threat images are added to
X-ray screens to see whether the staff notice.
"""

import re
from collections import Counter
from random import Random, SystemRandom

from vouch.work import Work


def make_decoy(work: Work, random: Random | None = None) -> tuple[Work, str]:
    """Copy the work with one wrong number or quote. Return the copy and the changed ID."""
    random = random or SystemRandom()
    decoy = work.model_copy(deep=True)
    if random.randrange(len(decoy.claims) + len(decoy.quotes)) >= len(decoy.claims):
        quote = random.choice(decoy.quotes)
        original, quote.quote = quote.quote, _misquote(quote.quote, random)
        decoy.text = decoy.text.replace(original, quote.quote)
        return decoy, quote.id

    # Prefer a number that only one claim uses. Changing a shared number in the
    # text would leave the other claim out of step, which would give it away.
    uses = Counter(claim.value for claim in decoy.claims)
    in_names = " ".join(claim.model_dump_json(exclude={"id", "value"}) for claim in decoy.claims)
    choices = [
        claim
        for claim in decoy.claims
        if uses[claim.value] == 1 and str(claim.value) not in in_names
    ] or decoy.claims
    claim = random.choice(choices)

    old = claim.value
    claim.value = _nearby(old, random)
    # "c3" in a citation is not a number, so it must stay as it is.
    whole_number = rf"(?<![\w.]){re.escape(str(old))}(?!\d|\.\d)"
    decoy.text = re.sub(whole_number, str(claim.value), decoy.text)
    return decoy, claim.id


def _misquote(quote: str, random: Random) -> str:
    """Change a number in the quote, or swap two of its words."""
    numbers = list(re.finditer(r"(?<![\w.])\d{1,9}(?![\w]|\.\d)", quote))
    if numbers:
        found = random.choice(numbers)
        return f"{quote[: found.start()]}{_nearby(int(found[0]), random)}{quote[found.end() :]}"
    words = quote.split()
    if len(set(words)) < 2:
        return f"not {quote}"
    first, second = random.sample(range(len(words)), 2)
    while words[first] == words[second]:
        first, second = random.sample(range(len(words)), 2)
    words[first], words[second] = words[second], words[first]
    return " ".join(words)


def _nearby(value: int | float, random: Random) -> int | float:
    """Return a believable but different number, with the same number of decimals."""
    decimals = 0 if isinstance(value, int) else min(6, max(1, len(str(value).partition(".")[2])))
    step = 10**-decimals
    largest_change = max(3 * step, abs(value) * 0.3)
    change = random.randint(1, round(largest_change / step)) * step
    if random.random() < 0.5 and value - change >= 0:
        change = -change
    changed = round(value + change, decimals)
    return int(changed) if isinstance(value, int) else changed
