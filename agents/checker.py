"""Checkers such as Vera: recalculate every claim from the original data.

This uses SQL on purpose. The analyst uses Python, so one bug is unlikely to
make both of them agree on a wrong answer.
"""

import sqlite3
from collections.abc import Sequence
from typing import Any

from agents.client import Agent
from agents.definitions import Question, Table, default_questions, describe, problem_with_text
from vouch.documents import whole_sentences
from vouch.tables import to_number
from vouch.work import TEXT, problem_with, question_key

# Numbers are stored as whole ten-thousandths, so SQL adds them up exactly.
SCALE = 10_000

# Averages are worked out in hundredths, with halves rounded away from zero.
MEASURE_SQL = {
    "sum": "COALESCE(SUM({c}), 0)",
    "smallest": "MIN({c})",
    "largest": "MAX({c})",
    "average": "(2 * ABS(SUM({c})) + 100 * COUNT({c})) / (200 * COUNT({c}))"
    " * CASE WHEN SUM({c}) < 0 THEN -1 ELSE 1 END",
}


def _scaled(cell: str) -> int | None:
    number = to_number(cell)
    return None if number is None else int(number * SCALE)


class Recalculator:
    """The files as SQL tables. Columns are t0, t1... for text and n0, n1... for numbers."""

    def __init__(self, tables: Sequence[Table]) -> None:
        self.kinds = {table["name"]: table["kinds"] for table in tables}
        self.numbers = {table["name"]: number for number, table in enumerate(tables)}
        self.conn = sqlite3.connect(":memory:")
        self.conn.create_function("fold", 1, str.casefold, deterministic=True)
        for number, table in enumerate(tables):
            columns = list(table["kinds"])
            names = [f"t{i} TEXT" for i in range(len(columns))]
            names += [f"n{i} INTEGER" for i in range(len(columns))]
            self.conn.execute(f"CREATE TABLE file{number} ({', '.join(names)})")
            number_columns = {c for c in columns if table["kinds"][c] == "number"}
            self.conn.executemany(
                f"INSERT INTO file{number} VALUES ({', '.join('?' * len(names))})",
                (
                    [row[c] for c in columns]
                    + [_scaled(row[c]) if c in number_columns else None for c in columns]
                    for row in table["rows"]
                ),
            )

    def close(self) -> None:
        self.conn.close()

    def answer(self, q: Question) -> int | float | None:
        """The right answer, or None if there is nothing to measure."""
        columns = list(self.kinds[q["file"]])
        conditions, values = ["1"], []
        for condition in q["where"]:
            sql, extra = self._condition(q["file"], columns, condition)
            conditions.append(sql)
            values += extra
        measure = "COUNT(*)"
        if q["measure"] != "count":
            measure = MEASURE_SQL[q["measure"]].format(c=f"n{columns.index(q['column'])}")
        source = f"file{self.numbers[q['file']]}"
        sql = f"SELECT {measure} FROM {source} WHERE {' AND '.join(conditions)}"
        result = self.conn.execute(sql, values).fetchone()[0]
        if result is None or q["measure"] == "count":
            return result
        scale = 100 if q["measure"] == "average" else SCALE
        return result // scale if result % scale == 0 else result / scale

    def _condition(
        self, file: str, columns: list[str], condition: dict[str, Any]
    ) -> tuple[str, list[Any]]:
        index, test = columns.index(condition["column"]), condition["test"]
        values: list[Any] = condition["values"]
        if test == "contains":
            found = " OR ".join(f"instr(fold(t{index}), fold(?))" for _ in values)
            return f"({found})", values
        column = f"t{index}"
        if self.kinds[file][condition["column"]] == "number":
            column, values = f"n{index}", [_scaled(value) for value in values]
        if test in ("is", "is not"):
            same = " OR ".join(f"{column} = ?" for _ in values)
            return f"{'NOT ' if test == 'is not' else ''}COALESCE({same}, 0)", values
        return f"(t{index} != '' AND {column} {'>=' if test == 'at least' else '<='} ?)", values


