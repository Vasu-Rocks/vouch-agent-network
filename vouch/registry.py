"""Registering owners and agents, and reading their profiles."""

import json
import sqlite3
from typing import Annotated, Any

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from vouch import events, identity
from vouch.config import RESERVED_NAMES, Permission, Skill
from vouch.db import transaction


def _check_name(name: str) -> str:
    key = identity.name_key(name)
    if len(key) < 2:
        raise ValueError("Name needs at least two letters or numbers")
    if key in {identity.name_key(reserved) for reserved in RESERVED_NAMES}:
        raise ValueError("Name is reserved")
    return name


# ASCII only, so letters from other alphabets cannot be used to copy a name.
Name = Annotated[
    str,
    Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]*$"),
    AfterValidator(_check_name),
]
PublicKey = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Signature = Annotated[str, Field(pattern=r"^[0-9a-f]{128}$")]


class NewOwner(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    public_key: PublicKey
    signature: Signature


class NewAgent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_id: str
    name: Name
    public_key: PublicKey
    description: Annotated[str, Field(max_length=300)]
    skills: Annotated[list[Skill], Field(min_length=1, max_length=10)]
    permissions: Annotated[list[Permission], Field(max_length=10)]
    owner_signature: Signature
    agent_signature: Signature


def _refuse_if_taken(conn: sqlite3.Connection, table: str, new_id: str, key: str) -> None:
    # `table` is always a fixed name from this file, never user input.
    row = conn.execute(
        f"SELECT id, name FROM {table} WHERE id = ? OR name_key = ?", (new_id, key)
    ).fetchone()
    if row is None:
        return
    if row["id"] == new_id:
        raise HTTPException(409, "This key is already registered")
    raise HTTPException(409, f"Name is too similar to '{row['name']}'")


def add_owner(conn: sqlite3.Connection, new: NewOwner) -> dict[str, Any]:
    message = identity.owner_message(new.name, new.public_key)
    if not identity.is_signed_by(new.public_key, new.signature, message):
        raise HTTPException(401, "Owner signature is not valid")

    owner_id = identity.make_id("owner", new.public_key)
    key = identity.name_key(new.name)
    with transaction(conn):
        _refuse_if_taken(conn, "owners", owner_id, key)
        conn.execute(
            """INSERT INTO owners (id, name, name_key, public_key, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (owner_id, new.name, key, new.public_key, events.now_text()),
        )
        events.record(
            conn,
            actor="network",
            action="owner.registered",
            subject=owner_id,
            reason=f"{new.name} proved it holds the key for this owner ID.",
        )
    return {"id": owner_id, "name": new.name}


def add_agent(conn: sqlite3.Connection, new: NewAgent) -> dict[str, Any]:
    owner = conn.execute(
        "SELECT name, public_key FROM owners WHERE id = ?", (new.owner_id,)
    ).fetchone()
    if owner is None:
        raise HTTPException(404, "Owner not found")

    message = identity.profile_message(new.model_dump())
    if not identity.is_signed_by(owner["public_key"], new.owner_signature, message):
        raise HTTPException(401, "The named owner did not sign this profile")
    if not identity.is_signed_by(new.public_key, new.agent_signature, message):
        raise HTTPException(401, "The agent did not prove it holds its key")

    agent_id = identity.make_id("agent", new.public_key)
    key = identity.name_key(new.name)
    with transaction(conn):
        _refuse_if_taken(conn, "agents", agent_id, key)
        conn.execute(
            """INSERT INTO agents (id, owner_id, name, name_key, public_key, description,
                                   skills, permissions, owner_signature, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                agent_id,
                new.owner_id,
                new.name,
                key,
                new.public_key,
                new.description,
                json.dumps(new.skills),
                json.dumps(new.permissions),
                new.owner_signature,
                events.now_text(),
            ),
        )
        events.record(
            conn,
            actor="network",
            action="agent.registered",
            subject=agent_id,
            reason=f"{owner['name']} signed the profile of {new.name}.",
        )
    return get_agent(conn, agent_id)


PROFILE_QUERY = """
    SELECT agents.*, owners.name AS owner_name,
           (SELECT TOTAL(applied) FROM trust_changes WHERE agent_id = agents.id) AS trust
    FROM agents JOIN owners ON owners.id = agents.owner_id
"""


def _profile(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "owner": {"id": row["owner_id"], "name": row["owner_name"]},
        "description": row["description"],
        "skills": json.loads(row["skills"]),
        "permissions": json.loads(row["permissions"]),
        "public_key": row["public_key"],
        "trust": round(row["trust"], 2),
        "status": row["status"],
        "created_at": row["created_at"],
    }


def get_agent(conn: sqlite3.Connection, agent_id: str) -> dict[str, Any]:
    row = conn.execute(PROFILE_QUERY + " WHERE agents.id = ?", (agent_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Agent not found")
    return _profile(row)


def list_agents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [_profile(row) for row in conn.execute(PROFILE_QUERY + " ORDER BY agents.name")]


def network_state(conn: sqlite3.Connection) -> str:
    return conn.execute("SELECT value FROM settings WHERE key = 'network_state'").fetchone()[0]


def require_active(conn: sqlite3.Connection, agent_id: str) -> None:
    """Refuse an agent that may not act.

    This runs when a request arrives and again inside each change, so a request
    already in progress cannot slip through after someone presses stop.
    """
    if network_state(conn) == "stopped":
        raise HTTPException(423, "The operator has stopped the network")
    if get_agent(conn, agent_id)["status"] == "paused":
        raise HTTPException(423, "This agent is paused")
