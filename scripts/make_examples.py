"""Create the example files. Every product, review and date is made up.

The fixed seed means this always writes the same file.
"""

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from random import Random

EXAMPLES = Path(__file__).parent.parent / "examples"

# Product: (share of reviews, chance of a low rating, usual complaint)
PRODUCTS = {
    "Aero Kettle": (0.30, 0.15, "price"),
    "Luma Lamp": (0.25, 0.20, "delivery"),
    "Breeze Fan": (0.25, 0.55, "noise"),
    "Nook Speaker": (0.20, 0.35, "durability"),
}
COMPLAINTS = {
    "delivery": ["The courier left it at the wrong house.", "It arrived two weeks late."],
    "durability": ["It broke within a month.", "The case cracked on day one."],
    "noise": ["It is far too noisy at night.", "There is a loud buzz at every speed."],
    "price": ["It feels overpriced for what it does.", "Too expensive for such a basic item."],
}
PRAISE = [
    "Works exactly as described.",
    "Looks great and does the job.",
    "I use it every day.",
    "Simple to set up and easy to clean.",
]
MIXED = ["It is fine, nothing special.", "Does the job, but I expected a little more."]


# Words that show what a low-rated review complains about.
THEMES = [
    ["courier", "arrived", "deliver"],
    ["broke", "cracked", "stopped working"],
    ["noisy", "loud", "buzz"],
    ["overpriced", "expensive", "price"],
]


def write_task() -> None:
    """The questions a person might ask about the reviews."""

    def ask(measure: str, column: str | None = None, *where: tuple[str, str, list[str]]) -> dict:
        conditions = [{"column": c, "test": test, "values": values} for c, test, values in where]
        return {"file": "reviews.csv", "measure": measure, "column": column, "where": conditions}

    low = ("rating", "at most", ["2"])
    task = {
        "title": "What do customers think of our products?",
        "files": ["reviews.csv"],
        "questions": [
            ask("count"),
            ask("average", "rating"),
            ask("count", None, low),
            *(ask("average", "rating", ("product", "is", [name])) for name in sorted(PRODUCTS)),
            *(ask("count", None, low, ("text", "contains", words)) for words in THEMES),
        ],
    }
    text = json.dumps(task, indent=2) + "\n"
    (EXAMPLES / "reviews_task.json").write_text(text, encoding="utf-8", newline="\n")


POLICY = """\
# Returns policy (made up)

Customers can return any item within 30 days of delivery for a full refund.

If an item is faulty, noisy beyond its stated level or damaged on arrival, we collect it \
for free. For any other reason, the customer pays 4.50 for the collection.

Refunds are sent within 5 working days after the item reaches our warehouse.

We cannot accept returns of personalised items unless they are faulty.
"""


def write_typed_task() -> None:
    """A task in a person's own words, which needs an AI model."""
    task = {
        "title": "Unhappy customers",
        "files": ["reviews.csv", "returns_policy.md"],
        "instructions": "Which product are customers least happy with, and what do they "
        "complain about? What does our returns policy offer them?",
    }
    (EXAMPLES / "returns_policy.md").write_text(POLICY, encoding="utf-8", newline="\n")
    text = json.dumps(task, indent=2) + "\n"
    (EXAMPLES / "typed_task.json").write_text(text, encoding="utf-8", newline="\n")


def write_reviews() -> None:
    random = Random(2026)
    names = list(PRODUCTS)
    shares = [PRODUCTS[name][0] for name in names]
    with (EXAMPLES / "reviews.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["id", "date", "product", "rating", "text"])
        for number in range(1, 201):
            product = random.choices(names, shares)[0]
            _, low_chance, usual = PRODUCTS[product]
            if random.random() < low_chance:
                rating = random.choice([1, 2])
                theme = usual if random.random() < 0.6 else random.choice(list(COMPLAINTS))
                text = random.choice(COMPLAINTS[theme])
            else:
                rating = random.choices([3, 4, 5], [2, 4, 5])[0]
                text = random.choice(MIXED if rating == 3 else PRAISE)
            day = date(2026, 7, 1) + timedelta(days=random.randrange(150))
            writer.writerow([f"r{number:03}", day.isoformat(), product, rating, text])


if __name__ == "__main__":
    write_reviews()
    write_task()
    write_typed_task()
