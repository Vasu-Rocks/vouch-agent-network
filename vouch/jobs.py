"""Hiring and doing jobs.

    offered -> accepted -> checking -> verified
                              |-----> failed
                              `-----> needs_human -> verified or failed

Any unfinished job can be cancelled. checking.py handles everything after the
work is submitted.
"""

import json
import secrets
import sqlite3
from typing import Annotated, Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from vouch import checking, discovery, events, files, registry, trust
from vouch.config import MAX_JOB_VALUE, UNPROVEN_SKILLS, Skill
from vouch.db import transaction
from vouch.job_records import FINISHED, load, name_of, require_state, set_state
from vouch.work import MAX_QUESTIONS, Question, Reason, Work, problem_with


MAX_INSTRUCTIONS = 8000  # A person can type 2000. Agents may add facts to what they pass on.
IN_WORDS = ("task.plan", "document.read", "file.change")  # Skills that follow typed instructions.


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill: Skill
    title: Annotated[str, Field(min_length=3, max_length=120)]
    files: Annotated[list[str], Field(max_length=files.MAX_FILES_PER_JOB)]
    # With no questions, the worker describes the files using agreed defaults.
    questions: Annotated[list[Question], Field(max_length=MAX_QUESTIONS)] = []
    # What to do, in a person's own words. Only some skills use it.
    instructions: Annotated[str, Field(max_length=MAX_INSTRUCTIONS)] = ""
    value: Annotated[int, Field(ge=1, le=MAX_JOB_VALUE)]
    reason: Reason


class AgentJobRequest(JobRequest):
    worker_id: str
    parent_id: str | None = None
    retry_of: str | None = None


# --- Hiring ----------------------------------------------------------------------


def post_by_operator(conn: sqlite3.Connection, new: JobRequest) -> sqlite3.Row:
    """The network chooses the worker. The person only describes the job."""
    with transaction(conn):
        choice = discovery.rank(conn, None, new.skill, new.value)
        if not choice["candidates"]:
            raise HTTPException(409, "No suitable agent is available for this job")
        return _create(conn, new, None, choice["candidates"][0]["id"], choice, parent=None)


def hire(conn: sqlite3.Connection, client: dict[str, Any], new: AgentJobRequest) -> sqlite3.Row:
    """An agent hires another agent that the network agrees is suitable."""
    with transaction(conn):
        registry.require_active(conn, client["id"])
        parent = None
        if new.parent_id:
            parent = load(conn, new.parent_id)
            if parent["worker_id"] != client["id"]:
                raise HTTPException(403, "The parent job belongs to another agent")
            require_state(parent, "accepted")
            _allow_one_file_job(conn, new)
        if new.retry_of:
            failed = load(conn, new.retry_of)
            if failed["client_id"] != client["id"]:
                raise HTTPException(403, "The failed job belongs to another agent")
            require_state(failed, "failed")
        choice = discovery.rank(conn, client["id"], new.skill, new.value)
        if new.worker_id not in {agent["id"] for agent in choice["candidates"]}:
            raise HTTPException(409, "That agent is not suitable for this job")
        return _create(conn, new, client["id"], new.worker_id, choice, parent)


def _allow_one_file_job(conn: sqlite3.Connection, new: AgentJobRequest) -> None:
    """Otherwise the lead of a task could fill the network with new files."""
    earlier = conn.execute(
        """SELECT 1 FROM jobs WHERE parent_id = ? AND skill = 'file.change'
           AND state != 'cancelled'""",
        (new.parent_id,),
    ).fetchone()
    if new.skill == "file.change" and earlier:
        raise HTTPException(409, "A task can have only one job that changes files")


