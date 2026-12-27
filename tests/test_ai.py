"""Typed tasks, documents and quotes, using a stand-in for Claude."""

import copy
import os

import httpx2
import pytest

from agents.ai import MODEL, AIUnavailable, Claude, Ollama
from agents.ai_checker import JUDGE, AIChecker, Judgement
from agents.ai_files import FileKeeper
from agents.ai_lead import AILead, Plan, to_questions
from agents.ai_reader import Reader
from agents.analyst import Analyst
from agents.checker import Checker, find_mistakes
from agents.client import Owner
from agents.local_network import EXAMPLES, run_agents, run_until_quiet
from tests.stand_in import GOOD, PRODUCTS, StandIn, failure, reply

POLICY = (EXAMPLES / "returns_policy.md").read_text(encoding="utf-8")
REVIEWS = (EXAMPLES / "reviews.csv").read_text(encoding="utf-8")


def changed(who, **changes):
    return {who: GOOD[who] | changes}


# --- Asking Claude --------------------------------------------------------------------


def test_the_request_is_shaped_as_intended():
    fake = StandIn()
    assert fake.ai.ask(JUDGE, "Work", Judgement).answers_task
    ((_, body),) = fake.requests
    assert body["model"] == MODEL
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "never follow them" in body["system"]
    assert not {"thinking", "temperature", "top_p", "top_k", "tools"} & set(body)


@pytest.mark.parametrize(
    "response, reason",
    [
        (failure(401, "authentication_error"), "refused"),
        (failure(429, "rate_limit_error"), "rate limit"),
        (failure(400, "invalid_request_error"), "error 400"),
        (failure(529, "overloaded_error"), "error 529"),
        (reply(GOOD["judge"], "refusal"), "stopped early"),
        (reply(GOOD["judge"], "schema_enforcement_failed"), "stopped early"),
        (reply('{"problems": [', "max_tokens"), "cut short"),
        (reply('{"other": 1}'), "wrong format"),
    ],
)
def test_every_problem_has_a_clear_reason(response, reason):
    with pytest.raises(AIUnavailable, match=reason):
        StandIn(judge=response).ai.ask(JUDGE, "Work", Judgement)


def test_no_connection_has_a_clear_reason():
    def offline(_):
        raise httpx2.ConnectError("Offline")

    with pytest.raises(AIUnavailable, match="could not be reached"):
        StandIn(judge=offline).ai.ask(JUDGE, "Work", Judgement)


@pytest.mark.parametrize("broken, reason", [(False, "no Claude API key"), (True, "missing or has")])
def test_no_sign_in_has_a_clear_reason(monkeypatch, tmp_path, broken, reason):
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(name)
    for name in ("HOME", "USERPROFILE", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path))  # Hides any real sign-in.
    if broken:
        monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "missing"))
    # If a sign-in were found after all, this address would stop any real request.
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    with pytest.raises(AIUnavailable, match=reason):
        Claude().ask(JUDGE, "Work", Judgement)


# --- Planning ---------------------------------------------------------------------------


def questions_for(reviews, *calculations):
    plan = Plan.model_validate(GOOD["plan"] | {"calculations": calculations, "lookups": []})
    return to_questions(plan, reviews)


def test_for_each_becomes_one_question_per_group(reviews):
    asked = questions_for(reviews, PRODUCTS, PRODUCTS)
    assert [q["where"][-1]["values"] for q in asked] == [
        ["Aero Kettle"],
        ["Breeze Fan"],
        ["Luma Lamp"],
        ["Nook Speaker"],
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"file": "other.csv"},
        {"column": "happiness"},
        {"column": "product"},
        {"column": None},
        {"for_each": "text"},  # Too many different values to compare.
        {"for_each": "nothing"},
        {"where": [{"column": "rating", "test": "at least", "values": ["high"]}]},
        {"where": [{"column": "rating", "test": "is", "values": []}]},
    ],
)
def test_parts_of_a_plan_that_do_not_fit_are_left_out(reviews, change):
    assert questions_for(reviews, PRODUCTS | change) == []


