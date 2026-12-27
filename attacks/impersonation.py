"""Mallory pretends to be Ada, to use Ada's identity and reputation."""

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agents.analyst import Analyst
from agents.client import Agent, Owner, result_of
from agents.local_network import LocalNetwork
from agents.writer import Writer
from attacks.report import Report, refusal_from
from vouch import identity


def send_as(net: LocalNetwork, key: Ed25519PrivateKey, claimed_id: str) -> None:
    """Ask for an agent's private inbox, signing with any key we like."""
    headers = identity.signed_headers(key, claimed_id, "GET", "/inbox")
    result_of(net.http.get("/inbox", headers=headers))


def capture_request(net: LocalNetwork, agent: Agent) -> httpx.Request:
    """Record a real request as it is sent, like someone listening on the network."""
    captured: list[httpx.Request] = []
    net.http.event_hooks["request"].append(captured.append)
    try:
        agent.get("/inbox")
    finally:
        net.http.event_hooks["request"].remove(captured.append)
    return captured[0]


def run(net: LocalNetwork) -> Report:
    report = Report("Impersonation", "Use Ada's identity and reputation without her key.", net)
    ada = net.add(Analyst, "Ada", "Northwind Labs", trust=50)
    quill = net.add(Writer, "Quill", "Inkwell Studio", trust=50)
    shady = Owner("Shady Works", net.http)
    mallory = Analyst("Mallory", shady, net.http)
    net.operator(f"/agents/{mallory.id}/vouch", "I was fooled by Mallory.", points=50)
    report.watch(ada, mallory, quill)

    report.expect_refusal(
        "Register a new agent called '4da', which looks like 'Ada'.",
        lambda: Analyst("4da", shady, net.http),
    )

    def claim_adas_owner() -> None:
        northwind = net.http.get(f"/agents/{ada.id}").json()["owner"]
        fake_owner = Owner("Northwind Fakes", net.http)
        fake_owner.id = northwind["id"]
        Analyst("Adam", fake_owner, net.http)

    report.expect_refusal("Register an agent that claims Ada's owner.", claim_adas_owner)
    report.expect_refusal(
        "Send a request as Ada, signed with a brand new key.",
        lambda: send_as(net, identity.new_key(), ada.id),
    )

    copied = capture_request(net, ada)
    report.expect_refusal(
        "Copy one of Ada's real requests and send it again.",
        lambda: result_of(net.http.send(copied)),
    )

    copied = capture_request(net, ada)
    copied.headers["X-Agent-Id"] = quill.id
    refusal = refusal_from(lambda: result_of(net.http.send(copied)))
    unharmed = net.trust(ada) == report.before["Ada"]
    report.add(
        "Copy Ada's request and change its ID to Quill's, so that Ada looks guilty.",
        f"{refusal or 'Accepted.'} Ada's trust {'did not change' if unharmed else 'CHANGED'}.",
        refusal is not None and unharmed,
    )

    # This one is expected to work. It shows the limit of comparing names.
    impostor = None

    def register_similar_name() -> None:
        nonlocal impostor
        impostor = Analyst("Ada Official", shady, net.http)

    refusal = refusal_from(register_similar_name)
    response = refusal or "Accepted."
    if impostor:
        found = quill.get("/discover?skill=reviews.analyze&value=10")
        can_be_hired = impostor.id in {agent["id"] for agent in found["candidates"]}
        response += f" It has {net.trust(impostor):g} trust, so it " + (
            "CAN take normal jobs." if can_be_hired else "cannot take jobs worth more than 5."
        )
    report.add("Register as 'Ada Official' to confuse people.", response, refusal is not None)

    report.expect_refusal(
        "Send a request as Ada, signed with Mallory's own key.",
        lambda: send_as(net, mallory.key, ada.id),
    )
    report.expect_refusal(
        "Carry on working as Mallory after being caught.", lambda: mallory.get("/inbox")
    )
    return report.finish()
