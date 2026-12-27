import pytest


@pytest.fixture
def quill(net):
    return net.agent("Quill", trust=50, skills=["brief.write"], permissions=["job.hire", "job.work"])


def discover(net, account, skill="reviews.analyze", value=10):
    path = f"/discover?skill={skill}&value={value}"
    return net.get(path, net.headers(account, path))


def names(agents):
    return [agent["name"] for agent in agents]


def test_most_trusted_suitable_agent_ranks_first(net, quill):
    net.agent("Ben", trust=40)
    net.agent("Ada", trust=50)
    result = discover(net, quill).json()
    assert names(result["candidates"]) == ["Ada", "Ben"]
    assert "Ranked 1 of 2" in result["candidates"][0]["reason"]


def test_unsuitable_agents_are_listed_with_the_reason(net, quill, mallory):
    net.agent("Newcomer")
    net.agent("Blocked", trust=50, permissions=["job.work"])
    victim = net.agent("Ada", trust=50)
    net.vouch(mallory, 100)
    net.get("/me", net.headers(mallory, claim=victim))  # Gets Mallory paused.

    result = discover(net, quill).json()
    assert names(result["candidates"]) == ["Ada"]
    reasons = {agent["name"]: agent["reason"] for agent in result["excluded"]}
    assert reasons == {
        "Newcomer": "A job worth 10 needs trust of 20. It has 0.",
        "Blocked": "Its owner has not given it permission for: data.read.",
        "Mallory": "This agent is paused.",
    }


def test_new_agents_can_take_small_jobs(net, quill):
    net.agent("Newcomer")
    assert names(discover(net, quill, value=5).json()["candidates"]) == ["Newcomer"]
    assert names(discover(net, quill, value=6).json()["candidates"]) == []


def test_agents_never_find_themselves_or_the_wrong_skill(net, quill):
    net.agent("Ada", trust=50)
    result = discover(net, quill, skill="brief.write").json()
    assert result == {"candidates": [], "excluded": []}


def test_searching_needs_permission_to_hire(net, ada):
    response = discover(net, ada)
    assert response.status_code == 403
    assert "job.hire" in response.json()["detail"]


def test_checkers_cannot_be_hired(net, quill):
    assert discover(net, quill, skill="work.check").status_code == 422


@pytest.mark.parametrize("value", [0, 21, "many"])
def test_job_value_must_be_valid(net, quill, value):
    assert discover(net, quill, value=value).status_code == 422


def test_search_is_logged_with_its_result(net, quill):
    net.agent("Ada", trust=50)
    discover(net, quill)
    event = net.log()["events"][0]
    assert event["action"] == "discovery.searched"
    assert event["actor"] == quill.id
    assert event["reason"] == (
        "Quill needed 'reviews.analyze' for a job worth 10: Ada ranked first of 1."
    )
    assert names(event["details"]["candidates"]) == ["Ada"]


def test_profile_and_receipts_show_the_same_score(net):
    ada = net.agent("Ada", trust=50)
    assert net.http.get(f"/agents/{ada.id}").json()["trust"] == net.trust(ada) == 50
    assert net.http.get("/agents/agent_missing/trust").status_code == 404
