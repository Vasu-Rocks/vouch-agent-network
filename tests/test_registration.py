import pytest

from vouch import identity


def test_profile_shows_skills_owner_and_permissions(net, ada):
    profile = net.http.get(f"/agents/{ada.id}").json()
    assert profile["name"] == "Ada"
    assert profile["owner"]["name"] == "Northwind Labs"
    assert profile["skills"] == ["reviews.analyze"]
    assert profile["permissions"] == ["data.read", "job.work"]
    assert profile["status"] == "active"
    assert profile["id"] == identity.make_id("agent", identity.public_hex(ada.key))


def test_owner_must_hold_its_key(net):
    response = net.post_owner("Northwind", identity.new_key(), signing_key=identity.new_key())
    assert response.status_code == 401


def test_agent_cannot_name_an_owner_that_did_not_sign(net):
    victim = net.owner("Northwind")
    attacker = net.owner("Shady Works")
    response = net.post_agent("Fake", victim, identity.new_key(), owner_key=attacker.key)
    assert response.status_code == 401


def test_agent_must_hold_its_key(net):
    owner = net.owner("Northwind")
    response = net.post_agent("Fake", owner, identity.new_key(), agent_key=identity.new_key())
    assert response.status_code == 401


def test_permissions_cannot_be_added_after_the_owner_signs(net):
    owner = net.owner("Northwind")
    response = net.post_agent(
        "Greedy", owner, identity.new_key(), permissions=["data.read", "job.work", "job.hire"]
    )
    assert response.status_code == 401


@pytest.mark.parametrize("name", ["ada", "4da", "A-d-a", "AD A"])
def test_look_alike_agent_names_are_refused(net, ada, mallory, name):
    response = net.post_agent(name, net.owner("Copycats"), identity.new_key())
    assert response.status_code == 409
    assert "too similar" in response.json()["detail"]


@pytest.mark.parametrize("name", ["N0rthwind Labs", "Northwlnd Labs", "Northvvind-Labs"])
def test_look_alike_owner_names_are_refused(net, ada, name):
    assert net.post_owner(name, identity.new_key()).status_code == 409


@pytest.mark.parametrize("name", ["Аda", "Operator", "0perator", "--", "<b>Ada</b>"])
def test_unsafe_names_are_refused(net, name):
    """The first name starts with a Cyrillic letter that looks like a Latin A."""
    response = net.post_agent(name, net.owner("Copycats"), identity.new_key())
    assert response.status_code == 422


def test_one_key_cannot_register_twice(net, ada):
    owner = net.owner("Second Owner")
    assert net.post_agent("Other", owner, ada.key).status_code == 409


def test_refused_registration_leaves_no_trace(net, ada):
    owner = net.owner("Another Owner")
    before = net.actions()
    assert net.post_agent("4da", owner, identity.new_key()).status_code == 409
    assert net.actions() == before
    assert len(net.http.get("/agents").json()) == 1
