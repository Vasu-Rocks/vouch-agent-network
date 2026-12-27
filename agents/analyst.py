"""Analysts such as Ada: answer questions about any table with numbered claims."""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from agents.client import Agent
from agents.definitions import Question, Table, cite, default_questions, describe
from vouch.tables import to_number

Row = dict[str, str]


def _matches(row: Row, condition: dict[str, Any], kind: str) -> bool:
    cell, test, values = row[condition["column"]], condition["test"], condition["values"]
    if test == "contains":
        return any(value.casefold() in cell.casefold() for value in values)
    if test in ("is", "is not"):
        if kind == "number":
            same = bool(cell) and to_number(cell) in map(to_number, values)
        else:
            same = cell in values
        return same == (test == "is")
    if not cell:
        return False
    left, right = (to_number(cell), to_number(values[0])) if kind == "number" else (cell, values[0])
    return left >= right if test == "at least" else left <= right


def _plain(number: Decimal) -> int | float:
    return int(number) if number == int(number) else float(number)


def measure(table: Table, q: Question) -> int | float | None:
    """The answer to a question, or None if there is nothing to measure."""
    kinds = table["kinds"]
    rows = [
        row
        for row in table["rows"]
        if all(_matches(row, c, kinds[c["column"]]) for c in q["where"])
    ]
    if q["measure"] == "count":
        return len(rows)
    numbers = [to_number(row[q["column"]]) for row in rows if row[q["column"]]]
    if q["measure"] == "sum":
        return _plain(sum(numbers, Decimal(0)))
    if not numbers:
        return None
    if q["measure"] == "smallest":
        return _plain(min(numbers))
    if q["measure"] == "largest":
        return _plain(max(numbers))
    return _plain((sum(numbers) / len(numbers)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def analyse(tables: Sequence[Table], questions: Sequence[Question] = ()) -> dict[str, Any]:
    """Answer every question that has an answer, and say which ones do not."""
    by_name = {table["name"]: table for table in tables}
    claims, lines = [], []
    for q in questions or default_questions(tables):
        value = measure(by_name[q["file"]], q)
        if value is None:
            lines.append(f"No data to work out the {describe(q)}.")
        else:
            claims.append({**q, "id": f"c{len(claims) + 1}", "value": value})
            lines.append(cite(f"The {describe(q)} is {value}.", claims[-1:]))
    if not claims:  # Work needs at least one claim, so state the size of the file.
        rows = Question(file=tables[0]["name"], measure="count", column=None, where=[])
        claims.append({**rows, "id": "c1", "value": len(tables[0]["rows"])})
    return {"text": "\n".join(lines), "claims": claims}


class Analyst(Agent):
    description = "Answers questions about any table with numbered, checkable facts."
    skills = ["table.analyze"]
    permissions = ["data.read", "job.work"]

    def step(self) -> bool:
        offers = self.get("/inbox")["offers"]
        if not offers:
            return False
        job = offers[0]
        self.post(f"/jobs/{job['id']}/accept", {"reason": "I can work with these tables."})
        tables = self.get(f"/jobs/{job['id']}/data")
        work = self.do_work(tables, self.get(f"/jobs/{job['id']}")["questions"])
        rows = sum(len(table["rows"]) for table in tables)
        reason = f"I measured {rows} rows and made {len(work['claims'])} claims."
        self.post(f"/jobs/{job['id']}/submit", {"work": work, "reason": reason})
        return True

    def do_work(self, tables: Sequence[Table], questions: Sequence[Question]) -> dict[str, Any]:
        return analyse(tables, questions)
