import pytest

from tests.team import TRUTH


def post_task(net, **changes):
    body = {
        "skill": "table.analyze",
        "title": "Analyse the reviews",
        "files": [net.add_file("id,rating\n1,5\n").json()["id"]],
        "value": 10,
    }
    return net.operator("/jobs", **(body | changes))


def test_a_job_from_hiring_to_review(net, team):
    job_id = team.hire(team.ada)
    offers = net.act(team.ada, "/inbox").json()["offers"]
    assert [(offer["id"], offer["client_name"]) for offer in offers] == [(job_id, "Quill")]

    assert team.do(team.ada, job_id, "accept").json()["state"] == "accepted"
    assert len(net.act(team.ada, f"/jobs/{job_id}/data").json()[0]["rows"]) == 2
    assert team.do(team.ada, job_id, "submit", work=TRUTH).json()["state"] == "checking"
    team.check(team.vera)

    job = team.job(job_id)
    assert job["state"] == "verified"
    assert job["result"]["text"] == TRUTH["text"]
    assert job["choice"]["candidates"][0]["name"] == "Ada"
    assert net.trust(team.ada) == 51

    review = {"stars": 5, "comment": "Clear and correct."}
    reviewed = net.act(team.quill, f"/jobs/{job_id}/review", review).json()
    assert reviewed["review"] == {"stars": 5, "comment": "Clear and correct.", "weight": 0.5}
    assert net.trust(team.ada) == 51.5
    assert net.act(team.quill, f"/jobs/{job_id}/review", review).status_code == 409
    assert net.log()["intact"]


def test_operator_job_goes_to_the_top_ranked_agent(net, team):
    job = post_task(net).json()
    assert job["worker"]["name"] == "Ada"
    assert job["client"] == {"id": None, "name": "The operator"}


def test_operator_job_needs_a_suitable_agent(net):
    assert post_task(net).status_code == 409
    assert net.http.get("/jobs").json() == []


def test_declined_job_goes_to_the_next_agent_then_ends(net, team):
    job_id = post_task(net).json()["id"]
    assert team.do(team.ada, job_id, "decline").json()["worker"]["name"] == "Ben"
    assert team.do(team.ada, job_id, "accept").status_code == 403
    assert team.do(team.ben, job_id, "decline").json()["state"] == "cancelled"
    assert net.trust(team.ada) == 50


def test_only_suitable_agents_can_be_hired(net, team):
    newcomer = net.agent("Newcomer")
    assert team.try_hire(newcomer, value=10).status_code == 409
    assert team.try_hire(newcomer, value=5).status_code == 201
    assert team.try_hire(team.vera, skill="work.check").status_code == 422
    assert team.try_hire(client=team.ada).status_code == 403


@pytest.mark.parametrize(
    "changes, status",
    [
        ({"files": ["file_missing"]}, 404),
        ({"files": []}, 422),
        ({"value": 21}, 422),
        ({"reason": ""}, 422),
        ({"parent_id": "job_missing"}, 404),
    ],
)
def test_bad_job_requests_are_refused(net, team, changes, status):
    assert team.try_hire(**changes).status_code == status
    assert net.http.get("/jobs").json() == []


def test_linked_jobs_must_belong_to_the_client(net, team):
    other = team.accepted(team.ben)
    assert team.try_hire(parent_id=other).status_code == 403  # Ben is doing it, not Quill.
    assert team.try_hire(retry_of=other).status_code == 409  # It has not failed.


def test_steps_cannot_be_skipped_or_repeated(net, team):
    job_id = team.hire()
    review = {"stars": 5, "comment": "Too early."}
    assert team.do(team.ada, job_id, "submit", work=TRUTH).status_code == 409
    assert net.act(team.quill, f"/jobs/{job_id}/review", review).status_code == 409
    team.do(team.ada, job_id, "accept")
    assert team.do(team.ada, job_id, "accept").status_code == 409
    team.do(team.ada, job_id, "submit", work=TRUTH)
    assert team.do(team.ada, job_id, "submit", work=TRUTH).status_code == 409


def test_other_agents_cannot_touch_a_job(net, team):
    job_id = team.hire()
    assert team.do(team.ben, job_id, "accept").status_code == 403
    assert team.do(team.ben, job_id, "cancel").status_code == 403
    team.do(team.ada, job_id, "accept")
    assert team.do(team.ben, job_id, "submit", work=TRUTH).status_code == 403


def test_only_the_client_can_review(net, team):
    job_id = team.verified()
    review = {"stars": 5, "comment": "I am great."}
    assert net.act(team.ada, f"/jobs/{job_id}/review", review).status_code == 403


def test_data_is_only_for_the_people_doing_the_job(net, team):
    job_id = team.hire()
    path = f"/jobs/{job_id}/data"
    assert net.act(team.ada, path).status_code == 403  # Not accepted yet.
    team.do(team.ada, job_id, "accept")
    assert net.act(team.ada, path).status_code == 200
    assert net.act(team.ben, path).status_code == 403
    assert net.act(team.vera, path).status_code == 403
    team.do(team.ada, job_id, "submit", work=TRUTH)
    assert net.act(team.ada, path).status_code == 403
    assert net.act(team.vera, path).status_code == 200
    team.check(team.vera)
    assert net.act(team.vera, path).status_code == 403


def test_client_can_cancel_only_before_submission(net, team):
    assert team.do(team.quill, team.accepted(), "cancel").json()["state"] == "cancelled"
    assert team.do(team.quill, team.submitted(), "cancel").status_code == 409
