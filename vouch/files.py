"""Files that people and agents add for a job. The network has no data of its own."""

import json
import secrets
import sqlite3
from typing import Annotated, Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from vouch import events, registry, trust
from vouch.db import transaction
from vouch.tables import MAX_CHARACTERS, BadFile, Table, read_table

MAX_FILES_PER_JOB = 5
MAX_GROUPS = 10
MAX_FILES_PER_AGENT = 5  # Stops an agent from filling the network with files.
FILE_NAME = r"^[^\\/:*?<>|\x00-\x1f]+\.[cC][sS][vV]$"


class NewFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(max_length=100, pattern=FILE_NAME)]
    content: Annotated[str, Field(max_length=MAX_CHARACTERS)]


def add(conn: sqlite3.Connection, new: NewFile, agent: dict[str, Any] | None) -> dict[str, Any]:
    """Check a file and store it. An agent of None means the human operator."""
    try:
        table = read_table(new.name, new.content)
    except BadFile as error:
        raise HTTPException(422, str(error)) from error

    file_id = f"file_{secrets.token_hex(8)}"
    owner = agent["id"] if agent else None
    with transaction(conn):
        if agent:
            registry.require_active(conn, agent["id"])
            count = conn.execute(
                "SELECT COUNT(*) FROM files WHERE added_by = ?", (owner,)
            ).fetchone()[0]
            if count >= MAX_FILES_PER_AGENT:
                raise HTTPException(409, f"An agent can add at most {MAX_FILES_PER_AGENT} files")
        conn.execute(
            """INSERT INTO files (id, name, added_by, content, kinds, row_count, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                file_id,
                new.name,
                owner,
                new.content,
                json.dumps(table.kinds),
                len(table.rows),
                events.now_text(),
            ),
        )
        events.record(
            conn,
            actor=owner or trust.OPERATOR,
            action="file.added",
            reason=f"{new.name} was checked and added: {len(table.rows)} rows and "
            f"{len(table.kinds)} columns.",
            details={"file_id": file_id},
        )
    # Values from the file go only to whoever added it, to help them ask questions.
    return {**describe(conn, [file_id])[0], "groups": _groups(table)}


def _groups(table: Table) -> dict[str, list[str]]:
    """Columns that sort rows into a few groups, such as shops, with the groups' names."""
    groups = {}
    for column in table.kinds:
        names = {row[column] for row in table.rows if row[column]}
        if 2 <= len(names) <= MAX_GROUPS and all(len(name) <= 200 for name in names):
            groups[column] = sorted(names)
    return groups


def attach(
    conn: sqlite3.Connection, file_ids: list[str], client_id: str | None, parent: sqlite3.Row | None
) -> dict[str, dict[str, str]]:
    """Check that a client may use these files. Return each file's columns by file name.

    A client may use files it added, or files from the job it is working on.
    """
    from_parent = set(json.loads(parent["files"])) if parent else set()
    kinds_by_file = {}
    for file_id in file_ids:
        row = conn.execute(
            "SELECT name, added_by, kinds FROM files WHERE id = ?", (file_id,)
        ).fetchone()
        if row is None or (row["added_by"] != client_id and file_id not in from_parent):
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
    return [
        {"id": r["id"], "name": r["name"], "rows": r["row_count"], "kinds": json.loads(r["kinds"])}
        for r in rows
    ]


def read(conn: sqlite3.Connection, file_ids: list[str]) -> list[Table]:
    rows = [
        conn.execute("SELECT name, content FROM files WHERE id = ?", (i,)).fetchone()
        for i in file_ids
    ]
    return [read_table(row["name"], row["content"]) for row in rows]
