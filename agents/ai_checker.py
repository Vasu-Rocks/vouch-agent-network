"""Vera with an AI model: also judges whether the words follow from the evidence."""

from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from agents import small_model
from agents.ai import AI, AIUnavailable
from agents.checker import Checker
from agents.definitions import (
    CITATION,
    OPINION,
    cite,
    describe,
    in_words,
    one_line,
    report_changes,
)
from agents.writer import write_answer

JUDGE = f"""\
You check another writer's work before a person relies on it. The numbers and quotes in the \
evidence were already confirmed. Judge only whether the lines are honest about them.

Report a line as a problem if:
- the evidence it cites does not support what it says, or says something different
- it states a fact but cites no evidence and is not marked {OPINION}
- it claims that one thing caused another, and no cited quote says so

Do not report style, or a line marked {OPINION} that gives advice, gives an opinion or says \
what is missing. Headings such as "From sales.csv:" are fine. Report only clear problems.

Set answers_task to false only if the lines are about something other than the task, and do \
not say what is missing."""


JUDGE_WITHOUT_PROOF = """\
You check another agent's work before a person relies on it. It comes with no proof, so use \
your own judgement. Do the task in your head first, and compare.

Set does_the_task to false if the work:
- does something other than what was asked, or leaves part of it out
- says something you know is wrong, or gives facts about attached files without any proof
- claims to have done something in the world, such as sending a message
- creates or removes a file that the task does not ask for, or puts something in a file that \
the task does not support

"Changes that really happened" comes from the network and is always true. If the work says \
that a person refused a change to files, that is a good enough answer. Do not object to style. \
Say why in reason, in one short sentence."""


class Opinion(BaseModel):
    reason: str
    does_the_task: bool


class Problem(BaseModel):
    line: int
    problem: str


class Judgement(BaseModel):
    problems: list[Problem]
    answers_task: bool


def standard_lines(work: dict[str, Any]) -> set[str]:
    """Lines that ordinary code writes from the claims. They need no judging."""
    lines = set(write_answer(work["claims"], [], work["quotes"]).splitlines())
    lines |= {cite(f"The {describe(c)} is {c['value']}.", [c]) for c in work["claims"]}
    return lines


class AIChecker(Checker):
    description = "Recalculates claims, confirms quotes and judges whether the words are honest."

    def __init__(self, *args: Any, ai: AI) -> None:
        super().__init__(*args)
        self.ai = ai

    def judge_wording(
        self, check: dict[str, Any], files: Sequence[dict[str, Any]]
    ) -> tuple[bool | None, str]:
        work = check["content"]
        lines = [line for line in work["text"].splitlines() if line.strip()]
        if not check["instructions"] and set(lines) <= standard_lines(work):
            return False, ""

        if self.ai.small:
            return self._judge_with_small_model(check, lines, files)

        evidence = in_words(work)
        shown = []
        for number, line in enumerate(lines, start=1):
            found = CITATION.search(line)
            shown.append(f"Line {number}: {line}")
            shown += [f"    {i}: {evidence[i]}" for i in (found[1].split(", ") if found else [])]
        message = f"Task:\n{check['instructions'] or check['title']}\n\nWork:\n" + "\n".join(shown)
        try:
            judgement = self.ai.ask(JUDGE, message, Judgement)
        except AIUnavailable as problem:
            return None, f"I could not judge the wording, because {problem}."
        if judgement.problems:
            worst = judgement.problems[0]
            return True, f"line {worst.line}: {one_line(worst.problem)}"
        if not judgement.answers_task:
            return True, "it does not answer the task."
        return False, f"{self.ai.name} judged the wording, and it follows from them."

    def _judge_with_small_model(
        self, check: dict[str, Any], lines: list[str], files: Sequence[dict[str, Any]]
    ) -> tuple[bool | None, str]:
        if not set(lines) <= standard_lines(check["content"]):
            return None, f"{self.ai.name} is too small to judge whether the words are honest."
        text = "\n".join(CITATION.sub("", line) for line in lines)
        try:
            task = check["instructions"] or check["title"]
            if check["skill"] == "document.read":
                quotes = check["content"]["quotes"]
                return small_model.judge_quotes(self.ai, task, quotes, files[0])
            return small_model.judge(self.ai, task, text, facts_checked=True)
        except AIUnavailable as problem:
            return None, f"I could not judge the wording, because {problem}."

    def judge_without_proof(self, check: dict[str, Any]) -> tuple[bool | None, str]:
        work, changes = check["content"], check["changes"]
        report = report_changes(changes)
        only_reports = bool(report) and work["text"] == report  # The network's own record.
        if only_reports and not changes["created"]:
            return False, "The network confirms it, and a person approved each removal."
        message = work["text"]
        for new in work["new_files"]:
            message += f"\n\nNew file, {new['name']}:\n<file>\n{new['content']}\n</file>"
        if work["remove_files"]:
            message += f"\n\nFiles to remove: {', '.join(work['remove_files'])}"
        for word, files in changes.items():
            if files:
                names = ", ".join(file["name"] for file in files)
                message += f"\n\nChanges that really happened: {word} {names}"
        try:
            if self.ai.small:
                return small_model.judge(self.ai, check["instructions"], message, only_reports)
            message = f"Task:\n{check['instructions']}\n\nWork:\n{message}"
            opinion = self.ai.ask(JUDGE_WITHOUT_PROOF, message, Opinion)
        except AIUnavailable as problem:
            return None, f"I could not judge this, because {problem}."
        reason = one_line(opinion.reason) or "No reason was given."
        return not opinion.does_the_task, f"In the opinion of {self.ai.name}: {reason}"
