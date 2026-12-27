"""Checking work: choosing checkers, testing them with decoys, and settling jobs.

Each checker gets two copies of the work in random order. One has a planted
mistake. The checker must name the claims it thinks are wrong in each copy.

Some work has no evidence, such as a poem or a new file. Nobody can plant a mistake that
is certain to be wrong in it, so one checker gives an opinion, and no trust is earned.
"""

import json
import secrets
import sqlite3
from random import SystemRandom
from typing import Annotated, Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from vouch import events, files, registry, trust
from vouch.config import CHECKER_PERMISSIONS, MIN_CHECKER_TRUST, UNPROVEN_SKILLS
from vouch.db import transaction
from vouch.decoys import make_decoy
from vouch.job_records import load, name_of, require_state, set_state
from vouch.work import MAX_CLAIMS, MAX_QUOTES, TEXT, Reason, Work


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["pass", "fail", "unsure"]
    wrong_claims: Annotated[list[str], Field(max_length=MAX_CLAIMS + MAX_QUOTES + 1)] = []
    reason: Reason

    @model_validator(mode="after")
    def _names_mistakes(self) -> "Verdict":
        if (self.verdict == "fail") != bool(self.wrong_claims):
            raise ValueError("A fail must name the wrong claims, and nothing else may")
        return self


# --- Choosing a checker ----------------------------------------------------------


def _suitable_checkers(conn: sqlite3.Connection, job: sqlite3.Row) -> list[dict[str, Any]]:
    involved = {registry.get_agent(conn, job["worker_id"])["owner"]["id"]}
    if job["client_id"]:
        involved.add(registry.get_agent(conn, job["client_id"])["owner"]["id"])
    used = {
        row["checker_id"]
        for row in conn.execute("SELECT checker_id FROM checks WHERE job_id = ?", (job["id"],))
    }
    return [
        agent
        for agent in registry.list_agents(conn)
        if "work.check" in agent["skills"]
        and CHECKER_PERMISSIONS <= set(agent["permissions"])
        and agent["status"] == "active"
        and agent["trust"] >= MIN_CHECKER_TRUST
        and agent["owner"]["id"] not in involved
        and agent["id"] not in used
    ]


