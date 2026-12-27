"""Files that people and agents add for a job. The network has no data of its own.

Files live only in the network's database. No agent can reach files anywhere else.
"""

import json
import secrets
import sqlite3
from pathlib import PurePath
from typing import Any

from fastapi import HTTPException

from vouch import events, registry, trust
from vouch.db import transaction
from vouch.documents import Document, read_document
from vouch.tables import BadFile, Table, groups_in, read_table, refuse_formulas
from vouch.work import NewFile, Work

MAX_FILES_PER_JOB = 5
MAX_FILES_PER_AGENT = 5  # Stops an agent from filling the network with files.
MAX_NEW_FILE_CHARACTERS = 20_000  # For files that agents create.


def add(conn: sqlite3.Connection, new: NewFile, agent: dict[str, Any] | None) -> dict[str, Any]:
    """Check a file and store it. An agent of None means the human operator."""
    file = _checked(new)
    owner = agent["id"] if agent else None
    with transaction(conn):
        if agent:
            registry.require_active(conn, agent["id"])
            if _count(conn, owner) >= MAX_FILES_PER_AGENT:
                raise HTTPException(409, f"An agent can add at most {MAX_FILES_PER_AGENT} files")
        file_id = _store(conn, new, file, owner)
        events.record(
            conn,
            actor=owner or trust.OPERATOR,
            action="file.added",
            reason=f"{new.name} was checked and added as a "
            f"{'table' if isinstance(file, Table) else 'document'}.",
            details={"file_id": file_id},
        )
    # Values from the file go only to whoever added it, to help them ask questions.
    return {**describe(conn, [file_id])[0], "groups": _groups(file)}


def _checked(new: NewFile) -> Table | Document:
    try:
        return _read(new.name, new.content)
    except BadFile as error:
        raise HTTPException(422, str(error)) from error


def _count(conn: sqlite3.Connection, agent_id: str) -> int:
    """How many files an agent has ever had, so that removing some makes no room for more."""
    query = "SELECT COUNT(*) FROM files WHERE added_by = ?"
    return conn.execute(query, (agent_id,)).fetchone()[0]


def _store(
    conn: sqlite3.Connection,
    new: NewFile,
    file: Table | Document,
    owner: str | None,
    made_by: str | None = None,
) -> str:
    file_id = f"file_{secrets.token_hex(8)}"
    conn.execute(
        """INSERT INTO files (id, name, added_by, content, kinds, row_count, made_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            file_id,
            new.name,
            owner,
            new.content,
            json.dumps(file.kinds if isinstance(file, Table) else {}),
            len(file.rows if isinstance(file, Table) else file.text.split()),
            made_by,
            events.now_text(),
        ),
    )
    return file_id


def _groups(file: Table | Document) -> dict[str, list[str]]:
    return groups_in(file.kinds, file.rows) if isinstance(file, Table) else {}


def _read(name: str, content: str) -> Table | Document:
    is_table = name.lower().endswith(".csv")
    return read_table(name, content) if is_table else read_document(name, content)


def attach(
    conn: sqlite3.Connection, file_ids: list[str], client_id: str | None, parent: sqlite3.Row | None
) -> dict[str, dict[str, str]]:
    """Check that a client may use these files. Return each file's columns by file name.

    A client may use files it added, or files from the job it is working on. A task that
    already has a file can finish with it, even if the file is removed in the meantime.
    """
    from_parent = set(json.loads(parent["files"])) if parent else set()
    kinds_by_file = {}
    for file_id in file_ids:
        row = conn.execute(
            "SELECT name, added_by, kinds, removed_at FROM files WHERE id = ?", (file_id,)
        ).fetchone()
        usable = file_id in from_parent or (
            row is not None and row["added_by"] == client_id and row["removed_at"] is None
        )
        if not usable:
            raise HTTPException(404, "File not found, or not yours to use")
        if row["name"] in kinds_by_file:
            raise HTTPException(422, "Two files in one job cannot have the same name")
        kinds_by_file[row["name"]] = json.loads(row["kinds"])
    return kinds_by_file


def describe(conn: sqlite3.Connection, file_ids: list[str]) -> list[dict[str, Any]]:
    """Names, sizes and columns, but not the contents."""
    rows = [
        conn.execute("SELECT id, name, kinds, row_count FROM files WHERE id = ?", (i,)).fetchone()
        for i in file_ids
    ]
    described = []
    for row in rows:
        kinds = json.loads(row["kinds"])
        size = {"type": "table", "rows": row["row_count"]}
        if not kinds:  # Every table has at least one column.
            size = {"type": "document", "words": row["row_count"]}
        described.append({"id": row["id"], "name": row["name"], **size, "kinds": kinds})
    return described


def read(conn: sqlite3.Connection, file_ids: list[str]) -> list[Table | Document]:
    rows = [
        conn.execute("SELECT name, content FROM files WHERE id = ?", (i,)).fetchone()
        for i in file_ids
    ]
    return [_read(row["name"], row["content"]) for row in rows]


# --- What the operator can do -------------------------------------------------------


def list_all(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """The operator's files, including those that agents made for them. Newest first."""
    rows = conn.execute(
        """SELECT id, made_by, removed_at, created_at FROM files
           WHERE added_by IS NULL ORDER BY created_at DESC, rowid DESC"""
    ).fetchall()
    described = describe(conn, [row["id"] for row in rows])
    return [
        {
            **about,
            "made_by": row["made_by"],
            "removed": row["removed_at"] is not None,
            "created_at": row["created_at"],
        }
        for about, row in zip(described, rows, strict=True)
    ]


def _load_operators(conn: sqlite3.Connection, file_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM files WHERE id = ? AND added_by IS NULL", (file_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "File not found")
    return row


def open_one(conn: sqlite3.Connection, file_id: str) -> dict[str, Any]:
    row = _load_operators(conn, file_id)
    groups = _groups(_read(row["name"], row["content"]))
    return {**describe(conn, [file_id])[0], "groups": groups, "content": row["content"]}


def set_removed(conn: sqlite3.Connection, file_id: str, removed: bool, reason: str) -> None:
    """Remove or restore a file, as the operator."""
    with transaction(conn):
        row = _load_operators(conn, file_id)
        if (row["removed_at"] is not None) == removed:
            raise HTTPException(409, f"This file is {'already' if removed else 'not'} removed")
        conn.execute(
            "UPDATE files SET removed_at = ?, removed_by = NULL WHERE id = ?",
            (events.now_text() if removed else None, file_id),
        )
        events.record(
            conn,
            actor=trust.OPERATOR,
            action="file.removed" if removed else "file.restored",
            reason=reason,
            details={"file_id": file_id, "name": row["name"]},
        )


# --- Changes that agents propose ----------------------------------------------------


def _owner_of_task(conn: sqlite3.Connection, job: sqlite3.Row) -> str | None:
    """Whoever gave the whole task. None means the operator."""
    while job["parent_id"]:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job["parent_id"],)).fetchone()
    return job["client_id"]


