"""Routes for the human operator. They keep working while the network is stopped."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import Field

from vouch import checking, control, files, jobs, registry, trust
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