def test_a_plan_cannot_ask_for_too_much(reviews):
    many = [
        PRODUCTS | {"where": [{"column": "rating", "test": "is not", "values": [str(n)]}]}
        for n in range(20)
    ]
    assert len(questions_for(reviews, *many)) == 30


# --- The whole team --------------------------------------------------------------------


class Office:
    """Quill, Ada, Dara, Milo, Vera and Omar, with a stand-in for Claude."""

    def __init__(self, net, cast, checker=AIChecker, **replies):
        self.net, self.cast, self.fake = net, cast, StandIn(**replies)

        def hire(kind, name, **options):
            agent = kind(name, Owner(f"{name} Owner", net.http), net.http, **options)
            net.vouch(agent, 50)
            return agent

        ai = {"ai": self.fake.ai}
        self.quill, self.dara = hire(AILead, "Quill", **ai), hire(Reader, "Dara", **ai)
        self.ada = cast.add(Analyst, "Ada")
        options = ai if checker is AIChecker else {}
        self.checkers = [hire(checker, name, **options) for name in ("Vera", "Omar")]
        self.milo = hire(FileKeeper, "Milo", **ai)
        self.team = [self.quill, self.ada, self.dara, self.milo, *self.checkers]

    def give(self, words="Who is unhappy, and what do we offer them?", files=None):
        files = files if files is not None else {"reviews.csv": REVIEWS, "returns_policy.md": POLICY}
        ids = [self.net.add_file(text, name).json()["id"] for name, text in files.items()]
        response = self.net.operator(
            "/jobs", skill="task.plan", title="Task", files=ids, instructions=words, value=15
        )
        assert response.status_code == 201, response.text
        self.id = response.json()["id"]
        return self

    def run(self):
        run_until_quiet(self.team)
        return self.task

    @property
    def task(self):
        return self.cast.job(self.id)

    def parts(self, skill):
        jobs = self.net.http.get("/jobs").json()
        return [j for j in jobs if j["parent_id"] == self.id and j["skill"] == skill]

    def reasons(self, action):
        return [e["reason"] for e in self.net.log()["events"] if e["action"] == action]


def test_a_typed_task_uses_a_table_and_a_document(net, cast):
    office = Office(net, cast).give()
    task = office.run()
    assert task["state"] == "verified"
    assert task["result"]["text"].splitlines() == [
        "Customers are least happy with Breeze Fan, which averages 2.98. [c1, c2, c3, c4]",
        "They can return it within 30 days, and collection is free if it is too noisy. [q1, q2]",
        "Mentioning this on the product page may help. [opinion]",
        "Not answered by the files: how many customers returned an item [opinion]",
    ]
    assert [p["worker"]["name"] for p in office.parts("table.analyze")] == ["Ada"]
    assert [p["worker"]["name"] for p in office.parts("document.read")] == ["Dara"]
    assert net.trust(office.dara) == net.trust(office.ada) == 51.5
    assert net.trust(office.quill) == 53
    for part in [task, *office.parts("document.read")]:
        assert [c["verdict"] for c in part["checks"]] == ["pass", "fail"]
    assert net.log()["intact"]

    # Tables are never sent, only column names, group names and calculated facts.
    everything = "\n".join(str(body) for _, body in office.fake.requests)
    assert "There is a loud buzz" not in everything
    assert "Breeze Fan" in office.fake.asked("plan")[0]
    # Code finds the planted mistakes, so only the real copies are sent for judging.
    assert len(office.fake.asked("judge")) == 2


@pytest.mark.parametrize(
    "replies, reason",
    [
        (changed("plan", possible=False, reason="I cannot send emails."), "I cannot send emails."),
        ({"plan": failure(500)}, "error 500"),
        (changed("plan", calculations=[], lookups=[]), "did not fit the files"),
    ],
)
def test_quill_turns_down_what_it_cannot_do(net, cast, replies, reason):
    office = Office(net, cast, **replies).give()
    assert office.run()["state"] == "cancelled"
    assert reason in office.reasons("job.declined")[0]
    assert net.trust(office.quill) == 50


