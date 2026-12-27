"""Routes for the human operator. They keep working while the network is stopped."""

import json
import threading
import time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from vouch import checking, control, db, events, files, jobs, registry, trust
from vouch.agent_api import WithReason
from vouch.config import MAX_TRUST
from vouch.db import transaction
from vouch.deps import Conn, require_operator, require_running
from vouch.job_records import load, public_view

router = APIRouter(prefix="/operator", dependencies=[Depends(require_operator)])


class NewVouch(WithReason):
    points: Annotated[float, Field(gt=0, le=MAX_TRUST)]


class Decision(WithReason):
    accept: bool


class NewAI(BaseModel):
    model_config = ConfigDict(extra="forbid")
    use: Literal["claude", "ollama", "nothing"]
    key: Annotated[SecretStr, Field(max_length=300)] = SecretStr("")


@router.post("/files", status_code=201)
def add_file(new: files.NewFile, conn: Conn) -> dict[str, Any]:
    return files.add(conn, new, None)


@router.get("/files")
def list_files(conn: Conn) -> list[dict[str, Any]]:
    return files.list_all(conn)


@router.get("/files/{file_id}")
def open_file(file_id: str, conn: Conn) -> dict[str, Any]:
    return files.open_one(conn, file_id)


@router.post("/files/{file_id}/remove")
def remove_file(file_id: str, new: WithReason, conn: Conn) -> list[dict[str, Any]]:
    files.set_removed(conn, file_id, True, new.reason)
    return files.list_all(conn)


@router.post("/files/{file_id}/restore")
def restore_file(file_id: str, new: WithReason, conn: Conn) -> list[dict[str, Any]]:
    files.set_removed(conn, file_id, False, new.reason)
    return files.list_all(conn)


@router.get("/jobs/{job_id}/new-files")
def read_new_files(job_id: str, conn: Conn) -> list[dict[str, str]]:
    """What an agent wants to put in new files, to read before accepting them."""
    result = load(conn, job_id)["result"]
    return json.loads(result)["new_files"] if result else []


@router.post("/jobs", status_code=201, dependencies=[Depends(require_running)])
def post_job(new: jobs.JobRequest, conn: Conn) -> dict[str, Any]:
    return public_view(conn, jobs.post_by_operator(conn, new))


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, new: WithReason, conn: Conn) -> dict[str, Any]:
    jobs.cancel_by_operator(conn, job_id, new.reason)
    return public_view(conn, load(conn, job_id))


@router.post("/jobs/{job_id}/decide")
def decide_job(job_id: str, new: Decision, conn: Conn) -> dict[str, Any]:
    checking.decide(conn, job_id, new.accept, new.reason)
    return public_view(conn, load(conn, job_id))


@router.post("/agents/{agent_id}/vouch")
def vouch_for_agent(agent_id: str, new: NewVouch, conn: Conn) -> dict[str, Any]:
    with transaction(conn):
        registry.get_agent(conn, agent_id)
        trust.vouched(conn, agent_id, new.points, new.reason)
    return registry.get_agent(conn, agent_id)


@router.post("/agents/{agent_id}/pause")
def pause_agent(agent_id: str, new: WithReason, conn: Conn) -> dict[str, Any]:
    control.pause_by_operator(conn, agent_id, new.reason)
    return registry.get_agent(conn, agent_id)


@router.post("/agents/{agent_id}/resume")
def resume_agent(agent_id: str, new: WithReason, conn: Conn) -> dict[str, Any]:
    control.resume_agent(conn, agent_id, new.reason)
    return registry.get_agent(conn, agent_id)


@router.post("/network/stop")
def stop_network(new: WithReason, conn: Conn) -> dict[str, str]:
    control.set_network(conn, "stopped", new.reason)
    return {"network": "stopped"}


@router.post("/network/resume")
def resume_network(new: WithReason, conn: Conn) -> dict[str, str]:
    control.set_network(conn, "running", new.reason)
    return {"network": "running"}


@router.post("/ai")
def choose_ai(new: NewAI, request: Request, conn: Conn) -> dict[str, Any]:
    """Choose the AI model. A key is kept in memory only, and is never sent back."""
    choice = request.app.state.ai_choice
    if choice is None:
        raise HTTPException(404, "The AI model cannot be changed here")
    key = new.key.get_secret_value().strip()
    if new.use == "claude" and (not key.startswith("sk-ant-") or not key.isascii() or " " in key):
        raise HTTPException(422, "This is not a Claude API key. It should start with sk-ant-")
    try:
        if new.use == "claude":
            choice.use_claude(key)
        elif new.use == "ollama":
            choice.use_ollama()
        else:
            choice.use_nothing()
    except request.app.state.ai_problem as problem:
        text = str(problem)
        raise HTTPException(409, f"{text[:1].upper()}{text[1:]}") from problem
    shown = choice.shown()
    with transaction(conn):
        events.record(
            conn,
            actor=trust.OPERATOR,
            action="ai.changed",
            reason=f"The AI model is now {shown['model']}."
            if shown["model"]
            else "The AI model was switched off.",
        )
    return shown


@router.post("/safety-tests/{name}")
def run_safety_test(name: str, request: Request) -> Any:
    """Attack a separate, temporary network, and keep the report for the dashboard.

    On a slow server the attack can outlast the request, so it goes on in the background.
    """
    state = request.app.state
    if name not in state.safety_tests:
        raise HTTPException(404, "This safety test is not available here")
    if not state.one_test.acquire(blocking=False):
        raise HTTPException(409, "Another safety test is still running. Try again in a minute")
    done: dict[str, Any] = {}

    def attack() -> None:
        try:
            report = state.safety_tests[name]()
            _keep_report(state, report)
            done["report"] = report
        finally:
            state.one_test.release()
            done["finished"] = True

    thread = threading.Thread(target=attack, daemon=True)
    thread.start()
    thread.join(timeout=state.test_wait)
    if "report" in done:
        return done["report"]
    if "finished" in done:
        raise HTTPException(500, "The safety test stopped because of an unexpected problem")
    return JSONResponse({"running": True}, status_code=202)


def _keep_report(state: Any, report: dict[str, Any]) -> None:
    report["finished_at"] = time.time()
    others = [old for old in state.attack_reports if old["name"] != report["name"]]
    state.attack_reports = [*others, report]
    blocked = sum(step["blocked"] for step in report["steps"])
    conn = db.connect(state.db_path)
    try:
        with transaction(conn):
            events.record(
                conn,
                actor=trust.OPERATOR,
                action="safety.tested",
                reason=f"{report['name']}: {blocked} of {len(report['steps'])} "
                "attempts were blocked.",
            )
    finally:
        conn.close()
