"""Quill with an AI model: plans a task typed in words, and writes the answer."""

import json
from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from agents.ai import AI, MODEL, AIUnavailable
from agents.definitions import OPINION, Question, cite, in_words, one_line, problem_with_text
from agents.writer import Part, Writer
from vouch.jobs import MAX_INSTRUCTIONS
from vouch.tables import groups_in
from vouch.work import MAX_NEW_FILES, problem_with
from vouch.work import MAX_QUESTIONS as MAX_NUMBERS
from vouch.work import Question as QuestionRules

PLAN = f"""\
You lead a small team that does a person's task. Decide what the team needs. Do not do the \
task yourself.

Set needs_files to true if the answer should come from the attached files. Set it to false if \
the task can be done well without them, such as counting, general knowledge or writing. Then \
leave calculations and lookups empty.

Tables: ask for calculations. An analyst works them out exactly.
- measure "count" counts rows and needs no column. The others need a number column.
- for_each repeats a calculation for every group in a column. Use it to compare. It works \
only with columns listed under "groups".
- where limits the rows. All conditions must be true, and any one of a condition's values is \
enough. "at least" and "at most" take exactly one number or YYYY-MM-DD date.
- Use exact file, column and group names. Ask for at most {MAX_NUMBERS} numbers in total, \
counting one for each group.

Documents: ask questions in words. A reader finds exact quotes that answer them.

Changing files: only if the person asks for it.
- create lists new .csv, .txt or .md files, with a short name for each and what it should \
contain. At most {MAX_NEW_FILES}. Nobody can change a file, but a new version can be created. \
The helper who writes files can read attached documents, but not the rows of tables.
- remove lists attached files that the person asked to remove, by exact name. A person \
approves this later, so you do not need to ask.

Ask only for what the task needs. Set possible to false if the team cannot do the task: if it \
needs information that is not in the files and not general knowledge, such as today's news, if \
it asks to remove a file that is not attached, or if it asks for something to be done in the \
world, such as sending a message, buying something or posting. Say why in reason, in one short \
sentence for the person."""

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


ANSWER = """\
You do a person's task yourself, in plain text. No files or tools are involved.

- Do exactly what was asked, and nothing more. No introduction, and no Markdown.
- If you are not sure of a fact, say so. Do not guess.
- Never say that you did something in the world, such as sending a message."""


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


class PlannedFile(BaseModel):
    name: str
    contents: str


class Plan(BaseModel):
    possible: bool
    reason: str
    needs_files: bool
    calculations: list[Calculation]
    lookups: list[Lookup]
    create: list[PlannedFile]
    remove: list[str]


class DirectAnswer(BaseModel):
    text: str


class Line(BaseModel):
    text: str
    evidence: list[str]


class Answer(BaseModel):
    lines: list[Line]
    missing: str


def part_for_files(plan: Plan, files: list[dict[str, Any]]) -> Part | None:
    """The job of creating and removing files, if the person asked for that."""
    attached = {file["name"]: file for file in files}
    unknown = [name for name in plan.remove if name not in attached]
    if unknown:
        raise NotPossible(f"To remove {one_line(unknown[0])}, attach it to the task first")
    lines = [
        f"Create {one_line(new.name)}: {one_line(new.contents)}"
        for new in plan.create[:MAX_NEW_FILES]
    ]
    lines += [f"Remove {name}" for name in plan.remove]
    if not lines:
        return None
    # The helper gets only what it needs: files to remove, and documents to work from.
    needed = [
        file
        for name, file in attached.items()
        if name in plan.remove or (plan.create and file["type"] == "document")
    ]
    return Part(needed, "file.change", instructions="\n".join(lines)[:MAX_INSTRUCTIONS])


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
    description = "Plans any task typed in words, hires agents for each part and writes the answer."
    skills = ["task.lead", "task.plan"]
    permissions = ["data.read", "job.hire", "job.work"]

    def __init__(self, *args: Any, ai: AI) -> None:
        super().__init__(*args)
        self.ai = ai
        # Plans are kept only in memory. After a restart, Quill plans the task again.
        self.plans: dict[str, list[Part]] = {}
        self.file_parts: dict[str, Part | None] = {}

    def _answer(self, offer: dict[str, Any]) -> None:
        if offer["skill"] == "task.plan":
            reason = "I will plan this."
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
                self._give_up(job, str(problem))
                return None
        return self.plans[job["id"]]

    def _give_up(self, job: dict[str, Any], why: str) -> None:
        reason = one_line(f"I cannot do this task. {why[:1].upper()}{why[1:]}.")[:300]
        self.post(f"/jobs/{job['id']}/decline", {"reason": reason})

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
            raise NotPossible(plan.reason.strip().rstrip(".") or "The team cannot do it")
        self.file_parts[job["id"]] = part_for_files(plan, job["files"])
        if not plan.needs_files:
            return []

        questions = to_questions(plan, [file for file in files if file["kinds"]])
        parts = []
        for file in job["files"]:
            if file["type"] == "table":
                wanted = [q for q in questions if q["file"] == file["name"]]
                if wanted:
                    parts.append(Part([file], questions=wanted))
            else:
                asked = [one_line(x.question) for x in plan.lookups if x.file == file["name"]]
                text = "\n".join(line for line in asked if line)[:2000]
                if text:
                    parts.append(Part([file], "document.read", instructions=text))
        if not parts and not self.file_parts[job["id"]]:
            raise NotPossible("The plan did not fit the files")
        return parts

    def compose(self, job: dict[str, Any], evidence: dict[str, Any]) -> tuple[str, str] | None:
        task = job["instructions"] or job["title"]
        if not evidence["claims"] and not evidence["quotes"]:
            return self._compose_without_evidence(job, task)
        try:
            text = self._write(task, evidence)
        except AIUnavailable as problem:
            text, _ = super().compose(job, evidence)
            return text, one_line(f"I used my own template, because {problem}.")[:300]
        count = len(evidence["claims"]) + len(evidence["quotes"])
        return text, f"Claude ({MODEL}) wrote the words, using {count} checked facts and quotes."

    def last_part(self, job: dict[str, Any], evidence: dict[str, Any]) -> Part | None:
        part = self.file_parts.get(job["id"])
        if part is None:
            return None
        facts = "\n".join(in_words(evidence).values())
        if not facts:
            return part
        words = f"{part.instructions}\n\nChecked facts to use:\n{facts}"[:MAX_INSTRUCTIONS]
        return replace(part, instructions=words)

    def _compose_without_evidence(
        self, job: dict[str, Any], task: str
    ) -> tuple[str, str] | None:
        changes = self.get(f"/jobs/{job['id']}")["changes"]
        lines = [f"Created {file['name']}." for file in changes["created"]]
        lines += [f"Removed {file['name']}. You can restore it." for file in changes["removed"]]
        if lines:
            return "\n".join(lines), "The network confirms these changes to files."
        if self.file_parts.get(job["id"]):
            return "No files were changed, because a person refused it.", "The change was refused."
        if self.plans.get(job["id"]):
            return f"The files do not answer this. {OPINION}", "Nothing in the files helped."
        try:
            text = self.ai.ask(ANSWER, f"Task:\n{task}", DirectAnswer).text.strip()
        except AIUnavailable as problem:
            self._give_up(job, str(problem))
            return None
        if not text:
            self._give_up(job, "Claude's answer was empty")
            return None
        return text[:10_000], f"Claude ({MODEL}) wrote this. It has no proof."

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
