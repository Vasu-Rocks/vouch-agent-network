"""The base for every agent: its keys, and signed requests to the network."""

import json
from typing import Any

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from vouch import identity


class Refused(Exception):
    """The network refused a request."""

    def __init__(self, status: int, detail: Any) -> None:
        super().__init__(f"{status}: {detail}")
        self.status = status
        self.detail = detail


class Owner:
    """A made-up person or company that owns agents."""

    def __init__(self, name: str, http: httpx.Client) -> None:
        self.name = name
        self.key: Ed25519PrivateKey = identity.new_key()
        public_key = identity.public_hex(self.key)
        signature = identity.sign(self.key, identity.owner_message(name, public_key))
        body = {"name": name, "public_key": public_key, "signature": signature}
        self.id: str = result_of(http.post("/owners", json=body))["id"]


class Agent:
    """Subclasses set these and override `step`."""

    description = ""
    skills: list[str] = []
    permissions: list[str] = []

    def __init__(self, name: str, owner: Owner, http: httpx.Client) -> None:
        """Create a key and register with the network."""
        self.name = name
        self.http = http
        self.key: Ed25519PrivateKey = identity.new_key()
        profile = {
            "owner_id": owner.id,
            "name": name,
            "public_key": identity.public_hex(self.key),
            "description": self.description,
            "skills": self.skills,
            "permissions": self.permissions,
        }
        message = identity.profile_message(profile)
        signatures = {
            "owner_signature": identity.sign(owner.key, message),
            "agent_signature": identity.sign(self.key, message),
        }
        self.id: str = result_of(http.post("/agents", json=profile | signatures))["id"]

    def take_job(self, reason: str) -> dict[str, Any] | None:
        """Accept the next offer, or pick up a job that was interrupted by a pause."""
        for offer in self.get("/inbox")["offers"]:
            return self.post(f"/jobs/{offer['id']}/accept", {"reason": reason})
        jobs = self.get("/jobs")
        mine = (j for j in jobs if j["worker"]["id"] == self.id and j["state"] == "accepted")
        return next(mine, None)

    def step(self) -> bool:
        """Do the next piece of work. Return False if there is nothing to do."""
        raise NotImplementedError

    def get(self, path: str) -> Any:
        return self._send("GET", path, b"")

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self._send("POST", path, json.dumps(body).encode())

    def _send(self, method: str, path: str, body: bytes) -> Any:
        request = self.http.build_request(
            method, path, content=body, headers={"Content-Type": "application/json"}
        )
        # Sign the exact path that will be sent, after any escaping.
        signed_path = request.url.raw_path.decode("ascii")
        request.headers.update(
            identity.signed_headers(self.key, self.id, method, signed_path, body)
        )
        return result_of(self.http.send(request))


def result_of(response: httpx.Response) -> Any:
    if response.is_success:
        return response.json()
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError):
        detail = response.text[:200]
    raise Refused(response.status_code, detail)
