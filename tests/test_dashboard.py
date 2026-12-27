"""The page itself was tried in a browser. These tests protect what it relies on."""

import re
import threading
from functools import partial
from pathlib import Path

from agents import writer
from agents.local_network import LocalNetwork
from attacks import impersonation
from attacks.catalog import ATTACKS, attack_separately
from tests.test_run import run
from vouch import config, files, work

STATIC = Path(__file__).parent.parent / "vouch" / "static"


def test_page_can_only_run_its_own_script(net):
    response = net.http.get("/")
    assert response.status_code == 200
    policy = response.headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "script-src 'self'" in policy
    assert "unsafe" not in policy
    page = response.text
    assert not re.search(r"<script(?![^>]*\bsrc=)|\son\w+=|\sstyle=", page)
    for file in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
        assert net.http.get(file).status_code == 200


def test_text_from_agents_is_never_treated_as_html():
    script = "\n".join(
        line
        for file in STATIC.glob("*.js")
        for line in file.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("//")
    )
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert unsafe not in script


def test_limits_on_the_page_match_the_server():
    form = (STATIC / "task_form.js").read_text(encoding="utf-8")
    view = (STATIC / "task_view.js").read_text(encoding="utf-8")
    assert f"MAX_FILES = {files.MAX_FILES_PER_JOB};" in form
    assert f"MAX_QUESTIONS = {work.MAX_QUESTIONS};" in form
    assert f"ATTEMPTS = {writer.MAX_ATTEMPTS};" in view


def test_browsers_always_ask_for_the_newest_script(net):
    assert net.http.get("/static/app.js").headers["cache-control"] == "no-cache"


def test_page_works_offline():
    for file in STATIC.iterdir():
        assert not re.search(r"https?://", file.read_text(encoding="utf-8")), file.name


def test_script_uses_every_part_of_the_page():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    script = "\n".join(f.read_text(encoding="utf-8") for f in STATIC.glob("*.js"))
    ids = set(re.findall(r'\bid="([^"]+)"', page))
    assert set(re.findall(r'\$\("([^"]+)"\)', script)) <= ids


def test_attack_results_are_shown_only_on_their_own_network(net):
    assert net.http.get("/attacks").json() == []
    with LocalNetwork() as attacked:
        attacked.show_attack(impersonation.run(attacked).as_dict())
        (report,) = attacked.http.get("/attacks").json()
    assert report["name"] == "Impersonation"
    assert report["before"]["Mallory"] == 50
    assert report["after"]["Mallory"] == 20
    assert [step["blocked"] for step in report["steps"]].count(False) == 1
    assert net.http.get("/attacks").json() == []


def test_every_event_and_attack_has_plain_words_on_the_page():
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    code = "\n".join(f.read_text(encoding="utf-8") for f in (STATIC.parent).glob("*.py"))
    for action in re.findall(r'action="([a-z_]+\.[a-z_]+)"', code):
        assert f'"{action}":' in script, action
    assert set(re.findall(r'^  \["([a-z-]+)", "', script, re.MULTILINE)) == set(ATTACKS)


def test_the_chain_follows_every_step_of_a_job():
    chain = (STATIC / "chain.js").read_text(encoding="utf-8")
    code = "\n".join(f.read_text(encoding="utf-8") for f in (STATIC.parent).glob("*.py"))
    recorded = set(re.findall(r'action="(job\.[a-z_]+|check\.assigned)"', code))
    recorded |= {"job.verified", "job.failed"}  # Recorded as f"job.{state}".
    followed = set(re.findall(r'^    "([a-z_]+\.[a-z_]+)": ', chain, re.MULTILINE))
    # Accepting and reviewing a job do not hand anything over.
    assert followed == recorded - {"job.accepted", "job.reviewed"}


def test_page_calls_an_agent_trusted_when_the_network_does():
    helpers = (STATIC / "dom.js").read_text(encoding="utf-8")
    assert f"score >= {config.MIN_CHECKER_TRUST} ?" in helpers


# --- Safety tests ----------------------------------------------------------------------------


def report(blocked):
    steps = [{"tried": "A trick", "response": "Refused.", "blocked": blocked}]
    return {"name": "Impersonation", "goal": "Cheat", "steps": steps, "before": {}, "after": {}}


def test_only_the_operator_can_run_a_safety_test(net):
    net.http.app.state.safety_tests = {"impersonation": lambda: report(True)}
    assert net.http.post("/operator/safety-tests/impersonation", json={}).status_code == 401
    assert net.http.get("/attacks").json() == []


def test_a_safety_test_shows_its_latest_result_and_is_logged(net):
    results = iter([False, True])
    net.http.app.state.safety_tests = {"impersonation": lambda: report(next(results))}
    for _ in range(2):
        assert net.operator("/safety-tests/impersonation").status_code == 200
    (shown,) = net.http.get("/attacks").json()
    assert shown["steps"][0]["blocked"] is True
    assert net.actions()[:2] == ["safety.tested", "safety.tested"]
    assert net.log()["intact"]
    assert net.operator("/safety-tests/unknown").status_code == 404


def test_only_one_safety_test_runs_at_a_time(net):
    started, finish = threading.Event(), threading.Event()

    def slow():
        started.set()
        finish.wait(10)
        return report(True)

    net.http.app.state.safety_tests = {"slow": slow}
    first = threading.Thread(target=net.operator, args=("/safety-tests/slow",))
    first.start()
    try:
        assert started.wait(10)
        assert net.operator("/safety-tests/slow").status_code == 409
    finally:
        finish.set()
        first.join()
    assert net.operator("/safety-tests/slow").status_code == 200


def test_a_safety_test_leaves_the_real_network_alone(net):
    net.agent("Ada", trust=50)
    net.http.app.state.safety_tests = {"impersonation": partial(attack_separately, "impersonation")}
    result = net.operator("/safety-tests/impersonation").json()
    assert result["after"]["Mallory"] == 20
    assert [agent["name"] for agent in net.http.get("/agents").json()] == ["Ada"]


def test_only_one_attack_can_stay_open():
    result = run("attack", "all", "--keep")
    assert result.returncode == 2
    assert "one attack at a time" in result.stderr