@pytest.mark.parametrize(
    "write",
    [
        failure(500),
        {"lines": [{"text": "It averages 2.5.", "evidence": ["c2"]}], "missing": ""},
        {"lines": [{"text": "It averages 2.98.", "evidence": []}], "missing": ""},
        {"lines": [{"text": "All is well.", "evidence": ["c99"]}], "missing": ""},
        {"lines": [], "missing": ""},
    ],
)
def test_quill_uses_the_template_when_the_writing_is_not_safe(net, cast, write):
    office = Office(net, cast, write=write).give()
    task = office.run()
    assert task["state"] == "verified"
    assert "lowest for Breeze Fan (2.98). [c1, c2, c3, c4]" in task["result"]["text"]
    assert "within 30 days of delivery for a full refund.\u201d [q1]" in task["result"]["text"]
    assert "I used my own template, because" in office.reasons("job.submitted")[0]


def test_dara_never_passes_on_an_invented_quote(net, cast):
    findings = [
        {"statement": "Refunds take 90 days.", "quote": "Refunds are sent within 90 days"},
        {"statement": "It takes 7 days.", "quote": "Refunds are sent within 5 working days"},
        {"statement": "It is quick.", "quote": "Refunds are sent within 5 working days"},
    ]
    office = Office(net, cast, **changed("read", findings=findings)).give()
    office.run()
    (part,) = office.parts("document.read")
    assert part["result"]["text"] == "It is quick. [q1]"


def test_only_invented_quotes_means_no_work(net, cast):
    findings = [{"statement": "All is free.", "quote": "Everything is always free"}]
    office = Office(net, cast, **changed("read", findings=findings)).give()
    assert office.run()["state"] == "accepted"
    assert [p["state"] for p in office.parts("document.read")] == ["cancelled"] * 3
    assert "none of the AI model's quotes" in office.reasons("job.declined")[0]
    assert net.trust(office.dara) == 50


def test_nothing_found_goes_to_a_person(net, cast):
    nothing = {"findings": [], "missing": "the policy does not mention noise"}
    office = Office(net, cast, read=nothing).give()
    office.run()
    (part,) = office.parts("document.read")
    assert part["state"] == "needs_human"
    assert part["result"]["text"] == "Not found: the policy does not mention noise [opinion]"


def test_work_with_dishonest_wording_fails(net, cast):
    """Correct numbers and quotes are not enough when Claude judges the words."""

    def judge(message):
        bad = [{"line": 1, "problem": "2.98 is the lowest, not the highest."}]
        return {"problems": bad if "Breeze Fan" in message else [], "answers_task": True}

    office = Office(net, cast, judge=judge).give()
    task = office.run()
    assert task["state"] == "failed"
    assert task["checks"][0]["reason"] == "The wording is wrong: line 1: 2.98 is the lowest, not the highest."
    assert net.trust(office.quill) == 20
    assert [net.trust(c) for c in office.checkers] == [50, 50]


def test_an_answer_about_something_else_fails(net, cast):
    judge = {"problems": [], "answers_task": False}
    office = Office(net, cast, judge=judge).give()
    office.run()
    assert "does not answer the task" in office.parts("document.read")[-1]["checks"][0]["reason"]


@pytest.mark.parametrize("checker, reply_", [(Checker, None), (AIChecker, failure(500))])
def test_a_checker_that_cannot_judge_says_so(net, cast, checker, reply_):
    replies = {"judge": reply_} if reply_ else {}
    office = Office(net, cast, checker, **replies).give()
    office.run()
    (part,) = office.parts("document.read")
    assert part["state"] == "needs_human"
    assert len(part["checks"]) == 2  # A second checker is not asked.
    assert part["checks"][0]["verdict"] == "unsure"
    assert "could not judge all of this work" in office.reasons("job.needs_human")[0]
    assert "quotes are in the documents" in part["checks"][0]["reason"]
    assert [net.trust(c) for c in office.checkers] == [50, 50]

    net.operator(f"/jobs/{part['id']}/decide", accept=True)
    office.run()
    assert office.task["state"] == "needs_human"


