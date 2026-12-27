"""SQLite storage: tables, connections and transactions."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS owners (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    name_key    TEXT NOT NULL UNIQUE,
    public_key  TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agents (
    id               TEXT PRIMARY KEY,
    owner_id         TEXT NOT NULL REFERENCES owners(id),
    name             TEXT NOT NULL,
    name_key         TEXT NOT NULL UNIQUE,
    public_key       TEXT NOT NULL UNIQUE,
    description      TEXT NOT NULL,
    skills           TEXT NOT NULL,
    permissions      TEXT NOT NULL,
    owner_signature  TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused')),
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nonces (
    agent_id  TEXT NOT NULL REFERENCES agents(id),
    nonce     TEXT NOT NULL,
    seen_at   REAL NOT NULL,
    PRIMARY KEY (agent_id, nonce)
);

CREATE TABLE IF NOT EXISTS files (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    added_by    TEXT REFERENCES agents(id),  -- Empty means the human operator.
    content     TEXT NOT NULL,
    kinds       TEXT NOT NULL,
    row_count   INTEGER NOT NULL,
    made_by     TEXT REFERENCES jobs(id),  -- The job that created it, if an agent did.
    removed_by  TEXT REFERENCES jobs(id),  -- The job that removed it, if an agent did.
    removed_at  TEXT,  -- Removed files stay here, so that a person can restore them.
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,
    parent_id    TEXT REFERENCES jobs(id),
    retry_of     TEXT REFERENCES jobs(id),
    client_id    TEXT REFERENCES agents(id),  -- Empty means the human operator.
    worker_id    TEXT NOT NULL REFERENCES agents(id),
    skill        TEXT NOT NULL,
    title        TEXT NOT NULL,
    files        TEXT NOT NULL,
    questions    TEXT NOT NULL,
    instructions TEXT NOT NULL,
    value        INTEGER NOT NULL,
    state        TEXT NOT NULL CHECK (state IN ('offered', 'accepted', 'checking', 'needs_human',
                                                'verified', 'failed', 'cancelled')),
    choice       TEXT NOT NULL,
    declined_by  TEXT NOT NULL DEFAULT '[]',
    result       TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checks (
    id             TEXT PRIMARY KEY,
    job_id         TEXT NOT NULL REFERENCES jobs(id),
    checker_id     TEXT NOT NULL REFERENCES agents(id),
    round          INTEGER NOT NULL,
    is_decoy       INTEGER NOT NULL,
    planted_claim  TEXT,
    content        TEXT NOT NULL,
    verdict        TEXT CHECK (verdict IN ('pass', 'fail', 'unsure', 'void')),
    wrong_claims   TEXT NOT NULL DEFAULT '[]',
    reason         TEXT,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews (
    job_id       TEXT PRIMARY KEY REFERENCES jobs(id),
    reviewer_id  TEXT NOT NULL REFERENCES agents(id),
    stars        INTEGER NOT NULL,
    comment      TEXT NOT NULL,
    weight       REAL NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
INSERT OR IGNORE INTO settings VALUES ('network_state', 'running');

CREATE TABLE IF NOT EXISTS trust_changes (
    id               INTEGER PRIMARY KEY,
    agent_id         TEXT NOT NULL REFERENCES agents(id),
    kind             TEXT NOT NULL CHECK (kind IN ('vouched', 'verified', 'review', 'failed',
                                                   'missed_decoy', 'impersonation')),
    requested        REAL NOT NULL,
    applied          REAL NOT NULL,
    job_id           TEXT,
    client_owner_id  TEXT,
    reason           TEXT NOT NULL,
    created_at       TEXT NOT NULL
);

-- One job can change one agent's trust only once for each kind of result.
CREATE UNIQUE INDEX IF NOT EXISTS one_result_per_job
    ON trust_changes (agent_id, job_id, kind) WHERE job_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS events (
    id             INTEGER PRIMARY KEY,
    actor          TEXT NOT NULL,
    action         TEXT NOT NULL,
    subject        TEXT,
    reason         TEXT NOT NULL,
    details        TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    previous_hash  TEXT NOT NULL,
    hash           TEXT NOT NULL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    # The web server may open and use a connection on different threads, but
    # each request has its own connection and uses it one step at a time.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")  # Safe with WAL, and much faster.
    return conn


def create_tables(path: str | Path) -> None:
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """Save every change inside the block, or none of them.

    IMMEDIATE takes the write lock first, so two requests cannot both read the
    same "last event" and break the log's chain.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
