import pytest

from tests.team import TRUTH
from vouch import identity, jobs
from vouch.server import create_app


@pytest.mark.parametrize(
    "path",
    [
        "/jobs",
        "/jobs/x/cancel",
        "/jobs/x/decide",
        "/agents/x/vouch",
        "/agents/x/pause",
        "/agents/x/resume",
        "/network/stop",
        "/network/resume",
    ],
)
def test_every_control_needs_the_operator_token(net, path):
    for headers in ({}, {"X-Operator-Token": "wrong"}, {"X-Operator-Token": "wröng".encode()}):
        response = net.http.post(f"/operator{path}", json={}, headers=headers)
        assert response.status_code == 401


def test_a_weak_operator_token_is_refused(tmp_path):
    with pytest.raises(ValueError):
        create_app(tmp_path / "x.db", "")


def test_operator_can_vouch(net, ada):
    assert net.operator(f"/agents/{ada.id}/vouch", points=50).json()["trust"] == 50
    assert net.operator(f"/agents/{ada.id}/vouch", points=-5).status_code == 422
    assert net.operator("/agents/agent_missing/vouch", points=5).status_code == 404


def test_paused_agent_cannot_act_in_the_middle_of_a_job(net, team):
    job_id = team.accepted()
    net.operator(f"/agents/{team.ada.id}/pause", "Something looks wrong.")
    assert net.log()["events"][0]["reason"] == "Something looks wrong."
    assert team.do(team.ada, job_id, "submit", work=TRUTH).status_code == 423
    assert net.act(team.ada, f"/jobs/{job_id}/data").status_code == 423
    assert net.act(team.quill, "/inbox").status_code == 200  # Others carry on.

    net.operator(f"/agents/{team.ada.id}/resume")
    assert team.do(team.ada, job_id, "submit", work=TRUTH).status_code == 200


def test_stop_refuses_everyone_until_resumed(net, team):
    job_id = team.accepted()
    assert net.operator("/network/stop").json() == {"network": "stopped"}
    assert net.log()["network"] == "stopped"
    for agent in (team.ada, team.quill, team.vera):
        assert net.act(agent, "/inbox").status_code == 423
    assert team.do(team.ada, job_id, "submit", work=TRUTH).status_code == 423
    assert net.post_owner("Latecomer", identity.new_key()).status_code == 423

    assert net.http.get(f"/jobs/{job_id}").status_code == 200  # People can still look.
    assert net.operator(f"/agents/{team.ben.id}/pause").status_code == 200
    net.operator("/network/resume")
    assert net.act(team.ben, "/inbox").status_code == 423  # Paused agents stay paused.
    assert team.do(team.ada, job_id, "submit", work=TRUTH).status_code == 200


def test_stop_also_catches_a_request_already_in_progress(net, team):
    """The request passed the first check, then the operator pressed stop."""
    job_id = team.hire()
    profile = net.http.get(f"/agents/{team.ada.id}").json()
    net.operator("/network/stop")
    with pytest.raises(jobs.HTTPException) as refused:
        jobs.accept(net.conn, profile, job_id, "Too late.")
    assert refused.value.status_code == 423
    assert team.job(job_id)["state"] == "offered"


def test_pausing_a_checker_hands_its_work_to_another(net, team):
    job_id = team.submitted()
    omar = team.add_checker("Omar")
    team.verdict(team.vera, team.checks(team.vera)[0]["id"])
    net.operator(f"/agents/{team.vera.id}/pause")
    team.check(omar)
    job = team.job(job_id)
    assert job["state"] == "verified"
    assert "void" in [check["verdict"] for check in job["checks"]]
    assert net.trust(team.vera) == 50


def test_impersonating_checker_also_loses_its_work(net, team):
    job_id = team.submitted()
    net.get("/me", net.headers(team.vera, claim=team.ada))
    assert net.status(team.vera) == "paused"
    assert team.job(job_id)["state"] == "needs_human"


@pytest.mark.parametrize("accept, state, trust", [(True, "verified", 51), (False, "failed", 30)])
def test_a_person_can_decide(net, team, accept, state, trust):
    net.operator(f"/agents/{team.vera.id}/pause")
    job_id = team.submitted()
    assert team.job(job_id)["state"] == "needs_human"
    assert net.operator(f"/jobs/{job_id}/decide", accept=accept).json()["state"] == state
    assert net.trust(team.ada) == trust
    assert net.operator(f"/jobs/{job_id}/decide", accept=accept).status_code == 409


def test_a_person_can_end_slow_checking(net, team):
    job_id = team.submitted()
    net.operator(f"/jobs/{job_id}/decide", accept=True)
    assert team.job(job_id)["state"] == "verified"
    assert team.checks(team.vera) == []


def test_a_person_cannot_decide_before_work_exists(net, team):
    assert net.operator(f"/jobs/{team.accepted()}/decide", accept=True).status_code == 409


@pytest.mark.parametrize("stage", ["hire", "accepted", "submitted"])
def test_operator_can_cancel_any_unfinished_job(net, team, stage):
    job_id = getattr(team, stage)()
    assert net.operator(f"/jobs/{job_id}/cancel").json()["state"] == "cancelled"
    assert team.checks(team.vera) == []
    assert net.trust(team.ada) == 50
    assert net.operator(f"/jobs/{job_id}/cancel").status_code == 409


def test_controls_say_when_nothing_changed(net, ada):
    assert net.operator(f"/agents/{ada.id}/resume").status_code == 409
    net.operator(f"/agents/{ada.id}/pause")
    assert net.operator(f"/agents/{ada.id}/pause").status_code == 409
    assert net.operator("/network/resume").status_code == 409


def test_every_control_leaves_a_reason(net, team):
    before = net.log()["events"][0]["id"]
    net.operator(f"/agents/{team.ada.id}/pause", "Reason one.")
    net.operator(f"/agents/{team.ada.id}/resume", "Reason two.")
    net.operator("/network/stop", "Reason three.")
    net.operator("/network/resume", "Reason four.")
    new = [event for event in net.log()["events"] if event["id"] > before]
    assert [event["reason"] for event in reversed(new)] == [
        "Reason one.",
        "Reason two.",
        "Reason three.",
        "Reason four.",
    ]
    assert {event["actor"] for event in new} == {"operator"}
