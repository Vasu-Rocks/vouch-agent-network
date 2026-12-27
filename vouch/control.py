"""Human control: pausing agents and stopping the whole network."""

import sqlite3

from fastapi import HTTPException

from vouch import checking, events, registry
from vouch.db import transaction
from vouch.trust import OPERATOR


def pause(conn: sqlite3.Connection, agent_id: str, actor: str, reason: str) -> None:
    """Call inside a transaction. The server refuses a paused agent's requests."""
    conn.execute("UPDATE agents SET status = 'paused' WHERE id = ?", (agent_id,))
    events.record(conn, actor=actor, action="agent.paused", subject=agent_id, reason=reason)
    checking.replace_checker(conn, agent_id)


def pause_by_operator(conn: sqlite3.Connection, agent_id: str, reason: str) -> None:
    with transaction(conn):
        if registry.get_agent(conn, agent_id)["status"] == "paused":
            raise HTTPException(409, "This agent is already paused")
        pause(conn, agent_id, OPERATOR, reason)


def resume_agent(conn: sqlite3.Connection, agent_id: str, reason: str) -> None:
    with transaction(conn):
        if registry.get_agent(conn, agent_id)["status"] == "active":
            raise HTTPException(409, "This agent is not paused")
        conn.execute("UPDATE agents SET status = 'active' WHERE id = ?", (agent_id,))
        events.record(
            conn, actor=OPERATOR, action="agent.resumed", subject=agent_id, reason=reason
        )


def set_network(conn: sqlite3.Connection, state: str, reason: str) -> None:
    """Stop or restart everything. State is 'stopped' or 'running'."""
    with transaction(conn):
        if registry.network_state(conn) == state:
            raise HTTPException(409, f"The network is already {state}")
        conn.execute("UPDATE settings SET value = ? WHERE key = 'network_state'", (state,))
        events.record(conn, actor=OPERATOR, action=f"network.{state}", reason=reason)
