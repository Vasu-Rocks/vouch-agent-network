"""Run Vouch.

    python run.py demo           three agents complete one task
    python run.py demo --file my.csv    the same, with your own file
    python run.py serve          start the network and its dashboard

    python run.py attack impersonation
    python run.py attack fake-reviews
    python run.py attack bad-work
    python run.py attack all

Add --keep to a demo or a single attack to open the dashboard afterwards.

Add --ollama or --claude to a demo or serve to give tasks in your own words and use
documents. Ollama runs a free model on this computer. Claude uses your paid API account:

    python run.py demo --ollama --file sales.csv --task "Which shop needs help, and why?"
    python run.py demo --ollama --task "Count from 1 to 10"
"""

import argparse
import io
import sys
import time
from functools import partial
from pathlib import Path
from typing import Any

from agents.ai import AI, OLLAMA_MODEL, Claude, Ollama
from agents.ai_checker import AIChecker
from agents.ai_files import FileKeeper
from agents.ai_lead import AILead
from agents.ai_reader import Reader
from agents.analyst import Analyst
from agents.checker import Checker
from agents.client import Agent, Refused
from agents.definitions import describe, one_line
from agents.local_network import LocalNetwork, run_agents, run_until_quiet
from agents.writer import Writer
from attacks import bad_files, bad_work, fake_reviews, impersonation
from attacks.report import Report

DEFAULT_PORT = 8000
ATTACKS = {
    "impersonation": impersonation.run,
    "fake-reviews": fake_reviews.run,
    "bad-work": bad_work.run,
    "bad-files": bad_files.run,
}


def add_team(net: LocalNetwork, ai: AI | None) -> list[Agent]:
    """The working agents. Ben is there so that Quill has a real choice to make."""
    analysts = [
        net.add(Analyst, "Ada", "Northwind Labs", trust=50),
        net.add(Analyst, "Ben", "Harbour Data", trust=45),
    ]
    if ai is None:
        return [
            net.add(Writer, "Quill", "Inkwell Studio", trust=50),
            *analysts,
            net.add(Checker, "Vera", "Plumb Line Audits", trust=50),
        ]
    # Judging words is less certain than checking numbers, so there is a second checker.
    return [
        net.add(AILead, "Quill", "Inkwell Studio", trust=50, ai=ai),
        *analysts,
        net.add(Reader, "Dara", "Paper Trail", trust=50, ai=ai),
        net.add(FileKeeper, "Milo", "Tidy Shelf", trust=50, ai=ai),
        net.add(AIChecker, "Vera", "Plumb Line Audits", trust=50, ai=ai),
        net.add(AIChecker, "Omar", "Second Look", trust=50, ai=ai),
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


def why(net: LocalNetwork, job: dict[str, Any]) -> str:
    """The last reason given for a job that did not finish."""
    ends = ("job.declined", "job.needs_human", "job.failed")
    events = net.log()["events"]
    return next(
        (e["reason"] for e in events if e["subject"] == job["id"] and e["action"] in ends), ""
    )


def demo(net: LocalNetwork, ai: AI | None, files: list[Path], task: str) -> list[Agent]:
    team = add_team(net, ai)
    before = {agent.name: net.trust(agent) for agent in team}
    last_event = net.log()["events"][0]["id"]

    if files or task:
        try:
            title = task[:120] or "What does this data show?"
            job_id = net.give_task(title, files, instructions=task)
        except Refused as refused:
            raise SystemExit(refused.detail) from refused
    else:
        job_id = net.give_example_task("typed_task.json" if ai else "reviews_task.json")
    run_until_quiet(team)

    heading("What happened, and why")
    show_story(net, team, last_event)
    heading("How the work was checked")
    show_checks(net)
    job = net.job(job_id)
    if job["state"] != "verified":
        print(f"\nThe task was not finished. Its state is '{job['state']}'.")
        raise SystemExit(why(net, job))
    heading("The answer")
    print(job["result"]["text"])
    for word, changed in job["changes"].items():
        for file in changed:
            print(f"File {word}: {file['name']}")
    if job["proven"]:
        heading("Proof: what each number means")
    else:
        print("\nThis is not proven from a file. Another agent judged it, and no trust was earned.")
    for claim in job["result"]["claims"]:
        print(f"{claim['id']:<4} {claim['file']}, {describe(claim)}: {claim['value']}")
    for quote in job["result"]["quotes"]:
        print(f"{quote['id']:<4} {quote['file']} says: {one_line(quote['quote'])}")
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


def attack_separately(name: str) -> dict[str, Any]:
    with LocalNetwork() as net:
        return ATTACKS[name](net).as_dict()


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
    demo_command.add_argument(
        "--task",
        default="",
        help="what you want to know, in your own words (needs --ollama or --claude)",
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
        models = command.add_mutually_exclusive_group()
        models.add_argument(
            "--ollama",
            nargs="?",
            const=OLLAMA_MODEL,
            metavar="MODEL",
            help="understand typed tasks, with a free model on this computer "
            f"(default: {OLLAMA_MODEL})",
        )
        models.add_argument(
            "--claude",
            action="store_true",
            help="understand typed tasks, with Claude (uses your paid API account)",
        )
    args = parser.parse_args()
    # Answers can be in any language, but some Windows terminals cannot show every letter.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")

    if args.command == "attack":
        if args.keep and args.name == "all":
            parser.error("--keep works with one attack at a time")
        attack(list(ATTACKS) if args.name == "all" else [args.name], args.keep, args.port)
        return

    ai: AI | None = None
    if args.command != "attack":
        ai = Claude() if args.claude else Ollama(args.ollama) if args.ollama else None
    if args.command == "demo":
        if args.task and not ai:
            parser.error("--task needs --ollama or --claude")
        if ai and args.file and not args.task:
            parser.error("with an AI model, say what to do with the file by adding --task")
        if args.task and len(args.task.strip()) < 3:
            parser.error("--task is too short")

    stays_open = args.command == "serve" or args.keep
    with LocalNetwork(args.port if stays_open else 0) as net:
        if args.command == "demo":
            agents = demo(net, ai, args.file, args.task.strip())
        else:
            agents = add_team(net, ai)
        if stays_open:
            net.offer_safety_tests({name: partial(attack_separately, name) for name in ATTACKS})
            keep_running(net, agents, args.pause)


if __name__ == "__main__":
    main()
