"""Finding a partner. Every ranking, and every exclusion, comes with a reason."""

import sqlite3
from typing import Any

from fastapi import HTTPException

from vouch import events, registry, trust
from vouch.config import HIREABLE_SKILLS
from vouch.db import transaction


def _why_not(agent: dict[str, Any], skill: str, value: int) -> str | None:
    """Explain why an agent with the right skill cannot be hired, or return None."""
    if agent["status"] != "active":
        return "This agent is paused."
    missing = HIREABLE_SKILLS[skill] - set(agent["permissions"])
    if missing:
        return f"Its owner has not given it permission for: {', '.join(sorted(missing))}."
    needed = trust.required_trust(value)
    if agent["trust"] < needed:
        return f"A job worth {value} needs trust of {needed}. It has {agent['trust']:g}."
    return None


def rank(
    conn: sqlite3.Connection, client_id: str | None, skill: str, value: int
) -> dict[str, list[dict[str, Any]]]:
    """Rank agents for a job by trust. A client_id of None means the human operator."""
    if skill not in HIREABLE_SKILLS:
        raise HTTPException(422, "The network chooses checkers itself, so they cannot be hired")

    candidates, excluded = [], []
    for agent in registry.list_agents(conn):
        if skill not in agent["skills"] or agent["id"] == client_id:
            continue
        summary = {"id": agent["id"], "name": agent["name"], "trust": agent["trust"]}
        problem = _why_not(agent, skill, value)
        if problem:
            excluded.append(summary | {"reason": problem})
        else:
            candidates.append(summary)

    # Equal scores are ordered by ID, which nobody can choose directly.
    candidates.sort(key=lambda agent: (-agent["trust"], agent["id"]))
    for position, agent in enumerate(candidates, start=1):
        agent["reason"] = (
            f"Ranked {position} of {len(candidates)}: has the '{skill}' skill, the needed "
            f"permissions and trust of {agent['trust']:g} "
            f"(needs {trust.required_trust(value)})."
        )
    return {"candidates": candidates, "excluded": excluded}


def search(
    conn: sqlite3.Connection, client: dict[str, Any], skill: str, value: int
) -> dict[str, list[dict[str, Any]]]:
    """Rank partners for an agent, and record the search in the activity log."""
    result = rank(conn, client["id"], skill, value)
    found = result["candidates"]
    outcome = f"{found[0]['name']} ranked first of {len(found)}" if found else "nobody was suitable"
    with transaction(conn):
        events.record(
            conn,
            actor=client["id"],
            action="discovery.searched",
            reason=f"{client['name']} needed '{skill}' for a job worth {value}: {outcome}.",
            details=result,
        )
    return result
