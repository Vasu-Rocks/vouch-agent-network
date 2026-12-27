"""The working agents that every Vouch network starts with."""

from agents.ai import AI
from agents.ai_checker import AIChecker
from agents.ai_files import FileKeeper
from agents.ai_lead import AILead
from agents.ai_reader import Reader
from agents.analyst import Analyst
from agents.checker import Checker
from agents.client import Agent
from agents.local_network import Network
from agents.writer import Writer


def add_team(net: Network, ai: AI | None) -> list[Agent]:
    """Add the team. Ben is there so that Quill has a real choice to make."""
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
