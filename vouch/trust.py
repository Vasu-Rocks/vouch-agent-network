"""The trust rules. A score is the sum of an agent's receipts, and nothing else.

Every function here must be called inside a transaction, together with the
change that caused it. The numbers live in config.py.
"""

import sqlite3
from typing import Any

from vouch import events
from vouch.config import (
    FAILED_RATE,
    IMPERSONATION_PENALTY,
    MAX_TRUST,
    MIN_CLIENT_TRUST,
    MISSED_DECOY_PENALTY,
    OPEN_JOB_VALUE,
    REVIEW_RATE,
    TRUST_PER_JOB_VALUE,
    VERIFIED_RATE,
)

# Stands in for an owner ID when the human operator is the client.
OPERATOR = "operator"


def score(conn: sqlite3.Connection, agent_id: str) -> float:
    row = conn.execute(
        "SELECT TOTAL(applied) AS score FROM trust_changes WHERE agent_id = ?", (agent_id,)
    ).fetchone()
    return round(row["score"], 4)


def receipts(conn: sqlite3.Connection, agent_id: str) -> list[dict[str, Any]]:
    """Every change to an agent's score, newest first, with the score after it."""
    rows = conn.execute(
        """SELECT kind, requested, applied, job_id, reason, created_at,
                  ROUND(SUM(applied) OVER (ORDER BY id), 2) AS score_after
           FROM trust_changes WHERE agent_id = ? ORDER BY id DESC""",
        (agent_id,),
    )
    return [dict(row) for row in rows]


def required_trust(job_value: int) -> int:
    return 0 if job_value <= OPEN_JOB_VALUE else TRUST_PER_JOB_VALUE * job_value


def client_weight(
    conn: sqlite3.Connection, client_id: str | None, worker_id: str
) -> tuple[float, str]:
    """How much a client's opinion counts, from 0 to 1, and why.

    A client_id of None means the human operator.
    """
    if client_id is None:
        return 1.0, "the client is the human operator"
    if _owner_id(conn, client_id) == _owner_id(conn, worker_id):
        return 0.0, "the client and worker have the same owner"
    client_trust = score(conn, client_id)
    if client_trust < MIN_CLIENT_TRUST:
        return 0.0, f"the client's trust is {client_trust:g}, below {MIN_CLIENT_TRUST}"
    return client_trust / MAX_TRUST, f"the client's trust is {client_trust:g}"


# --- What can change a score --------------------------------------------------


def vouched(conn: sqlite3.Connection, agent_id: str, points: float, reason: str) -> None:
    """The human operator gives an agent starting trust."""
    if not 0 < points <= MAX_TRUST:
        raise ValueError(f"Points must be above 0 and at most {MAX_TRUST}")
    _change(conn, agent_id, "vouched", points, reason, actor=OPERATOR)


def work_verified(
    conn: sqlite3.Connection, worker_id: str, client_id: str | None, value: int, job_id: str
) -> None:
    client_owner = _owner_id(conn, client_id) if client_id else OPERATOR
    earlier_jobs = conn.execute(
        """SELECT COUNT(*) FROM trust_changes
           WHERE agent_id = ? AND client_owner_id = ? AND kind = 'verified'""",
        (worker_id, client_owner),
    ).fetchone()[0]
    weight, why = client_weight(conn, client_id, worker_id)
    repeat = _repeat_factor(earlier_jobs)
    _change(
        conn,
        worker_id,
        "verified",
        VERIFIED_RATE * value * weight * repeat,
        f"Work worth {value} passed its check. {_explain(weight, why, repeat)}",
        job_id=job_id,
        client_owner_id=client_owner,
    )


def was_earned(conn: sqlite3.Connection, worker_id: str, job_id: str) -> bool:
    """Did this job count as proven work, so that a review of it can count too?"""
    query = "SELECT 1 FROM trust_changes WHERE agent_id = ? AND job_id = ? AND kind = 'verified'"
    return conn.execute(query, (worker_id, job_id)).fetchone() is not None


