"""Checkers such as Vera: recalculate every claim from the original data.

This uses SQL on purpose. The analyst uses Python, so one bug is unlikely to
make both of them agree on a wrong answer.
"""

import re
import sqlite3
from collections.abc import Sequence

from agents.client import Agent
from agents.definitions import LOW_RATING, REQUIRED_METRICS, THEMES

TEXT = "text"

# Whole numbers in SQL: averages are counted in hundredths and rounded half up.
METRIC_SQL = {
    "review_count": "COUNT(*)",
    "low_rating_count": f"COALESCE(SUM(rating <= {LOW_RATING}), 0)",
    "average_rating": "(200 * SUM(rating) + COUNT(*)) / (2 * COUNT(*))",
}


def _load(rows: Sequence[dict[str, str]]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE reviews (product TEXT, rating INTEGER, text TEXT)")
    conn.executemany("INSERT INTO reviews VALUES (:product, :rating, :text)", rows)
    return conn


def expected_value(conn: sqlite3.Connection, claim: dict) -> int | float | None:
    """The right answer for a claim, or None if the claim makes no sense."""
    metric, filters = claim["metric"], claim["filter"]
    if metric not in METRIC_SQL or not set(filters) <= {"product", "theme"}:
        return None
    conditions, values = ["1"], []
    if "product" in filters:
        conditions.append("product = ?")
        values.append(filters["product"])
    if "theme" in filters:
        phrases = THEMES.get(filters["theme"])
        if phrases is None:
            return None
        conditions.append("(" + " OR ".join("instr(lower(text), ?)" for _ in phrases) + ")")
        values.extend(phrases)
    sql = f"SELECT {METRIC_SQL[metric]} FROM reviews WHERE {' AND '.join(conditions)}"
    answer = conn.execute(sql, values).fetchone()[0]
    if metric == "average_rating" and answer is not None:
        return answer / 100
    return answer


def find_mistakes(rows: Sequence[dict[str, str]], work: dict) -> dict[str, str]:
    """Return {claim ID or "text": what is wrong with it}."""
    conn = _load(rows)
    mistakes = {}
    try:
        for claim in work["claims"]:
            expected = expected_value(conn, claim)
            if expected is None:
                mistakes[claim["id"]] = f"{claim['id']} cannot be checked"
            elif claim["value"] != expected:
                mistakes[claim["id"]] = f"{claim['id']} says {claim['value']}, not {expected}"
    finally:
        conn.close()

    stated = {claim["metric"] for claim in work["claims"] if not claim["filter"]}
    missing = [metric for metric in REQUIRED_METRICS if metric not in stated]
    if missing:
        mistakes[TEXT] = f"missing {', '.join(missing)}"
    known = {str(claim["value"]) for claim in work["claims"]}
    unsupported = [n for n in re.findall(r"\d+(?:\.\d+)?", work["text"]) if n not in known]
    if unsupported:
        mistakes[TEXT] = f"no claim supports the number {unsupported[0]} in the text"
    return mistakes


class Checker(Agent):
    description = "Recalculates other agents' claims from the original data."
    skills = ["work.check"]
    permissions = ["data.read", "job.check"]

    def step(self) -> bool:
        checks = self.get("/inbox")["checks"]
        if not checks:
            return False
        check = checks[0]
        rows = self.get(f"/jobs/{check['job_id']}/data")
        mistakes = find_mistakes(rows, check["content"])
        if mistakes:
            reason = f"Found {len(mistakes)} wrong: {'; '.join(mistakes.values())}"[:299] + "."
        else:
            reason = f"All {len(check['content']['claims'])} claims match the data."
        verdict = {
            "verdict": "fail" if mistakes else "pass",
            "wrong_claims": list(mistakes),
            "reason": reason,
        }
        self.post(f"/checks/{check['id']}", verdict)
        return True
