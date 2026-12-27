"""Run Vouch.

    python run.py demo           three agents complete one task
    python run.py demo --file my.csv    the same, with your own file
    python run.py serve          start the network and its dashboard

    python run.py attack impersonation
    python run.py attack fake-reviews
    python run.py attack bad-work
    python run.py attack all

Add --keep to a demo or a single attack to open the dashboard afterwards.

Add --claude to let Quill write with Claude. This uses your Claude API account.
"""

import argparse
import time
from pathlib import Path

from agents.analyst import Analyst
from agents.checker import Checker
from agents.claude_writer import ClaudeWriter
from agents.client import Agent, Refused
from agents.definitions import describe
from agents.local_network import LocalNetwork, run_agents, run_until_quiet
from agents.writer import Writer
from attacks import bad_work, fake_reviews, impersonation
from attacks.report import Report

DEFAULT_PORT = 8000
ATTACKS = {
    "impersonation": impersonation.run,
    "fake-reviews": fake_reviews.run,
    "bad-work": bad_work.run,
}


def add_team(net: LocalNetwork, use_claude: bool) -> list[Agent]:
    """The three working agents, and Ben, so that Quill has a real choice to make."""
    return [
        net.add(ClaudeWriter if use_claude else Writer, "Quill", "Inkwell Studio", trust=50),
        net.add(Analyst, "Ada", "Northwind Labs", trust=50),
        net.add(Checker, "Vera", "Plumb Line Audits", trust=50),
        net.add(Analyst, "Ben", "Harbour Data", trust=45),
    ]


def heading(text: str) -> None:
    print(f"\n{text}\n{'-' * len(text)}")


def show_story(net: LocalNetwork, agents: list[Agent], after_event: int) -> None:
    names = {agent.id: agent.name for agent in agents}
    for event in reversed(net.log()["events"]):
        if event["id"] > after_event:
            actor = names.get(event["actor"], event["actor"].capitalize())
            print(f"{actor:<9} {event['action']:<20} {event['reason']}")


def show_checks(net: LocalNetwork) -> None:
    for job in sorted(net.jobs(), key=lambda job: job["updated_at"]):
        for check in job["checks"]:
            copy = f"planted mistake in {check['planted_claim']}" if check["is_decoy"] else "real"
            print(f"{job['worker']['name']}'s work, {copy}: {check['verdict']}. {check['reason']}")


def demo(net: LocalNetwork, use_claude: bool, files: list[Path]) -> list[Agent]:
    team = add_team(net, use_claude)
    before = {agent.name: net.trust(agent) for agent in team}
    last_event = net.log()["events"][0]["id"]

    if files:
        try:
            job_id = net.give_task("What does this data show?", files)
        except Refused as refused:
            raise SystemExit(refused.detail) from refused
    else:
        job_id = net.give_example_task()
    run_until_quiet(team)

    heading("What happened, and why")
    show_story(net, team, last_event)
    heading("How the work was checked")
    show_checks(net)
    job = net.job(job_id)
    if job["state"] != "verified":
        raise SystemExit(f"\nThe task was not finished. Its state is '{job['state']}'.")
    heading("The answer")
    print(job["result"]["text"])
    heading("Proof: what each number means")
    for claim in job["result"]["claims"]:
        print(f"{claim['id']:<4} {claim['file']}, {describe(claim)}: {claim['value']}")
    heading("Trust")
    for agent in team:
        print(f"{agent.name:<6} {before[agent.name]:g} -> {net.trust(agent):g}")
    print(f"\nActivity log intact: {'yes' if net.log()['intact'] else 'NO'}")
    return team


def attack(names: list[str], keep: bool, port: int) -> None:
    """Run each attack on its own new network, so they cannot affect each other."""
    reports: list[Report] = []
    for name in names:
        with LocalNetwork(port if keep else 0) as net:
            report = ATTACKS[name](net)
            report.show()
            print(f"Activity log intact: {'yes' if net.log()['intact'] else 'NO'}")
            if keep:
                net.show_attack(report.as_dict())
                print("\nThe attack is over and its agents have stopped, so new jobs will wait.")
                keep_running(net, [], pause=0)
        reports.append(report)

    heading("What got through")
    for report in reports:
        for step in report.got_through:
            print(f"{report.name}: {step.tried}")
    if not any(report.got_through for report in reports):
        print("Nothing.")


def keep_running(net: LocalNetwork, agents: list[Agent], pause: float) -> None:
    print("\nDashboard, with controls (keep this link private):")
    print(f"    {net.url}/#token={net.token}")
    print(f"API guide: {net.url}/docs")
    print("Press Ctrl+C to stop. The database is temporary and will be deleted.")
    try:
        while True:
            if not run_agents(agents, pause):
                time.sleep(0.5)
    except KeyboardInterrupt:
        print("Stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="A network where AI agents earn trust.")
    commands = parser.add_subparsers(dest="command", required=True)
    demo_command = commands.add_parser("demo", help="three agents complete one task")
    demo_command.add_argument("--keep", action="store_true", help="open the dashboard after")
    demo_command.add_argument(
        "--file",
        type=Path,
        action="append",
        default=[],
        help="a CSV file to use instead of the example (repeat for more files)",
    )
    serve_command = commands.add_parser("serve", help="start the network and wait for work")
    attack_command = commands.add_parser("attack", help="attack the network and show the result")
    attack_command.add_argument("name", choices=[*ATTACKS, "all"])
    attack_command.add_argument("--keep", action="store_true", help="open the dashboard after")
    for command in (demo_command, serve_command, attack_command):
        command.add_argument("--port", type=int, default=DEFAULT_PORT)
    for command in (demo_command, serve_command):
        command.add_argument(
            "--pause",
            type=float,
            default=1.5,
            help="seconds between agents' steps while the dashboard is open (default 1.5)",
        )
        command.add_argument(
            "--claude", action="store_true", help="let Quill write with Claude (uses your account)"
        )
    args = parser.parse_args()

    if args.command == "attack":
        if args.keep and args.name == "all":
            parser.error("--keep works with one attack at a time")
        attack(list(ATTACKS) if args.name == "all" else [args.name], args.keep, args.port)
        return

    stays_open = args.command == "serve" or args.keep
    with LocalNetwork(args.port if stays_open else 0) as net:
        if args.command == "demo":
            agents = demo(net, args.claude, args.file)
        else:
            agents = add_team(net, args.claude)
        if stays_open:
            keep_running(net, agents, args.pause)


if __name__ == "__main__":
    main()
