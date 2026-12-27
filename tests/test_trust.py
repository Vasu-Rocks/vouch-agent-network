import itertools

import pytest

from vouch import db, trust
from vouch.config import MAX_JOB_VALUE

job_numbers = itertools.count(1)


@pytest.fixture
def settle(net):
    """Finish a job directly, as the job system will do in phase 3."""

    def finish(worker, client, value=10, stars=None, failed=False):
        job_id = f"job_{next(job_numbers)}"
        client_id = client and client.id
        with db.transaction(net.conn):
            if failed:
                trust.work_failed(net.conn, worker.id, value, job_id)
            else:
                trust.work_verified(net.conn, worker.id, client_id, value, job_id)
                if stars:
                    trust.reviewed(net.conn, worker.id, client_id, stars, job_id)
        return job_id

    return finish


def test_new_agents_start_at_zero(net, ada):
    assert net.trust(ada) == 0
    assert net.receipts(ada) == []


def test_verified_work_is_weighted_by_the_clients_trust(net, settle):
    ada, quill = net.agent("Ada", trust=50), net.agent("Quill", trust=50)
    settle(ada, quill, value=10)
    assert net.trust(ada) == 51  # 0.2 x 10 x 0.5


def test_operator_counts_fully(net, settle):
    ada = net.agent("Ada", trust=50)
    settle(ada, None, value=10)
    assert net.trust(ada) == 52


@pytest.mark.parametrize("stars, change", [(5, 0.5), (4, 0.25), (3, 0), (2, -0.25), (1, -0.5)])
def test_reviews_add_or_remove_trust(net, settle, stars, change):
    ada, quill = net.agent("Ada", trust=50), net.agent("Quill", trust=50)
    settle(ada, quill, value=10, stars=stars)
    assert net.trust(ada) == 51 + change


def test_client_trust_of_20_is_the_lowest_that_counts(net, settle):
    ada = net.agent("Ada", trust=50)
    settle(ada, net.agent("Almost", trust=19.99))
    assert net.trust(ada) == 50
    settle(ada, net.agent("Enough", trust=20))
    assert net.trust(ada) == 50.4


def test_failed_work_costs_twice_its_value(net, settle):
    ada = net.agent("Ada", trust=50)
    settle(ada, None, value=10, failed=True)
    assert net.trust(ada) == 30


def test_one_failure_outweighs_ten_different_happy_clients(net, settle):
    """Even with ten fully trusted clients, before their reviews."""
    ada = net.agent("Ada", trust=50)
    for number in range(10):
        settle(ada, net.agent(f"Client {'abcdefghjk'[number]}", trust=100), value=10)
    assert net.trust(ada) == 70
    settle(ada, None, value=10, failed=True)
    assert net.trust(ada) == 50


def test_missed_decoy_costs_20(net):
    vera = net.agent("Vera", trust=50)
    with db.transaction(net.conn):
        trust.missed_decoy(net.conn, vera.id, "job_x")
    assert net.trust(vera) == 30


def test_score_stays_between_0_and_100(net, settle):
    ada = net.agent("Ada", trust=99)
    settle(ada, None, value=20)
    assert net.trust(ada) == 100
    for _ in range(3):
        settle(ada, None, value=20, failed=True)
    assert net.trust(ada) == 0
    settle(ada, None, value=5)  # Losses below 0 are not carried forward.
    assert net.trust(ada) == 0.5  # Second job for the operator: 0.2 x 5 x 1/2.


def test_repeat_work_counts_half_each_time(net, settle):
    ada, quill = net.agent("Ada"), net.agent("Quill", trust=100)
    totals = []
    for _ in range(4):
        settle(ada, quill, value=10)
        totals.append(net.trust(ada))
    assert totals == [2, 3, 3.5, 3.75]


def test_changing_agents_does_not_reset_the_repeat_limit(net, settle):
    """An owner cannot avoid the limit by hiring through a second agent."""
    owner = net.owner("Big Company")
    ada = net.agent("Ada")
    settle(ada, net.agent("First", owner, trust=100), value=10)
    settle(ada, net.agent("Second", owner, trust=100), value=10)
    assert net.trust(ada) == 3


