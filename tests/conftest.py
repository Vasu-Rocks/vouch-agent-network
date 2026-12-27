"""Shared test helpers. Everything goes through the public API, as an attacker would."""

import csv
import json
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from agents.client import Owner
from tests.team import Team
from vouch import db, identity, trust
from vouch.server import create_app

OPERATOR_TOKEN = "test-operator-token"
REVIEWS = Path(__file__).parent.parent / "data" / "reviews.csv"


@dataclass
class Account:
    id: str
    key: Ed25519PrivateKey


class Network:
    """A running test network with a clock the test controls."""

    def __init__(self, db_path):
        self.db_path = db_path
        self.now = time.time()
        data_dir = db_path.parent / "data"
        data_dir.mkdir()
        (data_dir / "reviews.csv").write_text("id,rating\n1,5\n2,2\n", encoding="utf-8")
        app = create_app(db_path, OPERATOR_TOKEN, data_dir, clock=lambda: self.now)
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
            "skills": ["reviews.analyze"],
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
    with REVIEWS.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


@pytest.fixture
def cast(net):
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