def _create(
    conn: sqlite3.Connection,
    new: JobRequest,
    client_id: str | None,
    worker_id: str,
    choice: dict[str, Any],
    parent: sqlite3.Row | None,
) -> sqlite3.Row:
    kinds_by_file = files.attach(conn, new.files, client_id, parent)
    _check_fits_skill(new, kinds_by_file)
    questions = [question.model_dump() for question in new.questions]
    for number, question in enumerate(questions, start=1):
        problem = problem_with(question, kinds_by_file)
        if problem:
            raise HTTPException(422, f"Question {number} cannot be answered: {problem}")
    job_id = f"job_{secrets.token_hex(8)}"
    now = events.now_text()
    conn.execute(
        """INSERT INTO jobs (id, parent_id, retry_of, client_id, worker_id, skill, title,
                             files, questions, instructions, value, state,
                             choice, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'offered', ?, ?, ?)""",
        (
            job_id,
            getattr(new, "parent_id", None),
            getattr(new, "retry_of", None),
            client_id,
            worker_id,
            new.skill,
            new.title,
            json.dumps(new.files),
            json.dumps(questions),
            new.instructions.strip(),
            new.value,
            json.dumps(choice),
            now,
            now,
        ),
    )
    events.record(
        conn,
        actor=client_id or trust.OPERATOR,
        action="job.offered",
        subject=job_id,
        reason=new.reason,
        details={"worker_id": worker_id, "value": new.value},
    )
    return load(conn, job_id)


def _check_fits_skill(new: JobRequest, kinds_by_file: dict[str, dict[str, str]]) -> None:
    in_words = new.skill in IN_WORDS
    if in_words != bool(new.instructions.strip()):
        raise HTTPException(
            422,
            "This skill needs typed instructions"
            if in_words
            else "This skill does not read typed instructions",
        )
    if not kinds_by_file and new.skill not in UNPROVEN_SKILLS:
        raise HTTPException(422, "This job needs at least one file")
    documents = [name for name, kinds in kinds_by_file.items() if not kinds]
    if new.skill == "document.read" and len(documents) < len(kinds_by_file):
        raise HTTPException(422, "Only documents can be read for quotes, not tables")
    if documents and not in_words:
        raise HTTPException(
            422, f"{documents[0]} is a document. Documents need a task typed in words"
        )


# --- Doing the job -----------------------------------------------------------------


def _load_own(
    conn: sqlite3.Connection, job_id: str, agent: dict[str, Any], role: str
) -> sqlite3.Row:
    """Load a job if this agent is its 'worker' or 'client', and may still act."""
    registry.require_active(conn, agent["id"])
    job = load(conn, job_id)
    if job[f"{role}_id"] != agent["id"]:
        raise HTTPException(403, f"Only the {role} of this job can do that")
    return job


def accept(conn: sqlite3.Connection, worker: dict[str, Any], job_id: str, reason: str) -> None:
    with transaction(conn):
        require_state(_load_own(conn, job_id, worker, "worker"), "offered")
        set_state(conn, job_id, "accepted")
        events.record(
            conn, actor=worker["id"], action="job.accepted", subject=job_id, reason=reason
        )


def decline(conn: sqlite3.Connection, worker: dict[str, Any], job_id: str, reason: str) -> None:
    """Turn down an offer, or give up. The network offers the job to the next best agent."""
    with transaction(conn):
        job = _load_own(conn, job_id, worker, "worker")
        require_state(job, "offered", "accepted")
        if conn.execute("SELECT 1 FROM jobs WHERE parent_id = ?", (job_id,)).fetchone():
            raise HTTPException(409, "Others were already hired for this job")
        events.record(
            conn, actor=worker["id"], action="job.declined", subject=job_id, reason=reason
        )
        declined = [*json.loads(job["declined_by"]), worker["id"]]
        choice = discovery.rank(conn, job["client_id"], job["skill"], job["value"])
        remaining = [a for a in choice["candidates"] if a["id"] not in declined]
        if not remaining:
            _cancel(conn, job_id, "network", "Every suitable agent declined this job.")
            return
        conn.execute(
            "UPDATE jobs SET worker_id = ?, declined_by = ?, choice = ? WHERE id = ?",
            (remaining[0]["id"], json.dumps(declined), json.dumps(choice), job_id),
        )
        set_state(conn, job_id, "offered")
        events.record(
            conn,
            actor="network",
            action="job.offered",
            subject=job_id,
            reason=f"{worker['name']} declined, and {remaining[0]['name']} ranked next.",
            details={"worker_id": remaining[0]["id"], "value": job["value"]},
        )


