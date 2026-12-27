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
    words = {
        "count": "number of rows",
        "sum": f"total {q['column']}",
        "average": f"average {q['column']}",
        "smallest": f"smallest {q['column']}",
        "largest": f"largest {q['column']}",
    }[q["measure"]]
    if q["where"]:
        words += " where " + " and ".join(describe_condition(c) for c in q["where"])
    return words


def describe_condition(condition: dict[str, Any]) -> str:
    test = condition["test"]
    verb = test if test in ("is", "is not", "contains") else f"is {test}"
    return f"{condition['column']} {verb} {listing(condition['values'], 'or')}"


def listing(words: Sequence[str], joiner: str = "and") -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} {joiner} {words[-1]}"


def unsupported_numbers(
    text: str, claims: Iterable[dict[str, Any]], questions: Iterable[Question] = ()
) -> list[str]:
    """Numbers in the text that no claim supports.

    Numbers inside names, such as a product called "Lamp 3", are allowed.
    """
    claims = list(claims)
    known = {str(claim["value"]) for claim in claims}
    for q in [*claims, *questions]:
        names = [q["file"], q["column"] or ""]
        for condition in q["where"]:
            names += [condition["column"], *condition["values"]]
        for name in names:
            known.update(NUMBER.findall(name))
    return [number for number in NUMBER.findall(text) if number not in known]