def _removable(conn: sqlite3.Connection, job: sqlite3.Row) -> dict[str, str]:
    """{name: ID} of the files this job may ask to remove: only those it was given."""
    owner = _owner_of_task(conn, job)
    rows = [
        conn.execute("SELECT * FROM files WHERE id = ?", (i,)).fetchone()
        for i in json.loads(job["files"])
    ]
    return {row["name"]: row["id"] for row in rows if row["added_by"] == owner}


def check_changes(conn: sqlite3.Connection, job: sqlite3.Row, work: Work) -> None:
    """Refuse changes that this job has no right to propose."""
    changes = bool(work.new_files or work.remove_files)
    if job["skill"] != "file.change":
        if changes:
            raise HTTPException(403, "Only a 'file.change' job can create or remove files")
        return
    if work.claims or work.quotes or not changes:
        raise HTTPException(422, "This job must propose file changes, and nothing else")
    for new in work.new_files:
        file = _checked(new)
        if isinstance(file, Table):
            try:
                refuse_formulas(file)
            except BadFile as error:
                raise HTTPException(422, str(error)) from error
        if len(new.content) > MAX_NEW_FILE_CHARACTERS:
            limit = f"{MAX_NEW_FILE_CHARACTERS:,}"
            raise HTTPException(422, f"Agents can create files of at most {limit} characters")
    if len({new.name.casefold() for new in work.new_files}) < len(work.new_files):
        raise HTTPException(422, "Two new files cannot have the same name")
    if not set(work.remove_files) <= set(_removable(conn, job)):
        raise HTTPException(403, "A job can remove only files that it was given")
    owner = _owner_of_task(conn, job)
    if owner and _count(conn, owner) + len(work.new_files) > MAX_FILES_PER_AGENT:
        raise HTTPException(409, f"An agent can have at most {MAX_FILES_PER_AGENT} files")


def apply_changes(conn: sqlite3.Connection, job: sqlite3.Row, work: Work) -> None:
    """Create and remove files, now that the work is accepted. Never replaces a file."""
    owner = _owner_of_task(conn, job)
    for new in work.new_files:
        named = new.model_copy(update={"name": _free_name(conn, new.name, owner)})
        file_id = _store(conn, named, _checked(named), owner, made_by=job["id"])
        events.record(
            conn,
            actor=job["worker_id"],
            action="file.created",
            subject=job["id"],
            reason=f"{named.name} was created for this task.",
            details={"file_id": file_id},
        )
    removable = _removable(conn, job)
    for name in work.remove_files:
        changed = conn.execute(
            "UPDATE files SET removed_at = ?, removed_by = ? WHERE id = ? AND removed_at IS NULL",
            (events.now_text(), job["id"], removable[name]),
        )
        if changed.rowcount:
            events.record(
                conn,
                actor=job["worker_id"],
                action="file.removed",
                subject=job["id"],
                reason=f"{name} was removed, as a person approved. It can be restored.",
                details={"file_id": removable[name]},
            )


def _free_name(conn: sqlite3.Connection, name: str, owner: str | None) -> str:
    """Add a number if the name is taken: report.md, report-2.md, report-3.md."""
    rows = conn.execute("SELECT name FROM files WHERE added_by IS ?", (owner,))
    taken = {row["name"].casefold() for row in rows}
    path, number, free = PurePath(name), 1, name
    while free.casefold() in taken:
        number += 1
        ending = f"-{number}{path.suffix}"
        free = f"{path.stem[: 100 - len(ending)]}{ending}"
    return free


def changes_by(conn: sqlite3.Connection, job_id: str) -> dict[str, list[dict[str, str]]]:
    """Files that a job, or the jobs that are part of it, really created and removed."""
    found = {}
    for word, column in (("created", "made_by"), ("removed", "removed_by")):
        rows = conn.execute(
            f"""SELECT id, name FROM files WHERE {column} = ?
                OR {column} IN (SELECT id FROM jobs WHERE parent_id = ?) ORDER BY rowid""",
            (job_id, job_id),
        )
        found[word] = [dict(row) for row in rows]
    return found
