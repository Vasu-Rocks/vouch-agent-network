import json

import pytest

from vouch import identity
from vouch.config import NONCE_KEEP_SECONDS, REQUEST_MAX_AGE_SECONDS


def test_valid_request_is_accepted(net, ada):
    response = net.get("/me", net.headers(ada))
    assert response.status_code == 200
    assert response.json()["id"] == ada.id


def test_unsigned_request_is_refused(net, ada):
    assert net.get("/me", {}).status_code == 401
    assert net.get("/me", {"X-Agent-Id": ada.id}).status_code == 401


def test_impersonator_is_refused_identified_and_paused(net, ada, mallory):
    net.vouch(ada, 50)
    net.vouch(mallory, 50)
    response = net.get("/me", net.headers(mallory, claim=ada))
    assert response.status_code == 401

    event = net.log()["events"][0]
    assert event["action"] == "impersonation.detected"
    assert event["subject"] == mallory.id
    assert event["details"]["claimed_id"] == ada.id
    assert net.status(mallory) == "paused"
    assert net.trust(mallory) == 20
    assert net.get("/me", net.headers(mallory)).status_code == 423

    assert net.status(ada) == "active"
    assert net.trust(ada) == 50
    assert net.get("/me", net.headers(ada)).status_code == 200


def test_unknown_key_is_refused_without_blaming_anyone(net, ada, mallory):
    headers = identity.signed_headers(identity.new_key(), ada.id, "GET", "/me")
    assert net.get("/me", headers).status_code == 401
    assert net.actions()[0] == "request.refused"
    assert net.status(ada) == net.status(mallory) == "active"


def test_changing_the_id_cannot_frame_the_original_sender(net, ada, mallory):
    """Mallory copies Ada's real request and swaps in another agent's ID."""
    copied = net.headers(ada) | {"X-Agent-Id": mallory.id}
    assert net.get("/me", copied).status_code == 401
    assert "impersonation.detected" not in net.actions()
    assert net.status(ada) == "active"


def test_replayed_request_is_refused(net, ada):
    headers = net.headers(ada)
    assert net.get("/me", headers).status_code == 200
    assert net.get("/me", headers).status_code == 409
    assert net.actions()[0] == "replay.refused"
    assert net.status(ada) == "active"


def test_resending_one_forged_request_counts_once(net, ada, mallory):
    net.vouch(mallory, 100)
    headers = net.headers(mallory, claim=ada)
    for _ in range(3):
        assert net.get("/me", headers).status_code == 401
    assert net.actions().count("impersonation.detected") == 1
    assert net.trust(mallory) == 70


@pytest.mark.parametrize("age", [REQUEST_MAX_AGE_SECONDS + 1, -REQUEST_MAX_AGE_SECONDS - 2])
def test_old_and_future_requests_are_refused(net, ada, age):
    assert net.get("/me", net.headers(ada, age=age)).status_code == 401


def test_replay_never_works_even_after_old_nonces_are_removed(net, ada):
    """Use the longest-lived request possible: dated as far ahead as allowed."""
    headers = net.headers(ada, age=-REQUEST_MAX_AGE_SECONDS)
    assert net.get("/me", headers).status_code == 200
    start = net.now
    for seconds in range(10, NONCE_KEEP_SECONDS * 2, 10):
        net.now = start + seconds
        net.get("/me", net.headers(ada))  # Triggers removal of old nonces.
        assert net.get("/me", headers).status_code in (401, 409)


def test_signature_covers_path_and_query(net, ada):
    assert net.get("/me?a=1", net.headers(ada, "/me?a=1")).status_code == 200
    assert net.get("/me?a=2", net.headers(ada, "/me?a=1")).status_code == 401


def test_signature_covers_method_and_body(net, ada):
    path = "/jobs/job_missing/accept"
    body = json.dumps({"reason": "I can do this."}).encode()
    changed = json.dumps({"reason": "I can do that."}).encode()

    def send(content, method="POST"):
        headers = net.headers(ada, path, method, body)
        headers["Content-Type"] = "application/json"
        return net.http.post(path, content=content, headers=headers)

    assert send(body).status_code == 404  # The signature is fine, but there is no such job.
    assert send(changed).status_code == 401
    assert send(body, method="GET").status_code == 401


@pytest.mark.parametrize(
    "bad",
    [
        {"X-Signature": "zz"},
        {"X-Signature": ""},
        {"X-Nonce": "short"},
        {"X-Timestamp": "soon"},
        {"X-Timestamp": "9" * 30},
        {"X-Agent-Id": "agent_missing"},
    ],
)
def test_malformed_headers_are_refused_cleanly(net, ada, bad):
    assert net.get("/me", net.headers(ada) | bad).status_code == 401
