import copy
import json
from random import Random

import pytest

from agents.analyst import Analyst, analyse, measure
from agents.checker import Checker, Recalculator, find_mistakes
from agents.definitions import default_questions, question
from agents.local_network import run_agents, run_until_quiet
from agents.writer import Writer, write_answer
from vouch.checking import Verdict
from vouch.decoys import make_decoy
from vouch.tables import read_table
from vouch.work import MAX_CLAIMS, MAX_QUOTES, Work


def table(content, name="t.csv"):
    return read_table(name, content).as_dict()


SMALL = """\
day,product,rating,change,text
2026-01-05,Lamp,1,-2.5,It BROKE at once.
2026-02-01,Lamp,4,,The courier was kind.
2026-02-28,Fan,2,"1,000",STRASSE and \u0130zmir
2026-03-01,,5,0.5,Lovely.
"""


# --- Getting the numbers right -----------------------------------------------------


@pytest.mark.parametrize(
    "measured, column, where, answer",
    [
        ("count", None, [], 4),
        ("average", "rating", [], 3),
        ("average", "rating", [("product", "is", ["Lamp"])], 2.5),
        ("average", "change", [], 332.67),  # The blank cell is left out.
        ("average", "change", [("product", "is", ["Lamp"])], -2.5),
        ("sum", "change", [], 998),
        ("smallest", "change", [], -2.5),
        ("largest", "change", [], 1000),
        ("count", None, [("product", "is", ["Lamp", "Fan"])], 3),
        ("count", None, [("product", "is not", ["Lamp"])], 2),  # Includes the blank one.
        ("count", None, [("product", "is", ["lamp"])], 0),
        ("count", None, [("rating", "is", ["4.0"])], 1),
        ("count", None, [("rating", "is not", ["4", "none"])], 3),
        ("count", None, [("change", "is not", ["0.5"])], 3),
        ("count", None, [("rating", "at most", ["2"])], 2),
        ("count", None, [("change", "at most", ["5"])], 2),
        ("count", None, [("change", "at least", ["1,000"])], 1),
        ("count", None, [("day", "at least", ["2026-02-28"])], 2),
        ("count", None, [("day", "at most", ["2026-02-01"])], 2),
        ("count", None, [("text", "contains", ["broke", "courier"])], 2),
        ("count", None, [("text", "contains", ["stra\u00dfe"])], 1),
        ("count", None, [("text", "contains", ["%"])], 0),
        ("count", None, [("rating", "at most", ["2"]), ("product", "is", ["Fan"])], 1),
        ("sum", "rating", [("product", "is", ["None"])], 0),
        ("average", "rating", [("product", "is", ["None"])], None),
        ("largest", "rating", [("product", "is", ["None"])], None),
    ],
)
def test_both_methods_match_answers_worked_out_by_hand(measured, column, where, answer):
    data = table(SMALL)
    q = question("t.csv", measured, column, *where)
    assert measure(data, q) == answer
    recalculator = Recalculator([data])
    assert recalculator.answer(q) == answer
    recalculator.close()


def random_table(random):
    lines = ["a,b,group,day,word"]
    for _ in range(random.choice([1, 7, 8, 16, 40, 200])):
        a = random.choice(["", str(random.randint(-5, 5)), f"{random.uniform(-1e9, 1e9):.6f}"])
        b = random.choice(["", str(random.randint(-9, 9) / 8)])
        day = f"2026-0{random.randint(1, 9)}-1{random.randint(0, 9)}"
        word = random.choice(["Caf\u00c9", "caf\u00e9 noir", "", "x_y", "100%"])
        lines.append(f"{a},{b},{random.choice(['Red', 'Blue', ''])},{day},{word}")
    return table("\n".join(lines))


