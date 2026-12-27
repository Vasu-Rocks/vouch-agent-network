"""What questions and claims mean. The analyst and the checker share these
definitions, but calculate the answers with separate code.

Measures
    count       number of rows
    sum         total of a column
    average     mean of a column, rounded to 2 decimals (halves away from zero)
    smallest    lowest number in a column
    largest     highest number in a column

Conditions
    is, is not      exact text, or an equal number in a number column
    contains        the text includes the value, in any case
    at least/most   compares numbers, or dates written as YYYY-MM-DD

Blank cells are left out of every measure, and only "is not" matches them.
An average, smallest or largest of no numbers has no answer.
"""

import re
from collections.abc import Iterable, Sequence
from typing import Any

Question = dict[str, Any]
Table = dict[str, Any]  # name, kinds (column: "number", "date" or "text") and rows

NUMBER = re.compile(r"(?:(?<![\w.])-)?\d+(?:\.\d+)?", re.ASCII)
CITATION = re.compile(r" \[(c\d{1,3}(?:, c\d{1,3})*)\]$", re.ASCII)

# Limits on the questions asked when a person adds a file without any.
MAX_GROUPS = 6
MAX_NUMBER_COLUMNS = 3


def question(
    file: str, measure: str, column: str | None = None, *where: tuple[str, str, list[str]]
) -> Question:
    conditions = [{"column": c, "test": test, "values": values} for c, test, values in where]
    return {"file": file, "measure": measure, "column": column, "where": conditions}


def default_questions(tables: Sequence[Table]) -> list[Question]:
    """What to work out when nobody asked anything specific: at most 12 per file."""
    return [q for table in tables for q in _defaults_for(table)]


def _defaults_for(table: Table) -> list[Question]:
    file, kinds, rows = table["name"], table["kinds"], table["rows"]
    questions = [question(file, "count")]
    numbers = [c for c, kind in kinds.items() if kind == "number" and not _is_id(c)]
    numbers = numbers[:MAX_NUMBER_COLUMNS]
    questions += [question(file, "average", column) for column in numbers]
    if numbers:
        questions += [question(file, measure, numbers[0]) for measure in ("smallest", "largest")]

    for column in kinds:
        groups = {row[column] for row in rows if row[column]}
        is_group = 2 <= len(groups) <= MAX_GROUPS and len(groups) < len(rows)
        if kinds[column] == "text" and is_group and all(len(g) <= 200 for g in groups):
            measure, target = ("average", numbers[0]) if numbers else ("count", None)
            questions += [
                question(file, measure, target, (column, "is", [g])) for g in sorted(groups)
            ]
            break
    return questions


def _is_id(column: str) -> bool:
    """An average of ID numbers would mean nothing."""
    return re.split(r"[\s_-]", column.lower())[-1] in ("id", "no", "number", "code")


def describe(q: Question) -> str:
    """Put a question or claim into words, without its value."""
    column = one_line(q["column"] or "")
    words = {
        "count": "number of rows",
        "sum": f"total {column}",
        "average": f"average {column}",
        "smallest": f"smallest {column}",
        "largest": f"largest {column}",
    }[q["measure"]]
    if q["where"]:
        words += " where " + " and ".join(describe_condition(c) for c in q["where"])
    return words


def describe_condition(condition: dict[str, Any]) -> str:
    test = condition["test"]
    verb = test if test in ("is", "is not", "contains") else f"is {test}"
    values = [one_line(value) for value in condition["values"]]
    return f"{one_line(condition['column'])} {verb} {listing(values, 'or')}"


def one_line(name: str) -> str:
    """Names in files can contain line breaks, but a statement must stay on one line."""
    return " ".join(name.split())


def listing(words: Sequence[str], joiner: str = "and") -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} {joiner} {words[-1]}"


def cite(statement: str, claims: Iterable[dict[str, Any]]) -> str:
    """End a statement with the claims that prove it, such as "The total is 5. [c1, c2]"."""
    return f"{statement} [{', '.join(claim['id'] for claim in claims)}]"


def problem_with_text(
    text: str, claims: Sequence[dict[str, Any]], questions: Iterable[Question] = ()
) -> str | None:
    """Check that every number in the text matches a claim cited on the same line.

    Numbers inside names, such as a product called "Lamp 3", need no proof.
    """
    in_names = set()
    for q in [*claims, *questions]:
        names = [q["file"], q["column"] or ""]
        for condition in q["where"]:
            names += [condition["column"], *condition["values"]]
        for name in names:
            in_names.update(NUMBER.findall(name))

    values = {claim["id"]: str(claim["value"]) for claim in claims}
    for line in text.splitlines():
        found = CITATION.search(line)
        cited = found[1].split(", ") if found else []
        for claim_id in cited:
            if claim_id not in values:
                return f"the text cites {claim_id}, which does not exist"
        allowed = in_names | {values[claim_id] for claim_id in cited}
        for number in NUMBER.findall(line[: found.start()] if found else line):
            if number not in allowed:
                return f"the number {number} in the text does not match a claim cited beside it"
    return None
