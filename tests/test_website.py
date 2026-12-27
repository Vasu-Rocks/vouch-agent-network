"""The public website: private copies, limits, and AI settings that never reveal a key."""

import json
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import website
from agents.ai import AIUnavailable, find_ollama
from agents.ai_choice import AIChoice
from vouch.server import DASHBOARD_HEADERS
from website import Website

ROOT = Path(__file__).parent.parent
KEY = "sk-ant-test-1234567890"


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Visitor:
    def __init__(self, http):
        self.http = http
        answer = http.post("/copies")
        assert answer.status_code == 201, answer.text
        self.copy, self.token = answer.json()["copy"], answer.json()["token"]
        self.headers = {"X-Vouch-Copy": self.copy, "X-Operator-Token": self.token}

    def get(self, path):
        return self.http.get(path, headers=self.headers)

    def post(self, path, **body):
        return self.http.post(path, headers=self.headers, json=body)

    def add_example(self):
        return self.post("/operator/files", **self.get("/example").json())


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def site(clock, monkeypatch):
    monkeypatch.setattr(website, "PAUSE_SECONDS", 0)
    site = Website(clock)
    yield site
    site.close()


@pytest.fixture
def http(site):
    with TestClient(site) as http:
        yield http


def test_a_visitor_without_a_copy_sees_only_the_page(http):
    assert http.get("/site").json() == {"public": True}
    assert http.get("/").status_code == http.get("/static/app.js").status_code == 200
    for path in ("/agents", "/jobs", "/events", "/status", "/operator/files", "/docs"):
        assert http.get(path).status_code == 404, path


def test_the_hosted_backend_does_not_serve_the_dashboard(clock):
    site = Website(clock, with_dashboard=False)
    with TestClient(site) as http:
        assert "backend" in http.get("/").json()["service"]
        assert http.get("/static/app.js").status_code == 404
        assert http.get("/site").json() == {"public": True}
        assert Visitor(http).get("/agents").status_code == 200
    site.close()


def test_the_team_does_a_task_without_an_ai_model(http):
    visitor = Visitor(http)
    file = visitor.add_example().json()
    task = {"skill": "task.lead", "title": "Main facts", "files": [file["id"]], "value": 15}
    job = visitor.post("/operator/jobs", reason="Testing.", **task).json()
    deadline = time.monotonic() + 30
    while job["state"] != "verified" and time.monotonic() < deadline:
        time.sleep(0.1)
        job = visitor.get(f"/jobs/{job['id']}").json()
    assert job["state"] == "verified"
    assert job["proven"]
    assert visitor.get("/events").json()["intact"]


def test_visitors_cannot_see_or_control_each_other(http):
    ana, bo = Visitor(http), Visitor(http)
    ana.add_example()
    assert len(ana.get("/operator/files").json()) == 1
    assert bo.get("/operator/files").json() == []
    mixed = {"X-Vouch-Copy": ana.copy, "X-Operator-Token": bo.token}
    assert http.get("/operator/files", headers=mixed).status_code == 401
    assert http.post("/operator/network/stop", headers=mixed, json={"reason": "Mischief."}).status_code == 401
    bo.post("/operator/network/stop", reason="Only mine.")
    assert ana.get("/events").json()["network"] == "running"


def test_answers_are_never_cached(http):
    visitor = Visitor(http)
    for path in ("/agents", "/status", "/operator/files", "/missing"):
        assert visitor.get(path).headers["cache-control"] == "private, no-store", path


def test_only_built_in_agents_may_join(http):
    visitor = Visitor(http)
    assert visitor.post("/owners", name="X").status_code == 403
    assert visitor.post("/agents", name="X").status_code == 403
    assert visitor.http.delete("/agents", headers=visitor.headers).status_code == 403


def test_a_quiet_copy_ends_and_is_deleted(http, site, clock):
    visitor = Visitor(http)
    copy = site.copies[visitor.copy]
    clock.now += website.IDLE_SECONDS + 1
    assert visitor.get("/agents").status_code == 410
    copy._thread.join(10)
    assert copy.app is None
    assert Visitor(http).get("/agents").status_code == 200


