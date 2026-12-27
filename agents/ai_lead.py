"""Quill with an AI model: plans a task typed in words, and writes the answer."""

import json
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from agents.ai import AI, MODEL, AIUnavailable
from agents.definitions import OPINION, Question, cite, in_words, one_line, problem_with_text
from agents.writer import Part, Writer
from vouch.tables import groups_in
from vouch.work import MAX_QUESTIONS as MAX_NUMBERS
from vouch.work import Question as QuestionRules
from vouch.work import problem_with

PLAN = f"""\
You lead a small team that answers a person's task using only the files they gave. Decide \
what the team should look up. Do not answer the task yourself.

Tables: ask for calculations. An analyst works them out exactly.
- measure "count" counts rows and needs no column. The others need a number column.
- for_each repeats a calculation for every group in a column. Use it to compare. It works \
only with columns listed under "groups".
- where limits the rows. All conditions must be true, and any one of a condition's values is \
enough. "at least" and "at most" take exactly one number or YYYY-MM-DD date.
- Use exact file, column and group names. Ask for at most {MAX_NUMBERS} numbers in total, \
counting one for each group.

Documents: ask questions in words. A reader finds exact quotes that answer them.

Ask only for what the task needs. Set possible to false if the files cannot help with the \
task, or if it asks for something to be done in the world, such as sending a message, buying \
something or posting. Say why in reason, in one short sentence for the person."""

WRITE = """\
You write the final answer to a person's task from evidence that was already checked.

- Answer the task directly in the first line. Use 3 to 8 short lines of plain text in total.
- For each line, list the IDs of the evidence that proves it, such as c1 or q2.
- Copy numbers exactly as given, in digits. Do not calculate new ones, such as differences or \
percentages.
- A line with no evidence is shown to the person as opinion. Use one only for advice, or if \
the task asks for an opinion, and put no numbers in it.
- Do not claim that one thing caused another unless a quote says so.
- In missing, say what the evidence does not answer. Leave it empty if nothing is missing."""


class NotPossible(Exception):
    """The files or the agents cannot do this task. The message says why."""


class Condition(BaseModel):
    column: str
    test: Literal["is", "is not", "contains", "at least", "at most"]
    values: list[str]


class Calculation(BaseModel):
    file: str
    measure: Literal["count", "sum", "average", "smallest", "largest"]
    column: str | None
    for_each: str | None
    where: list[Condition]


class Lookup(BaseModel):
    file: str
    question: str


class Plan(BaseModel):
    possible: bool
    reason: str
    calculations: list[Calculation]
    lookups: list[Lookup]


class Line(BaseModel):
    text: str
    evidence: list[str]


class Answer(BaseModel):
    lines: list[Line]
    missing: str


def to_questions(plan: Plan, files: list[dict[str, Any]]) -> list[Question]:
    """Turn the plan into exact questions, leaving out any that do not fit the files."""
    kinds = {file["name"]: file["kinds"] for file in files}
    groups = {file["name"]: groups_in(file["kinds"], file["rows"]) for file in files}
    questions = []
    for wanted in plan.calculations:
        where = [condition.model_dump() for condition in wanted.where]
        versions = [where]
        if wanted.for_each:
            names = groups.get(wanted.file, {}).get(wanted.for_each, [])
            # The group goes last, because answers compare claims by their last condition.
            versions = [
                [*where, {"column": wanted.for_each, "test": "is", "values": [name]}]
                for name in names
            ]
        for conditions in versions:
            try:
                question = QuestionRules(
                    file=wanted.file,
                    measure=wanted.measure,
                    column=None if wanted.measure == "count" else wanted.column,
                    where=conditions,
                ).model_dump()
            except ValidationError:
                continue
            if problem_with(question, kinds) is None and question not in questions:
                questions.append(question)
    return questions[:MAX_NUMBERS]


