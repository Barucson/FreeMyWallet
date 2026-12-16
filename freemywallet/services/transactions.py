"""Entries: validate against the plan, simulate, save, edit and delete."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from ..db import repository
from ..engine import analyze, transaction_from_dict, transaction_to_dict, validate_transaction
from ..engine.errors import InputError
from ..engine.models import Plan
from ..engine.months import months_between
from .common import ActivePlan, jsonable, transactional


def _parse_transaction(plan: Plan, data: dict) -> Any:
    data = dict(data)
    data.pop("id", None)
    tx = transaction_from_dict(data)
    errors = validate_transaction(tx, plan)
    if errors:
        raise InputError.of(errors)
    return tx


def simulate_transaction(current: ActivePlan, data: dict, today: date, replace_id: int | None = None) -> dict:
    """What an entry would do to the payoff, before it is saved (used to
    warn about new card purchases). ``replace_id``: the entry being edited,
    left out of the "after" picture."""
    tx = _parse_transaction(current.plan, data)
    baseline = current.version["baseline"]
    before = analyze(current.plan, baseline, current.transactions, today)
    others = [t for t in current.transactions if replace_id is None or t.id != replace_id]
    after = analyze(current.plan, baseline, [*others, tx], today)
    p1, p2 = before.projection.payoff_month, after.projection.payoff_month
    return {
        "before_payoff": p1,
        "after_payoff": p2,
        "shift_months": months_between(p1, p2) if p1 and p2 else None,
        "extra_debt": after.situation.remaining_total - before.situation.remaining_total,
        "after_status": jsonable(after.status),
    }


def list_transactions(current: ActivePlan, limit: int | None = None) -> list[dict]:
    # Newest first: the UI shows the latest entries at the top.
    txs = sorted(current.transactions, key=lambda t: (t.date, t.id or 0), reverse=True)
    return [transaction_to_dict(t) for t in txs[:limit]]


@transactional
def add_transaction(conn: sqlite3.Connection, current: ActivePlan, data: dict) -> dict:
    tx = _parse_transaction(current.plan, data)
    tx.id = repository.add_transaction(conn, current.id, tx)
    return transaction_to_dict(tx)


@transactional
def update_transaction(conn: sqlite3.Connection, current: ActivePlan, tx_id: int, data: dict) -> dict:
    tx = _parse_transaction(current.plan, data)
    repository.update_transaction(conn, current.id, tx_id, tx)
    tx.id = tx_id
    return transaction_to_dict(tx)


@transactional
def delete_transaction(conn: sqlite3.Connection, current: ActivePlan, tx_id: int) -> None:
    repository.delete_transaction(conn, current.id, tx_id)
