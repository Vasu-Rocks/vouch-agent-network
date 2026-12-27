"""Create data/reviews.csv. Every product, review and date is made up.

The fixed seed means this always writes the same file.
"""

import csv
from datetime import date, timedelta
from pathlib import Path
from random import Random

OUTPUT = Path(__file__).parent.parent / "data" / "reviews.csv"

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


def main() -> None:
    random = Random(2026)
    names = list(PRODUCTS)
    shares = [PRODUCTS[name][0] for name in names]
    with OUTPUT.open("w", encoding="utf-8", newline="") as file:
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
    main()
