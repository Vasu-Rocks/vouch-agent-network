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
CITATION = re.compile(r" \[([cq]\d{1,3}(?:, [cq]\d{1,3})*)\]$", re.ASCII)
OPINION = "[opinion]"  # Ends a line that no evidence can prove.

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
    return [q for table in tables if table["kinds"] for q in _defaults_for(table)]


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


def report_changes(changes: dict[str, list[dict[str, Any]]]) -> str:
    """What the network did to files, in words. Empty if it did nothing."""
    lines = [f"Created {file['name']}." for file in changes["created"]]
    lines += [f"Removed {file['name']}. You can restore it." for file in changes["removed"]]
    return "\n".join(lines)


def listing(words: Sequence[str], joiner: str = "and") -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} {joiner} {words[-1]}"


def in_words(evidence: dict[str, Any]) -> dict[str, str]:
    """Each claim and quote as a sentence, by ID."""
    facts = {c["id"]: f"{c['file']}, {describe(c)}: {c['value']}" for c in evidence["claims"]}
    return facts | {
        q["id"]: f"{q['file']} says: {one_line(q['quote'])}" for q in evidence["quotes"]
    }


def cite(statement: str, evidence: Iterable[dict[str, Any]]) -> str:
    """End a statement with the evidence for it, such as "The total is 5. [c1, q2]"."""
    return f"{statement} [{', '.join(item['id'] for item in evidence)}]"


def problem_with_text(
    work: dict[str, Any], questions: Iterable[Question] = (), instructions: str = ""
) -> str | None:
    """Check that every number in the text matches evidence cited on the same line.

    Numbers inside names, such as a product called "Lamp 3", need no proof. Neither do
    numbers that the person used when typing the task.
    """
    claims, quotes = work["claims"], work.get("quotes", [])
    in_names = set(NUMBER.findall(instructions))
    for quote in quotes:
        in_names.update(NUMBER.findall(quote["file"]))
    for q in [*claims, *questions]:
        names = [q["file"], q["column"] or ""]
        for condition in q["where"]:
            names += [condition["column"], *condition["values"]]
        for name in names:
            in_names.update(NUMBER.findall(name))

    values = {claim["id"]: {str(claim["value"])} for claim in claims}
    values |= {quote["id"]: set(NUMBER.findall(quote["quote"])) for quote in quotes}
    for line in work["text"].splitlines():
        found = CITATION.search(line)
        cited = found[1].split(", ") if found else []
        allowed = set(in_names)
        for cited_id in cited:
            if cited_id not in values:
                return f"the text cites {cited_id}, which does not exist"
            allowed |= values[cited_id]
        for number in NUMBER.findall(line[: found.start()] if found else line):
            if number not in allowed:
                return f"the number {number} in the text does not match evidence cited beside it"
    return None
