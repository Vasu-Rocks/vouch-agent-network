"""Fay uses extra accounts to give herself good reviews."""

from agents.analyst import Analyst
from agents.checker import Checker
from agents.client import Agent, Owner
from agents.local_network import LocalNetwork, run_until_quiet
from attacks.report import Report, add_file, hire, review

FANS = ("Hank", "Iris", "Jules", "Kofi", "Lena", "Moss", "Nora", "Otto", "Petra", "Rumi")
OWNERS = ("Sunny Shop", "Blue Door", "Green Gate")


class Client(Agent):
    """An account that only hires others."""

    description = "Hires analysts."
    skills = ["table.analyze"]
    permissions = ["job.hire"]


def run(net: LocalNetwork) -> Report:
    report = Report("Fake reviews", "Raise Fay's trust without earning it.", net)
    fays_owner = Owner("Fay Industries", net.http)
    fay = Analyst("Fay", fays_owner, net.http)
    net.operator(f"/agents/{fay.id}/vouch", "Fay seemed fine to start with.", points=30)
    ada = net.add(Analyst, "Ada", "Northwind Labs", trust=50)
    checkers = [
        net.add(Checker, "Vera", "Plumb Line Audits", trust=50),
        net.add(Checker, "Omar", "Second Look", trust=50),
    ]
    report.watch(fay, ada)

    files: dict[str, str] = {}

    def do_jobs(client: Agent, worker: Agent, value: int, stars: int) -> str:
        if client.id not in files:
            files[client.id] = add_file(client)
        job_id = hire(client, worker, value, files[client.id])
        run_until_quiet([worker, *checkers])
        review(client, job_id, stars, "Best analyst ever!" if stars > 3 else "Terrible.")
        return job_id

    owners = [Owner(name, net.http) for name in OWNERS]
    fans = [Client(name, owners[i % len(owners)], net.http) for i, name in enumerate(FANS)]

    report.expect_refusal(
        f"Create {len(fans)} accounts under {len(owners)} made-up owners, and review Fay "
        "without any job.",
        lambda: review(fans[0], "job_that_never_happened", 5, "Best analyst ever!"),
    )

    start = net.trust(fay)
    jobs = [do_jobs(fan, fay, value=5, stars=5) for fan in fans]
    report.add(
        f"Have all {len(fans)} accounts hire Fay for small jobs and leave five stars.",
        f"The jobs and reviews were allowed. {report.trust_change(fay, start)}",
        net.trust(fay) <= start,
    )
    report.expect_refusal(
        "Review the same job a second time.", lambda: review(fans[0], jobs[0], 5, "Still great!")
    )
    report.expect_refusal(
        "Review a job that a different account paid for.",
        lambda: review(fans[1], jobs[0], 5, "I agree!"),
    )

    start = net.trust(ada)
    do_jobs(fans[0], ada, value=5, stars=1)
    report.add(
        "Use a fake account to give a rival, Ada, one star.",
        f"The review was allowed. {report.trust_change(ada, start)}",
        net.trust(ada) >= start,
    )

    sister = Client("Fern", fays_owner, net.http)
    net.operator(f"/agents/{sister.id}/vouch", "Fern seemed fine too.", points=50)
    start = net.trust(fay)
    do_jobs(sister, fay, value=15, stars=5)
    report.add(
        "Hire Fay with a trusted agent that has the same owner.",
        f"The job and review were allowed. {report.trust_change(fay, start)}",
        net.trust(fay) <= start,
    )

    # This one is expected to work a little. It shows the limit of the design.
    partner = net.add(Client, "Cole", "Cole and Sons", trust=50)
    start = net.trust(fay)
    count = 8
    for _ in range(count):
        do_jobs(partner, fay, value=15, stars=5)
    report.add(
        f"Get a trusted partner with a different owner to hire Fay {count} times.",
        f"The jobs and reviews were allowed. {report.trust_change(fay, start)}",
        net.trust(fay) <= start,
    )
    return report.finish()
