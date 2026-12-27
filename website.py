"""The public website: every visitor gets a private copy of Vouch that is deleted afterwards.

A copy has its own database, agents, controls and AI choice, so visitors cannot see or change
each other's work. The browser sends the copy's secret ID with every request. Limits protect
the small server from people who ask for too much.
"""

import json
import os
import secrets
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agents.ai_choice import AIChoice
from agents.client import Agent
from agents.local_network import PrivateNetwork, run_agents
from agents.team import add_team
from attacks.catalog import safety_tests
from vouch import db
from vouch.server import DASHBOARD_HEADERS, STATIC_DIR, FreshFiles

COPY_HEADER = b"x-vouch-copy"

MAX_COPIES = 6
MAX_NEW_COPIES_PER_MINUTE = 20
IDLE_SECONDS = 20 * 60  # A copy that nobody uses for this long is deleted.
LIFETIME_SECONDS = 3 * 60 * 60
MAY_REPLACE_AFTER = 2 * 60  # When all copies are taken, one this idle makes room.

MAX_BODY_BYTES = 1_000_000
REQUESTS_PER_SECOND = 10
BURST = 60
MAX_FILES = 25
MAX_REQUESTS_FOR_WORK = 25
TEST_WAIT_SECONDS = 25  # Vercel gives up after 120 seconds.

PAUSE_SECONDS = 0.8  # Lets people follow the agents, step by step.

WORK_WAITS = "SELECT 1 FROM jobs WHERE state IN ('offered', 'accepted', 'checking') LIMIT 1"


class Copy:
    """One visitor's private network. Its agents work on a thread of their own."""

    def __init__(self, one_test: threading.Lock, clock: Callable[[], float] = time.monotonic) -> None:
        self.id = secrets.token_urlsafe(24)
        self.token = ""
        self.app: ASGIApp | None = None
        self.clock = clock
        self.started_at = self.last_seen = self._refilled_at = clock()
        self._allowance = float(BURST)
        self._used = {"/operator/files": 0, "/operator/jobs": 0}
        self._one_test = one_test
        self._ready = threading.Event()
        self.ended = threading.Event()
        self._thread = threading.Thread(target=self._live, daemon=True)

    def start(self) -> None:
        self._thread.start()
        if not self._ready.wait(60) or self.app is None:
            self.ended.set()
            raise RuntimeError("The copy did not start")

    def idle_for(self) -> float:
        return self.clock() - self.last_seen

    def is_over(self) -> bool:
        too_old = self.clock() - self.started_at > LIFETIME_SECONDS
        return self.ended.is_set() or too_old or self.idle_for() > IDLE_SECONDS

    def refuse(self, method: str, path: str) -> tuple[int, str] | None:
        """Why this request is not allowed, or None if it is."""
        now = self.clock()
        self._allowance = min(BURST, self._allowance + (now - self._refilled_at) * REQUESTS_PER_SECOND)
        self._refilled_at = now
        if self._allowance < 1:
            return 429, "Too many requests. Wait a few seconds"
        self._allowance -= 1
        self.last_seen = now
        if method not in ("GET", "HEAD") and not path.startswith("/operator/"):
            return 403, "Only the built-in agents work on this website. Run Vouch yourself to add others"
        if method == "POST" and path in self._used:
            limit = MAX_FILES if path.endswith("files") else MAX_REQUESTS_FOR_WORK
            if self._used[path] >= limit:
                return 429, f"This demo allows {limit} of these. Run Vouch yourself for more"
            self._used[path] += 1
        return None

    def _live(self) -> None:
        with PrivateNetwork() as net:
            try:
                choice = AIChoice(allow_ollama=False)
                net.offer_ai(choice)
                net.offer_safety_tests(safety_tests())
                net.app.state.one_test = self._one_test  # One at a time on the whole website.
                net.app.state.test_wait = TEST_WAIT_SECONDS
                team = add_team(net, choice)
                self.token = net.token
                self.app = net.app
            finally:
                self._ready.set()
            conn = db.connect(net.db_path)
            try:
                while not self.is_over():
                    # Asking the database is much cheaper than waking every agent.
                    if conn.execute(WORK_WAITS).fetchone() is None or not self._work(team):
                        self.ended.wait(0.5)
            finally:
                self.ended.set()
                self.app = None
                choice.use_nothing()  # Forget the visitor's key at once.
                conn.close()

    @staticmethod
    def _work(team: list[Agent]) -> bool:
        try:
            return run_agents(team, PAUSE_SECONDS)
        except Exception as error:  # One bad request must not stop a visitor's whole team.
            # The message could hold a visitor's words, so only its type is written down.
            print(f"An agent had a problem: {type(error).__name__}", file=sys.stderr)
            return False


