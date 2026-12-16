"""Creating plans (wizard and sample data), listing, switching and deleting them."""

from __future__ import annotations

import logging
import re
import sqlite3
import unicodedata
import uuid
from datetime import date

from .. import plan_import
from ..db import repository
from ..demo import demo_plan_dict, demo_transactions
from ..engine import create_baseline, plan_from_dict, plan_to_dict, project, transaction_from_dict, validate_transaction
from ..engine.errors import InputError
from ..engine.models import Plan
from ..engine.months import month_of
from .common import locale_texts, transactional

log = logging.getLogger(__name__)

MAX_IMPORT_CHARS = 200_000


def _slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:24] or "item"


def _new_id(name: str) -> str:
    return f"{_slug(name)}-{uuid.uuid4().hex[:6]}"


def _assign_ids(items: list[dict]) -> None:
    """Give every debt / fixed expense a stable id. Ids never change after
    creation, so renaming an item keeps its history."""
    for item in items:
        if not item.get("id"):
            item["id"] = _new_id(str(item.get("name", "")))


def prepare_plan(data: dict) -> Plan:
    """Validate a plan sent by the UI, filling in the ids it does not know."""
    data = dict(data)
    for key in ("debts", "fixed_expenses"):
        data[key] = [dict(item) for item in data.get(key) or []]
        _assign_ids(data[key])
    return plan_from_dict(data)


def preview(data: dict, today: date) -> dict:
    """Projection for a plan that is not saved yet (wizard review step)."""
    plan = prepare_plan(data)
    projection = project(plan, [], today)
    return {
        "plan": plan_to_dict(plan),
        "payoff_month": projection.payoff_month,
        "debt_payoff": projection.debt_payoff,
        "available": plan.available,
        "total_debt": sum(d.original_total for d in plan.debts),
        "months": [
            {"month": r.month, "remaining": r.remaining_total, "deficit": r.deficit}
            for r in projection.rows
            if projection.payoff_month is None or r.month <= projection.payoff_month
        ][:120],
    }


def import_prompt(language: str, today: date) -> str:
    """Instructions for an AI to write a plan from the user's documents."""
    return plan_import.build_prompt(locale_texts(language), today)


def read_import(text: str, language: str, today: date) -> dict:
    """Read a plan written by an AI and preview it; nothing is saved."""
    if len(text or "") > MAX_IMPORT_CHARS:
        raise InputError("response_too_long", maximum=MAX_IMPORT_CHARS)
    texts = locale_texts(language)
    defaults = list(texts["wizard"]["default_categories"].values())
    data = plan_import.extract(text)
    result = plan_import.to_plan(data, today, language=language, default_categories=defaults, new_id=_new_id)
    shown = preview(result["plan"], today)
    log.info("Plan read from an AI answer (%d debts)", len(result["plan"]["debts"]))
    return shown | {
        "opening_balance": result["opening_balance"],
        "notes": result["notes"],
        "ignored": result["ignored"],
    }


@transactional
def create_plan(
    conn: sqlite3.Connection,
    data: dict,
    today: date,
    *,
    opening_balance: int = 0,
    source: str = "wizard",
    is_demo: bool = False,
    transactions: list[dict] | None = None,
) -> int:
    plan = prepare_plan(data)
    txs = [transaction_from_dict(t) for t in transactions or []]
    if opening_balance:
        # What is in the account right now, as a signed adjustment dated today.
        txs.insert(
            0,
            transaction_from_dict(
                {
                    "type": "balance_adjustment",
                    "date": today.isoformat(),
                    "month": month_of(today),
                    "amount": opening_balance,
                    "note": "",
                }
            ),
        )
    for tx in txs:
        errors = validate_transaction(tx, plan)
        if errors:
            raise InputError.of(errors)
    # The baseline is the plan as created, before anything happened: it is the
    # yardstick for "ahead / late" from now on.
    baseline = create_baseline(plan, [], today)
    plan_id = repository.create_plan(conn, plan, baseline, source=source, is_demo=is_demo)
    for tx in txs:
        repository.add_transaction(conn, plan_id, tx)
    return plan_id


@transactional
def load_demo(conn: sqlite3.Connection, language: str, today: date) -> int:
    """Load the sample plan, shifted to start this month. Replaces any
    previous demo so the button can be pressed twice safely."""
    repository.delete_demo_plans(conn)
    data = demo_plan_dict(language, month_of(today))
    return create_plan(conn, data, today, source="demo", is_demo=True, transactions=demo_transactions(data, today))


@transactional
def delete_demo(conn: sqlite3.Connection) -> int:
    removed = repository.delete_demo_plans(conn)
    ensure_one_active(conn)
    log.info("Sample data deleted (%d plan(s))", removed)
    return removed


def ensure_one_active(conn: sqlite3.Connection) -> None:
    if repository.get_active_plan_id(conn) is None:
        plans = repository.list_plans(conn)
        if plans:
            repository.set_active_plan(conn, plans[-1]["id"])


def list_plans(conn: sqlite3.Connection) -> list[dict]:
    return repository.list_plans(conn)


@transactional
def activate_plan(conn: sqlite3.Connection, plan_id: int) -> None:
    repository.set_active_plan(conn, plan_id)
    log.info("Plan %d is now the active plan", plan_id)


@transactional
def delete_plan(conn: sqlite3.Connection, plan_id: int) -> None:
    if not any(p["id"] == plan_id for p in repository.list_plans(conn)):
        raise LookupError(f"plan {plan_id} not found")
    repository.delete_plan(conn, plan_id)
    ensure_one_active(conn)
    log.info("Plan %d deleted", plan_id)
