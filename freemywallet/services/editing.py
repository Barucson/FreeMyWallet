"""Editing the active plan: new versions, reverting, settings, and the check
that an edit never orphans registered entries.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from datetime import date

from ..db import repository
from ..engine import Analysis, analyze, create_baseline, plan_to_dict, validate_transaction
from ..engine.errors import InputError
from ..engine.models import Category, Plan
from .common import ActivePlan, jsonable, transactional
from .plans import prepare_plan


class PlanEditError(ValueError):
    """An edit that the registered entries would not survive, such as removing
    a debt that has payments. ``code`` and ``params`` let the UI translate it."""

    def __init__(self, code: str, **params: str) -> None:
        super().__init__(f"{code}: {params}")
        self.code = code
        self.params = params


def _check_entries(old: Plan, new: Plan, transactions: list) -> None:
    for tx in transactions:
        if tx.debt_id is not None:
            debt = new.debt_by_id(tx.debt_id)
            before = old.debt_by_id(tx.debt_id)
            name = before.name if before else tx.debt_id
            if debt is None:
                raise PlanEditError("debt_in_use", name=name)
            if validate_transaction(tx, new):
                raise PlanEditError("debt_kind_in_use", name=name)
        if tx.fixed_expense_id is not None and not any(f.id == tx.fixed_expense_id for f in new.fixed_expenses):
            old_fixed = next((f for f in old.fixed_expenses if f.id == tx.fixed_expense_id), None)
            raise PlanEditError("fixed_in_use", name=old_fixed.name if old_fixed else tx.fixed_expense_id)
        if tx.category is not None and not any(c.name == tx.category for c in new.categories):
            raise PlanEditError("category_in_use", name=tx.category)


def edited(current: ActivePlan, data: dict, category_renames: dict[str, str] | None) -> tuple[Plan, list]:
    """The edited plan plus the entries as they will look after the edit."""
    plan = prepare_plan(data)
    renames = {k: v for k, v in (category_renames or {}).items() if k != v}
    old_names = {c.name for c in current.plan.categories}
    new_names = {c.name for c in plan.categories}
    for old, new in renames.items():
        if not isinstance(old, str) or not isinstance(new, str) or old not in old_names or new not in new_names:
            raise InputError("invalid_rename", old=str(old), new=str(new))
    txs = [
        dataclasses.replace(tx, category=renames[tx.category]) if tx.category in renames else tx
        for tx in current.transactions
    ]
    _check_entries(current.plan, plan, txs)
    return plan, txs


def summary(result: Analysis) -> dict:
    return {
        "payoff_month": result.projection.payoff_month,
        "baseline_payoff": result.comparison.baseline_payoff,
        "delay_months": result.comparison.delay_months,
        "remaining_total": result.situation.remaining_total,
        "deficit_months": result.projection.deficit_months[:12],
        "status": jsonable(result.status),
    }


def simulate_edit(
    current: ActivePlan,
    data: dict,
    today: date,
    *,
    reset_baseline: bool = False,
    category_renames: dict[str, str] | None = None,
) -> dict:
    """Before / after of an edit, without saving anything."""
    plan, txs = edited(current, data, category_renames)
    baseline = create_baseline(plan, txs, today) if reset_baseline else current.version["baseline"]
    before = analyze(current.plan, current.version["baseline"], current.transactions, today)
    after = analyze(plan, baseline, txs, today)
    return {"before": summary(before), "after": summary(after)}


@transactional
def update_plan(
    conn: sqlite3.Connection,
    current: ActivePlan,
    data: dict,
    today: date,
    *,
    reset_baseline: bool = False,
    category_renames: dict[str, str] | None = None,
    note: str = "",
) -> None:
    """Save an edit as a new version. The baseline is carried over unless
    the user asks to reset it (see docs/ENGINE.md, "Baseline and status")."""
    plan, txs = edited(current, data, category_renames)
    baseline = create_baseline(plan, txs, today) if reset_baseline else current.version["baseline"]
    repository.add_version(
        conn,
        current.id,
        plan,
        baseline,
        source="edit",
        note=note,
        category_renames={k: v for k, v in (category_renames or {}).items() if k != v},
    )


def list_versions(conn: sqlite3.Connection, current: ActivePlan) -> list[dict]:
    return repository.list_versions(conn, current.id)


@transactional
def revert(conn: sqlite3.Connection, current: ActivePlan, version_id: int) -> int:
    """Go back to an older version by copying it (plan and baseline) into a
    new version, so the history is never rewritten."""
    target = repository.get_version(conn, version_id)
    if target["plan_id"] != current.id:
        raise LookupError(f"plan version {version_id} not found")
    plan: Plan = target["plan"]
    # Categories renamed or added after that version still have entries:
    # keep them (without a limit) instead of refusing the revert.
    known = {c.name for c in plan.categories}
    for tx in current.transactions:
        if tx.category is not None and tx.category not in known:
            plan.categories.append(Category(name=tx.category))
            known.add(tx.category)
    _check_entries(current.plan, plan, current.transactions)
    return repository.add_version(
        conn, current.id, plan, target["baseline"], source="revert", note=str(target["version"])
    )


@transactional
def update_settings(
    conn: sqlite3.Connection, current: ActivePlan, today: date, *, currency: str, locale: str, thresholds: dict
) -> bool:
    """Currency, number format and status limits live in the plan, so a
    change is saved as a new version (source "settings") like any edit. The
    baseline is kept. Returns False when nothing changed."""
    data = plan_to_dict(current.plan)
    new = data | {"currency": currency.upper(), "locale": locale, "thresholds": thresholds}
    if new == data:
        return False
    plan, _ = edited(current, new, None)  # also refuses a change the entries would not survive
    repository.add_version(conn, current.id, plan, current.version["baseline"], source="settings")
    return True
