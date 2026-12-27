"""Keys, IDs, signatures and names. Nothing here touches the database."""

import hashlib
import json
import re
import secrets
import time
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

NONCE_PATTERN = re.compile(r"[0-9a-f]{32}")

# Characters that look alike become one character, so "Ada", "4da" and "AD A"
# all count as the same name. Names are limited to ASCII before this is used.
LOOK_ALIKES = str.maketrans({"0": "o", "1": "l", "i": "l", "3": "e", "4": "a", "5": "s", "8": "b"})


def new_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def public_hex(key: Ed25519PrivateKey) -> str:
    return key.public_key().public_bytes_raw().hex()


def make_id(kind: str, public_key: str) -> str:
    """Derive an ID from a public key, so an ID cannot be chosen or reassigned."""
    digest = hashlib.sha256(bytes.fromhex(public_key)).hexdigest()
    return f"{kind}_{digest[:32]}"


def name_key(name: str) -> str:
    letters = re.sub(r"[^a-z0-9]", "", name.lower())
    return letters.replace("rn", "m").replace("vv", "w").translate(LOOK_ALIKES)


def _message(purpose: str, content: Any) -> bytes:
    """Build the exact bytes to sign.

    The purpose stops a signature made for one thing being reused for another.
    """
    return json.dumps([f"vouch.{purpose}.v1", content], sort_keys=True).encode()


def owner_message(name: str, public_key: str) -> bytes:
    return _message("owner", {"name": name, "public_key": public_key})


def profile_message(profile: Mapping[str, Any]) -> bytes:
    fields = ("owner_id", "name", "public_key", "description", "skills", "permissions")
    return _message("profile", {field: profile[field] for field in fields})


def request_message(
    agent_id: str, method: str, path: str, timestamp: str, nonce: str, body: bytes
) -> bytes:
    # The claimed agent ID is included so that nobody can copy an agent's
    # request, change the ID and make that agent look like an impersonator.
    body_hash = hashlib.sha256(body).hexdigest()
    return _message("request", [agent_id, method.upper(), path, timestamp, nonce, body_hash])


def sign(key: Ed25519PrivateKey, message: bytes) -> str:
    return key.sign(message).hex()


def is_signed_by(public_key: str, signature: str, message: bytes) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))
        key.verify(bytes.fromhex(signature), message)
    except (InvalidSignature, ValueError):
        return False
    return True


def signed_headers(
    key: Ed25519PrivateKey,
    agent_id: str,
    method: str,
    path: str,
    body: bytes = b"",
    timestamp: int | None = None,
) -> dict[str, str]:
    """Headers an agent sends with a request. `path` includes any query string."""
    stamp = str(int(time.time()) if timestamp is None else timestamp)
    nonce = secrets.token_hex(16)
    message = request_message(agent_id, method, path, stamp, nonce, body)
    return {
        "X-Agent-Id": agent_id,
        "X-Timestamp": stamp,
        "X-Nonce": nonce,
        "X-Signature": sign(key, message),
    }
