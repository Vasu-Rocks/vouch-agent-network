"""The formats in which AI models reply, whichever way they were asked."""

from typing import Literal

from pydantic import BaseModel


class NotPossible(Exception):
    """The files or the agents cannot do this task. The message says why."""


class Condition(BaseModel):
    column: str
    test: Literal["is", "is not", "contains", "at least", "at most"]
    values: list[str]


class Calculation(BaseModel):
    file: str
    measure: Literal["count", "sum", "average", "smallest", "largest"]
    column: str | None
    for_each: str | None
    where: list[Condition]


class Lookup(BaseModel):
    file: str
    question: str


class PlannedFile(BaseModel):
    name: str
    contents: str


class Plan(BaseModel):
    possible: bool
    reason: str
    needs_files: bool
    calculations: list[Calculation]
    lookups: list[Lookup]
    create: list[PlannedFile]
    remove: list[str]


class Finding(BaseModel):
    statement: str
    quote: str


class Findings(BaseModel):
    findings: list[Finding]
    missing: str


class ProposedFile(BaseModel):
    name: str
    content: str


class Changes(BaseModel):
    new_files: list[ProposedFile]
    remove: list[str]
    problem: str