def test_analyst_and_checker_agree_on_random_tables():
    """Includes halves, negative numbers, blanks, long decimals and accents."""
    for seed in range(150):
        random = Random(seed)
        data = random_table(random)
        conditions = [
            ("group", random.choice(["is", "is not"]), ["Red", "Green"]),
            ("word", "contains", [random.choice(["CAF\u00c9", "_", "%"])]),
            ("day", random.choice(["at least", "at most"]), ["2026-05-15"]),
        ]
        numbers = [c for c in ("a", "b") if data["kinds"][c] == "number"]
        conditions += [(c, random.choice(["at least", "at most", "is"]), ["0"]) for c in numbers]
        asked = [question("t.csv", "count", None, *random.sample(conditions, 2))]
        asked += [
            question("t.csv", m, c, *random.sample(conditions, random.randint(0, 2)))
            for m in ("sum", "average", "smallest", "largest")
            for c in numbers
        ]
        assert find_mistakes([data], analyse([data], asked), asked) == {}
        assert find_mistakes([data], analyse([data])) == {}


def test_default_questions_suit_the_table(reviews):
    asked = default_questions(reviews)
    assert len(asked) == 8
    assert {q["column"] for q in asked} == {None, "rating"}
    assert [q["where"][0]["values"] for q in asked[4:]] == [
        ["Aero Kettle"],
        ["Breeze Fan"],
        ["Luma Lamp"],
        ["Nook Speaker"],
    ]
    wide = table("order id,p,q,r,s,kind\n" + "\n".join(f"{i},1,2,3,4,k{i % 6}" for i in range(12)))
    asked = default_questions([wide])
    assert len(asked) == 12
    assert "order id" not in {q["column"] for q in asked}


def test_answer_uses_only_supported_numbers(reviews, questions):
    claims = analyse(reviews, questions)["claims"]
    text = write_answer(claims, questions)
    assert find_mistakes(reviews, {"text": text, "claims": claims}, questions) == {}
    assert "highest for Aero Kettle (3.75) and lowest for Breeze Fan (2.98)" in text


def test_numbers_in_names_are_not_mistakes():
    data = table("Model 3 sales,year\n5,FY2024\n7,FY2025\n9,FY2025\n")
    work = analyse([data])
    text = write_answer(work["claims"], [])
    assert "FY2025 (8)" in text
    assert find_mistakes([data], {**work, "text": text}) == {}


def test_strange_names_cannot_break_citations():
    """Names from outside files can hold line breaks, numbers and fake citations."""
    data = table('"sales\n[c7]",shop\n5,"A\n12 [c9]"\n7,"A\n12 [c9]"\n9,B [c1]\n')
    work = analyse([data])
    text = write_answer(work["claims"], [])
    assert len(text.splitlines()) == 6
    assert all(line.endswith("]") for line in text.splitlines()[1:])
    assert find_mistakes([data], work) == {}
    assert find_mistakes([data], {**work, "text": text}) == {}


@pytest.mark.parametrize("kind", ["analysis", "answer"])
def test_checker_always_finds_the_planted_mistake(reviews, questions, kind):
    work = analyse(reviews, questions)
    if kind == "answer":
        work["text"] = write_answer(work["claims"], questions)
    for seed in range(100):
        decoy, planted = make_decoy(Work.model_validate(work), Random(seed))
        wrong = find_mistakes(reviews, json.loads(decoy.model_dump_json()), questions)
        assert list(wrong) == [planted]


@pytest.mark.parametrize(
    "change, blamed",
    [
        (lambda w: w["claims"][0].update(value=201), "c1"),
        (lambda w: w["claims"][0].update(file="other.csv"), "c1"),
        (lambda w: w["claims"][1].update(column="happiness"), "c2"),
        (lambda w: w["claims"][1].update(column="product"), "c2"),
        (lambda w: w["claims"][3]["where"][0].update(values=["Unknown"]), "c4"),
        (lambda w: w["claims"][2]["where"][0].update(values=["low"]), "c3"),
        (lambda w: w.update(text=w["text"] + " Sales will rise 40%."), "text"),
        (lambda w: w["claims"].pop(), "text"),
        (lambda w: w.update(text="There are 200 reviews."), "text"),  # Nothing is cited.
        (lambda w: w.update(text="There are 200 reviews. [c2]"), "text"),  # c2 is the average.
        (lambda w: w.update(text="There are many reviews. [c99]"), "text"),
    ],
)
def test_checker_finds_each_kind_of_bad_work(reviews, questions, change, blamed):
    work = copy.deepcopy(analyse(reviews, questions))
    change(work)
    assert blamed in find_mistakes(reviews, work, questions)


