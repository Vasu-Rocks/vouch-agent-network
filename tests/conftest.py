"""Shared test helpers. Everything goes through the public API, as an attacker would."""

import time
from dataclasses import dataclass

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from vouch import identity
from vouch.server import CurrentAgent, create_app


@dataclass
class Account:
    id: str
    key: Ed25519PrivateKey


class Network:
    """A running test network with a clock the test controls."""

    def __init__(self, db_path):
        self.db_path = db_path
        self.now = time.time()
        app = create_app(db_path, clock=lambda: self.now)

        # Phase 1 has no signed POST route yet, so tests add one.
        @app.post("/echo")
        def echo(body: dict, agent: CurrentAgent):
            return {"from": agent["name"], "body": body}

        self.http = TestClient(app)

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

    def post_agent(self, name, owner, key, owner_key=None, agent_key=None, **changes):
        profile = {
            "owner_id": owner.id,
            "name": name,
            "public_key": identity.public_hex(key),
            "description": "Test agent",
            "skills": ["reviews.analyze"],
            "permissions": ["data.read", "job.work"],
        }
        message = identity.profile_message(profile)
        signed = {
            **profile,
            "owner_signature": identity.sign(owner_key or owner.key, message),
            "agent_signature": identity.sign(agent_key or key, message),
        }
        return self.http.post("/agents", json=signed | changes)

    def agent(self, name, owner):
        key = identity.new_key()
        response = self.post_agent(name, owner, key)
        assert response.status_code == 201, response.text
        return Account(response.json()["id"], key)

    def headers(self, account, path="/me", method="GET", body=b"", claim=None, age=0):
        claimed_id = claim.id if claim else account.id
        stamp = int(self.now) - age
        return identity.signed_headers(account.key, claimed_id, method, path, body, stamp)

    def get(self, path, headers):
        return self.http.get(path, headers=headers)

    def status(self, account):
        return self.http.get(f"/agents/{account.id}").json()["status"]

    def log(self):
        return self.http.get("/events").json()

    def actions(self):
        return [event["action"] for event in self.log()["events"]]


@pytest.fixture
def net(tmp_path):
    return Network(tmp_path / "test.db")


@pytest.fixture
def ada(net):
    return net.agent("Ada", net.owner("Northwind Labs"))


@pytest.fixture
def mallory(net):
    return net.agent("Mallory", net.owner("Shady Works"))