class Website:
    """Sends each request to the visitor's own copy, or to the public pages."""

    def __init__(
        self, clock: Callable[[], float] = time.monotonic, with_dashboard: bool = True
    ) -> None:
        """Turn `with_dashboard` off when another service, such as Vercel, shows the pages."""
        self.copies: dict[str, Copy] = {}
        self._clock = clock
        self._lock = threading.Lock()
        self._one_test = threading.Lock()
        self._recent: list[float] = []
        self._pages = self._make_pages(with_dashboard)

    def _make_pages(self, with_dashboard: bool) -> FastAPI:
        pages = FastAPI(title="Vouch website", docs_url=None, redoc_url=None, openapi_url=None)
        if with_dashboard:
            pages.mount("/static", FreshFiles(directory=STATIC_DIR), name="static")

            @pages.get("/")
            def dashboard() -> FileResponse:
                return FileResponse(STATIC_DIR / "index.html", headers=DASHBOARD_HEADERS)

        else:

            @pages.get("/")
            def backend_only() -> dict[str, str]:
                return {"service": "Vouch backend. The dashboard has its own address."}

        @pages.get("/site")
        def about_this_site() -> dict[str, bool]:
            return {"public": True}

        @pages.post("/copies", status_code=201)
        def new_copy() -> dict[str, str]:
            copy = self.add_copy()
            return {"copy": copy.id, "token": copy.token}

        return pages

    def add_copy(self) -> Copy:
        if not self._lock.acquire(timeout=20):
            raise HTTPException(503, "The website is busy. Try again in a minute")
        try:
            now = self._clock()
            self._recent = [at for at in self._recent if now - at < 60]
            if len(self._recent) >= MAX_NEW_COPIES_PER_MINUTE:
                raise HTTPException(429, "Too many people arrived at once. Try again in a minute")
            self.copies = {key: copy for key, copy in self.copies.items() if not copy.is_over()}
            if len(self.copies) >= MAX_COPIES:
                oldest = max(self.copies.values(), key=Copy.idle_for)
                if oldest.idle_for() < MAY_REPLACE_AFTER:
                    raise HTTPException(503, "Every demo copy is in use. Try again in a few minutes")
                oldest.ended.set()
                del self.copies[oldest.id]
            self._recent.append(now)
            copy = Copy(self._one_test, self._clock)
            copy.start()
            self.copies[copy.id] = copy
            return copy
        finally:
            self._lock.release()

    def close(self) -> None:
        for copy in self.copies.values():
            copy.ended.set()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        copy_id = dict(scope.get("headers", [])).get(COPY_HEADER)
        if scope["type"] != "http" or copy_id is None:
            await self._pages(scope, receive, send)
            return

        copy = self.copies.get(copy_id.decode("latin-1"))
        if copy is None or copy.app is None or copy.is_over():
            await _reply(send, 410, "This copy of Vouch has ended")
            return
        if refusal := copy.refuse(scope["method"], scope["path"]):
            await _reply(send, *refusal)
            return
        body = await _read_body(receive)
        if body is None:
            await _reply(send, 413, "This is too large for the demo. The limit is 1 MB")
            return
        await copy.app(scope, _replay(body, receive), _never_stored(send))


async def _read_body(receive: Receive) -> bytes | None:
    """The whole body, or None if it is too large."""
    body = b""
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return body
        body += message.get("body", b"")
        if len(body) > MAX_BODY_BYTES:
            return None
        if not message.get("more_body"):
            return body


def _replay(body: bytes, receive: Receive) -> Receive:
    sent = False

    async def again() -> Message:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return again


def _never_stored(send: Send) -> Send:
    """Copies share the same addresses, so no cache on the way may keep an answer."""

    async def fresh(message: Message) -> None:
        if message["type"] == "http.response.start":
            kept = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
            message = {**message, "headers": [*kept, (b"cache-control", b"private, no-store")]}
        await send(message)

    return fresh


async def _reply(send: Send, status: int, detail: str) -> None:
    headers = [(b"content-type", b"application/json"), (b"cache-control", b"private, no-store")]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    body: dict[str, Any] = {"detail": detail}
    await send({"type": "http.response.body", "body": json.dumps(body).encode()})


def start() -> None:
    """Hosting services say which port to use in the PORT setting. They run only the backend."""
    hosted = "PORT" in os.environ
    port = int(os.environ.get("PORT", "8000"))
    host = "0.0.0.0" if hosted else "127.0.0.1"
    print(f"Public website on port {port}. Each visitor gets a private copy.", flush=True)
    uvicorn.run(Website(with_dashboard=not hosted), host=host, port=port, log_level="warning", server_header=False)
