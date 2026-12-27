"""The page itself was tried in a browser. These tests protect what it relies on."""

import re
from pathlib import Path

from agents import writer
from agents.local_network import LocalNetwork
from attacks import impersonation
from tests.test_run import run
from vouch import files, work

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


def test_only_one_attack_can_stay_open():
    result = run("attack", "all", "--keep")
    assert result.returncode == 2
    assert "one attack at a time" in result.stderr
