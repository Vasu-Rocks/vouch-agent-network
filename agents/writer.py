"""Writers such as Quill: lead a job, hire an analyst and write the brief."""

from typing import Any

from agents.client import Agent

ANALYSIS_VALUE = 10
MAX_ATTEMPTS = 3


def write_brief(claims: list[dict]) -> dict:
    """Write a short brief. Every number in it comes from one of the claims."""

    def find(metric: str, kind: str | None = None) -> list[dict]:
        wanted = {kind} if kind else set()
        return [c for c in claims if c["metric"] == metric and set(c["filter"]) == wanted]

    total, average, low = (
        find(metric)[0] for metric in ("review_count", "average_rating", "low_rating_count")
    )
    products = sorted(find("average_rating", "product"), key=lambda claim: claim["value"])
    themes = sorted(find("low_rating_count", "theme"), key=lambda claim: -claim["value"])
    worst, best = products[0], products[-1]
    top, second = themes[:2]
    worst_name = worst["filter"]["product"]

    text = (
        f"Customers left {total['value']} reviews, with an average rating of "
        f"{average['value']}. Of these, {low['value']} gave a low rating.\n\n"
        f"{best['filter']['product']} is rated highest, at {best['value']}. "
        f"{worst_name} is rated lowest, at {worst['value']}.\n\n"
        f"Among the low ratings, {top['value']} mention {top['filter']['theme']} and "
        f"{second['value']} mention {second['filter']['theme']}.\n\n"
        f"Suggested next step: look at {worst_name} first, and at complaints "
        f"about {top['filter']['theme']}."
    )
    return {"text": text, "claims": [total, average, low, best, worst, top, second]}


class Writer(Agent):
    description = "Leads a request and turns checked facts into a short brief."
    skills = ["brief.write"]
    permissions = ["job.hire", "job.work"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Jobs with nobody left to hire. Searching again every turn would only
        # fill the activity log, so these wait for the operator to cancel them.
        self.stuck: set[str] = set()

    def step(self) -> bool:
        for offer in self.get("/inbox")["offers"]:
            self._answer(offer)
            return True
        # The network holds all progress, so Quill can restart without losing work.
        jobs = self.get("/jobs")
        mine = [j for j in jobs if j["worker"]["id"] == self.id and j["state"] == "accepted"]
        return any(self._continue(job, jobs) for job in mine)

    def compose(self, claims: list[dict]) -> tuple[dict, str]:
        """Return the finished work, and a sentence on how it was written."""
        work = write_brief(claims)
        return work, f"I wrote the brief from {len(work['claims'])} checked claims."

    def _find_analyst(self) -> dict[str, Any] | None:
        path = f"/discover?skill=reviews.analyze&value={ANALYSIS_VALUE}"
        candidates = self.get(path)["candidates"]
        return candidates[0] if candidates else None

    def _answer(self, offer: dict[str, Any]) -> None:
        if self._find_analyst() is None:
            reason = "I cannot write this brief because no suitable analyst is available."
            self.post(f"/jobs/{offer['id']}/decline", {"reason": reason})
        else:
            reason = "I can write this, and analysts are available to help."
            self.post(f"/jobs/{offer['id']}/accept", {"reason": reason})

    def _continue(self, job: dict[str, Any], jobs: list[dict[str, Any]]) -> bool:
        """Move one accepted job forward. `jobs` is newest first."""
        attempts = [j for j in jobs if j["parent_id"] == job["id"]]
        latest = attempts[0] if attempts else None
        if latest is None or latest["state"] in ("failed", "cancelled"):
            return self._hire(job, latest, len(attempts))
        if latest["state"] != "verified":
            return False  # Someone else is working on it.

        if latest["review"] is None:
            name = latest["worker"]["name"]
            review = {"stars": 5, "comment": f"{name}'s claims were checked and easy to use."}
            self.post(f"/jobs/{latest['id']}/review", review)
        work, reason = self.compose(latest["result"]["claims"])
        self.post(f"/jobs/{job['id']}/submit", {"work": work, "reason": reason})
        return True

    def _hire(self, job: dict[str, Any], previous: dict[str, Any] | None, attempts: int) -> bool:
        if job["id"] in self.stuck:
            return False
        analyst = self._find_analyst() if attempts < MAX_ATTEMPTS else None
        if analyst is None:
            self.stuck.add(job["id"])
            return False
        request = {
            "worker_id": analyst["id"],
            "skill": "reviews.analyze",
            "title": f"Facts for: {job['title']}"[:120],
            "dataset": job["dataset"],
            "value": ANALYSIS_VALUE,
            "parent_id": job["id"],
            "reason": f"I need facts for the brief. {analyst['name']} has the most trust "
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
