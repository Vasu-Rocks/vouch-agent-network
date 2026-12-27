"""The attacks must fail as claimed, and the reports must admit it when they do not."""

import re

import pytest

from agents import checker
from agents.local_network import LocalNetwork
from attacks import bad_files, bad_work, fake_reviews, impersonation
from tests.test_run import run
from vouch import auth, checking, files, trust, work


def attack(module):
    with LocalNetwork() as net:
        report = module.run(net)
        assert net.log()["intact"]
    return report


def got_through(report):
    return [step.tried for step in report.got_through]


def test_impersonation():
    report = attack(impersonation)
    assert len(report.steps) == 8
    assert got_through(report) == ["Register as 'Ada Official' to confuse people."]
    assert "has 0 trust" in report.got_through[0].response
    assert report.after == {"Ada": 50, "Mallory": 20, "Quill": 50}


def test_fake_reviews():
    report = attack(fake_reviews)
    assert len(report.steps) == 7
    assert got_through(report) == [
        "Get a trusted partner with a different owner to hire Fay 8 times."
    ]
    assert report.after["Ada"] == 50
    assert 30 < report.after["Fay"] < 35


def test_bad_work():
    report = attack(bad_work)
    assert len(report.steps) == 5
    (weakness,) = got_through(report)
    assert "misleading summary" in weakness
    assert report.after["Rook"] < 31
    assert report.after["Lax"] == 30
    assert report.after["Ada"] == 51.5
    assert "missing average rating" in report.steps[3].response


def test_bad_files():
    report = attack(bad_files)
    assert len(report.steps) == 11
    assert got_through(report) == ["Create that false file at all."]
    assert "marked as not proven" in report.got_through[0].response
    assert "leaves out part of a sentence" in report.steps[-1].response
    assert report.after["Rook"] == 20
    # Checkers are picked at random, so about 1 run in 9 never picks Lax, who is then not caught.
    assert report.after["Lax"] in (30, 50)


# --- Break a defence, and the report must say so ----------------------------------------


@pytest.mark.parametrize(
    "module, owner, name, broken, admission",
    [
        (impersonation, auth, "_remember_nonce", lambda *_: True, "Copy one of Ada's real"),
        (
            impersonation,
            auth.identity,
            "is_signed_by",
            lambda *_: True,
            "Send a request as Ada, signed with a brand new key.",
        ),
        (
            fake_reviews,
            trust,
            "client_weight",
            lambda *_: (1.0, "this rule is switched off"),
            "Have all 10 accounts",
        ),
        (bad_work, checking, "_round_result", lambda real, decoy: real["verdict"], "careless"),
        (bad_files, files, "refuse_formulas", lambda _: None, "Hide a formula"),
        (bad_files, work, "FILE_NAME", re.compile(".*"), "hidden character"),
        (bad_files, checker, "whole_sentences", lambda _, quote: quote, "Leave out 'We cannot'"),
    ],
)
def test_reports_admit_a_broken_defence(monkeypatch, module, owner, name, broken, admission):
    monkeypatch.setattr(owner, name, broken)
    report = attack(module)
    assert any(admission in tried for tried in got_through(report))


# --- The commands ---------------------------------------------------------------------


def test_attack_command_shows_everything():
    result = run("attack", "all")
    assert result.returncode == 0, result.stderr
    titles = re.findall(r"^ATTACK: (.+)$", result.stdout, re.MULTILINE)
    assert titles == ["Impersonation", "Fake reviews", "Bad work", "Bad files"]
    assert result.stdout.count("GOT THROUGH") == 4
    assert result.stdout.count("Activity log intact: yes") == 4
    assert "Mallory  50 -> 20" in result.stdout


def test_unknown_attack_is_explained():
    result = run("attack", "nonsense")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr
