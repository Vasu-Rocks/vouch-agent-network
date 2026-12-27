"""Analysts such as Ada: read the reviews and turn them into numbered claims."""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from agents.client import Agent
from agents.definitions import LOW_RATING, METRICS, THEMES, describe

Row = dict[str, str]


def _matches(row: Row, filters: dict[str, str]) -> bool:
    if "product" in filters and row["product"] != filters["product"]:
        return False
    if "theme" in filters:
        text = row["text"].lower()
        return any(phrase in text for phrase in THEMES[filters["theme"]])
    return True


def measure(rows: Sequence[Row], metric: str, filters: dict[str, str]) -> int | float:
    ratings = [int(row["rating"]) for row in rows if _matches(row, filters)]
    if metric == "review_count":
        return len(ratings)
    if metric == "low_rating_count":
        return sum(rating <= LOW_RATING for rating in ratings)
    average = Decimal(sum(ratings)) / len(ratings)
    return float(average.quantize(Decimal("0.01"), ROUND_HALF_UP))


def analyse(rows: Sequence[Row]) -> dict:
    """Measure everything, each product, and what the low ratings complain about."""
    products = sorted({row["product"] for row in rows})
    questions = [(metric, {}) for metric in METRICS]
    questions += [("average_rating", {"product": product}) for product in products]
    questions += [("low_rating_count", {"theme": theme}) for theme in THEMES]

    claims = [
        {"id": f"c{number}", "metric": metric, "filter": f, "value": measure(rows, metric, f)}
        for number, (metric, f) in enumerate(questions, start=1)
    ]
    text = "\n".join(f"{describe(claim)}: {claim['value']}." for claim in claims)
    return {"text": text, "claims": claims}


class Analyst(Agent):
    description = "Turns customer reviews into numbered, checkable facts."
    skills = ["reviews.analyze"]
    permissions = ["data.read", "job.work"]

    def step(self) -> bool:
        offers = self.get("/inbox")["offers"]
        if not offers:
            return False
        job = offers[0]
        self.post(f"/jobs/{job['id']}/accept", {"reason": "I can measure these reviews."})
        rows = self.get(f"/jobs/{job['id']}/data")
        work = self.do_work(rows)
        reason = f"I measured {len(rows)} reviews and made {len(work['claims'])} claims."
        self.post(f"/jobs/{job['id']}/submit", {"work": work, "reason": reason})
        return True

    def do_work(self, rows: Sequence[Row]) -> dict:
        return analyse(rows)
