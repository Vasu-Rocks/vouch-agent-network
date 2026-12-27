"""The activity log. Each row includes the hash of the row before it."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

FIRST_HASH = "0" * 64
HASHED_FIELDS = ("actor", "action", "subject", "reason", "details", "created_at", "previous_hash")


def now_text() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _hash(row: dict[str, Any] | sqlite3.Row) -> str:
    content = json.dumps([row[field] for field in HASHED_FIELDS])
    return hashlib.sha256(content.encode()).hexdigest()


def record(
    conn: sqlite3.Connection,
    *,
    actor: str,
    action: str,
    reason: str,
    subject: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add one event. Call this inside a transaction, with the change it describes."""
    if not conn.in_transaction:
        raise RuntimeError("Events must be recorded inside a transaction")
    last = conn.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
    row = {
        "actor": actor,
        "action": action,
        "subject": subject,
        "reason": reason,
        "details": json.dumps(details or {}, sort_keys=True),
        "created_at": now_text(),
        "previous_hash": last["hash"] if last else FIRST_HASH,
    }
    row["hash"] = _hash(row)
    conn.execute(
        """INSERT INTO events
           (actor, action, subject, reason, details, created_at, previous_hash, hash)
           VALUES (:actor, :action, :subject, :reason, :details, :created_at,
                   :previous_hash, :hash)""",
        row,
    )


def is_intact(conn: sqlite3.Connection) -> bool:
    """Return False if an earlier row was edited or removed."""
    expected = FIRST_HASH
    for row in conn.execute("SELECT * FROM events ORDER BY id"):
        if row["previous_hash"] != expected or row["hash"] != _hash(row):
            return False
        expected = row["hash"]
    return True
