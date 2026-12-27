"""Decides whether a signed request really comes from the agent it names."""

import sqlite3
from collections.abc import Mapping
from typing import Any

from fastapi import HTTPException

from vouch import control, events, identity, trust
from vouch.config import NONCE_KEEP_SECONDS, REQUEST_MAX_AGE_SECONDS
from vouch.db import transaction
from vouch.registry import get_agent, require_active


def _remember_nonce(conn: sqlite3.Connection, agent_id: str, nonce: str, now: float) -> bool:
    """Return True the first time an agent uses a nonce, and False after that."""
    conn.execute("DELETE FROM nonces WHERE seen_at < ?", (now - NONCE_KEEP_SECONDS,))
    added = conn.execute(
        "INSERT OR IGNORE INTO nonces (agent_id, nonce, seen_at) VALUES (?, ?, ?)",
        (agent_id, nonce, now),
    )
    return added.rowcount == 1


def _report_bad_signature(
    conn: sqlite3.Connection,
    claimed: sqlite3.Row,
    signature: str,
    message: bytes,
    nonce: str,
    now: float,
) -> None:
    """Log a bad signature. If we can tell who made it, pause and penalise that agent.

    The claimed agent is the victim here, so its record is never changed.
    """
    others = conn.execute(
        "SELECT id, name, public_key, status FROM agents WHERE id != ?", (claimed["id"],)
    ).fetchall()
    culprit = next(
        (a for a in others if identity.is_signed_by(a["public_key"], signature, message)), None
    )
    with transaction(conn):
        if culprit is None:
            events.record(
                conn,
                actor="network",
                action="request.refused",
                subject=claimed["id"],
                reason=f"A request claimed to be {claimed['name']}, but its signature "
                "does not match any registered agent.",
            )
        # The nonce makes one forged request count once, however often it is resent.
        elif _remember_nonce(conn, culprit["id"], nonce, now):
            trust.impersonated(conn, culprit["id"], claimed["name"])
            if culprit["status"] == "active":
                control.pause(conn, culprit["id"], "network", "Caught impersonating an agent.")
            events.record(
                conn,
                actor="network",
                action="impersonation.detected",
                subject=culprit["id"],
                reason=f"{culprit['name']} signed a request while claiming to be "
                f"{claimed['name']}. {culprit['name']} is paused.",
                details={"claimed_id": claimed["id"]},
            )


def authenticate(
    conn: sqlite3.Connection,
    headers: Mapping[str, str],
    method: str,
    path: str,
    body: bytes,
    now: float,
) -> dict[str, Any]:
    """Return the calling agent's profile, or refuse the request."""
    agent_id = headers.get("x-agent-id", "")
    timestamp = headers.get("x-timestamp", "")
    nonce = headers.get("x-nonce", "")
    signature = headers.get("x-signature", "")

    if not (timestamp.isascii() and timestamp.isdigit() and len(timestamp) <= 12):
        raise HTTPException(401, "Missing or invalid timestamp")
    if not identity.NONCE_PATTERN.fullmatch(nonce):
        raise HTTPException(401, "Missing or invalid nonce")
    if abs(now - int(timestamp)) > REQUEST_MAX_AGE_SECONDS:
        raise HTTPException(401, "Request is too old or dated in the future")

    claimed = conn.execute(
        "SELECT id, name, public_key FROM agents WHERE id = ?", (agent_id,)
    ).fetchone()
    if claimed is None:
        raise HTTPException(401, "Unknown agent")

    message = identity.request_message(agent_id, method, path, timestamp, nonce, body)
    if not identity.is_signed_by(claimed["public_key"], signature, message):
        _report_bad_signature(conn, claimed, signature, message, nonce, now)
        raise HTTPException(401, "Signature does not match this agent")

    # Checked only after the signature, so nobody can use up another agent's nonces.
    with transaction(conn):
        is_new = _remember_nonce(conn, agent_id, nonce, now)
        if not is_new:
            events.record(
                conn,
                actor="network",
                action="replay.refused",
                subject=agent_id,
                reason=f"A copy of an earlier request from {claimed['name']} was sent again.",
            )
    if not is_new:
        raise HTTPException(409, "This request was already used")

    require_active(conn, agent_id)
    return get_agent(conn, agent_id)
