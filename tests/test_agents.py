import csv
import json
from pathlib import Path
from random import Random

import pytest

from agents import analyst, checker
from agents.analyst import Analyst, analyse
from agents.checker import Checker, find_mistakes
from agents.client import Owner
from agents.definitions import THEMES
from agents.local_network import run_agents, run_until_quiet
from agents.writer import Writer, write_brief
from vouch.decoys import make_decoy
from vouch.work import Work

REVIEWS = Path(__file__).parent.parent / "data" / "reviews.csv"

SMALL = [
    {"product": "Lamp", "rating": "1", "text": "It BROKE at once."},
    {"product": "Lamp", "rating": "4", "text": "The courier was kind."},
    {"product": "Fan", "rating": "2", "text": "Too loud, and it arrived late."},
    {"product": "Fan", "rating": "5", "text": "Lovely."},
]


@pytest.fixture(scope="module")
def reviews():
    with REVIEWS.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


# --- Getting the numbers right -----------------------------------------------------


@pytest.mark.parametrize(
    "metric, filters, answer",
    [
        ("review_count", {}, 4),
        ("average_rating", {}, 3.0),
        ("average_rating", {"product": "Lamp"}, 2.5),
        ("low_rating_count", {}, 2),
        ("low_rating_count", {"theme": "durability"}, 1),
        ("low_rating_count", {"theme": "delivery"}, 1),  # The kind courier was rated 4.
        ("review_count", {"theme": "delivery"}, 2),
        ("low_rating_count", {"product": "Lamp", "theme": "noise"}, 0),
    ],
)
def test_both_methods_match_answers_worked_out_by_hand(metric, filters, answer):
    assert analyst.measure(SMALL, metric, filters) == answer
    conn = checker._load(SMALL)
    assert checker.expected_value(conn, {"metric": metric, "filter": filters}) == answer
    conn.close()


def test_analyst_and_checker_agree_on_random_data():
    """Includes averages that end exactly halfway, such as 2.125."""
    phrases = [phrase for group in THEMES.values() for phrase in group] + ["fine"]
    for seed in range(150):
        random = Random(seed)
        rows = [
            {
                "product": random.choice(["Fan", "Lamp", "Kettle"]),
                "rating": str(random.randint(1, 5)),
                "text": random.choice(phrases).title(),
            }
            for _ in range(random.choice([1, 7, 8, 16, 40, 200]))
        ]
        assert find_mistakes(rows, analyse(rows)) == {}


def test_brief_uses_only_supported_numbers(reviews):
    brief = write_brief(analyse(reviews)["claims"])
    assert find_mistakes(reviews, brief) == {}
    assert "200 reviews" in brief["text"]


@pytest.mark.parametrize("kind", ["analysis", "brief"])
def test_checker_always_finds_the_planted_mistake(reviews, kind):
    work = analyse(reviews)
    if kind == "brief":
        work = write_brief(work["claims"])
    for seed in range(100):
        decoy, planted = make_decoy(Work.model_validate(work), Random(seed))
        assert planted in find_mistakes(reviews, json.loads(decoy.model_dump_json()))


@pytest.mark.parametrize(
    "change, blamed",
    [
        (lambda w: w["claims"][0].update(value=201), "c1"),
        (lambda w: w["claims"][0].update(metric="happiness"), "c1"),
        (lambda w: w["claims"][0].update(filter={"colour": "red"}), "c1"),
        (lambda w: w["claims"][3].update(filter={"product": "Unknown"}), "c4"),
        (lambda w: w["claims"][7].update(filter={"theme": "unknown"}), "c8"),
        (lambda w: w.update(text=w["text"] + " Sales will rise 40%."), "text"),
    ],
)
def test_checker_finds_each_kind_of_bad_work(reviews, change, blamed):
    work = analyse(reviews)
    change(work)
    assert blamed in find_mistakes(reviews, work)


def test_one_true_but_useless_claim_is_not_enough(reviews):
    work = {
        "text": "There are 200 reviews.",
        "claims": [{"id": "c1", "metric": "review_count", "filter": {}, "value": 200}],
    }
    assert find_mistakes(reviews, work) == {"text": "missing average_rating, low_rating_count"}


# --- Working together --------------------------------------------------------------


