"""What each claim means. The analyst and the checker share these definitions,
but calculate the answers with separate code.

Metrics
    review_count       number of reviews
    average_rating     mean rating, rounded half up to 2 decimals
    low_rating_count   number of reviews rated 2 or lower

Filters (any combination)
    product            exact product name
    theme              the text contains one of the theme's phrases, in any case
"""

import re

METRICS = ("review_count", "average_rating", "low_rating_count")
LOW_RATING = 2

THEMES = {
    "delivery": ("courier", "arrived", "deliver"),
    "durability": ("broke", "cracked", "stopped working"),
    "noise": ("noisy", "loud", "buzz"),
    "price": ("overpriced", "expensive", "price"),
}

# Work must state these for all reviews. Otherwise an agent could submit one
# true but useless claim and be paid in trust for it.
REQUIRED_METRICS = METRICS


def unsupported_numbers(text: str, claims: list[dict]) -> list[str]:
    """Numbers in the text that no claim supports."""
    known = {str(claim["value"]) for claim in claims}
    return [number for number in re.findall(r"\d+(?:\.\d+)?", text) if number not in known]


def describe(claim: dict) -> str:
    """Put a claim's meaning into words, without its value."""
    words = {
        "review_count": "Number of reviews",
        "average_rating": "Average rating",
        "low_rating_count": "Number of low ratings",
    }[claim["metric"]]
    if "product" in claim["filter"]:
        words += f" for {claim['filter']['product']}"
    if "theme" in claim["filter"]:
        words += f" about {claim['filter']['theme']}"
    return words
