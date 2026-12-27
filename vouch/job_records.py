"""Reading and updating job rows. The rules for changing them live elsewhere."""

import json
import sqlite3
from typing import Any

from fastapi import HTTPException

from vouch import events, files

FINISHED = ("verified", "failed", "cancelled")


def load(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


def require_state(job: sqlite3.Row, *states: str) -> None:
    if job["state"] not in states:
        raise HTTPException(409, f"This job is '{job['state']}', not {' or '.join(states)}")


def set_state(conn: sqlite3.Connection, job_id: str, state: str) -> None:
    conn.execute(
        "UPDATE jobs SET state = ?, updated_at = ? WHERE id = ?",
        (state, events.now_text(), job_id),
    )


def name_of(conn: sqlite3.Connection, agent_id: str | None) -> str:
    if agent_id is None:
        return "The operator"
    return conn.execute("SELECT name FROM agents WHERE id = ?", (agent_id,)).fetchone()["name"]


def public_view(conn: sqlite3.Connection, job: sqlite3.Row) -> dict[str, Any]:
    """What anyone may see.

    During checking, the work and the verdicts are hidden. Otherwise a checker
    could look up the real work and see which of its two copies is the decoy.
    """
    checking = job["state"] == "checking"
    result = None if checking or not job["result"] else json.loads(job["result"])
    if result:
        # Anyone can read this, so new files are listed here without their contents.
        result["new_files"] = [new["name"] for new in result["new_files"]]
    review = conn.execute(
        "SELECT stars, comment, weight FROM reviews WHERE job_id = ?", (job["id"],)
    ).fetchone()
    return {
        "id": job["id"],
        "parent_id": job["parent_id"],
        "retry_of": job["retry_of"],
        "client": {"id": job["client_id"], "name": name_of(conn, job["client_id"])},
        "worker": {"id": job["worker_id"], "name": name_of(conn, job["worker_id"])},
        "skill": job["skill"],
        "title": job["title"],
        "files": files.describe(conn, json.loads(job["files"])),
        "questions": json.loads(job["questions"]),
        "instructions": job["instructions"],
        "value": job["value"],
        "state": job["state"],
        "choice": json.loads(job["choice"]),
        "result": result,
        "proven": bool(result["claims"] or result["quotes"]) if result else None,
        "changes": files.changes_by(conn, job["id"]),
        "checks": [] if checking else _checks(conn, job["id"]),
        "review": dict(review) if review else None,
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
    }


def _checks(conn: sqlite3.Connection, job_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT checks.*, agents.name AS checker_name
           FROM checks JOIN agents ON agents.id = checks.checker_id
           WHERE job_id = ? ORDER BY round, is_decoy""",
        (job_id,),
    )
    return [
        {
            "round": row["round"],
            "checker": row["checker_name"],
            "is_decoy": bool(row["is_decoy"]),
            "planted_claim": row["planted_claim"],
            "verdict": row["verdict"],
            "wrong_claims": json.loads(row["wrong_claims"]),
            "reason": row["reason"],
        }
        for row in rows
    ]
