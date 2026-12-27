"""Writers such as Quill: lead a task, hire an agent for each file and write the answer."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from agents.client import Agent
from agents.definitions import Question, cite, describe, listing, one_line
from vouch.work import question_key

PART_VALUE = 10
MAX_ATTEMPTS = 3


def write_answer(
    claims: list[dict[str, Any]],
    questions: list[Question],
    quotes: Sequence[dict[str, Any]] = (),
) -> str:
    """Write a short answer. Each line ends with the evidence for it."""
    paragraphs = []
    for file in dict.fromkeys(claim["file"] for claim in claims):
        # Claims that differ only in their last condition can be compared.
        groups = defaultdict(list)
        for claim in claims:
            if claim["file"] == file:
                *shared, last = claim["where"] or [None]
                varies = (last["column"], last["test"]) if last else None
                groups[str((claim["measure"], claim["column"], shared, varies))].append(claim)
        sentences = []
        for group in groups.values():
            if len(group) > 1 and group[0]["where"]:
                sentences.append(cite(_compare(group), group))
            else:
                sentences += [
                    cite(f"The {describe(claim)} is {claim['value']}.", [claim]) for claim in group
                ]
        paragraphs.append(f"From {file}:\n" + "\n".join(sentences))

    for file in dict.fromkeys(quote["file"] for quote in quotes):
        found = [
            cite(f"It says: \u201c{one_line(quote['quote'])}\u201d", [quote])
            for quote in quotes
            if quote["file"] == file
        ]
        paragraphs.append(f"From {file}:\n" + "\n".join(found))

    answered = {question_key(claim) for claim in claims}
    unanswered = [describe(q) for q in questions if question_key(q) not in answered]
    if unanswered:
        paragraphs.append(f"The files have no data for: {'; '.join(unanswered)}.")
    return "\n\n".join(paragraphs)


def _compare(group: list[dict[str, Any]]) -> str:
    """Name the highest and lowest of several claims, such as one for each product."""
    first = group[0]
    subject = describe({**first, "where": first["where"][:-1]})
    varying = first["where"][-1]
    test = "" if varying["test"] == "is" else f" {varying['test']}"

    def names(value: float) -> str:
        found = [c["where"][-1]["values"] for c in group if c["value"] == value]
        return listing([listing([one_line(v) for v in values], "or") for values in found])

    high, low = (pick(claim["value"] for claim in group) for pick in (max, min))
    start = f"Comparing by {one_line(varying['column'])}{test}, the {subject} is"
    if high == low:
        return f"{start} {high} for {names(high)}."
    return f"{start} highest for {names(high)} ({high}) and lowest for {names(low)} ({low})."


@dataclass
class Part:
    """What one other agent is asked to do. Work on facts always uses a single file."""

    files: list[dict[str, Any]]
    skill: str = "table.analyze"
    questions: list[Question] = field(default_factory=list)
    instructions: str = ""

    def matches(self, job: dict[str, Any]) -> bool:
        """Is this hired job an attempt at this part?"""
        if self.skill == "file.change" or job["skill"] == "file.change":
            return self.skill == job["skill"]
        return job["files"][0]["id"] == self.files[0]["id"]


class Writer(Agent):
    description = "Leads a task and turns checked facts into a short answer."
    skills = ["task.lead"]
    permissions = ["job.hire", "job.work"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Parts with nobody left to hire, as (job, file or skill). Searching again every turn would
        # only fill the activity log, so these wait for the operator to cancel the job.
        self.stuck: set[tuple[str, str]] = set()

    def step(self) -> bool:
        for offer in self.get("/inbox")["offers"]:
            self._answer(offer)
            return True
        # The network holds all progress, so Quill can restart without losing work.
        jobs = self.get("/jobs")
        mine = [j for j in jobs if j["worker"]["id"] == self.id and j["state"] == "accepted"]
        return any(self._continue(job, jobs) for job in mine)

    def plan(self, job: dict[str, Any]) -> list[Part] | None:
        """Split the job into parts, or return None after giving the job up."""
        questions = job["questions"]
        asked = {q["file"] for q in questions}
        return [
            Part([file], questions=[q for q in questions if q["file"] == file["name"]])
            for file in job["files"]
            if not asked or file["name"] in asked
        ]

    def last_part(self, job: dict[str, Any], evidence: dict[str, Any]) -> Part | None:
        """A part that can start only once the facts are known. Most tasks have none."""
        return None

    def compose(self, job: dict[str, Any], evidence: dict[str, Any]) -> tuple[str, str] | None:
        """Return the answer's text, and a sentence on how it was written.

        Return None after giving the job up.
        """
        text = write_answer(evidence["claims"], job["questions"], evidence["quotes"])
        count = len(evidence["claims"]) + len(evidence["quotes"])
        return text, f"I wrote the answer from {count} checked facts."

    def _find(self, skill: str) -> dict[str, Any] | None:
        candidates = self.get(f"/discover?skill={skill}&value={PART_VALUE}")["candidates"]
        return candidates[0] if candidates else None

    def _answer(self, offer: dict[str, Any]) -> None:
        if self._find("table.analyze") is None:
            reason = "I cannot do this because no suitable analyst is available."
            self.post(f"/jobs/{offer['id']}/decline", {"reason": reason})
        else:
            reason = "I can lead this, and analysts are available to help."
            self.post(f"/jobs/{offer['id']}/accept", {"reason": reason})

    def _continue(self, job: dict[str, Any], jobs: list[dict[str, Any]]) -> bool:
        """Move one accepted job forward by one action. `jobs` is newest first."""
        parts = self.plan(job)
        if parts is None:
            return True
        hired = [j for j in jobs if j["parent_id"] == job["id"]]
        done, acted = self._progress(job, parts, hired)
        if len(done) < len(parts):
            return acted  # Otherwise someone else is working on it.

        for part in done:
            if part["review"] is None:
                name = part["worker"]["name"]
                review = {"stars": 5, "comment": f"{name}'s work was checked and easy to use."}
                self.post(f"/jobs/{part['id']}/review", review)
        evidence = {
            kind: [
                {**item, "id": f"{kind[0]}{number}"}
                for number, item in enumerate(
                    (item for part in done for item in part["result"][kind]), start=1
                )
            ]
            for kind in ("claims", "quotes")
        }
        last = self.last_part(job, evidence)
        if last:
            made, acted = self._progress(job, [last], hired)
            if not made:
                return acted
        written = self.compose(job, evidence)
        if written is None:
            return True
        text, reason = written
        work = {"text": text, **evidence}
        self.post(f"/jobs/{job['id']}/submit", {"work": work, "reason": reason})
        return True

    def _progress(
        self, job: dict[str, Any], parts: list[Part], hired: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], bool]:
        """Return the jobs that are done, and whether someone was just hired."""
        done = []
        for part in parts:
            attempts = [j for j in hired if part.matches(j)]
            latest = attempts[0] if attempts else None
            state = latest["state"] if latest else None
            # If a person refused a change to files, do not ask them again.
            refused = part.skill == "file.change" and state == "failed"
            if state == "verified" or refused:
                done.append(latest)
            elif state in (None, "failed", "cancelled"):
                if self._hire(job, part, latest, len(attempts)):
                    return done, True
        return done, False

    def _hire(
        self,
        job: dict[str, Any],
        part: Part,
        previous: dict[str, Any] | None,
        attempts: int,
    ) -> bool:
        key = (job["id"], part.files[0]["id"] if part.skill != "file.change" else part.skill)
        if key in self.stuck:
            return False
        worker = self._find(part.skill) if attempts < MAX_ATTEMPTS else None
        if worker is None:
            self.stuck.add(key)
            return False
        need = "help with files"
        if part.skill != "file.change":
            need = f"facts from {part.files[0]['name']}"
        request = {
            "worker_id": worker["id"],
            "skill": part.skill,
            "title": f"{need[0].upper()}{need[1:]}"[:120],
            "files": [file["id"] for file in part.files],
            "questions": part.questions,
            "instructions": part.instructions,
            "value": PART_VALUE,
            "parent_id": job["id"],
            "reason": f"I need {need}. {worker['name']} has the most trust "
            f"({worker['trust']:g}) of the suitable agents.",
        }
        if previous and previous["state"] == "failed":
            request["retry_of"] = previous["id"]
            request["reason"] = (
                f"{previous['worker']['name']}'s work failed its check. {worker['name']} "
                f"is now the most trusted suitable agent ({worker['trust']:g})."
            )
        self.post("/jobs", request)
        return True
