"""Application services: glue between the HTTP layer, the database and the engine.

Routes stay thin and the engine stays pure; everything that needs both a
connection and a calculation lives here. Errors meant for the user are raised
as ``ValueError`` (bad input) or ``LookupError`` (missing data).
"""

from __future__ import annotations

import dataclasses
import re
import sqlite3
import unicodedata
import uuid
from datetime import date
from typing import Any

from .db import repository
from .demo import demo_plan_dict, demo_transactions
from .engine import (
    Analysis,
    analyze,
    create_baseline,
    plan_from_dict,
    plan_to_dict,
    project,
    transaction_from_dict,
    transaction_to_dict,
    validate_transaction,
)
from .engine.models import TX_NEW_CARD_PURCHASE, Plan
from .engine.months import month_of


# ---------------------------------------------------------------- ids


def _slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:24] or "item"


def _assign_ids(items: list[dict]) -> None:
    """Give every debt / fixed expense a stable id. Ids never change after
    creation, so renaming an item keeps its history."""
    for item in items:
        if not item.get("id"):
            item["id"] = f"{_slug(str(item.get('name', '')))}-{uuid.uuid4().hex[:6]}"


# ---------------------------------------------------------------- plans


@dataclasses.dataclass
class ActivePlan:
    id: int
    is_demo: bool
    version: dict  # repository.get_current_version()
    transactions: list

    @property
    def plan(self) -> Plan:
        return self.version["plan"]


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
        txs.insert(0, transaction_from_dict({
            "type": "balance_adjustment", "date": today.isoformat(), "month": month_of(today),
            "amount": opening_balance, "note": "",
        }))
    for tx in txs:
        errors = validate_transaction(tx, plan)
        if errors:
            raise ValueError("; ".join(errors))
    # The baseline is the plan as created, before anything happened: it is the
    # yardstick for "ahead / late" from now on.
    baseline = create_baseline(plan, [], today)
    plan_id = repository.create_plan(conn, plan, baseline, source=source, is_demo=is_demo)
    for tx in txs:
        repository.add_transaction(conn, plan_id, tx)
    return plan_id


def load_demo(conn: sqlite3.Connection, language: str, today: date) -> int:
    """Load the sample plan, shifted to start this month. Replaces any
    previous demo so the button can be pressed twice safely."""
    repository.delete_demo_plans(conn)
    data = demo_plan_dict(language, month_of(today))
    return create_plan(
        conn, data, today, source="demo", is_demo=True, transactions=demo_transactions(data, today)
    )


def delete_demo(conn: sqlite3.Connection) -> int:
    removed = repository.delete_demo_plans(conn)
    _ensure_one_active(conn)
    return removed


def _ensure_one_active(conn: sqlite3.Connection) -> None:
    if repository.get_active_plan_id(conn) is None:
        plans = repository.list_plans(conn)
        if plans:
            repository.set_active_plan(conn, plans[-1]["id"])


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


# ---------------------------------------------------------------- analysis


def _jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value):
        return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def analysis_dict(current: ActivePlan, today: date) -> dict:
    plan = current.plan
    result: Analysis = analyze(plan, current.version["baseline"], current.transactions, today)
    situation = result.situation

    # Progress per debt: how much of everything ever owed is gone. New card
    # purchases add to what was owed, so the bar does not jump backwards.
    added: dict[str, int] = {}
    for tx in current.transactions:
        if tx.type == TX_NEW_CARD_PURCHASE and tx.debt_id:
            added[tx.debt_id] = added.get(tx.debt_id, 0) + tx.amount
    debts = []
    for debt in plan.debts:
        total = debt.original_total + added.get(debt.id, 0)
        remaining = situation.remaining_by_debt.get(debt.id, 0)
        debts.append({
            "id": debt.id,
            "name": debt.name,
            "kind": debt.kind,
            "total": total,
            "remaining": remaining,
            "payoff_month": result.projection.debt_payoff.get(debt.id),
            "baseline_payoff": current.version["baseline"].debt_payoff.get(debt.id),
        })

    current_row = next((r for r in result.projection.rows if r.month == result.projection.current_month), None)
    return {
        "today": today.isoformat(),
        "status": _jsonable(result.status),
        "comparison": _jsonable(result.comparison),
        "payoff_month": result.projection.payoff_month,
        "balance": situation.balance,
        "remaining_total": situation.remaining_total,
        "total_debt": sum(d["total"] for d in debts),
        "debts": debts,
        "cycle": _jsonable(situation.cycle),
        "upcoming": _jsonable(situation.upcoming),
        "current_month": _jsonable(current_row) if current_row else None,
    }


# ---------------------------------------------------------------- transactions


def _parse_transaction(plan: Plan, data: dict) -> Any:
    data = dict(data)
    data.pop("id", None)
    tx = transaction_from_dict(data)
    errors = validate_transaction(tx, plan)
    if errors:
        raise ValueError("; ".join(errors))
    return tx


def list_transactions(current: ActivePlan, limit: int | None = None) -> list[dict]:
    # Newest first: the UI shows the latest entries at the top.
    txs = sorted(current.transactions, key=lambda t: (t.date, t.id or 0), reverse=True)
    return [transaction_to_dict(t) for t in txs[:limit]]


def add_transaction(conn: sqlite3.Connection, current: ActivePlan, data: dict) -> dict:
    tx = _parse_transaction(current.plan, data)
    tx.id = repository.add_transaction(conn, current.id, tx)
    return transaction_to_dict(tx)


def update_transaction(conn: sqlite3.Connection, current: ActivePlan, tx_id: int, data: dict) -> dict:
    tx = _parse_transaction(current.plan, data)
    repository.update_transaction(conn, current.id, tx_id, tx)
    tx.id = tx_id
    return transaction_to_dict(tx)


def delete_transaction(conn: sqlite3.Connection, current: ActivePlan, tx_id: int) -> None:
    repository.delete_transaction(conn, current.id, tx_id)