def test_a_busy_copy_still_ends(http, clock):
    visitor = Visitor(http)
    for _ in range(website.LIFETIME_SECONDS // 600):
        assert visitor.get("/status").status_code == 200
        clock.now += 600
    clock.now += 1
    assert visitor.get("/status").status_code == 410


def test_a_full_website_replaces_only_a_quiet_copy(http, clock, monkeypatch):
    monkeypatch.setattr(website, "MAX_COPIES", 2)
    first, second = Visitor(http), Visitor(http)
    refused = http.post("/copies")
    assert refused.status_code == 503
    assert "in use" in refused.json()["detail"]
    clock.now += website.MAY_REPLACE_AFTER + 1
    second.get("/status")
    Visitor(http)
    assert first.get("/status").status_code == 410
    assert second.get("/status").status_code == 200


def test_copies_cannot_be_made_endlessly(http, monkeypatch):
    monkeypatch.setattr(website, "MAX_NEW_COPIES_PER_MINUTE", 1)
    Visitor(http)
    assert http.post("/copies").status_code == 429


def test_limits_on_one_visitor(http, clock, monkeypatch):
    monkeypatch.setattr(website, "MAX_FILES", 1)
    visitor = Visitor(http)
    assert visitor.post("/operator/files", name="a.txt", content="x" * 1_100_000).status_code == 413
    refused = visitor.add_example()
    assert refused.status_code == 429
    assert "Run Vouch yourself" in refused.json()["detail"]
    codes = {visitor.get("/status").status_code for _ in range(website.BURST + 1)}
    assert codes == {200, 429}
    clock.now += 5
    assert visitor.get("/status").status_code == 200


def test_one_safety_test_at_a_time_on_the_whole_website(http, site, monkeypatch):
    ana, bo = Visitor(http), Visitor(http)
    finish = threading.Event()
    report = {"name": "Impersonation", "steps": [], "before": {}, "after": {}}
    state = site.copies[ana.copy].app.state
    state.safety_tests = {"impersonation": lambda: finish.wait(20) and dict(report)}
    state.test_wait = 0.1
    slow = ana.post("/operator/safety-tests/impersonation")
    assert (slow.status_code, slow.json()) == (202, {"running": True})
    assert bo.post("/operator/safety-tests/impersonation").status_code == 409
    finish.set()
    deadline = time.monotonic() + 10
    while not ana.get("/attacks").json() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ana.get("/attacks").json()[0]["name"] == "Impersonation"
    assert ana.get("/status").json()["tested_at"] > 0
    assert bo.get("/attacks").json() == []


def test_a_real_safety_test_works_on_the_website(http):
    visitor = Visitor(http)
    report = visitor.post("/operator/safety-tests/impersonation").json()
    assert [step["blocked"] for step in report["steps"]].count(False) == 1
    assert len(visitor.get("/agents").json()) == 7


# --- Choosing an AI model ---------------------------------------------------------------------


def fake_claude(monkeypatch, status=200):
    """Stands in for the network under the real SDK, so nothing is sent."""
    import anthropic
    import httpx2

    seen = []

    def answer(request):
        seen.append(request)
        body = {"id": "claude-opus-5-6", "type": "model", "display_name": "Claude", "created_at": "2026-01-01T00:00:00Z"}
        error = {"type": "error", "error": {"type": "x", "message": f"bad {KEY}"}}
        return httpx2.Response(status, json=body if status == 200 else error)

    real = anthropic.Anthropic
    client = httpx2.Client(transport=httpx2.MockTransport(answer))
    monkeypatch.setattr(
        "agents.ai_choice.anthropic.Anthropic",
        lambda **options: real(**{**options, "max_retries": 0}, http_client=client),
    )
    return seen


def test_a_key_is_used_but_never_shown_or_saved(http, site, monkeypatch, capfd):
    seen = fake_claude(monkeypatch)
    visitor = Visitor(http)
    copy = site.copies[visitor.copy]
    folder = Path(copy.app.state.db_path).parent
    assert visitor.get("/status").json()["ai"] == {"model": None, "allow_ollama": False}
    answer = visitor.post("/operator/ai", use="claude", key=f" {KEY} ")
    assert answer.status_code == 200, answer.text
    assert "Claude" in answer.json()["model"]
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    assert seen[0].method == "GET"  # Checking a key costs nothing.

    shown = answer.text + "".join(
        visitor.get(path).text for path in ("/status", "/events", "/agents", "/jobs", "/operator/files")
    )
    assert KEY not in shown
    for file in folder.iterdir():
        assert KEY.encode() not in file.read_bytes()
    assert KEY not in "".join(capfd.readouterr())
    assert Visitor(http).get("/status").json()["ai"]["model"] is None  # Only for this visitor.


def test_a_key_is_forgotten_when_the_copy_ends(http, site, clock, monkeypatch):
    fake_claude(monkeypatch)
    visitor = Visitor(http)
    copy = site.copies[visitor.copy]
    visitor.post("/operator/ai", use="claude", key=KEY)
    choice = copy.app.state.ai_choice
    clock.now += website.IDLE_SECONDS + 1
    copy._thread.join(10)
    assert choice.shown()["model"] is None


@pytest.mark.parametrize("status, words", [(401, "did not accept"), (404, "cannot use"), (500, "error 500")])
def test_a_bad_key_changes_nothing(http, monkeypatch, status, words):
    fake_claude(monkeypatch, status)
    visitor = Visitor(http)
    refused = visitor.post("/operator/ai", use="claude", key=KEY)
    assert refused.status_code == 409
    assert words in refused.json()["detail"]
    assert KEY not in refused.text
    assert visitor.get("/status").json()["ai"]["model"] is None


@pytest.mark.parametrize("key", ["", "hello", "sk-ant-\u00e9", "sk-ant-a b", "sk-ant-" + "x" * 400])
def test_something_that_is_not_a_key_is_never_sent(http, monkeypatch, key):
    seen = fake_claude(monkeypatch)
    refused = Visitor(http).post("/operator/ai", use="claude", key=key)
    assert refused.status_code == 422
    assert seen == []
    assert not key or key not in refused.text


def test_choosing_a_model_needs_the_operator(http):
    visitor = Visitor(http)
    headers = {"X-Vouch-Copy": visitor.copy}
    assert http.post("/operator/ai", headers=headers, json={"use": "nothing"}).status_code == 401


def test_the_website_never_uses_ollama(http):
    refused = Visitor(http).post("/operator/ai", use="ollama")
    assert refused.status_code == 409
    assert "Run Vouch on your computer" in refused.json()["detail"]


def ollama(reply):
    return httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(reply))