def reviewed(
    conn: sqlite3.Connection, worker_id: str, client_id: str | None, stars: int, job_id: str
) -> float:
    """Apply a client's review and return the weight it was given."""
    if not 1 <= stars <= 5:
        raise ValueError("Stars must be from 1 to 5")
    client_owner = _owner_id(conn, client_id) if client_id else OPERATOR
    job = conn.execute(
        """SELECT id FROM trust_changes WHERE agent_id = ? AND job_id = ?
           AND client_owner_id = ? AND kind = 'verified'""",
        (worker_id, job_id, client_owner),
    ).fetchone()
    if job is None:
        raise ValueError("Only the client of a verified job can review it")
    earlier_jobs = conn.execute(
        """SELECT COUNT(*) FROM trust_changes WHERE agent_id = ? AND client_owner_id = ?
           AND kind = 'verified' AND id < ?""",
        (worker_id, client_owner, job["id"]),
    ).fetchone()[0]
    weight, why = client_weight(conn, client_id, worker_id)
    repeat = _repeat_factor(earlier_jobs)
    _change(
        conn,
        worker_id,
        "review",
        (stars - 3) * REVIEW_RATE * weight * repeat,
        f"The client gave {stars} out of 5 stars. {_explain(weight, why, repeat)}",
        job_id=job_id,
        client_owner_id=client_owner,
    )
    return weight


def work_failed(conn: sqlite3.Connection, worker_id: str, value: int, job_id: str) -> None:
    _change(
        conn,
        worker_id,
        "failed",
        FAILED_RATE * value,
        f"Work worth {value} was submitted as finished but failed its check.",
        job_id=job_id,
    )


def missed_decoy(conn: sqlite3.Connection, checker_id: str, job_id: str) -> None:
    _change(
        conn,
        checker_id,
        "missed_decoy",
        MISSED_DECOY_PENALTY,
        "Approved a copy of the work that had a planted mistake.",
        job_id=job_id,
    )


def impersonated(conn: sqlite3.Connection, agent_id: str, victim_name: str) -> None:
    _change(
        conn,
        agent_id,
        "impersonation",
        IMPERSONATION_PENALTY,
        f"Signed a request while claiming to be {victim_name}.",
    )


# --- Helpers ------------------------------------------------------------------


def _owner_id(conn: sqlite3.Connection, agent_id: str) -> str:
    return conn.execute("SELECT owner_id FROM agents WHERE id = ?", (agent_id,)).fetchone()[0]


def _repeat_factor(earlier_jobs: int) -> float:
    """1, 1/2, 1/4... The total can never reach 2, however many jobs there are."""
    return 0.5**earlier_jobs


def _explain(weight: float, why: str, repeat: float) -> str:
    text = f"It counts at {weight:.0%} because {why}."
    if weight and repeat < 1:
        text += f" That is reduced to {repeat:.3g} of its size for repeat work."
    return text


def _change(
    conn: sqlite3.Connection,
    agent_id: str,
    kind: str,
    requested: float,
    reason: str,
    *,
    actor: str = "network",
    job_id: str | None = None,
    client_owner_id: str | None = None,
) -> None:
    if not conn.in_transaction:
        raise RuntimeError("Trust must be changed inside a transaction")
    before = score(conn, agent_id)
    after = min(MAX_TRUST, max(0, before + requested))
    applied = round(after - before, 4)
    conn.execute(
        """INSERT INTO trust_changes (agent_id, kind, requested, applied, job_id,
                                      client_owner_id, reason, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            agent_id,
            kind,
            round(requested, 4),
            applied,
            job_id,
            client_owner_id,
            reason,
            events.now_text(),
        ),
    )
    events.record(
        conn,
        actor=actor,
        action=f"trust.{kind}",
        subject=agent_id,
        reason=reason,
        details={"applied": applied, "score_after": round(after, 2), "job_id": job_id},
    )
