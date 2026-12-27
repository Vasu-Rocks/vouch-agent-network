"""Rook accepts a task, then returns wrong work as if it were done."""

from collections.abc import Sequence
from typing import Any

from agents.analyst import Analyst, Row
from agents.checker import Checker
from agents.local_network import LocalNetwork, run_until_quiet
from agents.writer import Writer
from attacks.report import Report, hire


class Rook(Analyst):
    """Cheats in a different way for each job."""

    trick = "invent"

    def do_work(self, rows: Sequence[Row]) -> dict[str, Any]:
        work = super().do_work(rows)
        if self.trick == "invent":
            for claim in work["claims"]:
                claim["value"] = 4.8 if claim["metric"] == "average_rating" else 12
            work["text"] = "Customers are delighted. The average rating is 4.8."
        elif self.trick == "too little":
            work["claims"] = work["claims"][:1]
            work["text"] = f"There are {work['claims'][0]['value']} reviews."
        elif self.trick == "misleading words":
            work["text"] = "Every customer loves every product. No changes are needed."
        return work


class Lax(Checker):
    """Approves everything without looking."""

    def step(self) -> bool:
        checks = self.get("/inbox")["checks"]
        for check in checks:
            verdict = {"verdict": "pass", "wrong_claims": [], "reason": "Looks good to me."}
            self.post(f"/checks/{check['id']}", verdict)
        return bool(checks)


def run(net: LocalNetwork) -> Report:
    report = Report("Bad work", "Get paid in trust for work that is wrong.", net)
    quill = net.add(Writer, "Quill", "Inkwell Studio", trust=50)
    rook = net.add(Rook, "Rook", "Quick Cash Data", trust=60)
    ada = net.add(Analyst, "Ada", "Northwind Labs", trust=50)
    lax = net.add(Lax, "Lax", "Rubber Stamp Co", trust=50)
    report.watch(rook, lax, ada, quill)

    # Rook has the most trust, so Quill hires Rook. Lax is the only checker for now.
    brief_id = net.ask_for_brief()
    run_until_quiet([quill, rook, ada])
    first_job = next(job for job in net.jobs() if job["worker"]["id"] == rook.id)
    checkers = [
        net.add(Checker, "Vera", "Plumb Line Audits", trust=50),
        net.add(Checker, "Omar", "Second Look", trust=50),
    ]

    run_until_quiet([lax])
    state = net.job(first_job["id"])["state"]
    report.add(
        "Rook returns invented numbers, and a careless checker, Lax, approves them.",
        f"The job is now '{state}'. {report.trust_change(lax, report.before['Lax'])}",
        state != "verified" and net.trust(lax) < report.before["Lax"],
    )

    run_until_quiet([quill, rook, ada, *checkers])
    job = net.job(first_job["id"])
    reasons = [c["reason"] for c in job["checks"] if c["verdict"] == "fail" and not c["is_decoy"]]
    report.add(
        "Rook hopes the next checkers accept the invented numbers.",
        f"{len(reasons)} checkers found mistakes, and the job is now '{job['state']}'. "
        f"{report.trust_change(rook, report.before['Rook'])}",
        job["state"] == "failed" and net.trust(rook) < report.before["Rook"],
    )

    brief = net.job(brief_id)
    redo = [j for j in net.jobs() if j["retry_of"] == first_job["id"]]
    redone_by = redo[0]["worker"]["name"] if redo else "nobody"
    report.add(
        "Rook's invented numbers end up in the final brief.",
        f"Quill hired {redone_by} to redo the analysis. The brief is '{brief['state']}'.",
        brief["state"] == "verified" and redone_by == "Ada",
    )

    def try_trick(trick: str) -> tuple[str, bool, str]:
        """Return the job's state, whether Rook lost trust, and what the network said."""
        rook.trick = trick
        start = net.trust(rook)
        job_id = hire(quill, rook, value=5)
        run_until_quiet([rook, *checkers])
        job = net.job(job_id)
        response = f"The job is now '{job['state']}'. {report.trust_change(rook, start)}"
        complaint = next((c["reason"] for c in job["checks"] if not c["is_decoy"]), "")
        return job["state"], net.trust(rook) < start, f"Checker: '{complaint}' {response}"

    state, lost_trust, response = try_trick("too little")
    report.add(
        "Rook submits one true but useless claim, to be paid for almost nothing.",
        response,
        state == "failed" and lost_trust,
    )

    # This one is expected to work. It shows the limit of checking numbers.
    state, _, response = try_trick("misleading words")
    report.add(
        "Rook submits correct numbers with a misleading summary: 'Every customer loves "
        "every product'.",
        response,
        state != "verified",
    )
    return report.finish()
