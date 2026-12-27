"""Runs the real command, with a real server, as a judge would."""

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).parent.parent


def run(*args):
    return subprocess.run(
        [sys.executable, "run.py", *args], cwd=ROOT, capture_output=True, text=True, timeout=60
    )


def test_demo_command_finishes_the_task():
    result = run("demo")
    assert result.returncode == 0, result.stderr
    assert "Customers left 200 reviews" in result.stdout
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
        [sys.executable, "-u", "run.py", "serve", "--port", port, "--pause", "0"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ | {"TEMP": str(tmp_path), "TMPDIR": str(tmp_path)},
    )
    try:
        lines = [process.stdout.readline() for _ in range(4)]
        token = re.search(r"/#token=(\S+)", "".join(lines)).group(1)
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as http:
            job = http.post(
                "/operator/jobs",
                headers={"X-Operator-Token": token},
                json={
                    "skill": "brief.write",
                    "title": "Write a brief",
                    "dataset": "reviews",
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