@pytest.fixture
def cast(net, reviews):
    """Real agents on a test network that uses the real reviews."""
    (net.db_path.parent / "data" / "reviews.csv").write_bytes(REVIEWS.read_bytes())

    class Cast:
        def add(self, kind, name, trust=50):
            agent = kind(name, Owner(f"{name} Owner", net.http), net.http)
            if trust:
                net.vouch(agent, trust)
            return agent

        def ask(self):
            response = net.operator(
                "/jobs", skill="brief.write", title="Write a brief", dataset="reviews", value=15
            )
            return response.json()["id"]

        def job(self, job_id):
            return net.http.get(f"/jobs/{job_id}").json()

        def analyses(self):
            return [j for j in net.http.get("/jobs").json() if j["skill"] == "reviews.analyze"]

    return Cast()


class BadAnalyst(Analyst):
    def do_work(self, rows):
        work = super().do_work(rows)
        work["claims"][0]["value"] += 50
        return work


def test_three_agents_finish_the_brief(net, cast):
    quill, ada, vera = (
        cast.add(Writer, "Quill"),
        cast.add(Analyst, "Ada"),
        cast.add(Checker, "Vera"),
    )
    job_id = cast.ask()
    run_until_quiet([quill, ada, vera])

    brief = cast.job(job_id)
    assert brief["state"] == "verified"
    (analysis,) = cast.analyses()
    assert analysis["client"]["name"] == "Quill"
    assert analysis["worker"]["name"] == "Ada"
    assert analysis["parent_id"] == job_id
    assert analysis["review"]["stars"] == 5
    assert (net.trust(quill), net.trust(ada), net.trust(vera)) == (53, 51.5, 50)
    assert net.log()["intact"]


def test_quill_replaces_an_analyst_whose_work_fails(net, cast):
    quill, rook, ada = (
        cast.add(Writer, "Quill"),
        cast.add(BadAnalyst, "Rook", trust=60),
        cast.add(Analyst, "Ada"),
    )
    checkers = [cast.add(Checker, "Vera"), cast.add(Checker, "Omar")]
    job_id = cast.ask()
    run_until_quiet([quill, rook, ada, *checkers])

    second, first = cast.analyses()
    assert (first["worker"]["name"], first["state"]) == ("Rook", "failed")
    assert (second["worker"]["name"], second["state"]) == ("Ada", "verified")
    assert second["retry_of"] == first["id"]
    assert cast.job(job_id)["state"] == "verified"
    assert net.trust(rook) == 40


def test_quill_gives_up_after_three_failures(net, cast):
    quill = cast.add(Writer, "Quill")
    bad = [cast.add(BadAnalyst, name, trust=90) for name in ("Rook", "Crow", "Jay", "Daw")]
    checkers = [cast.add(Checker, "Vera"), cast.add(Checker, "Omar")]
    job_id = cast.ask()
    run_until_quiet([quill, *bad, *checkers])
    assert [job["state"] for job in cast.analyses()] == ["failed"] * 3
    assert cast.job(job_id)["state"] == "accepted"  # A person can now cancel it.


def test_quill_declines_when_there_is_no_analyst(net, cast):
    quill = cast.add(Writer, "Quill")
    job_id = cast.ask()
    run_until_quiet([quill])
    assert cast.job(job_id)["state"] == "cancelled"


def test_quill_searches_once_if_every_analyst_disappears(net, cast):
    quill, ada = cast.add(Writer, "Quill"), cast.add(Analyst, "Ada")
    cast.ask()
    run_agents([quill])  # Quill accepts.
    net.operator(f"/agents/{ada.id}/pause")
    run_agents([quill])
    events = len(net.log()["events"])
    for _ in range(5):
        assert run_agents([quill]) is False
    assert len(net.log()["events"]) == events


def test_agents_wait_while_stopped_and_then_carry_on(net, cast):
    team = [cast.add(Writer, "Quill"), cast.add(Analyst, "Ada"), cast.add(Checker, "Vera")]
    job_id = cast.ask()
    run_agents(team[:1])
    net.operator("/network/stop")
    events = len(net.log()["events"])
    assert run_agents(team) is False
    assert len(net.log()["events"]) == events
    net.operator("/network/resume")
    run_until_quiet(team)
    assert cast.job(job_id)["state"] == "verified"
