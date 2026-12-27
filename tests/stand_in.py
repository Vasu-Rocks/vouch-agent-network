"""A stand-in for the Claude API, so that tests send nothing and cost nothing.

It uses the real SDK and returns real response shapes. It proves that our code handles
replies correctly. It does not prove how well Claude itself does the job.
"""

import json

import anthropic
import httpx2

from agents import ai, ai_checker, ai_files, ai_lead, ai_reader

WHO = {
    ai_lead.PLAN + ai.SAFETY: "plan",
    ai_lead.WRITE + ai.SAFETY: "write",
    ai_reader.READ + ai.SAFETY: "read",
    ai_checker.JUDGE + ai.SAFETY: "judge",
    ai_lead.ANSWER + ai.SAFETY: "answer",
    ai_files.CHANGE + ai.SAFETY: "change",
    ai_checker.JUDGE_WITHOUT_PROOF + ai.SAFETY: "opinion",
}

PRODUCTS = {
    "file": "reviews.csv",
    "measure": "average",
    "column": "rating",
    "for_each": "product",
    "where": [],
}
GOOD = {
    "plan": {
        "possible": True,
        "reason": "",
        "needs_files": True,
        "create": [],
        "remove": [],
        "calculations": [PRODUCTS],
        "lookups": [{"file": "returns_policy.md", "question": "What is offered for noisy items?"}],
    },
    "read": {
        "findings": [
            {
                "statement": "Items can be returned within 30 days for a full refund.",
                "quote": "return any item within 30 days of delivery for a full refund",
            },
            {
                "statement": "Noisy or faulty items are collected for free.",
                "quote": "If an item is faulty, noisy beyond its stated level or damaged on "
                "arrival, we collect it for free.",
            },
        ],
        "missing": "",
    },
    "write": {
        "lines": [
            {
                "text": "Customers are least happy with Breeze Fan, which averages 2.98.",
                "evidence": ["c1", "c2", "c3", "c4"],
            },
            {
                "text": "They can return it within 30 days, and collection is free if it is "
                "too noisy.",
                "evidence": ["q1", "q2"],
            },
            {"text": "Mentioning this on the product page may help.", "evidence": []},
        ],
        "missing": "how many customers returned an item",
    },
    "judge": {"problems": [], "answers_task": True},
    "answer": {"text": "1, 2, 3, 4, 5, 6, 7, 8, 9, 10"},
    "change": {
        "new_files": [{"name": "summary.md", "content": "Breeze Fan averages 2.98."}],
        "remove": [],
        "problem": "",
    },
    "opinion": {"reason": "It does what was asked.", "does_the_task": True},
}


def reply(content, stop_reason="end_turn"):
    text = content if isinstance(content, str) else json.dumps(content)
    body = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": ai.MODEL,
        "content": [
            {"type": "thinking", "thinking": "", "signature": "x"},
            {"type": "text", "text": text},
        ],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    return httpx2.Response(200, json=body)


def failure(status, kind="api_error"):
    error = {"type": "error", "error": {"type": kind, "message": "Test."}}
    return httpx2.Response(status, json=error)


class StandIn:
    """Answers each kind of request with GOOD, unless a test gives something else."""

    def __init__(self, **replies):
        self.replies = GOOD | replies
        self.requests = []  # (who asked, request body)
        transport = httpx2.MockTransport(self._respond)
        client = anthropic.DefaultHttpxClient(transport=transport)
        self.ai = ai.Claude(anthropic.Anthropic(api_key="test", max_retries=0, http_client=client))

    def _respond(self, request):
        body = json.loads(request.content)
        who = WHO[body["system"]]
        self.requests.append((who, body))
        answer = self.replies[who]
        if callable(answer):
            answer = answer(body["messages"][0]["content"])
        return answer if isinstance(answer, httpx2.Response) else reply(answer)

    def asked(self, who):
        return [body["messages"][0]["content"] for name, body in self.requests if name == who]
