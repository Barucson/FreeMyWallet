"""Debt state: how much is still owed, after applying transactions."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import date

from .models import (
    INSTALLMENTS,
    LUMP_SUM,
    TX_INSTALLMENT_PAID,
    TX_LUMP_SUM_PAYMENT,
    TX_NEW_CARD_PURCHASE,
    TX_PREPAYMENT,
    Plan,
    Transaction,
)
from .months import add_months


@dataclass
class DebtState:
    # installments debt id -> {month: amount still owed for that month}
    schedules: dict[str, dict[str, int]]
    # lump-sum debt id -> amount still owed
    lump: dict[str, int]

    def copy(self) -> "DebtState":
        return copy.deepcopy(self)

    def remaining(self, debt_id: str) -> int:
        if debt_id in self.schedules:
            return sum(self.schedules[debt_id].values())
        return self.lump.get(debt_id, 0)

    def remaining_by_debt(self) -> dict[str, int]:
        result = {debt_id: sum(s.values()) for debt_id, s in self.schedules.items()}
        result.update(self.lump)
        return result

    def total(self) -> int:
        return sum(self.remaining_by_debt().values())


def initial_state(plan: Plan) -> DebtState:
    schedules: dict[str, dict[str, int]] = {}
    lump: dict[str, int] = {}
    for debt in plan.debts:
        if debt.kind == INSTALLMENTS:
            schedules[debt.id] = {m: v for m, v in debt.installments.items() if v > 0}
        elif debt.kind == LUMP_SUM:
            lump[debt.id] = debt.amount
    return DebtState(schedules, lump)


def reduce_latest_first(schedule: dict[str, int], value: int) -> tuple[dict[str, int], int]:
    """Abate ``value`` from the most distant months first.

    Why the most distant: prepaying the last installments shortens the debt
    (the payoff month moves earlier) without touching the near months, whose
    bills are usually already closed.
    Returns (amount abated per month, leftover that did not fit).
    """
    applied: dict[str, int] = {}
    for month in sorted(schedule, reverse=True):
        if value <= 0:
            break
        take = min(schedule[month], value)
        if take > 0:
            schedule[month] -= take
            applied[month] = take
            value -= take
    _drop_zeros(schedule)
    return applied, value


def split_purchase(total: int, count: int, first_month: str) -> dict[str, int]:
    """Split a purchase into ``count`` monthly installments.

    Cents that do not divide evenly go to the first installment, which is
    how most card issuers do it (R$ 100,00 in 3x = 33,34 + 33,33 + 33,33).
    """
    base, rest = divmod(total, count)
    parts = {add_months(first_month, i): base for i in range(count)}
    parts[first_month] += rest
    return parts


def apply_transaction(state: DebtState, tx: Transaction) -> None:
    """Update the debt state with one transaction (cash-only types are ignored)."""
    if tx.type == TX_INSTALLMENT_PAID:
        schedule = state.schedules.get(tx.debt_id or "")
        if schedule is None:
            return
        month = tx.installment_month or tx.month
        take = min(schedule.get(month, 0), tx.amount)
        if take:
            schedule[month] -= take
        # Paying more than that month's installment is treated as a prepayment.
        reduce_latest_first(schedule, tx.amount - take)
        _drop_zeros(schedule)

    elif tx.type == TX_LUMP_SUM_PAYMENT:
        if tx.debt_id in state.lump:
            state.lump[tx.debt_id] = max(0, state.lump[tx.debt_id] - tx.amount)

    elif tx.type == TX_PREPAYMENT:
        schedule = state.schedules.get(tx.debt_id or "")
        if schedule is None:
            return
        # A discount means the debt drops by more than the cash paid.
        value = tx.amount + tx.discount
        for month, amount in sorted(tx.months.items()):
            take = min(schedule.get(month, 0), amount, value)
            if take:
                schedule[month] -= take
                value -= take
        reduce_latest_first(schedule, value)

    elif tx.type == TX_NEW_CARD_PURCHASE:
        schedule = state.schedules.get(tx.debt_id or "")
        if schedule is None or not tx.installments_count or not tx.first_month:
            return
        for month, amount in split_purchase(tx.amount, tx.installments_count, tx.first_month).items():
            schedule[month] = schedule.get(month, 0) + amount


def tx_sort_key(tx: Transaction) -> tuple[date, int]:
    return (tx.date, tx.id or 0)


def build_state(plan: Plan, transactions: list[Transaction]) -> DebtState:
    state = initial_state(plan)
    for tx in sorted(transactions, key=tx_sort_key):
        apply_transaction(state, tx)
    return state


def _drop_zeros(schedule: dict[str, int]) -> None:
    for month in [m for m, v in schedule.items() if v <= 0]:
        del schedule[month]
