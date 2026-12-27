"""Refusals must say what is wrong, in words, without repeating what was sent."""

import pytest

GOOD = {"skill": "task.plan", "title": "A task", "files": [], "value": 5, "instructions": "Go"}


@pytest.mark.parametrize(
    "change, message",
    [
        ({"title": "ab"}, "The task name is too short. It needs at least 3 characters"),
        ({"instructions": "x" * 8001}, "The task is too long. The limit is 8,000 characters"),
        ({"value": 0}, "The value must be at least 1"),
        ({"value": None}, "The value is wrong. Input should be a valid integer"),
        ({"files": ["a"] * 6}, "The files can have at most 5"),
        ({"skill": "nonsense"}, "The skill must be 'table.analyze', "),
        ({"secret": 1}, "The secret is not something this request can include"),
        ({"title": "ab", "value": 0}, "characters. There is 1 more to fix"),
    ],
)
def test_task_problems_are_explained(net, change, message):
    response = net.operator("/jobs", **(GOOD | change))
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert "xxx" not in response.json()["detail"]


def test_file_names_are_explained(net):
    detail = net.add_file("Hello.", "../a.exe").json()["detail"]
    assert detail.startswith("A file name must end in .csv, .txt or .md")


def test_missing_and_broken_requests(net):
    headers = {"X-Operator-Token": "wrong", "Content-Type": "application/json"}
    assert net.http.post("/owners", json={}).json()["detail"].startswith("The name is missing")
    broken = net.http.post("/owners", content="{", headers=headers)
    assert broken.json()["detail"] == "The request is not valid JSON"
