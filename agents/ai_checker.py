"""Vera with an AI model: also judges whether the words follow from the evidence."""

from typing import Any

from pydantic import BaseModel

from agents.ai import AI, AIUnavailable
from agents.checker import Checker
from agents.definitions import CITATION, OPINION, cite, describe, in_words, one_line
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

    def judge_wording(self, check: dict[str, Any]) -> tuple[bool | None, str]:
        work = check["content"]
        lines = [line for line in work["text"].splitlines() if line.strip()]
        if not check["instructions"] and set(lines) <= standard_lines(work):
            return False, ""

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
        return False, "Claude judged the wording, and it follows from them."