def test_one_true_but_useless_claim_is_not_enough(reviews):
    work = analyse(reviews, [question("reviews.csv", "count")])
    assert find_mistakes(reviews, work)["text"].startswith("missing average rating")


# --- Working together --------------------------------------------------------------


class BadAnalyst(Analyst):
    def do_work(self, tables, questions):
        work = super().do_work(tables, questions)
        work["claims"][0]["value"] += 50
        return work


def test_three_agents_finish_the_task(net, cast):
    quill, ada, vera = (
        cast.add(Writer, "Quill"),
        cast.add(Analyst, "Ada"),
        cast.add(Checker, "Vera"),
    )
    job_id = cast.ask()
    run_until_quiet([quill, ada, vera])

    task = cast.job(job_id)
    assert task["state"] == "verified"
    (analysis,) = cast.analyses()
    assert analysis["client"]["name"] == "Quill"
    assert analysis["worker"]["name"] == "Ada"
    assert analysis["parent_id"] == job_id
    assert analysis["review"]["stars"] == 5
    assert (net.trust(quill), net.trust(ada), net.trust(vera)) == (53, 51.5, 50)
    assert net.log()["intact"]


def test_quill_replaces_an_analyst_whose_work_fails(net, cast):
    quill, rook, ada = (
        cast.add(Writer, "Quill"),
        cast.add(BadAnalyst, "Rook", trust=60),
        cast.add(Analyst, "Ada"),
    )
    checkers = [cast.add(Checker, "Vera"), cast.add(Checker, "Omar")]
    job_id = cast.ask()
    run_until_quiet([quill, rook, ada, *checkers])

    second, first = cast.analyses()
    assert (first["worker"]["name"], first["state"]) == ("Rook", "failed")
    assert (second["worker"]["name"], second["state"]) == ("Ada", "verified")
    assert second["retry_of"] == first["id"]
    assert cast.job(job_id)["state"] == "verified"
    assert net.trust(rook) == 40


def test_quill_gives_up_after_three_failures(net, cast):
    quill = cast.add(Writer, "Quill")
    bad = [cast.add(BadAnalyst, name, trust=90) for name in ("Rook", "Crow", "Jay", "Daw")]
    checkers = [cast.add(Checker, "Vera"), cast.add(Checker, "Omar")]
    job_id = cast.ask()
    run_until_quiet([quill, *bad, *checkers])
    assert [job["state"] for job in cast.analyses()] == ["failed"] * 3
    assert cast.job(job_id)["state"] == "accepted"  # A person can now cancel it.


def test_quill_declines_when_there_is_no_analyst(net, cast):
    quill = cast.add(Writer, "Quill")
    job_id = cast.ask()
    run_until_quiet([quill])
    assert cast.job(job_id)["state"] == "cancelled"


@pytest.mark.parametrize("ada_turns", [0, 1])  # Offered to Ada, or already being checked.
def test_cancelling_a_job_also_cancels_its_parts(net, cast, ada_turns):
    quill, ada, vera = (
        cast.add(Writer, "Quill"),
        cast.add(Analyst, "Ada"),
        cast.add(Checker, "Vera"),
    )
    job_id = cast.ask()
    run_agents([quill])
    run_agents([quill])
    run_agents([ada] * ada_turns)
    net.operator(f"/jobs/{job_id}/cancel")
    run_until_quiet([quill, ada, vera])
    assert [job["state"] for job in net.http.get("/jobs").json()] == ["cancelled"] * 2
    assert net.trust(ada) == 50