def start_round(conn: sqlite3.Connection, job_id: str) -> None:
    """Send the work to a random unused checker, or to a person if there is none."""
    job = load(conn, job_id)
    work = Work.model_validate_json(job["result"])
    proven = bool(work.claims or work.quotes)
    if not proven and job["skill"] not in UNPROVEN_SKILLS:
        _ask_a_person(conn, job_id, "This work gives no evidence, so only a person can judge it.")
        return
    checkers = _suitable_checkers(conn, job)
    if not checkers:
        _ask_a_person(conn, job_id, "No suitable checker is available.")
        return

    checker = SystemRandom().choice(checkers)
    round_number = conn.execute(
        "SELECT COALESCE(MAX(round), 0) + 1 FROM checks WHERE job_id = ?", (job_id,)
    ).fetchone()[0]
    copies: list[tuple[Work, str | None]] = [(work, None)]
    if proven:
        copies.append(make_decoy(work))
    for content, planted in copies:
        conn.execute(
            """INSERT INTO checks (id, job_id, checker_id, round, is_decoy, planted_claim,
                                   content, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                f"check_{secrets.token_hex(16)}",
                job_id,
                checker["id"],
                round_number,
                planted is not None,
                planted,
                content.model_dump_json(),
                events.now_text(),
            ),
        )
    set_state(conn, job_id, "checking")
    events.record(
        conn,
        actor="network",
        action="check.assigned",
        subject=job_id,
        reason=f"{checker['name']} was picked at random. Independent checkers with trust of "
        f"at least {MIN_CHECKER_TRUST}: {len(checkers)}.",
        details={"checker_id": checker["id"], "round": round_number},
    )


def waiting_for(conn: sqlite3.Connection, checker_id: str) -> list[dict[str, Any]]:
    """Checks an agent still has to do. Ordered by random ID, which hides the decoy."""
    rows = conn.execute(
        """SELECT checks.id, checks.job_id, checks.content, jobs.title, jobs.skill,
                  jobs.questions, jobs.instructions
           FROM checks JOIN jobs ON jobs.id = checks.job_id
           WHERE checker_id = ? AND verdict IS NULL ORDER BY checks.id""",
        (checker_id,),
    )
    return [
        {
            **dict(row),
            "content": json.loads(row["content"]),
            "questions": json.loads(row["questions"]),
            # What the network itself did to files, so that nobody has to take the worker's word.
            "changes": files.changes_by(conn, row["job_id"]),
        }
        for row in rows
    ]


# --- Verdicts --------------------------------------------------------------------


def submit_verdict(
    conn: sqlite3.Connection, checker: dict[str, Any], check_id: str, new: Verdict
) -> None:
    with transaction(conn):
        registry.require_active(conn, checker["id"])
        check = conn.execute("SELECT * FROM checks WHERE id = ?", (check_id,)).fetchone()
        if check is None or check["checker_id"] != checker["id"]:
            raise HTTPException(404, "Check not found")
        if check["verdict"] is not None:
            raise HTTPException(409, "This check is already finished")
        content = json.loads(check["content"])
        known = {item["id"] for item in content["claims"] + content["quotes"]} | {TEXT}
        if not set(new.wrong_claims) <= known:
            raise HTTPException(422, "The verdict names a claim that is not in the work")

        conn.execute(
            "UPDATE checks SET verdict = ?, wrong_claims = ?, reason = ? WHERE id = ?",
            (new.verdict, json.dumps(new.wrong_claims), new.reason, check_id),
        )
        # The verdict itself stays out of the log until the job is settled, so
        # that a second checker cannot copy the first one.
        events.record(
            conn,
            actor=checker["id"],
            action="check.submitted",
            subject=check["job_id"],
            reason=f"{checker['name']} finished a check.",
        )
        unfinished = conn.execute(
            "SELECT 1 FROM checks WHERE job_id = ? AND round = ? AND verdict IS NULL",
            (check["job_id"], check["round"]),
        ).fetchone()
        if not (content["claims"] or content["quotes"]):
            _finish_opinion(conn, checker, check["job_id"], content, new.verdict)
        elif unfinished is None:
            _finish_round(conn, check["job_id"])


def _round_result(real: sqlite3.Row, decoy: sqlite3.Row) -> str:
    """Turn one checker's two verdicts into: pass, fail, unsure, unclear or missed."""
    planted = decoy["planted_claim"]
    if planted in json.loads(decoy["wrong_claims"]):
        return real["verdict"]
    # The checker says the planted number is right and the real one is wrong.
    # Either it guessed badly, or the work really was wrong and the random
    # replacement happened to be the true answer. A second checker will tell us.
    if planted in json.loads(real["wrong_claims"]):
        return "unclear"
    return "missed"


def _results(conn: sqlite3.Connection, job_id: str) -> list[tuple[str, str]]:
    """(checker ID, result) for each finished round, in order."""
    rounds: dict[int, list[sqlite3.Row]] = {}
    for row in conn.execute(
        "SELECT * FROM checks WHERE job_id = ? ORDER BY round, is_decoy", (job_id,)
    ):
        rounds.setdefault(row["round"], []).append(row)
    return [
        (real["checker_id"], _round_result(real, decoy))
        for real, decoy in rounds.values()
        if {real["verdict"], decoy["verdict"]} <= {"pass", "fail", "unsure"}
    ]


def _finish_round(conn: sqlite3.Connection, job_id: str) -> None:
    *earlier, (checker_id, latest) = _results(conn, job_id)
    doubts = [(who, result) for who, result in earlier if result in ("fail", "unclear")]

    if latest == "missed":
        trust.missed_decoy(conn, checker_id, job_id)
        start_round(conn, job_id)
    elif latest == "unsure":
        reason = f"{name_of(conn, checker_id)} could not judge all of this work."
        _ask_a_person(conn, job_id, reason)
    elif latest == "pass":
        if any(result == "fail" for _, result in doubts):
            _ask_a_person(conn, job_id, "Two checkers disagreed about this work.")
            return
        # Anyone who was "unclear" chose the planted number over correct work.
        for doubter_id, _ in doubts:
            trust.missed_decoy(conn, doubter_id, job_id)
        settle(conn, job_id, True, f"{name_of(conn, checker_id)} found no mistakes.")
    elif not doubts:
        start_round(conn, job_id)
    elif "fail" in {latest, *(result for _, result in doubts)}:
        settle(conn, job_id, False, "Two independent checkers found mistakes.")
    else:
        _ask_a_person(conn, job_id, "Two checkers found mistakes, but both missed the decoy.")


def _finish_opinion(
    conn: sqlite3.Connection,
    checker: dict[str, Any],
    job_id: str,
    content: dict[str, Any],
    verdict: str,
) -> None:
    if verdict != "pass":
        word = "found a problem with" if verdict == "fail" else "could not judge"
        _ask_a_person(conn, job_id, f"{checker['name']} {word} this work, which has no proof.")
    elif content["remove_files"]:
        _ask_a_person(conn, job_id, "Removing files always needs a person's approval.")
    else:
        reason = f"{checker['name']} judged that it does what was asked. It is not proven, "
        settle(conn, job_id, True, f"{reason}so it earns no trust.", earns_trust=False)


# --- Endings ---------------------------------------------------------------------


def settle(
    conn: sqlite3.Connection,
    job_id: str,
    accepted: bool,
    reason: str,
    actor: str = "network",
    earns_trust: bool = True,
) -> None:
    """Finish a job as verified or failed, and change files and the worker's trust to match."""
    job = load(conn, job_id)
    work = Work.model_validate_json(job["result"])
    if accepted and work.remove_files and actor != trust.OPERATOR:
        raise RuntimeError("Only a person can approve removing files")
    void_unfinished(conn, job_id)
    state = "verified" if accepted else "failed"
    set_state(conn, job_id, state)
    events.record(conn, actor=actor, action=f"job.{state}", subject=job_id, reason=reason)
    if accepted:
        files.apply_changes(conn, job, work)
    if accepted and earns_trust:
        trust.work_verified(conn, job["worker_id"], job["client_id"], job["value"], job_id)
    elif not accepted:
        trust.work_failed(conn, job["worker_id"], job["value"], job_id)


def _ask_a_person(conn: sqlite3.Connection, job_id: str, reason: str) -> None:
    set_state(conn, job_id, "needs_human")
    events.record(conn, actor="network", action="job.needs_human", subject=job_id, reason=reason)


def decide(conn: sqlite3.Connection, job_id: str, accepted: bool, reason: str) -> None:
    """The operator's decision. Also ends checking that is taking too long."""
    with transaction(conn):
        require_state(load(conn, job_id), "needs_human", "checking")
        settle(conn, job_id, accepted, reason, actor=trust.OPERATOR)


def void_unfinished(conn: sqlite3.Connection, job_id: str) -> None:
    conn.execute(
        """UPDATE checks SET verdict = 'void', reason = 'No longer needed.'
           WHERE job_id = ? AND verdict IS NULL""",
        (job_id,),
    )


def replace_checker(conn: sqlite3.Connection, checker_id: str) -> None:
    """Hand a paused agent's unfinished checks to someone else."""
    rows = conn.execute(
        "SELECT DISTINCT job_id FROM checks WHERE checker_id = ? AND verdict IS NULL",
        (checker_id,),
    ).fetchall()
    for row in rows:
        void_unfinished(conn, row["job_id"])
        start_round(conn, row["job_id"])
