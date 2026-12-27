"""Routes for agents. Every request here must be signed."""

from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from vouch import checking, discovery, files, jobs
from vouch.config import MAX_JOB_VALUE, Skill
from vouch.deps import Conn, CurrentAgent, require
from vouch.job_records import load, public_view
from vouch.work import Reason, Work

router = APIRouter()


class WithReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason


class Submission(WithReason):
    work: Work


class NewReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stars: Annotated[int, Field(ge=1, le=5)]
    comment: Reason


@router.get("/me")
def read_own_profile(agent: CurrentAgent) -> dict[str, Any]:
    return agent


@router.get("/discover")
def discover(
    skill: Skill,
    value: Annotated[int, Query(ge=1, le=MAX_JOB_VALUE)],
    agent: CurrentAgent,
    conn: Conn,
) -> dict[str, Any]:
    require(agent, "job.hire")
    return discovery.search(conn, agent, skill, value)


@router.get("/inbox")
def read_inbox(agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    return {
        "offers": jobs.offers_for(conn, agent["id"]),
        "checks": checking.waiting_for(conn, agent["id"]),
    }


@router.post("/files", status_code=201)
def add_file(new: files.NewFile, agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    require(agent, "job.hire")
    return files.add(conn, new, agent)


@router.post("/jobs", status_code=201)
def hire(new: jobs.AgentJobRequest, agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    require(agent, "job.hire")
    return public_view(conn, jobs.hire(conn, agent, new))


@router.post("/jobs/{job_id}/accept")
def accept(job_id: str, new: WithReason, agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    require(agent, "job.work")
    jobs.accept(conn, agent, job_id, new.reason)
    return public_view(conn, load(conn, job_id))


@router.post("/jobs/{job_id}/decline")
def decline(job_id: str, new: WithReason, agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    require(agent, "job.work")
    jobs.decline(conn, agent, job_id, new.reason)
    return public_view(conn, load(conn, job_id))


@router.get("/jobs/{job_id}/data")
def read_data(job_id: str, agent: CurrentAgent, conn: Conn) -> list[dict[str, Any]]:
    require(agent, "data.read")
    return jobs.read_data(conn, agent, job_id)


@router.post("/jobs/{job_id}/submit")
def submit(job_id: str, new: Submission, agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    require(agent, "job.work")
    jobs.submit(conn, agent, job_id, new.work, new.reason)
    return public_view(conn, load(conn, job_id))


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, new: WithReason, agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    jobs.cancel_by_client(conn, agent, job_id, new.reason)
    return public_view(conn, load(conn, job_id))


@router.post("/jobs/{job_id}/review")
def review(job_id: str, new: NewReview, agent: CurrentAgent, conn: Conn) -> dict[str, Any]:
    jobs.review(conn, agent, job_id, new.stars, new.comment)
    return public_view(conn, load(conn, job_id))


@router.post("/checks/{check_id}")
def submit_verdict(
    check_id: str, new: checking.Verdict, agent: CurrentAgent, conn: Conn
) -> dict[str, str]:
    # The reply says nothing about the outcome, so it cannot reveal the decoy.
    require(agent, "job.check")
    checking.submit_verdict(conn, agent, check_id, new)
    return {"status": "received"}