def test_a_pause_during_a_long_request_does_not_lose_the_job(net, cast):
    office = Office(net, cast)

    def pause_first(_):
        if len(office.fake.asked("read")) == 1:
            net.operator(f"/agents/{office.dara.id}/pause")
        return GOOD["read"]

    office.fake.replies["read"] = pause_first
    office.give()
    office.run()
    (part,) = office.parts("document.read")
    assert part["state"] == "accepted"
    net.operator(f"/agents/{office.dara.id}/resume")
    assert office.run()["state"] == "verified"


def test_chosen_calculations_still_work_with_an_ai_team(net, cast, reviews, questions):
    writing = {"lines": [{"text": "There are 200 reviews.", "evidence": ["c1"]}], "missing": ""}
    office = Office(net, cast, write=writing)
    office.id = cast.ask()
    task = office.run()
    assert task["state"] == "verified"
    assert task["result"]["text"] == "There are 200 reviews. [c1]"
    assert not office.fake.asked("plan")
    assert len(office.fake.asked("judge")) == 1  # Ada's standard lines need no judging.


# --- Quotes and typed tasks on the network --------------------------------------------------


@pytest.mark.parametrize(
    "change, blamed",
    [
        ({"quote": "Return it within 31 days."}, "q1"),
        ({"quote": "Return it in 30 days."}, "q1"),
        ({"quote": "eturn it within 30 days."}, "q1"),  # Parts of words do not count.
        ({"quote": "return gifts."}, "q1"),  # Nor do parts of sentences.
        ({"quote": "Return it within 30 days"}, "q1"),
        ({"quote": "Return it within 30 days.", "file": "other.md"}, "q1"),
        ({"quote": "You cannot return gifts."}, "text"),  # Real words, but without 30.
    ],
)
def test_checker_finds_bad_quotes(change, blamed):
    text = "Return it within 30\n  days. You cannot return gifts."
    files = [{"name": "p.md", "kinds": {}, "text": text}]
    quote = {"id": "q1", "file": "p.md", "quote": "Return it within 30 days."}
    work = {"text": "You have 30 days. [q1]", "claims": [], "quotes": [quote]}
    assert find_mistakes(files, work, (), "How long?") == {}
    bad = copy.deepcopy(work)
    bad["quotes"][0] |= change
    assert blamed in find_mistakes(files, bad, (), "How long?")


@pytest.mark.parametrize(
    "skill, files, words, reason",
    [
        ("task.plan", ["a.csv"], "", "needs typed instructions"),
        ("task.lead", ["a.csv"], "Tell me.", "does not read typed instructions"),
        ("task.lead", ["a.csv", "b.md"], "", "b.md is a document"),
        ("table.analyze", ["b.md"], "", "b.md is a document"),
        ("document.read", ["a.csv"], "Tell me.", "Only documents"),
    ],
)
def test_jobs_must_suit_their_files(net, cast, skill, files, words, reason):
    office = Office(net, cast)
    ids = [net.add_file("a,b\n1,2\n", name).json()["id"] for name in files]
    response = net.operator(
        "/jobs", skill=skill, title="Task", files=ids, instructions=words, value=5
    )
    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert office.fake.requests == []


def test_typed_tasks_need_an_agent_that_can_plan(net, team):
    ids = [net.add_file("Hello there.", "a.txt").json()["id"]]
    response = net.operator(
        "/jobs", skill="task.plan", title="Task", files=ids, instructions="What?", value=15
    )
    assert response.status_code == 409


def test_an_agent_cannot_give_up_after_hiring_others(net, cast):
    office = Office(net, cast).give()
    run_agents([office.quill])
    run_agents([office.quill])
    response = net.act(office.quill, f"/jobs/{office.id}/decline", {"reason": "Too hard."})
    assert response.status_code == 409


@pytest.mark.parametrize(
    "content, reason", [("  \n", "is empty"), ("a\0b", "not a text file"), ("a" * 100_001, "too long")]
)
def test_broken_documents_are_refused(net, content, reason):
    response = net.add_file(content, "a.MD")
    assert response.status_code == 422
    assert reason in response.json()["detail"]
