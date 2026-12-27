from concurrent.futures import ThreadPoolExecutor

import pytest

from vouch import db, events, identity


@pytest.fixture
def conn(net, ada, mallory):
    conn = db.connect(net.db_path)
    yield conn
    conn.close()


def test_every_event_has_a_reason(net, ada):
    log = net.log()
    assert log["intact"]
    assert all(event["reason"] for event in log["events"])


def test_editing_an_event_is_detected(net, conn):
    conn.execute("UPDATE events SET reason = 'Nothing happened' WHERE id = 2")
    assert net.log()["intact"] is False


def test_removing_an_earlier_event_is_detected(net, conn):
    conn.execute("DELETE FROM events WHERE id = 2")
    assert net.log()["intact"] is False


def test_failed_change_saves_nothing(net, conn):
    before = len(net.log()["events"])
    with pytest.raises(ValueError), db.transaction(conn):
        events.record(conn, actor="network", action="test", reason="Will be undone.")
        raise ValueError
    assert len(net.log()["events"]) == before


def test_events_need_a_transaction(conn):
    with pytest.raises(RuntimeError):
        events.record(conn, actor="network", action="test", reason="No transaction.")


def test_log_stays_intact_with_simultaneous_requests(net, ada):
    def replay(_):
        headers = net.headers(ada)
        return [net.get("/me", headers).status_code for _ in range(2)]

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(replay, range(24)))
    assert results == [[200, 409]] * 24
    log = net.log()
    assert log["intact"]
    assert net.actions().count("replay.refused") == 24


def test_simultaneous_refusals_are_all_logged(net, ada):
    """These requests read the last event before writing, so they need the write lock."""

    def forge(_):
        headers = identity.signed_headers(identity.new_key(), ada.id, "GET", "/me")
        return net.get("/me", headers).status_code

    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(forge, range(40))) == [401] * 40
    assert net.log()["intact"]
    assert net.actions().count("request.refused") == 40
