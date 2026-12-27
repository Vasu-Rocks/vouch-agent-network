import pytest

from tests.team import TRUTH, mistakes, wrong_work
from vouch import checking
from vouch.work import Work


def approve_everything(content):
    return []


def reject_everything(content):
    return [claim["id"] for claim in content["claims"]]


def assigned(team, *checkers):
    """The checker currently holding work. Selection is random, so tests ask."""
    return next(checker for checker in checkers if team.checks(checker))


def test_good_work_is_verified(net, team):
    job_id = team.verified()
    checks = team.job(job_id)["checks"]
    assert [(c["is_decoy"], c["verdict"]) for c in checks] == [(False, "pass"), (True, "fail")]
    assert net.trust(team.vera) == 50


def test_bad_work_fails_after_a_second_opinion(net, team):
    omar = team.add_checker("Omar")
    job_id = team.submitted(work=wrong_work())
    first = assigned(team, team.vera, omar)
    team.check(first)
    assert team.job(job_id)["state"] == "checking"
    team.check(assigned(team, team.vera, omar))

    assert team.job(job_id)["state"] == "failed"
    assert net.trust(team.ada) == 30
    assert net.trust(team.vera) == net.trust(omar) == 50


def test_failed_work_can_be_redone_by_the_next_agent(net, team):
    omar = team.add_checker("Omar")
    failed = team.submitted(work=wrong_work())
    team.check(assigned(team, team.vera, omar))
    team.check(assigned(team, team.vera, omar))
    found = net.act(team.quill, "/discover?skill=table.analyze&value=10").json()
    assert [agent["name"] for agent in found["candidates"]] == ["Ben", "Ada"]
    retry = team.hire(team.ben, retry_of=failed)
    assert team.job(retry)["retry_of"] == failed


def test_careless_checker_loses_trust_and_is_replaced(net, team):
    omar = team.add_checker("Omar")
    job_id = team.submitted(work=wrong_work())
    careless = assigned(team, team.vera, omar)
    honest = omar if careless is team.vera else team.vera
    team.check(careless, approve_everything)

    assert net.trust(careless) == 30
    assert team.job(job_id)["state"] == "checking"
    team.check(honest)
    # Only one valid verdict, so a person decides rather than one checker alone.
    assert team.job(job_id)["state"] == "needs_human"
    assert net.trust(team.ada) == 50


def test_one_checker_cannot_fail_good_work_alone(net, team):
    omar = team.add_checker("Omar")
    job_id = team.submitted()
    hostile = assigned(team, team.vera, omar)
    team.check(hostile, reject_everything)
    team.check(assigned(team, team.vera, omar))
    assert team.job(job_id)["state"] == "needs_human"
    assert net.trust(team.ada) == 50


def test_honest_checker_is_safe_if_the_decoy_is_right_by_chance(net, team, monkeypatch):
    """The work is wrong, and the random replacement happens to be the true number."""
    omar = team.add_checker("Omar")
    ordinary = Work.model_validate(wrong_work())
    ordinary.claims[1].value = 150
    # Both decoys are fixed. A random second one is also right by chance about
    # once in 90 runs, and then the network rightly asks a person instead.
    decoys = iter([(Work.model_validate(TRUTH), "c1"), (ordinary, "c2")])
    monkeypatch.setattr(checking, "make_decoy", lambda work: next(decoys))
    job_id = team.submitted(work=wrong_work())
    first = assigned(team, team.vera, omar)
    team.check(first)
    assert team.job(job_id)["state"] == "checking"
    team.check(assigned(team, team.vera, omar))
    assert team.job(job_id)["state"] == "failed"
    assert net.trust(first) == 50


def test_guessing_the_wrong_copy_is_punished_once_work_is_verified(net, team):
    """This checker compares its copies and guesses, instead of recalculating."""
    omar = team.add_checker("Omar")
    job_id = team.submitted()
    guesser = assigned(team, team.vera, omar)
    first, second = team.checks(guesser)
    real, decoy = (second, first) if mistakes(first["content"]) else (first, second)
    team.verdict(guesser, decoy["id"])
    team.verdict(guesser, real["id"], mistakes(decoy["content"]))
    assert net.trust(guesser) == 50

    team.check(assigned(team, team.vera, omar))
    assert team.job(job_id)["state"] == "verified"
    assert net.trust(guesser) == 30


def test_two_guessers_cannot_fail_good_work(net, team):
    omar = team.add_checker("Omar")
    job_id = team.submitted()
    for _ in range(2):
        guesser = assigned(team, team.vera, omar)
        first, second = team.checks(guesser)
        real, decoy = (second, first) if mistakes(first["content"]) else (first, second)
        team.verdict(guesser, real["id"], mistakes(decoy["content"]))
        team.verdict(guesser, decoy["id"])
    assert team.job(job_id)["state"] == "needs_human"
    assert net.trust(team.ada) == 50


# --- Secrecy --------------------------------------------------------------------


def test_nothing_reveals_which_copy_is_the_decoy(net, team):
    job_id = team.submitted()
    items = team.checks(team.vera)
    assert [set(item) for item in items] == [
        {"id", "job_id", "content", "title", "questions", "skill", "instructions", "changes"}
    ] * 2
    job = team.job(job_id)
    assert job["result"] is None
    assert job["checks"] == []
    team.verdict(team.vera, items[0]["id"], mistakes(items[0]["content"]))
    assert team.job(job_id)["checks"] == []
    public = net.http.get("/events").text + net.http.get("/jobs").text
    assert "decoy" not in public
    assert "planted" not in public


def test_order_of_copies_is_random(net, team):
    """The decoy must not always be first or always second."""
    decoy_first = []
    for _ in range(16):
        team.submitted(value=5)
        decoy_first.append(bool(mistakes(team.checks(team.vera)[0]["content"])))
        team.check(team.vera)
    assert set(decoy_first) == {True, False}


# --- Who may check ----------------------------------------------------------------


def test_work_goes_to_a_person_without_an_independent_checker(net, team):
    net.operator(f"/agents/{team.vera.id}/pause")
    worker_owner = net.owner("Analysts Inc")
    worker = net.agent("Cleo", worker_owner, trust=50)
    team.add_checker("Friend", owner=worker_owner)
    team.add_checker("Untrusted", trust=39)
    job_id = team.submitted(worker)
    assert team.job(job_id)["state"] == "needs_human"


def test_only_the_chosen_checker_can_answer_and_only_once(net, team):
    job_id = team.submitted()
    outsider = team.add_checker("Outsider")
    check_id = team.checks(team.vera)[0]["id"]
    assert team.verdict(outsider, check_id).status_code == 404
    assert team.verdict(team.vera, check_id).status_code == 200
    assert team.verdict(team.vera, check_id).status_code == 409
    assert team.job(job_id)["state"] == "checking"


@pytest.mark.parametrize(
    "body",
    [
        {"verdict": "fail", "wrong_claims": []},
        {"verdict": "pass", "wrong_claims": ["c1"]},
        {"verdict": "fail", "wrong_claims": ["c99"]},
        {"verdict": "maybe", "wrong_claims": []},
    ],
)
def test_verdicts_must_be_specific(net, team, body):
    team.submitted()
    check_id = team.checks(team.vera)[0]["id"]
    response = net.act(team.vera, f"/checks/{check_id}", {"reason": "Because.", **body})
    assert response.status_code == 422
