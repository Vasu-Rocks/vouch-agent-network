"""Writers such as Quill: lead a task, hire an analyst for each file and write the answer."""

from collections import defaultdict
from typing import Any

from agents.client import Agent
from agents.definitions import Question, cite, describe, listing, one_line
from vouch.work import question_key

ANALYSIS_VALUE = 10
MAX_ATTEMPTS = 3


def write_answer(claims: list[dict[str, Any]], questions: list[Question]) -> str:
    """Write a short answer. Each line ends with the claims that prove it."""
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


class Writer(Agent):
    description = "Leads a task and turns checked facts into a short answer."
    skills = ["task.lead"]
    permissions = ["job.hire", "job.work"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Parts with nobody left to hire, as (job, file). Searching again every turn would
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

    def compose(self, job: dict[str, Any], claims: list[dict[str, Any]]) -> tuple[str, str]:
        """Return the answer's text, and a sentence on how it was written."""
        text = write_answer(claims, job["questions"])
        return text, f"I wrote the answer from {len(claims)} checked claims."

    def _find_analyst(self) -> dict[str, Any] | None:
        path = f"/discover?skill=table.analyze&value={ANALYSIS_VALUE}"
        candidates = self.get(path)["candidates"]
        return candidates[0] if candidates else None

    def _answer(self, offer: dict[str, Any]) -> None:
        if self._find_analyst() is None:
            reason = "I cannot do this because no suitable analyst is available."
            self.post(f"/jobs/{offer['id']}/decline", {"reason": reason})
        else:
            reason = "I can lead this, and analysts are available to help."
            self.post(f"/jobs/{offer['id']}/accept", {"reason": reason})

    def _continue(self, job: dict[str, Any], jobs: list[dict[str, Any]]) -> bool:
        """Move one accepted job forward by one action. `jobs` is newest first."""
        asked = {q["file"] for q in job["questions"]}
        needed = [f for f in job["files"] if not asked or f["name"] in asked]
        parts = [j for j in jobs if j["parent_id"] == job["id"]]
        done = []
        for file in needed:
            attempts = [j for j in parts if j["files"][0]["id"] == file["id"]]
            latest = attempts[0] if attempts else None
            if latest is None or latest["state"] in ("failed", "cancelled"):
                if self._hire(job, file, latest, len(attempts)):
                    return True
            elif latest["state"] == "verified":
                done.append(latest)
        if len(done) < len(needed):
            return False  # Someone else is working on it.

        for part in done:
            if part["review"] is None:
                name = part["worker"]["name"]
                review = {"stars": 5, "comment": f"{name}'s claims were checked and easy to use."}
                self.post(f"/jobs/{part['id']}/review", review)
        found = [claim for part in done for claim in part["result"]["claims"]]
        claims = [{**claim, "id": f"c{n}"} for n, claim in enumerate(found, start=1)]
        text, reason = self.compose(job, claims)
        work = {"text": text, "claims": claims}
        self.post(f"/jobs/{job['id']}/submit", {"work": work, "reason": reason})
        return True

    def _hire(
        self,
        job: dict[str, Any],
        file: dict[str, Any],
        previous: dict[str, Any] | None,
        attempts: int,
    ) -> bool:
        part = (job["id"], file["id"])
        if part in self.stuck:
            return False
        analyst = self._find_analyst() if attempts < MAX_ATTEMPTS else None
        if analyst is None:
            self.stuck.add(part)
            return False
        request = {
            "worker_id": analyst["id"],
            "skill": "table.analyze",
            "title": f"Facts from {file['name']}"[:120],
            "files": [file["id"]],
            "questions": [q for q in job["questions"] if q["file"] == file["name"]],
            "value": ANALYSIS_VALUE,
            "parent_id": job["id"],
            "reason": f"I need facts from {file['name']}. {analyst['name']} has the most trust "
            f"({analyst['trust']:g}) of the suitable analysts.",
        }
        if previous and previous["state"] == "failed":
            request["retry_of"] = previous["id"]
            request["reason"] = (
                f"{previous['worker']['name']}'s work failed its check. {analyst['name']} "
                f"is now the most trusted suitable analyst ({analyst['trust']:g})."
            )
        self.post("/jobs", request)
        return True
