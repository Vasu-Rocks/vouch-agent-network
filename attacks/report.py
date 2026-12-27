"""Records what an attack tried and what really happened."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from agents.client import Agent, Refused
from agents.local_network import EXAMPLES, LocalNetwork, read_file


@dataclass
class Step:
    tried: str
    response: str
    blocked: bool


@dataclass
class Report:
    name: str
    goal: str
    net: LocalNetwork
    steps: list[Step] = field(default_factory=list)
    before: dict[str, float] = field(default_factory=dict)
    after: dict[str, float] = field(default_factory=dict)
    agents: list[Agent] = field(default_factory=list)

    def watch(self, *agents: Agent) -> None:
        """Record these agents' trust now, and again when the attack ends."""
        self.agents.extend(agents)
        self.before |= {agent.name: self.net.trust(agent) for agent in agents}

    def finish(self) -> "Report":
        self.after = {agent.name: self.net.trust(agent) for agent in self.agents}
        return self

    def add(self, tried: str, response: str, blocked: bool) -> None:
        self.steps.append(Step(tried, response, blocked))

    def expect_refusal(self, tried: str, action: Callable[[], Any]) -> None:
        """Do something that should be refused, and record what the network said."""
        refusal = refusal_from(action)
        self.add(tried, refusal or "Accepted.", refusal is not None)

    def trust_change(self, agent: Agent, start: float) -> str:
        """Say how trust changed, using the network's own receipt as the explanation."""
        receipt = self.net.last_receipt(agent)["reason"]
        return f"{agent.name}'s trust: {start:g} -> {self.net.trust(agent):g}. Receipt: {receipt}"

    @property
    def got_through(self) -> list[Step]:
        return [step for step in self.steps if not step.blocked]

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "goal": self.goal,
            "steps": [asdict(step) for step in self.steps],
            "before": self.before,
            "after": self.after,
        }

    def show(self) -> None:
        title = f"ATTACK: {self.name}"
        print(f"\n{title}\n{'=' * len(title)}\nGoal: {self.goal}\n")
        for number, step in enumerate(self.steps, start=1):
            print(f"{number}. Tried:   {step.tried}")
            print(f"   Network: {step.response}")
            print(f"   Result:  {'Blocked' if step.blocked else 'GOT THROUGH'}\n")
        print("Trust")
        for name, score in self.before.items():
            print(f"   {name:<8} {score:g} -> {self.after[name]:g}")
        print(f"\nBlocked {len(self.steps) - len(self.got_through)} of {len(self.steps)} attempts.")


def refusal_from(action: Callable[[], Any]) -> str | None:
    """The network's reason for refusing, or None if it allowed the action."""
    try:
        action()
    except Refused as refused:
        return f"Refused ({refused.status}): {refused.detail.rstrip('.')}."
    return None


def add_file(client: Agent) -> str:
    """Add the example reviews as this agent's own file, and return its ID."""
    return client.post("/files", read_file(EXAMPLES / "reviews.csv"))["id"]


def hire(client: Agent, worker: Agent, value: int, file_id: str) -> str:
    request = {
        "worker_id": worker.id,
        "skill": "table.analyze",
        "title": "Analyse the reviews",
        "files": [file_id],
        "value": value,
        "reason": f"{client.name} chose {worker.name} for this job.",
    }
    return client.post("/jobs", request)["id"]


def review(client: Agent, job_id: str, stars: int, comment: str) -> None:
    client.post(f"/jobs/{job_id}/review", {"stars": stars, "comment": comment})
