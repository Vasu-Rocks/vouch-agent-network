"""The web app. Public routes are here; the others are in agent_api and operator_api."""

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from vouch import agent_api, db, events, operator_api, registry, trust
from vouch.deps import Conn, require_running
from vouch.job_records import load, public_view
from vouch.problems import refuse_invalid

STATIC_DIR = Path(__file__).parent / "static"

# The dashboard may only run its own script, even if unsafe text got into the page.
DASHBOARD_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; img-src data:; form-action 'none'; base-uri 'none'; "
    "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class FreshFiles(StaticFiles):
    """Makes browsers ask for the newest copy, so an update never mixes old and new scripts."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(
    db_path: str | Path,
    operator_token: str,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    if len(operator_token) < 16:
        raise ValueError("The operator token must have at least 16 characters")
    db.create_tables(db_path)
    app = FastAPI(title="Vouch")
    app.add_exception_handler(RequestValidationError, refuse_invalid)
    app.state.db_path = db_path
    app.state.operator_token = operator_token
    app.state.clock = clock
    app.state.attack_reports = []
    app.state.safety_tests = {}  # Name: function that attacks a separate network. Set by run.py.
    app.state.one_test = threading.Lock()

    app.mount("/static", FreshFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers=DASHBOARD_HEADERS)

    @app.get("/attacks")
    def list_attacks() -> list[dict[str, Any]]:
        """Results of attacks that `run.py attack` ran on this network."""
        return app.state.attack_reports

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
