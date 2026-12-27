"""Files come from outside, so they can be broken, huge or hostile."""

import pytest

from tests.conftest import OPERATOR_TOKEN
from vouch import tables
from vouch.tables import BadFile, read_table

GOOD = "city,people\nLeeds,5\nYork,3\n"


def test_a_file_is_described_but_its_contents_stay_private(net, team):
    file = net.add_file("\ufeffcity,people,since\r\nLeeds,5,2020-01-31\r\n\r\n").json()
    assert file.pop("groups") == {}
    assert file["rows"] == 1
    assert file["kinds"] == {"city": "text", "people": "number", "since": "date"}
    job = net.operator("/jobs", skill="table.analyze", title="Count", files=[file["id"]], value=5)
    assert job.json()["files"] == [file]
    assert "Leeds" not in net.http.get("/jobs").text + net.http.get("/events").text


def test_groups_are_told_only_to_whoever_added_the_file(net, team):
    many = "".join(f"\n{shop},{i},{'x' * 201 if i % 2 else 'y'}" for i, shop in enumerate(["B", "A", ""] * 4))
    file = net.add_file("shop,n,long" + many).json()
    assert file["groups"] == {"shop": ["A", "B"]}  # n has too many, and long is too long.
    task = {"skill": "table.analyze", "title": "Task", "files": [file["id"]], "value": 5}
    assert "groups" not in net.operator("/jobs", **task).json()["files"][0]


@pytest.mark.parametrize(
    "content, reason",
    [
        ("", "is empty"),
        ("city,people\n", "has no rows"),
        ("city,\nLeeds,5\n", "a column without a name"),
        ("city,city\nLeeds,5\n", "two columns with the same name"),
        ("city,people\nLeeds\n", "line 2: expected 2 columns but found 1"),
        ("city,people\nLeeds,5,6\n", "line 2: expected 2 columns but found 3"),
        ('city,people\n"Leeds,5\n', "line 2"),
        ("city\0,people\nLeeds,5\n", "is not a text file"),
        ("c" * 101 + "\n1\n", "column name longer"),
        (",".join(f"c{i}" for i in range(51)) + "\n", "too many columns"),
    ],
)
def test_a_broken_file_is_refused_with_a_reason(net, content, reason):
    response = net.add_file(content)
    assert response.status_code == 422
    assert reason in response.json()["detail"]


def test_size_limits(monkeypatch):
    monkeypatch.setattr(tables, "MAX_ROWS", 2)
    assert len(read_table("a.csv", "n\n1\n2\n").rows) == 2
    with pytest.raises(BadFile, match="too many rows"):
        read_table("a.csv", "n\n1\n2\n3\n")
    monkeypatch.setattr(tables, "MAX_CHARACTERS", 5)
    with pytest.raises(BadFile, match="too large"):
        read_table("a.csv", "n\n1\n2\n")


@pytest.mark.parametrize(
    "cells, kind",
    [
        (["1", "", "-2.5", "1,000"], "number"),
        (["1", "2 kg"], "text"),
        (["1,00"], "text"),
        (["1e5"], "text"),
        (["\u0663"], "text"),  # An Arabic digit, which SQL and Python read differently.
        (["447700900123"], "text"),  # A phone number.
        (["2026-02-28", ""], "date"),
        (["2026-13-01"], "text"),
        (["", ""], "text"),
    ],
)
def test_kinds_of_column(cells, kind):
    rows = "\n".join(f'x,"{cell}"' for cell in cells)
    assert read_table("a.csv", f"x,c\n{rows}\n").kinds["c"] == kind


@pytest.mark.parametrize("name", ["../a.csv", "a\\b.csv", "a.exe", ".csv", "a.csv\n", "a" * 97 + ".csv"])
def test_bad_file_names_are_refused(net, name):
    assert net.add_file(GOOD, name).status_code == 422


def test_agents_cannot_use_or_read_each_others_files(net, team):
    rival = net.agent("Rival", trust=50, skills=["task.lead"], permissions=["job.hire", "job.work"])
    stolen = team.try_hire(client=rival, files=[net.file(team.quill)])
    assert stolen.status_code == 404
    operators = net.add_file(GOOD).json()["id"]
    assert team.try_hire(files=[operators]).status_code == 404

    job_id = team.accepted()
    assert net.act(team.ada, f"/jobs/{job_id}/data").status_code == 200
    for outsider in (team.quill, team.ben, team.vera, rival):
        assert net.act(outsider, f"/jobs/{job_id}/data").status_code == 403


def test_a_lead_can_share_only_its_own_tasks_files(net, team):
    mine, other = (net.add_file(GOOD, name).json()["id"] for name in ("a.csv", "b.csv"))
    task = net.operator("/jobs", skill="task.lead", title="Task", files=[mine], value=15).json()
    assert team.do(team.quill, task["id"], "accept").status_code == 200
    assert team.try_hire(files=[mine]).status_code == 404  # The parent job is not named.
    assert team.try_hire(files=[other], parent_id=task["id"]).status_code == 404
    assert team.try_hire(files=[mine], parent_id=task["id"]).status_code == 201


def test_limits_on_agents_adding_files(net, team):
    body = {"name": "a.csv", "content": GOOD}
    assert net.act(team.ada, "/files", body).status_code == 403  # Ada may not hire.
    answers = [net.act(team.quill, "/files", body).status_code for _ in range(6)]
    assert answers == [201] * 5 + [409]
    net.operator(f"/agents/{team.quill.id}/pause")
    assert net.act(team.quill, "/files", body).status_code == 423


def test_only_the_operator_can_use_the_operator_route(net):
    body = {"name": "a.csv", "content": GOOD}
    assert net.http.post("/operator/files", json=body).status_code == 401
    headers = {"X-Operator-Token": OPERATOR_TOKEN + "x"}
    assert net.http.post("/operator/files", json=body, headers=headers).status_code == 401


@pytest.mark.parametrize(
    "question, reason",
    [
        ({"file": "b.csv", "measure": "count"}, "no file called 'b.csv'"),
        ({"file": "a.csv", "measure": "sum", "column": "age"}, "no column called 'age'"),
        ({"file": "a.csv", "measure": "sum", "column": "city"}, "does not contain only numbers"),
        (
            {
                "file": "a.csv",
                "measure": "count",
                "where": [{"column": "city", "test": "at least", "values": ["5"]}],
            },
            "cannot compare",
        ),
        (
            {
                "file": "a.csv",
                "measure": "count",
                "where": [{"column": "people", "test": "at most", "values": ["1", "2"]}],
            },
            "exactly one value",
        ),
    ],
)
def test_questions_that_cannot_be_answered_are_refused(net, team, question, reason):
    files = [net.add_file(GOOD, "a.csv").json()["id"]]
    task = {"skill": "table.analyze", "title": "Task", "files": files, "value": 5}
    response = net.operator("/jobs", questions=[question], **task)
    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert net.http.get("/jobs").json() == []


@pytest.mark.parametrize("measure, column", [("count", "people"), ("sum", None), ("median", "people")])
def test_impossible_questions_are_refused(net, team, measure, column):
    files = [net.add_file(GOOD, "a.csv").json()["id"]]
    questions = [{"file": "a.csv", "measure": measure, "column": column}]
    task = {"skill": "table.analyze", "title": "Task", "files": files, "value": 5}
    assert net.operator("/jobs", questions=questions, **task).status_code == 422


def test_two_files_with_one_name_are_refused(net, team):
    files = [net.add_file(GOOD).json()["id"] for _ in range(2)]
    response = net.operator("/jobs", skill="table.analyze", title="Task", files=files, value=5)
    assert response.status_code == 422
