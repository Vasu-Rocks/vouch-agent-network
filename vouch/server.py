"""The web app. Public routes are here; the others are in agent_api and operator_api."""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query

from vouch import agent_api, db, events, operator_api, registry, trust
from vouch.deps import Conn, require_running
from vouch.job_records import load, public_view

DATA_DIR = Path(__file__).parent.parent / "data"


def create_app(
    db_path: str | Path,
    operator_token: str,
    data_dir: Path = DATA_DIR,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    if len(operator_token) < 16:
        raise ValueError("The operator token must have at least 16 characters")
    db.create_tables(db_path)
    app = FastAPI(title="Vouch")
    app.state.db_path = db_path
    app.state.operator_token = operator_token
    app.state.data_dir = data_dir
    app.state.clock = clock

    @app.post("/owners", status_code=201, dependencies=[Depends(require_running)])
    def register_owner(new: registry.NewOwner, conn: Conn) -> dict[str, Any]:
        return registry.add_owner(conn, new)

    @app.post("/agents", status_code=201, dependencies=[Depends(require_running)])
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

    @app.get("/jobs")
    def list_jobs(conn: Conn) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC, rowid DESC").fetchall()
        return [public_view(conn, row) for row in rows]

    @app.get("/jobs/{job_id}")
    def read_job(job_id: str, conn: Conn) -> dict[str, Any]:
        return public_view(conn, load(conn, job_id))

    @app.get("/events")
    def read_events(
        conn: Conn, limit: Annotated[int, Query(ge=1, le=500)] = 100
    ) -> dict[str, Any]:
        rows = conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
        return {
            "events": [{**dict(row), "details": json.loads(row["details"])} for row in rows],
            "intact": events.is_intact(conn),
            "network": registry.network_state(conn),
        }

    app.include_router(agent_api.router)
    app.include_router(operator_api.router)
    return app
