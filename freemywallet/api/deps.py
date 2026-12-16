"""Dependencies shared by the routes (connection, clock, active plan) and the
helpers that turn service errors into HTTP answers.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import date, datetime

from fastapi import Depends, HTTPException, Request

from ..db import database
from ..engine.errors import InputError
from ..services import editing as editing_service
from ..services.common import ActivePlan, active

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One short-lived SQLite connection per request (cheap, and thread-safe).

    A request that writes runs as a single transaction, from the first read
    (the active plan, the checks) to the last write: it is saved entirely or
    not at all, and a second write request waits for it instead of acting on
    data that is about to change. An error anywhere, including an
    ``HTTPException``, undoes it.
    """
    conn = database.connect(request.app.state.paths.database)
    try:
        if request.method in WRITE_METHODS:
            with database.atomic(conn):
                yield conn
        else:
            yield conn
    finally:
        conn.close()


def get_today() -> date:
    """The engine never reads the clock itself; tests override this."""
    return date.today()


def get_now() -> datetime:
    """Wall-clock time, for report file names and check-in dates."""
    return datetime.now()


def get_active(conn: sqlite3.Connection = Depends(get_conn)) -> ActivePlan:
    try:
        return active(conn)
    except LookupError:
        raise not_found("no_active_plan", "no active plan") from None


def bad_request(error: ValueError) -> HTTPException:
    # Input errors carry translatable issues; the English message is kept for
    # anyone reading the API directly.
    if isinstance(error, InputError):
        return HTTPException(status_code=422, detail=invalid_detail(error.issues, str(error)))
    return HTTPException(status_code=422, detail=str(error))


def invalid_detail(issues: list[dict], message: str) -> dict:
    return {"code": "invalid", "message": message, "errors": issues}


def not_found(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": code, "message": message})


def check_base_version(current: ActivePlan, base_version: int | None) -> None:
    if base_version is not None and base_version != current.version["version"]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "plan_changed",
                "version": current.version["version"],
                "message": "the plan changed since this edit started",
            },
        )


def edit_error(error: ValueError) -> HTTPException:
    # Edit errors carry a code so the UI can explain them in its own language.
    if isinstance(error, editing_service.PlanEditError):
        return HTTPException(status_code=422, detail={"code": error.code, **error.params})
    return bad_request(error)
