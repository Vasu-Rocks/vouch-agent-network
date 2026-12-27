"""Runs the real command, with a real server, as a judge would."""

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parent.parent


def run(*args):
    return subprocess.run(
        [sys.executable, "run.py", *args], cwd=ROOT, capture_output=True, text=True, timeout=60
    )


def test_demo_command_finishes_the_task():
    result = run("demo")
    assert result.returncode == 0, result.stderr
    assert "The number of rows is 200." in result.stdout
    assert "Quill  50 -> 53" in result.stdout
    assert "Ada    50 -> 51.5" in result.stdout
    assert "Activity log intact: yes" in result.stdout


def test_a_busy_port_gives_a_clear_message():
    with socket.socket() as other_program:
        other_program.bind(("127.0.0.1", 0))
        other_program.listen()
        port = other_program.getsockname()[1]
        result = run("serve", "--port", str(port))
    assert result.returncode != 0
    assert "already in use" in result.stderr
    assert "Traceback" not in result.stderr


def test_serve_keeps_agents_working(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    process = subprocess.Popen(
        [sys.executable, "-u", "run.py", "serve", "--no-ai", "--port", port, "--pause", "0"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ | {"TEMP": str(tmp_path), "TMPDIR": str(tmp_path)},
    )
    try:
        lines = [process.stdout.readline() for _ in range(4)]
        token = re.search(r"/#token=(\S+)", "".join(lines)).group(1)
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as http:
            headers = {"X-Operator-Token": token}
            file = {"name": "shops.csv", "content": "shop,sales\nLeeds,5\nYork,3\n"}
            file_id = http.post("/operator/files", headers=headers, json=file).json()["id"]
            job = http.post(
                "/operator/jobs",
                headers=headers,
                json={
                    "skill": "task.lead",
                    "title": "How are the shops doing?",
                    "files": [file_id],
                    "value": 15,
                    "reason": "Testing the server.",
                },
            ).json()
            deadline = time.monotonic() + 20
            state = job["state"]
            while state != "verified" and time.monotonic() < deadline:
                time.sleep(0.1)
                state = http.get(f"/jobs/{job['id']}").json()["state"]
        assert state == "verified"
    finally:
        process.kill()
        process.wait()
        process.stdout.close()


def test_demo_works_with_your_own_files(tmp_path):
    (tmp_path / "shops.csv").write_text("shop,sales\nLeeds,5\nYork,3\n", encoding="utf-8")
    (tmp_path / "staff.csv").write_text("name\nAna\n", encoding="utf-8")
    result = run(
        "demo", "--file", str(tmp_path / "shops.csv"), "--file", str(tmp_path / "staff.csv")
    )
    assert result.returncode == 0, result.stderr
    assert "The average sales is 4." in result.stdout
    assert "From staff.csv:" in result.stdout


@pytest.mark.parametrize(
    "content, reason",
    [(b"a,b\n1\n", "expected 2 columns"), (b"a\n\xff\n", "not saved as UTF-8"), (None, "Cannot open")],
)
def test_a_bad_file_is_explained_without_a_crash(tmp_path, content, reason):
    if content is not None:
        (tmp_path / "bad.csv").write_bytes(content)
    result = run("demo", "--file", str(tmp_path / "bad.csv"))
    assert result.returncode == 1
    assert reason in result.stderr
    assert "Traceback" not in result.stderr


def test_typed_tasks_explain_what_they_need(tmp_path):
    (tmp_path / "a.csv").write_text("a\n1\n", encoding="utf-8")
    result = run("demo", "--task", "What is this?", "--file", str(tmp_path / "a.csv"))
    assert result.returncode == 2
    assert "--task needs --ollama or --claude" in result.stderr
    result = run("demo", "--claude", "--file", str(tmp_path / "a.csv"))
    assert result.returncode == 2
    assert "say what to do with the file" in result.stderr
