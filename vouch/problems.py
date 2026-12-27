"""Says in plain words what is wrong with a request, for people and agents to read."""

from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

NAMES = {"title": "task name", "instructions": "task", "new_files": "new file"}
PROBLEMS = {
    "missing": "is missing",
    "extra_forbidden": "is not something this request can include",
    "string_too_short": "is too short. It needs at least {min_length} characters",
    "string_too_long": "is too long. The limit is {max_length:,} characters",
    "too_short": "must have at least {min_length}",
    "too_long": "can have at most {max_length}",
    "greater_than": "must be more than {gt:g}",
    "greater_than_equal": "must be at least {ge:g}",
    "less_than_equal": "must be at most {le:g}",
    "literal_error": "must be {expected}",
}


def explain(errors: Sequence[Mapping[str, Any]]) -> str:
    """The first problem. It never repeats what was sent, which could be long or private."""
    error = errors[0]
    if error["type"] == "value_error":  # Our own checks, which already explain themselves.
        text = str(error["ctx"]["error"])
    elif error["type"] == "json_invalid":
        text = "The request is not valid JSON"
    else:
        problem = PROBLEMS.get(error["type"])
        problem = problem.format(**error.get("ctx", {})) if problem else f"is wrong. {error['msg']}"
        text = f"The {_place(error['loc'])} {problem}"
    more = len(errors) - 1
    return f"{text}. There {'is' if more == 1 else 'are'} {more} more to fix" if more else text


def _place(location: Sequence[str | int]) -> str:
    """("body", "files", 0, "name") becomes "files 1 name"."""
    parts = [str(p + 1) if isinstance(p, int) else NAMES.get(p, p) for p in location[1:]]
    return " ".join(parts).replace("_", " ") or "request"


async def refuse_invalid(_: Request, error: RequestValidationError) -> JSONResponse:
    return JSONResponse({"detail": explain(error.errors())}, status_code=422)
