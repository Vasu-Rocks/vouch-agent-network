"""Starts networks on this computer, for people, the demo, the website and the attacks."""

import asyncio
import json
import secrets
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import httpx
import uvicorn
from fastapi import FastAPI

from agents.ai import AIUnavailable
from agents.ai_choice import AIChoice
from agents.client import Agent, Owner, Refused, result_of
from vouch.server import create_app

HOST = "127.0.0.1"
EXAMPLES = Path(__file__).parent.parent / "examples"


class Network:
    """What a person can do on a network, however it runs. Use it in a `with` block."""

    url = "http://vouch"

    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(24)
        self._folder = tempfile.TemporaryDirectory(prefix="vouch-", ignore_cleanup_errors=True)
        self.db_path = Path(self._folder.name) / "vouch.db"
        self.app = create_app(self.db_path, self.token)
        self.http: httpx.Client

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.http.close()
        self._folder.cleanup()

    # --- Things a person does ---------------------------------------------------

    def operator(self, path: str, reason: str, **body: Any) -> Any:
        headers = {"X-Operator-Token": self.token}
        return result_of(
            self.http.post(f"/operator{path}", json={"reason": reason, **body}, headers=headers)
        )

    def add(
        self, kind: type[Agent], name: str, owner: str, trust: float = 0, **options: Any
    ) -> Agent:
        """Register an agent with its own made-up owner, and vouch for it."""
        agent = kind(name, Owner(owner, self.http), self.http, **options)
        if trust:
            self.operator(
                f"/agents/{agent.id}/vouch", f"I tested {name} and trust it to start.", points=trust
            )
        return agent

    def give_task(
        self,
        title: str,
        files: Sequence[Path],
        questions: Sequence[dict[str, Any]] = (),
        instructions: str = "",
    ) -> str:
        """Add files from outside the network, then ask for work on them.

        Instructions are a task in the person's own words, which needs an AI model.
        """
        file_ids = [self.add_file(read_file(path)) for path in files]
        job = self.operator(
            "/jobs",
            "I need an answer from these files." if files else "I need this done.",
            skill="task.plan" if instructions else "task.lead",
            title=title,
            files=file_ids,
            questions=list(questions),
            instructions=instructions,
            value=15,
        )
        return job["id"]

    def give_example_task(self, name: str = "reviews_task.json") -> str:
        task = json.loads((EXAMPLES / name).read_text(encoding="utf-8"))
        files = [EXAMPLES / file for file in task["files"]]
        return self.give_task(
            task["title"], files, task.get("questions", ()), task.get("instructions", "")
        )

    def add_file(self, file: dict[str, str]) -> str:
        """Add a file as {"name": ..., "content": ...}, and return its ID."""
        headers = {"X-Operator-Token": self.token}
        return result_of(self.http.post("/operator/files", json=file, headers=headers))["id"]

    def show_attack(self, report: dict[str, Any]) -> None:
        """Make an attack's result visible in the dashboard."""
        self.app.state.attack_reports.append(report)

    def offer_safety_tests(self, tests: dict[str, Callable[[], dict[str, Any]]]) -> None:
        """Let the dashboard run these attacks. Each one must use a network of its own."""
        self.app.state.safety_tests = tests

    def offer_ai(self, choice: AIChoice) -> None:
        """Let the dashboard change the AI model that the agents use."""
        self.app.state.ai_choice = choice
        self.app.state.ai_problem = AIUnavailable

    # --- Reading ------------------------------------------------------------------

    def files(self) -> list[dict[str, Any]]:
        headers = {"X-Operator-Token": self.token}
        return result_of(self.http.get("/operator/files", headers=headers))

    def read_file(self, file_id: str) -> str:
        headers = {"X-Operator-Token": self.token}
        return result_of(self.http.get(f"/operator/files/{file_id}", headers=headers))["content"]

    def job(self, job_id: str) -> dict[str, Any]:
        return result_of(self.http.get(f"/jobs/{job_id}"))

    def jobs(self) -> list[dict[str, Any]]:
        return result_of(self.http.get("/jobs"))

    def trust(self, agent: Agent) -> float:
        return result_of(self.http.get(f"/agents/{agent.id}"))["trust"]

    def last_receipt(self, agent: Agent) -> dict[str, Any]:
        """The latest change to an agent's trust, with the network's reason for it."""
        return result_of(self.http.get(f"/agents/{agent.id}/trust"))["receipts"][0]

    def log(self) -> dict[str, Any]:
        return result_of(self.http.get("/events?limit=500"))


class LocalNetwork(Network):
    """A server on this computer with a new, empty database."""

    def __init__(self, port: int = 0) -> None:
        """Port 0 picks any free port."""
        super().__init__()
        # Opening the port here gives a clear error if another program is using it.
        self._socket = socket.socket()
        try:
            self._socket.bind((HOST, port))
        except OSError as error:
            self._socket.close()
            self._folder.cleanup()
            raise SystemExit(f"Port {port} is already in use. Try --port with another.") from error
        self.url = f"http://{HOST}:{self._socket.getsockname()[1]}"
        self._server = uvicorn.Server(uvicorn.Config(self.app, log_level="warning"))
        self._thread = threading.Thread(
            target=self._server.run, kwargs={"sockets": [self._socket]}, daemon=True
        )
        self.http = httpx.Client(base_url=self.url, timeout=30)

    def __enter__(self) -> Self:
        self._thread.start()
        deadline = time.monotonic() + 15
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise SystemExit("The server did not start.")
            time.sleep(0.02)
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5)
        self._socket.close()
        super().__exit__(kind, error, trace)


class InProcess(httpx.BaseTransport):
    """Hands requests straight to the app. It gets the same requests as over a real connection."""

    def __init__(self, app: FastAPI) -> None:
        self._app = httpx.ASGITransport(app)
        self._loop = asyncio.new_event_loop()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self._loop.run_until_complete(self._send(request, request.read()))

    async def _send(self, request: httpx.Request, body: bytes) -> httpx.Response:
        copy = httpx.Request(request.method, request.url, headers=request.headers, content=body)
        response = await self._app.handle_async_request(copy)
        content = await response.aread()
        return httpx.Response(response.status_code, headers=response.headers, content=content)

    def close(self) -> None:
        self._loop.close()


class PrivateNetwork(Network):
    """A network without an open port, for a small server. Use it on one thread only."""

    def __init__(self) -> None:
        super().__init__()
        self.http = httpx.Client(base_url=self.url, transport=InProcess(self.app))


def read_file(path: Path) -> dict[str, str]:
    try:
        return {"name": path.name, "content": path.read_text(encoding="utf-8-sig")}
    except UnicodeDecodeError as error:
        raise SystemExit(f"{path.name} is not saved as UTF-8 text.") from error
    except OSError as error:
        raise SystemExit(f"Cannot open {path}: {error.strerror}.") from error


def run_agents(agents: Iterable[Agent], pause: float = 0) -> bool:
    """Give each agent one turn. Return False if none of them had anything to do.

    A pause (in seconds) after each piece of work lets people follow along.
    """
    busy = False
    for agent in agents:
        try:
            if agent.step():
                busy = True
                time.sleep(pause)
        except Refused as refused:
            if refused.status != 423:  # Paused or stopped agents just wait.
                raise
    return busy


def run_until_quiet(agents: Iterable[Agent], max_turns: int = 100) -> None:
    agents = list(agents)
    for _ in range(max_turns):
        if not run_agents(agents):
            return
    raise RuntimeError("The agents did not finish in time")
