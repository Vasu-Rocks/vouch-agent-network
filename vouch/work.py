"""The format of questions about tables, and of the work that answers them."""

import json
import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from vouch.documents import MAX_QUOTE_CHARACTERS
from vouch.tables import DATE, MAX_CHARACTERS, to_number

# Used in a verdict when the text itself is wrong, not one of the claims.
TEXT = "text"

MAX_QUESTIONS = 30
MAX_CLAIMS = 60  # Enough for a final answer that combines several files.
MAX_QUOTES = 50
MAX_NEW_FILES = 3

# Without symbols that mean something to a computer, or hidden characters that can make
# a name look like another one.
FILE_NAME = re.compile(
    r"[^\\/:*?<>|\x00-\x1f\x7f\u061c\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff]+"
    r"\.(csv|txt|md)",
    re.IGNORECASE,
)

Reason = Annotated[str, Field(min_length=3, max_length=300)]
Number = Annotated[float, Field(ge=-1e14, le=1e14, strict=True)]
WholeNumber = Annotated[int, Field(ge=-(10**14), le=10**14, strict=True)]
Name = Annotated[str, Field(min_length=1, max_length=100)]
Value = Annotated[str, Field(min_length=1, max_length=200)]


class Condition(BaseModel):
    """Which rows to use. With several values, any one of them is enough."""

    model_config = ConfigDict(extra="forbid")

    column: Name
    test: Literal["is", "is not", "contains", "at least", "at most"]
    values: Annotated[list[Value], Field(min_length=1, max_length=10)]


class Question(BaseModel):
    """Something to work out from a table. All conditions must be true."""

    model_config = ConfigDict(extra="forbid")

    file: Name
    measure: Literal["count", "sum", "average", "smallest", "largest"]
    column: Name | None = None
    where: Annotated[list[Condition], Field(max_length=5)] = []

    @model_validator(mode="after")
    def _column_fits_measure(self) -> "Question":
        if (self.measure == "count") != (self.column is None):
            raise ValueError("Every measure except count needs a column")
        return self


class Claim(Question):
    """A question together with its answer."""

    id: Annotated[str, Field(pattern=r"^c[0-9]{1,3}$")]
    value: WholeNumber | Number


class Quote(BaseModel):
    """Words copied exactly from a document."""

    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(pattern=r"^q[0-9]{1,3}$")]
    file: Name
    quote: Annotated[str, Field(min_length=1, max_length=MAX_QUOTE_CHARACTERS)]


def _allowed_name(name: str) -> str:
    if not FILE_NAME.fullmatch(name):
        raise ValueError(
            "A file name must end in .csv, .txt or .md, without hidden characters or any of "
            "these: \\ / : * ? < > |"
        )
    return name


class NewFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(max_length=100), AfterValidator(_allowed_name)]
    content: Annotated[str, Field(max_length=MAX_CHARACTERS)]


class Work(BaseModel):
    """Text, and the evidence behind it. Without any evidence, only a person can judge it."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, Field(min_length=1, max_length=10_000)]
    claims: Annotated[list[Claim], Field(max_length=MAX_CLAIMS)] = []
    quotes: Annotated[list[Quote], Field(max_length=MAX_QUOTES)] = []
    # Proposed changes to files. Nothing happens to any file until the work is accepted.
    new_files: Annotated[list[NewFile], Field(max_length=MAX_NEW_FILES)] = []
    remove_files: Annotated[list[Name], Field(max_length=5)] = []

    @model_validator(mode="after")
    def _unique_ids(self) -> "Work":
        for items in (self.claims, self.quotes):
            if len({item.id for item in items}) != len(items):
                raise ValueError("Claim and quote IDs must be unique")
        return self


def question_key(question: dict[str, Any]) -> str:
    """The same text for the same question, whatever order it is written in."""
    where = sorted([c["column"], c["test"], sorted(c["values"])] for c in question["where"])
    return json.dumps([question["file"], question["measure"], question["column"], where])


def problem_with(question: dict[str, Any], kinds_by_file: dict[str, dict[str, str]]) -> str | None:
    """Say why a question cannot be answered from these files, or return None."""
    kinds = kinds_by_file.get(question["file"])
    if kinds is None:
        return f"there is no file called '{question['file']}'"
    if not kinds:
        return f"'{question['file']}' is a document, not a table"
    columns = [c["column"] for c in question["where"]]
    if question["column"] is not None:
        columns.append(question["column"])
    for column in columns:
        if column not in kinds:
            return f"'{question['file']}' has no column called '{column}'"
    if question["column"] is not None and kinds[question["column"]] != "number":
        return f"column '{question['column']}' does not contain only numbers"
    for condition in question["where"]:
        if condition["test"] in ("at least", "at most"):
            kind = kinds[condition["column"]]
            if len(condition["values"]) != 1:
                return f"'{condition['test']}' needs exactly one value"
            value = condition["values"][0]
            fits = (kind == "number" and to_number(value) is not None) or (
                kind == "date" and DATE.fullmatch(value)
            )
            if not fits:
                test, column = condition["test"], condition["column"]
                return f"'{test}' cannot compare '{column}' with '{value}'"
    return None