def submit(
    conn: sqlite3.Connection, worker: dict[str, Any], job_id: str, work: Work, reason: str
) -> None:
    with transaction(conn):
        job = _load_own(conn, job_id, worker, "worker")
        require_state(job, "accepted")
        files.check_changes(conn, job, work)
        conn.execute("UPDATE jobs SET result = ? WHERE id = ?", (work.model_dump_json(), job_id))
        events.record(
            conn, actor=worker["id"], action="job.submitted", subject=job_id, reason=reason
        )
        checking.start_round(conn, job_id)


def review(
    conn: sqlite3.Connection, client: dict[str, Any], job_id: str, stars: int, comment: str
) -> None:
    with transaction(conn):
        job = _load_own(conn, job_id, client, "client")
        require_state(job, "verified")
        if conn.execute("SELECT 1 FROM reviews WHERE job_id = ?", (job_id,)).fetchone():
            raise HTTPException(409, "This job is already reviewed")
        if not trust.was_earned(conn, job["worker_id"], job_id):
            raise HTTPException(409, "This work was not proven, so it cannot be reviewed")
        weight = trust.reviewed(conn, job["worker_id"], client["id"], stars, job_id)
        conn.execute(
            """INSERT INTO reviews (job_id, reviewer_id, stars, comment, weight, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (job_id, client["id"], stars, comment, weight, events.now_text()),
        )
        events.record(
            conn,
            actor=client["id"],
            action="job.reviewed",
            subject=job_id,
            reason=comment,
            details={"stars": stars, "weight": weight},
        )


def read_data(
    conn: sqlite3.Connection, agent: dict[str, Any], job_id: str
) -> list[dict[str, Any]]:
    """Give a job's files to its worker or current checker, and to nobody else."""
    with transaction(conn):
        registry.require_active(conn, agent["id"])
        job = load(conn, job_id)
        is_worker = job["worker_id"] == agent["id"] and job["state"] == "accepted"
        is_checker = conn.execute(
            "SELECT 1 FROM checks WHERE job_id = ? AND checker_id = ? AND verdict IS NULL",
            (job_id, agent["id"]),
        ).fetchone()
        if not (is_worker or is_checker):
            raise HTTPException(403, "Only the job's worker or current checker can read its data")
        tables = files.read(conn, json.loads(job["files"]))
        if not tables:
            return []
        events.record(
            conn,
            actor=agent["id"],
            action="data.read",
            subject=job_id,
            reason=f"{agent['name']} read {', '.join(table.name for table in tables)} to "
            f"{'do' if is_worker else 'check'} this job.",
        )
    return [table.as_dict() for table in tables]


def offers_for(conn: sqlite3.Connection, worker_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT id, client_id, skill, title, value FROM jobs
           WHERE worker_id = ? AND state = 'offered' ORDER BY created_at""",
        (worker_id,),
    ).fetchall()
    return [{**dict(row), "client_name": name_of(conn, row["client_id"])} for row in rows]


# --- Cancelling --------------------------------------------------------------------


def _cancel(conn: sqlite3.Connection, job_id: str, actor: str, reason: str) -> None:
    """Cancel a job and any unfinished jobs that were part of it."""
    checking.void_unfinished(conn, job_id)
    set_state(conn, job_id, "cancelled")
    events.record(conn, actor=actor, action="job.cancelled", subject=job_id, reason=reason)
    parts = conn.execute("SELECT id, state FROM jobs WHERE parent_id = ?", (job_id,)).fetchall()
    for part in parts:
        if part["state"] not in FINISHED:
            _cancel(conn, part["id"], "network", "The larger job it was part of was cancelled.")


def cancel_by_client(
    conn: sqlite3.Connection, client: dict[str, Any], job_id: str, reason: str
) -> None:
    """A client can cancel only before the work is submitted, not to avoid a verdict."""
    with transaction(conn):
        require_state(_load_own(conn, job_id, client, "client"), "offered", "accepted")
        _cancel(conn, job_id, client["id"], reason)


def cancel_by_operator(conn: sqlite3.Connection, job_id: str, reason: str) -> None:
    with transaction(conn):
        job = load(conn, job_id)
        if job["state"] in FINISHED:
            raise HTTPException(409, f"This job is already '{job['state']}'")
        _cancel(conn, job_id, trust.OPERATOR, reason)
