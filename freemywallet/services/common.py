"""Shared pieces of the services: the active plan as loaded for a request, the
transaction decorator and JSON conversion of engine results.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import sqlite3
from collections.abc import Callable
from datetime import date
from typing import Any, TypeVar

from ..config import LOCALES_DIR
from ..db import repository
from ..db.database import atomic
from ..engine import plan_to_dict
from ..engine.models import Plan

F = TypeVar("F", bound=Callable[..., Any])


LANGUAGES = ("pt-BR", "en")


def locale_texts(language: str) -> dict:
    """The interface texts of ``language`` (English when it is not known)."""
    lang = language if language in LANGUAGES else "en"
    return json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def transactional(function: F) -> F:
    """Run a service operation (first argument: the connection) as one
    transaction. Inside an HTTP request that writes, it is a savepoint of the
    request's own transaction (see ``api.deps.get_conn``)."""

    @functools.wraps(function)
    def wrapper(conn: sqlite3.Connection, *args: Any, **kwargs: Any) -> Any:
        with atomic(conn):
            return function(conn, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


@dataclasses.dataclass
class ActivePlan:
    id: int
    is_demo: bool
    version: dict  # repository.get_current_version()
    transactions: list

    @property
    def plan(self) -> Plan:
        return self.version["plan"]


def active(conn: sqlite3.Connection) -> ActivePlan:
    plan_id = repository.get_active_plan_id(conn)
    if plan_id is None:
        raise LookupError("no active plan")
    is_demo = next(p["is_demo"] for p in repository.list_plans(conn) if p["id"] == plan_id)
    return ActivePlan(
        id=plan_id,
        is_demo=is_demo,
        version=repository.get_current_version(conn, plan_id),
        transactions=repository.list_transactions(conn, plan_id),
    )


def plan_info(current: ActivePlan) -> dict:
    v = current.version
    return {
        "id": current.id,
        "is_demo": current.is_demo,
        "version": v["version"],
        "created_at": v["created_at"],
        "plan": plan_to_dict(current.plan),
    }


def jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value):
        return {f.name: jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [jsonable(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    return value
