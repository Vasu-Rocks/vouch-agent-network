"""The web API. Routes stay thin; the rules live in the other modules."""

import json
import sqlite3
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request

from vouch import auth, db, discovery, events, registry, trust
from vouch.config import MAX_JOB_VALUE, Permission, Skill


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = db.connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


async def get_body(request: Request) -> bytes:
    return await request.body()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


def get_current_agent(
    request: Request, conn: Conn, body: Annotated[bytes, Depends(get_body)]
) -> dict[str, Any]:
    path = request.scope["raw_path"].decode("ascii")
    query = request.scope["query_string"].decode("ascii")
    full_path = f"{path}?{query}" if query else path
    now = request.app.state.clock()
    return auth.authenticate(conn, request.headers, request.method, full_path, body, now)


CurrentAgent = Annotated[dict[str, Any], Depends(get_current_agent)]


def require(agent: dict[str, Any], permission: Permission) -> None:
    if permission not in agent["permissions"]:
        raise HTTPException(403, f"{agent['name']} does not have the '{permission}' permission")


def create_app(db_path: str | Path, clock: Callable[[], float] = time.time) -> FastAPI:
    db.create_tables(db_path)
    app = FastAPI(title="Vouch")
    app.state.db_path = db_path
    app.state.clock = clock

    @app.post("/owners", status_code=201)
    def register_owner(new: registry.NewOwner, conn: Conn) -> dict[str, Any]:
        return registry.add_owner(conn, new)

    @app.post("/agents", status_code=201)
    def register_agent(new: registry.NewAgent, conn: Conn) -> dict[str, Any]:
        return registry.add_agent(conn, new)

    @app.get("/agents")
    def list_agents(conn: Conn) -> list[dict[str, Any]]:
        return registry.list_agents(conn)

    @app.get("/agents/{agent_id}")
    def read_agent(agent_id: str, conn: Conn) -> dict[str, Any]:
        return registry.get_agent(conn, agent_id)

    @app.get("/agents/{agent_id}/trust")
    def read_trust(agent_id: str, conn: Conn) -> dict[str, Any]:
        agent = registry.get_agent(conn, agent_id)
        return {"trust": agent["trust"], "receipts": trust.receipts(conn, agent_id)}

    @app.get("/discover")
    def discover(
        skill: Skill,
        value: Annotated[int, Query(ge=1, le=MAX_JOB_VALUE)],
        agent: CurrentAgent,
        conn: Conn,
    ) -> dict[str, Any]:
        require(agent, "job.hire")
        return discovery.search(conn, agent, skill, value)

    @app.get("/me")
    def read_own_profile(agent: CurrentAgent) -> dict[str, Any]:
        return agent

    @app.get("/events")
    def read_events(
        conn: Conn, limit: Annotated[int, Query(ge=1, le=500)] = 100
    ) -> dict[str, Any]:
        rows = conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
        return {
            "events": [{**dict(row), "details": json.loads(row["details"])} for row in rows],
            "intact": events.is_intact(conn),
        }

    return app
