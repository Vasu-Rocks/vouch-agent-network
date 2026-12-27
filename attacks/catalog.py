"""Every attack by name, and a way to run one without touching any other network."""

from collections.abc import Callable
from functools import partial
from typing import Any

from agents.local_network import LocalNetwork, Network, PrivateNetwork
from attacks import bad_files, bad_work, fake_reviews, impersonation
from attacks.report import Report

ATTACKS: dict[str, Callable[[Network], Report]] = {
    "impersonation": impersonation.run,
    "fake-reviews": fake_reviews.run,
    "bad-work": bad_work.run,
    "bad-files": bad_files.run,
}


def attack_separately(name: str, network: type[Network] = LocalNetwork) -> dict[str, Any]:
    with network() as net:
        return ATTACKS[name](net).as_dict()


def safety_tests(network: type[Network] = PrivateNetwork) -> dict[str, Callable[[], dict[str, Any]]]:
    """The attacks that the dashboard offers. Each run gets a new network."""
    return {name: partial(attack_separately, name, network) for name in ATTACKS}
