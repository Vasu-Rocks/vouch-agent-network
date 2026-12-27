"""Shared test helpers. Everything goes through the public API, as an attacker would."""

import json
import time
from dataclasses import dataclass

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from agents.client import Owner
from agents.local_network import EXAMPLES, read_file
from tests.team import Team
from vouch import db, identity, trust
from vouch.server import create_app
from vouch.tables import read_table

OPERATOR_TOKEN = "test-operator-token"
SMALL_FILE = {"name": "reviews.csv", "content": "id,rating\n1,5\n2,2\n"}


@dataclass
class Account:
    id: str
    key: Ed25519PrivateKey


class Network:
    """A running test network with a clock the test controls."""

    def __init__(self, db_path):
        self.db_path = db_path
        self.now = time.time()
        self.files = {}
        app = create_app(db_path, OPERATOR_TOKEN, clock=lambda: self.now)
        self.http = TestClient(app)
        self.conn = db.connect(db_path)

    def post_owner(self, name, key, signing_key=None):
        public_key = identity.public_hex(key)
        message = identity.owner_message(name, public_key)
        signature = identity.sign(signing_key or key, message)
        return self.http.post(
            "/owners", json={"name": name, "public_key": public_key, "signature": signature}
        )

    def owner(self, name):
        key = identity.new_key()
        response = self.post_owner(name, key)
        assert response.status_code == 201, response.text
        return Account(response.json()["id"], key)

    def post_agent(self, name, owner, key, owner_key=None, agent_key=None, signed=None, **changes):
        """`signed` changes the profile before signing, and `changes` after signing."""
        profile = {
            "owner_id": owner.id,
            "name": name,
            "public_key": identity.public_hex(key),
            "description": "Test agent",
            "skills": ["table.analyze"],
            "permissions": ["data.read", "job.work"],
        } | (signed or {})
        message = identity.profile_message(profile)
        request = {
            **profile,
            "owner_signature": identity.sign(owner_key or owner.key, message),
            "agent_signature": identity.sign(agent_key or key, message),
        }
        return self.http.post("/agents", json=request | changes)

    def agent(self, name, owner=None, trust=0, **profile):
        """Register an agent. Without an owner, it gets a new one of its own."""
        key = identity.new_key()
        owner = owner or self.owner(f"{name} Owner")
        response = self.post_agent(name, owner, key, signed=profile)
        assert response.status_code == 201, response.text
        account = Account(response.json()["id"], key)
        if trust:
            self.vouch(account, trust)
        return account

    def vouch(self, account, points):
        with db.transaction(self.conn):
            trust.vouched(self.conn, account.id, points, "Test starting trust.")

    def trust(self, account):
        return self.http.get(f"/agents/{account.id}/trust").json()["trust"]

    def receipts(self, account):
        return self.http.get(f"/agents/{account.id}/trust").json()["receipts"]

    def headers(self, account, path="/me", method="GET", body=b"", claim=None, age=0):
        claimed_id = claim.id if claim else account.id
        stamp = int(self.now) - age
        return identity.signed_headers(account.key, claimed_id, method, path, body, stamp)

    def get(self, path, headers):
        return self.http.get(path, headers=headers)

    def act(self, account, path, body=None):
        """Send a signed request: POST with a body, or GET without one."""
        method = "GET" if body is None else "POST"
        content = b"" if body is None else json.dumps(body).encode()
        headers = self.headers(account, path, method, content)
        headers["Content-Type"] = "application/json"
        return self.http.request(method, path, content=content, headers=headers)

    def file(self, account):
        """The ID of a small file that this agent added. None if it is not allowed to."""
        if account.id not in self.files:
            response = self.act(account, "/files", SMALL_FILE)
            if response.status_code != 201:
                return "file_missing"
            self.files[account.id] = response.json()["id"]
        return self.files[account.id]

    def add_file(self, content, name="reviews.csv"):
        """Add a file as the operator."""
        headers = {"X-Operator-Token": OPERATOR_TOKEN}
        body = {"name": name, "content": content}
        return self.http.post("/operator/files", json=body, headers=headers)

    def operator(self, path, reason="Test reason.", **body):
        headers = {"X-Operator-Token": OPERATOR_TOKEN}
        body = {"reason": reason, **body}
        return self.http.post(f"/operator{path}", json=body, headers=headers)

    def status(self, account):
        return self.http.get(f"/agents/{account.id}").json()["status"]

    def log(self):
        return self.http.get("/events").json()

    def actions(self):
        return [event["action"] for event in self.log()["events"]]


@pytest.fixture
def net(tmp_path):
    network = Network(tmp_path / "test.db")
    with network.http:  # Keeps one event loop open, which is much faster.
        yield network
    network.conn.close()


@pytest.fixture
def ada(net):
    return net.agent("Ada", net.owner("Northwind Labs"))


@pytest.fixture
def mallory(net):
    return net.agent("Mallory", net.owner("Shady Works"))


@pytest.fixture
def team(net):
    return Team(net)


@pytest.fixture(scope="session")
def reviews():
    """The example file, as agents receive it."""
    file = read_file(EXAMPLES / "reviews.csv")
    return [read_table(file["name"], file["content"]).as_dict()]


@pytest.fixture(scope="session")
def questions():
    """The questions in the example task."""
    task = json.loads((EXAMPLES / "reviews_task.json").read_text(encoding="utf-8"))
    return task["questions"]


@pytest.fixture
def cast(net, questions):
    """Real agents on a test network."""

    class Cast:
        def add(self, kind, name, trust=50):
            agent = kind(name, Owner(f"{name} Owner", net.http), net.http)
            if trust:
                net.vouch(agent, trust)
            return agent

        def ask(self, files=None, asked=None):
            """Give the example task, or other files as {name: content}."""
            if files is None:
                example = read_file(EXAMPLES / "reviews.csv")
                files, asked = {example["name"]: example["content"]}, questions
            ids = [net.add_file(text, name).json()["id"] for name, text in files.items()]
            task = {"skill": "task.lead", "title": "What does this show?", "value": 15}
            response = net.operator("/jobs", files=ids, questions=asked or [], **task)
            assert response.status_code == 201, response.text
            return response.json()["id"]

        def job(self, job_id):
            return net.http.get(f"/jobs/{job_id}").json()

        def analyses(self):
            return [j for j in net.http.get("/jobs").json() if j["skill"] == "table.analyze"]

    return Cast()
