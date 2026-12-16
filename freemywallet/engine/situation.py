"""The current situation: account balance, debts left, the allowance cycle."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .ledger import build_state
from .models import (
    INSTALLMENTS,
    TX_ALLOWANCE_EXPENSE,
    TX_BALANCE_ADJUSTMENT,
    TX_FIXED_EXPENSE_PAID,
    TX_INCOME,
    TX_INSTALLMENT_PAID,
    TX_LUMP_SUM_PAYMENT,
    TX_PREPAYMENT,
    Plan,
    Transaction,
)
from .months import cycle_bounds, month_of

_CASH_OUT = {
    TX_FIXED_EXPENSE_PAID,
    TX_INSTALLMENT_PAID,
    TX_ALLOWANCE_EXPENSE,
    TX_LUMP_SUM_PAYMENT,
    TX_PREPAYMENT,
}


@dataclass
class CategorySpend:
    name: str
    limit: int | None
    spent: int


@dataclass
class Cycle:
    start: date  # payday that opened the cycle
    end: date  # next payday (exclusive)
    days_total: int
    days_elapsed: int  # including today
    days_left: int  # including today
    allowance: int
    spent: int
    remaining: int  # may be negative when overspent
    per_day: int  # how much can still be spent per day until the next payday
    expected_spent: int  # spending if the allowance were spent evenly up to today
    over_pace: bool
    categories: list[CategorySpend] = field(default_factory=list)


@dataclass
class Upcoming:
    kind: str  # installment | fixed | payday
    ref: str  # debt id / fixed expense id / ""
    name: str
    amount: int
    due: str  # YYYY-MM for bills, ISO date for payday
    # Installments only: part of the amount is from months before this one.
    overdue: bool = False


@dataclass
class Situation:
    today: date
    balance: int
    remaining_total: int
    remaining_by_debt: dict[str, int]
    cycle: Cycle
    upcoming: list[Upcoming]


def account_balance(transactions: list[Transaction]) -> int:
    """Money in the account according to what was registered.

    Every allowance expense counts as money leaving the account, whatever the
    payment method: the allowance is money set aside for the month, so a
    small card purchase is assumed to be covered by it. Purchases that should
    become debt go in as ``new_card_purchase`` instead (no cash effect).
    """
    balance = 0
    for tx in transactions:
        if tx.type == TX_INCOME:
            balance += tx.amount
        elif tx.type in _CASH_OUT:
            balance -= tx.amount
        elif tx.type == TX_BALANCE_ADJUSTMENT:
            balance += tx.amount  # signed
    return balance


def cycle_info(plan: Plan, transactions: list[Transaction], today: date) -> Cycle:
    start, end = cycle_bounds(today, plan.payday.kind, plan.payday.day)
    days_total = (end - start).days
    days_elapsed = (today - start).days + 1
    days_left = (end - today).days  # >= 1 because today < end

    spending = [t for t in transactions if t.type == TX_ALLOWANCE_EXPENSE and start <= t.date < end]
    spent = sum(t.amount for t in spending)
    remaining = plan.allowance - spent
    # Integer division rounds down: better to suggest a cent less than a cent too much.
    per_day = max(remaining, 0) // days_left
    expected = plan.allowance * days_elapsed // days_total
    tolerance = plan.thresholds.pace_tolerance_pct
    over_pace = spent * 100 > expected * (100 + tolerance)

    by_category: dict[str, int] = {}
    for t in spending:
        by_category[t.category or ""] = by_category.get(t.category or "", 0) + t.amount
    categories = [CategorySpend(c.name, c.limit, by_category.pop(c.name, 0)) for c in plan.categories]
    # Categories that were removed from the plan but still have spending.
    categories += [CategorySpend(name, None, amount) for name, amount in by_category.items()]

    return Cycle(
        start=start,
        end=end,
        days_total=days_total,
        days_elapsed=days_elapsed,
        days_left=days_left,
        allowance=plan.allowance,
        spent=spent,
        remaining=remaining,
        per_day=per_day,
        expected_spent=expected,
        over_pace=over_pace,
        categories=categories,
    )


def current_situation(plan: Plan, transactions: list[Transaction], today: date) -> Situation:
    state = build_state(plan, transactions)
    cycle = cycle_info(plan, transactions, today)
    month = month_of(today)

    upcoming: list[Upcoming] = []
    for debt in plan.debts:
        if debt.kind != INSTALLMENTS:
            continue
        schedule = state.schedules.get(debt.id, {})
        due = sum(v for m, v in schedule.items() if m <= month)
        if due > 0:
            overdue = any(v > 0 for m, v in schedule.items() if m < month)
            upcoming.append(Upcoming("installment", debt.id, debt.name, due, month, overdue))
    for fixed in plan.fixed_expenses:
        paid = sum(
            t.amount
            for t in transactions
            if t.type == TX_FIXED_EXPENSE_PAID and t.fixed_expense_id == fixed.id and t.month == month
        )
        if fixed.amount - paid > 0:
            upcoming.append(Upcoming("fixed", fixed.id, fixed.name, fixed.amount - paid, month))
    upcoming.append(Upcoming("payday", "", "", plan.monthly_income, cycle.end.isoformat()))

    return Situation(
        today=today,
        balance=account_balance(transactions),
        remaining_total=state.total(),
        remaining_by_debt=state.remaining_by_debt(),
        cycle=cycle,
        upcoming=upcoming,
    )
