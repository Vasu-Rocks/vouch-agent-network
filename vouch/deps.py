"""What routes need before they run: a connection, a signed-in agent or an operator."""

import secrets
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request

from vouch import auth, db, registry
from vouch.config import Permission


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = db.connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


async def get_body(request: Request) -> bytes:
    return await request.body()


def get_data_dir(request: Request) -> Path:
    return request.app.state.data_dir


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
DataDir = Annotated[Path, Depends(get_data_dir)]


def get_current_agent(
    request: Request, conn: Conn, body: Annotated[bytes, Depends(get_body)]
) -> dict[str, Any]:
    path = request.scope["raw_path"].decode("ascii")
    query = request.scope["query_string"].decode("ascii")
    full_path = f"{path}?{query}" if query else path
    now = request.app.state.clock()
    return auth.authenticate(conn, request.headers, request.method, full_path, body, now)


CurrentAgent = Annotated[dict[str, Any], Depends(get_current_agent)]


def require(agent: dict[str, Any], permission: Permission) -> None:
    if permission not in agent["permissions"]:
        raise HTTPException(403, f"{agent['name']} does not have the '{permission}' permission")


def require_running(conn: Conn) -> None:
    if registry.network_state(conn) == "stopped":
        raise HTTPException(423, "The operator has stopped the network")


def require_operator(
    request: Request, x_operator_token: Annotated[str, Header()] = ""
) -> None:
    expected = request.app.state.operator_token
    if not secrets.compare_digest(x_operator_token.encode(), expected.encode()):
        raise HTTPException(401, "The operator token is missing or wrong")