def find_mistakes(
    files: Sequence[dict[str, Any]],
    work: dict[str, Any],
    questions: Sequence[Question] = (),
    instructions: str = "",
) -> dict[str, str]:
    """Return {claim ID, quote ID or "text": what is wrong with it}."""
    tables = [file for file in files if file["kinds"]]
    documents = {file["name"]: file["text"] for file in files if not file["kinds"]}
    # A task typed in words has no fixed list of questions to answer.
    asked = questions or ([] if instructions else default_questions(tables))
    data = Recalculator(tables)
    mistakes = {}
    try:
        for claim in work["claims"]:
            problem = problem_with(claim, data.kinds)
            expected = None if problem else data.answer(claim)
            if problem:
                mistakes[claim["id"]] = f"{claim['id']} cannot be checked, because {problem}"
            elif expected is None:
                mistakes[claim["id"]] = f"{claim['id']} has no data behind it"
            elif claim["value"] != expected:
                mistakes[claim["id"]] = f"{claim['id']} says {claim['value']}, not {expected}"

        # Otherwise an agent could submit one true but useless claim and be paid for it.
        answered = {question_key(claim) for claim in work["claims"]}
        missing = [
            describe(q)
            for q in asked
            if question_key(q) not in answered and data.answer(q) is not None
        ]
    finally:
        data.close()

    for quote in work.get("quotes", []):
        whole = whole_sentences(documents.get(quote["file"], ""), quote["quote"])
        if whole is None:
            mistakes[quote["id"]] = f"{quote['id']} is not in {quote['file']}"
        elif whole != " ".join(quote["quote"].split()):
            mistakes[quote["id"]] = f"{quote['id']} leaves out part of a sentence: '{whole}'"

    problem = problem_with_text(work, asked, instructions)
    if problem:
        mistakes[TEXT] = problem
    if missing:
        mistakes[TEXT] = f"missing {', '.join(missing)}"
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
        verdict, wrong, reason = self.examine(check, self.get(f"/jobs/{check['job_id']}/data"))
        # The network accepts reasons of up to 300 characters.
        short = reason if len(reason) <= 300 else f"{reason[:297]}..."
        body = {"verdict": verdict, "wrong_claims": wrong, "reason": short}
        self.post(f"/checks/{check['id']}", body)
        return True

    def examine(
        self, check: dict[str, Any], files: Sequence[dict[str, Any]]
    ) -> tuple[str, list[str], str]:
        """Return the verdict, the IDs of anything wrong, and the reason."""
        work = check["content"]
        if not work["claims"] and not work["quotes"]:
            problem, note = self.judge_without_proof(check)
            verdict = {None: "unsure", True: "fail", False: "pass"}[problem]
            return verdict, [TEXT] if problem else [], note
        mistakes = find_mistakes(files, work, check["questions"], check["instructions"])
        if mistakes:
            listed = "; ".join(mistakes.values())
            return "fail", list(mistakes), f"Found {len(mistakes)} wrong: {listed}."

        found = []
        if work["claims"]:
            found.append(f"All {len(work['claims'])} claims match the data.")
        if work["quotes"]:
            found.append(f"All {len(work['quotes'])} quotes are in the documents.")
        problem, note = self.judge_wording(check, files)
        if problem is None:
            return "unsure", [], " ".join([*found, note])
        if problem:
            return "fail", [TEXT], f"The wording is wrong: {note}"
        return "pass", [], " ".join([*found, note]).strip()

    def judge_without_proof(self, check: dict[str, Any]) -> tuple[bool | None, str]:
        """Is there a problem with work that has no claims or quotes to check?"""
        return None, "This has no proof, so judging it needs a person or an AI model."

    def judge_wording(
        self, check: dict[str, Any], files: Sequence[dict[str, Any]]
    ) -> tuple[bool | None, str]:
        """Is there a problem with what the words say? None means this checker cannot tell."""
        if check["instructions"]:
            return None, "Judging whether they answer the task needs a person or an AI model."
        return False, ""