class AILead(Writer):
    description = "Plans tasks typed in words, hires agents for each part and writes the answer."
    skills = ["task.lead", "task.plan"]
    permissions = ["data.read", "job.hire", "job.work"]

    def __init__(self, *args: Any, ai: AI) -> None:
        super().__init__(*args)
        self.ai = ai
        # Plans are kept only in memory. After a restart, Quill plans the task again.
        self.plans: dict[str, list[Part]] = {}

    def _answer(self, offer: dict[str, Any]) -> None:
        if offer["skill"] == "task.plan":
            reason = "I will look at the files and plan this."
            self.post(f"/jobs/{offer['id']}/accept", {"reason": reason})
        else:
            super()._answer(offer)

    def plan(self, job: dict[str, Any]) -> list[Part] | None:
        if job["skill"] != "task.plan":
            return super().plan(job)
        if job["id"] not in self.plans:
            try:
                self.plans[job["id"]] = self._plan_in_words(job)
            except (AIUnavailable, NotPossible) as problem:
                reason = f"I cannot do this task. {str(problem)[:1].upper()}{str(problem)[1:]}."
                self.post(f"/jobs/{job['id']}/decline", {"reason": one_line(reason)[:300]})
                return None
        return self.plans[job["id"]]

    def _plan_in_words(self, job: dict[str, Any]) -> list[Part]:
        files = self.get(f"/jobs/{job['id']}/data")
        # Claude sees column and group names, but not the rows of a table.
        about = [
            {
                "file": file["name"],
                "columns": file["kinds"],
                "rows": len(file["rows"]),
                "groups": groups_in(file["kinds"], file["rows"]),
            }
            if file["kinds"]
            else {"file": file["name"], "document": True}
            for file in files
        ]
        message = f"Task:\n{job['instructions']}\n\nFiles:\n{json.dumps(about, ensure_ascii=False)}"
        plan = self.ai.ask(PLAN, message, Plan)
        if not plan.possible:
            raise NotPossible(plan.reason.strip().rstrip(".") or "The files cannot answer it")

        questions = to_questions(plan, [file for file in files if file["kinds"]])
        parts = []
        for file in job["files"]:
            if file["type"] == "table":
                wanted = [q for q in questions if q["file"] == file["name"]]
                if wanted:
                    parts.append(Part(file, questions=wanted))
            else:
                asked = [one_line(x.question) for x in plan.lookups if x.file == file["name"]]
                text = "\n".join(line for line in asked if line)[:2000]
                if text:
                    parts.append(Part(file, "document.read", instructions=text))
        if not parts:
            raise NotPossible("The plan did not fit the files")
        return parts

    def compose(self, job: dict[str, Any], evidence: dict[str, Any]) -> tuple[str, str]:
        task = job["instructions"] or job["title"]
        try:
            text = self._write(task, evidence)
        except AIUnavailable as problem:
            text, _ = super().compose(job, evidence)
            return text or f"The files do not answer this. {OPINION}", one_line(
                f"I used my own template, because {problem}."
            )[:300]
        count = len(evidence["claims"]) + len(evidence["quotes"])
        return text, f"Claude ({MODEL}) wrote the words, using {count} checked facts and quotes."

    def _write(self, task: str, evidence: dict[str, Any]) -> str:
        facts = in_words(evidence)
        listed = "\n".join(f"{item}: {fact}" for item, fact in facts.items())
        message = f"Task:\n{task}\n\nEvidence:\n{listed or 'None was found.'}"
        answer = self.ai.ask(WRITE, message, Answer)

        known = {item["id"]: item for item in [*evidence["claims"], *evidence["quotes"]]}
        lines = []
        for line in answer.lines:
            text = one_line(line.text)
            if not set(line.evidence) <= set(known):
                raise AIUnavailable("Claude cited evidence that does not exist")
            cited = [known[item] for item in dict.fromkeys(line.evidence)]
            if text:
                lines.append(cite(text, cited) if cited else f"{text} {OPINION}")
        if answer.missing.strip():
            lines.append(f"Not answered by the files: {one_line(answer.missing)} {OPINION}")
        text = "\n".join(lines)
        if not text or len(text) > 5000:
            raise AIUnavailable("Claude's answer was empty or too long")
        problem = problem_with_text({"text": text, **evidence}, (), task)
        if problem:
            raise AIUnavailable(f"Claude's answer failed proofreading ({problem})")
        return text
