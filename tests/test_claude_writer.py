"""Uses the real Claude SDK with a stand-in for the API. Nothing is sent or billed."""

import json
import os

import anthropic
import httpx2
import pytest

from agents.analyst import Analyst, analyse
from agents.checker import Checker, find_mistakes
from agents.claude_writer import MODEL, ClaudeUnavailable, ClaudeWriter, ask_claude
from agents.client import Owner
from agents.local_network import run_until_quiet
from agents.writer import Writer

GOOD = "Of 200 reviews, 55 gave a low rating. The average is 3.43. [c1, c2, c3]\n\nLook at noise first."
INVENTED = "Of 200 reviews, 27.5% gave a low rating. The average is 3.43. [c1, c2, c3]"


def reply(text, stop_reason="end_turn"):
    return httpx2.Response(
        200,
        json={
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": MODEL,
            "content": [
                {"type": "thinking", "thinking": "", "signature": "x"},
                {"type": "text", "text": text},
            ],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        },
    )


def failure(status, kind):
    error = {"type": "error", "error": {"type": kind, "message": "Test."}}
    return httpx2.Response(status, json=error)


def fake_client(respond, **options):
    transport = httpx2.MockTransport(respond)
    return anthropic.Anthropic(
        max_retries=0, http_client=anthropic.DefaultHttpxClient(transport=transport), **options
    )


def answering(response):
    return fake_client(lambda request: response, api_key="test")


@pytest.fixture
def claims(reviews, questions):
    return analyse(reviews, questions)["claims"]


def test_claude_gets_only_the_checked_facts(claims):
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return reply(GOOD)

    assert ask_claude("What do customers think?", claims, fake_client(respond, api_key="test")) == GOOD
    (request,) = sent
    assert request["model"] == MODEL
    message = request["messages"][0]["content"]
    assert "Task: What do customers think?\n\nFacts:\n- c1: reviews.csv, number of rows: 200" in message
    assert "- c5: reviews.csv, average rating where product is Breeze Fan: 2.98" in message
    assert message.count("\n- ") == len(claims)


@pytest.mark.parametrize(
    "response, reason",
    [
        (reply(INVENTED), "number 27.5 in the text does not match"),
        (reply("There are 200 reviews."), "number 200 in the text does not match"),
        (reply("Many reviews. [c99]"), "cites c99"),
        (reply(""), "empty"),
        (reply("word " * 1000), "too long"),
        (reply("Of 200", "max_tokens"), "stopped early"),
        (reply("", "refusal"), "stopped early"),
        (failure(401, "authentication_error"), "refused"),
        (failure(429, "rate_limit_error"), "rate limit"),
        (failure(400, "invalid_request_error"), "error 400"),
        (failure(529, "overloaded_error"), "error 529"),
    ],
)
def test_every_problem_has_a_clear_reason(claims, response, reason):
    with pytest.raises(ClaudeUnavailable, match=reason):
        ask_claude("What do customers think?", claims, answering(response))


def test_no_connection_has_a_clear_reason(claims):
    def no_connection(request):
        raise httpx2.ConnectError("Offline")

    with pytest.raises(ClaudeUnavailable, match="could not be reached"):
        ask_claude("What do customers think?", claims, fake_client(no_connection, api_key="test"))


@pytest.mark.parametrize("broken, reason", [(False, "no Claude API key"), (True, "missing or has")])
def test_no_sign_in_has_a_clear_reason(claims, monkeypatch, tmp_path, broken, reason):
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(name)
    for name in ("HOME", "USERPROFILE", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path))  # Hides any real sign-in.
    if broken:
        monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "missing"))
    # If a sign-in were found after all, this address would stop any real request.
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    with pytest.raises(ClaudeUnavailable, match=reason):
        ask_claude("What do customers think?", claims)


# --- On the network -----------------------------------------------------------------


def finish_brief(net, cast, response, kind=ClaudeWriter):
    quill = kind("Quill", Owner("Inkwell", net.http), net.http, client=answering(response))
    net.vouch(quill, 50)
    checkers = [cast.add(Checker, "Vera"), cast.add(Checker, "Omar")]
    job_id = cast.ask()
    run_until_quiet([quill, cast.add(Analyst, "Ada"), *checkers])
    submitted = [
        event["reason"]
        for event in net.log()["events"]
        if event["action"] == "job.submitted" and event["subject"] == job_id
    ]
    return cast.job(job_id), submitted[0], net.trust(quill)


def test_claudes_brief_is_checked_and_accepted(net, cast):
    job, reason, trust = finish_brief(net, cast, reply(GOOD))
    assert job["state"] == "verified"
    assert job["result"]["text"] == GOOD
    assert reason == f"Claude ({MODEL}) wrote the words, using 11 checked claims."
    assert trust == 53


@pytest.mark.parametrize(
    "response", [reply(INVENTED), failure(500, "api_error"), reply("", "refusal")]
)
def test_quill_still_delivers_when_claude_does_not(net, cast, response):
    job, reason, _ = finish_brief(net, cast, response)
    assert job["state"] == "verified"
    assert "The number of rows is 200." in job["result"]["text"]
    assert reason.startswith("I used my own template, because ")


def test_network_rejects_an_invented_number_if_quill_does_not_proofread(net, cast):
    """The network must not depend on Quill being careful."""

    class CarelessWriter(Writer):
        def __init__(self, *args, client):
            super().__init__(*args)

        def compose(self, job, claims):
            return INVENTED, "I did not proofread this."

    job, _, trust = finish_brief(net, cast, reply(INVENTED), CarelessWriter)
    assert job["state"] == "failed"
    assert trust == 20


def test_checker_accepts_the_example(reviews, questions, claims):
    assert find_mistakes(reviews, {"text": GOOD, "claims": claims}, questions) == {}