def test_ollama_is_found_only_with_the_right_model():
    def having(*names):
        return ollama(lambda _: httpx.Response(200, json={"models": [{"name": n} for n in names]}))

    assert find_ollama(having("other:latest", "llama3.2:latest")) == "llama3.2"
    with pytest.raises(AIUnavailable, match="does not have"):
        find_ollama(having("other:latest"))

    def off(request):
        raise httpx.ConnectError("off", request=request)

    with pytest.raises(AIUnavailable, match="not running"):
        find_ollama(ollama(off))


def test_ollama_can_be_chosen_on_your_own_computer(monkeypatch):
    monkeypatch.setattr("agents.ai_choice.find_ollama", lambda: "llama3.2")
    choice = AIChoice()
    choice.use_ollama()
    assert choice.shown() == {"model": "llama3.2 (Ollama)", "allow_ollama": True}
    choice.use_nothing()
    with pytest.raises(AIUnavailable, match="Settings"):
        choice.ask("Choose.", "Task", object)


# --- Hosting files ---------------------------------------------------------------------------------


def test_vercel_keeps_the_same_browser_protection():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    headers = {h["key"]: h["value"] for h in config["headers"][0]["headers"]}
    for name in ("Content-Security-Policy", "Referrer-Policy"):
        assert headers[name] == DASHBOARD_HEADERS[name]
    # Every address the page uses must reach the server.
    passed_on = config["rewrites"][1]["source"]
    script = "".join(f.read_text(encoding="utf-8") for f in (ROOT / "vouch/static").glob("*.js"))
    for path in ("site", "copies", "status", "example", "agents", "jobs", "events", "attacks", "operator"):
        assert f"/{path}" in script
        assert path in passed_on
