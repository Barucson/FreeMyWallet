"""What the dashboard and the timeline show: the engine's analysis as JSON."""

from __future__ import annotations

from datetime import date
from typing import Any

from ..engine import Analysis, analyze, project
from ..engine.models import TX_NEW_CARD_PURCHASE
from ..engine.months import add_months
from .common import ActivePlan, jsonable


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
        debts.append(
            {
                "id": debt.id,
                "name": debt.name,
                "kind": debt.kind,
                "total": total,
                "remaining": remaining,
                "payoff_month": result.projection.debt_payoff.get(debt.id),
                "baseline_payoff": current.version["baseline"].debt_payoff.get(debt.id),
            }
        )

    current_row = next((r for r in result.projection.rows if r.month == result.projection.current_month), None)
    return {
        "today": today.isoformat(),
        "status": jsonable(result.status),
        "comparison": jsonable(result.comparison),
        "payoff_month": result.projection.payoff_month,
        "balance": situation.balance,
        "remaining_total": situation.remaining_total,
        "total_debt": sum(d["total"] for d in debts),
        "debts": debts,
        "cycle": jsonable(situation.cycle),
        "upcoming": jsonable(situation.upcoming),
        "current_month": jsonable(current_row) if current_row else None,
    }


TIMELINE_MAX_MONTHS = 120


def timeline_dict(current: ActivePlan, today: date) -> dict:
    """Month by month: baseline vs actual / projected debt, and payments per debt."""
    plan = current.plan
    baseline = current.version["baseline"]
    projection = project(plan, current.transactions, today)
    rows = {r.month: r for r in projection.rows}

    last = max([*rows, *baseline.months] or [plan.start_month])
    first = min([plan.start_month, *baseline.months])
    months: list[dict[str, Any]] = []
    month = first
    while month <= last and len(months) < TIMELINE_MAX_MONTHS:
        row = rows.get(month)
        planned = baseline.months.get(month)
        months.append(
            {
                "month": month,
                "kind": row.kind if row else ("actual" if month < projection.current_month else "projected"),
                # The baseline only exists from the month it was created on.
                "baseline_remaining": baseline.remaining_at(month)
                if baseline.months and month >= min(baseline.months)
                else None,
                "baseline_paid": (planned.installments + planned.lump_sum + planned.prepaid) if planned else 0,
                "remaining": row.remaining_total if row else 0,
                "remaining_by_debt": row.remaining_by_debt if row else {},
                "paid_by_debt": row.paid_by_debt if row else {},
                "paid": sum(row.paid_by_debt.values()) if row else 0,
                "deficit": row.deficit if row else 0,
                "leftover": row.leftover if row else 0,
            }
        )
        month = add_months(month, 1)

    return {
        "current_month": projection.current_month,
        "payoff_month": projection.payoff_month,
        "baseline_payoff": baseline.payoff_month,
        "truncated": month <= last,
        "debts": [{"id": d.id, "name": d.name, "kind": d.kind} for d in plan.debts],
        "months": months,
    }