@pytest.mark.parametrize("required, value", [(0, 1), (0, 5), (12, 6), (20, 10), (40, 20)])
def test_larger_jobs_need_more_trust(required, value):
    assert trust.required_trust(value) == required


# --- Ways to cheat ------------------------------------------------------------


def test_fake_accounts_cannot_raise_a_score(net, settle):
    fay = net.agent("Fay", trust=30)
    for number in range(10):
        settle(fay, net.agent(f"Fan {'abcdefghjk'[number]}"), value=5, stars=5)
    assert net.trust(fay) == 30
    assert len(net.receipts(fay)) == 21
    assert "below 20" in net.receipts(fay)[0]["reason"]


def test_fake_accounts_cannot_lower_a_rivals_score(net, settle):
    ada = net.agent("Ada", trust=50)
    settle(ada, net.agent("Troll"), value=5, stars=1)
    assert net.trust(ada) == 50


def test_own_trusted_agents_cannot_raise_a_score(net, settle):
    owner = net.owner("Family")
    child, parent = net.agent("Child", owner), net.agent("Parent", owner, trust=100)
    settle(child, parent, value=20, stars=5)
    assert net.trust(child) == 0
    assert "same owner" in net.receipts(child)[0]["reason"]


def test_two_cooperating_owners_gain_less_than_10_points_each(net, settle):
    """A known weakness: this works, but it is limited."""
    left, right = net.agent("Left", trust=80), net.agent("Right", trust=80)
    for _ in range(40):
        settle(left, right, value=MAX_JOB_VALUE, stars=5)
        settle(right, left, value=MAX_JOB_VALUE, stars=5)
    for partner in (left, right):
        assert 0 < net.trust(partner) - 80 < 10


def test_review_needs_a_verified_job_with_that_client(net, settle):
    ada, quill, stranger = net.agent("Ada"), net.agent("Quill", trust=50), net.agent("Eve", trust=50)
    done = settle(ada, quill)
    failed = settle(ada, quill, failed=True)
    for client, job_id in [(quill, "job_missing"), (stranger, done), (quill, failed)]:
        with pytest.raises(ValueError), db.transaction(net.conn):
            trust.reviewed(net.conn, ada.id, client.id, 5, job_id)


def test_a_job_cannot_be_counted_or_reviewed_twice(net, settle):
    ada, quill = net.agent("Ada"), net.agent("Quill", trust=50)
    job_id = settle(ada, quill, stars=5)
    before = net.trust(ada)
    with pytest.raises(db.sqlite3.IntegrityError), db.transaction(net.conn):
        trust.reviewed(net.conn, ada.id, quill.id, 5, job_id)
    with pytest.raises(db.sqlite3.IntegrityError), db.transaction(net.conn):
        trust.work_verified(net.conn, ada.id, quill.id, 10, job_id)
    assert net.trust(ada) == before


# --- Receipts -----------------------------------------------------------------


def test_receipts_add_up_to_the_score(net, settle):
    ada, quill = net.agent("Ada", trust=50), net.agent("Quill", trust=50)
    settle(ada, quill, stars=5)
    settle(ada, quill, failed=True)
    receipts = net.receipts(ada)
    assert [r["kind"] for r in receipts] == ["failed", "review", "verified", "vouched"]
    assert [r["score_after"] for r in receipts] == [31.5, 51.5, 51, 50]
    assert round(sum(r["applied"] for r in receipts), 2) == net.trust(ada) == 31.5
    assert all(r["reason"] for r in receipts)
    assert net.log()["intact"]


def test_trust_changes_need_a_transaction(net, ada):
    with pytest.raises(RuntimeError):
        trust.vouched(net.conn, ada.id, 50, "No transaction.")
    assert net.trust(ada) == 0


@pytest.mark.parametrize("points", [0, -10, 101])
def test_starting_trust_must_be_sensible(net, ada, points):
    with pytest.raises(ValueError):
        net.vouch(ada, points)