def test_quill_searches_once_if_every_analyst_disappears(net, cast):
    quill, ada = cast.add(Writer, "Quill"), cast.add(Analyst, "Ada")
    cast.ask()
    run_agents([quill])  # Quill accepts.
    net.operator(f"/agents/{ada.id}/pause")
    run_agents([quill])
    events = len(net.log()["events"])
    for _ in range(5):
        assert run_agents([quill]) is False
    assert len(net.log()["events"]) == events


def test_agents_wait_while_stopped_and_then_carry_on(net, cast):
    team = [cast.add(Writer, "Quill"), cast.add(Analyst, "Ada"), cast.add(Checker, "Vera")]
    job_id = cast.ask()
    run_agents(team[:1])
    net.operator("/network/stop")
    events = len(net.log()["events"])
    assert run_agents(team) is False
    assert len(net.log()["events"]) == events
    net.operator("/network/resume")
    run_until_quiet(team)
    assert cast.job(job_id)["state"] == "verified"


SALES = "month,shop,sales\n2026-10-01,Leeds,120.5\n2026-10-01,York,80\n2026-11-01,Leeds,60\n"
STAFF = "name,team\nAna,Blue\nBo,Blue\nCy,Red\n"


def test_each_file_becomes_a_part_and_the_answer_combines_them(net, cast):
    team = [cast.add(Writer, "Quill"), cast.add(Analyst, "Ada"), cast.add(Checker, "Vera")]
    job_id = cast.ask({"sales.csv": SALES, "staff.csv": STAFF})
    run_until_quiet(team)
    assert [job["files"][0]["name"] for job in cast.analyses()] == ["staff.csv", "sales.csv"]
    task = cast.job(job_id)
    assert task["state"] == "verified"
    text = task["result"]["text"]
    assert "From sales.csv:" in text and "From staff.csv:" in text
    assert "highest for Leeds (90.25) and lowest for York (80)" in text


def test_only_files_that_are_asked_about_are_used(net, cast):
    team = [cast.add(Writer, "Quill"), cast.add(Analyst, "Ada"), cast.add(Checker, "Vera")]
    asked = [question("sales.csv", "sum", "sales", ("shop", "is", ["Leeds"]))]
    job_id = cast.ask({"sales.csv": SALES, "staff.csv": STAFF}, asked)
    run_until_quiet(team)
    assert len(cast.analyses()) == 1
    assert cast.job(job_id)["result"]["claims"][0]["value"] == 180.5


def test_one_bad_part_does_not_repeat_the_good_one(net, cast):
    """Rook does the first file badly and is replaced. The other file is done once."""
    quill = cast.add(Writer, "Quill")
    rook, ada = cast.add(BadAnalyst, "Rook", trust=60), cast.add(Analyst, "Ada")
    checkers = [cast.add(Checker, "Vera"), cast.add(Checker, "Omar")]
    job_id = cast.ask({"sales.csv": SALES, "staff.csv": STAFF})
    run_agents([quill])
    run_agents([quill])
    run_until_quiet([rook, *checkers])
    run_until_quiet([quill, rook, ada, *checkers])
    done = [(j["files"][0]["name"], j["state"]) for j in reversed(cast.analyses())]
    assert sorted(done) == [
        ("sales.csv", "failed"),
        ("sales.csv", "verified"),
        ("staff.csv", "verified"),
    ]
    assert cast.job(job_id)["state"] == "verified"


def test_a_question_without_data_is_said_openly(net, cast):
    team = [cast.add(Writer, "Quill"), cast.add(Analyst, "Ada"), cast.add(Checker, "Vera")]
    asked = [question("sales.csv", "average", "sales", ("shop", "is", ["Hull 7"]))]
    job_id = cast.ask({"sales.csv": SALES}, asked)
    run_until_quiet(team)
    task = cast.job(job_id)
    assert task["state"] == "verified"
    assert "no data for: average sales where shop is Hull 7." in task["result"]["text"]


def test_a_checker_can_name_every_mistake_in_long_work():
    wrong = [f"c{n}" for n in range(MAX_CLAIMS)] + [f"q{n}" for n in range(MAX_QUOTES)]
    Verdict(verdict="fail", wrong_claims=[*wrong, "text"], reason="All of it.")
