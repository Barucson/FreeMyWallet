"""Month-by-month projection of where the money goes until every debt is paid.

The timeline has three kinds of rows:

* ``actual``: months before the current one. Only what was registered
  (transactions with that competence month) is shown. Nothing is guessed.
* ``current``: this month. Payments already made are kept, and the rest of
  the month's money is projected following the plan.
* ``projected``: future months, fully following the plan.

Installments that were due in past months and never registered as paid stay
in the debt and come back as overdue (arrears) in the current month: an
unregistered payment is treated as an unpaid one.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from .ledger import (
    DebtState,
    apply_transaction,
    initial_state,
    reduce_latest_first,
    tx_sort_key,
)
from .models import (
    INSTALLMENTS,
    LUMP_SUM,
    TX_ALLOWANCE_EXPENSE,
    TX_FIXED_EXPENSE_PAID,
    TX_INCOME,
    TX_INSTALLMENT_PAID,
    TX_LUMP_SUM_PAYMENT,
    TX_PREPAYMENT,
    Plan,
    Transaction,
)
from .months import add_months, month_of, month_range

# Stop projecting after 30 years: past that the plan clearly does not work,
# and the payoff month is reported as None ("not at this pace").
HORIZON_MONTHS = 360

ACTUAL = "actual"
CURRENT = "current"
PROJECTED = "projected"


@dataclass
class MonthRow:
    month: str
    kind: str  # actual | current | projected
    available: int  # money for debts this month (income - fixed - allowance)
    due: int  # installments due this month, including overdue ones
    paid_due: int  # paid towards installments due
    lump_sum: dict[str, int] = field(default_factory=dict)  # debt id -> paid
    prepaid: dict[str, int] = field(default_factory=dict)  # debt id -> cash used to prepay
    paid_by_debt: dict[str, int] = field(default_factory=dict)  # debt id -> all cash paid
    deficit: int = 0  # money missing to cover the month's obligations
    leftover: int = 0  # money left after all debts got what they could
    remaining_total: int = 0  # debt left at the end of the month
    remaining_by_debt: dict[str, int] = field(default_factory=dict)


@dataclass
class Projection:
    rows: list[MonthRow]
    current_month: str
    debt_payoff: dict[str, str | None]  # debt id -> month it is fully paid (None: not within horizon)
    payoff_month: str | None  # month every debt is paid

    @property
    def deficit_months(self) -> list[str]:
        return [r.month for r in self.rows if r.deficit > 0]

    @property
    def has_deficit(self) -> bool:
        return bool(self.deficit_months)

    def row(self, month: str) -> MonthRow | None:
        return next((r for r in self.rows if r.month == month), None)


def project(
    plan: Plan,
    transactions: list[Transaction],
    today: date,
    horizon: int = HORIZON_MONTHS,
) -> Projection:
    start = plan.start_month
    current = max(month_of(today), start)
    txs = sorted(transactions, key=tx_sort_key)
    by_month: dict[str, list[Transaction]] = defaultdict(list)
    for tx in txs:
        by_month[tx.month].append(tx)

    state = initial_state(plan)
    for tx in txs:
        if tx.month < start:
            apply_transaction(state, tx)

    rows: list[MonthRow] = []

    # Past months: replay what really happened.
    for month in month_range(start, add_months(current, -1)):
        for tx in by_month.get(month, []):
            apply_transaction(state, tx)
        rows.append(_actual_row(plan, state, month, by_month.get(month, [])))

    # Everything registered from the current month on is already a fact.
    for tx in txs:
        if tx.month >= current:
            apply_transaction(state, tx)

    month = current
    for i in range(horizon):
        if i > 0 and state.total() == 0:
            break
        if i == 0:
            current_txs = by_month.get(current, [])
            already = _debt_payments(current_txs)
            row = _project_month(plan, state, month, _current_month_free(plan, current_txs), CURRENT)
            _merge_payments(row, already)
        else:
            row = _project_month(plan, state, month, plan.available, PROJECTED)
        rows.append(row)
        month = add_months(month, 1)

    debt_payoff = {d.id: _payoff_month(rows, d.id) for d in plan.debts}
    if not plan.debts:
        payoff = start
    elif any(v is None for v in debt_payoff.values()):
        payoff = None
    else:
        payoff = max(v for v in debt_payoff.values() if v is not None)
    return Projection(rows=rows, current_month=current, debt_payoff=debt_payoff, payoff_month=payoff)


def _project_month(plan: Plan, state: DebtState, month: str, free: int, kind: str) -> MonthRow:
    """Allocate ``free`` money for one month following the priority rules.

    1. Installments due this month (and overdue ones, oldest first): mandatory.
    2. Then each debt in ``plan.priority_order()``: lump sums are paid down,
       installment debts are prepaid from their most distant month.
    Whatever is left over stays in the account.
    """
    debts = {d.id: d for d in plan.debts}
    paid_by_debt: dict[str, int] = defaultdict(int)
    cash = free

    # 1. Due installments, oldest month first so overdue ones are settled first.
    due_items = sorted(
        (m, debt_id)
        for debt_id, schedule in state.schedules.items()
        for m in schedule
        if m <= month
    )
    due = sum(state.schedules[debt_id][m] for m, debt_id in due_items)
    paid_due = 0
    for m, debt_id in due_items:
        take = min(state.schedules[debt_id][m], max(cash, 0))
        if take:
            state.schedules[debt_id][m] -= take
            paid_due += take
            paid_by_debt[debt_id] += take
            cash -= take
    # Unpaid installments stay in the schedule and become arrears next month.
    deficit = max(0, due - free)

    # 2. Extra money, in priority order.
    lump_paid: dict[str, int] = {}
    prepaid: dict[str, int] = {}
    for debt_id in plan.priority_order():
        if cash <= 0:
            break
        debt = debts[debt_id]
        if debt.kind == LUMP_SUM:
            take = min(cash, state.lump.get(debt_id, 0))
            if take:
                state.lump[debt_id] -= take
                lump_paid[debt_id] = take
        elif debt.kind == INSTALLMENTS:
            applied, _ = reduce_latest_first(state.schedules[debt_id], cash)
            take = sum(applied.values())
            if take:
                prepaid[debt_id] = take
        else:  # pragma: no cover - validated earlier
            take = 0
        if take:
            paid_by_debt[debt_id] += take
            cash -= take

    for schedule in state.schedules.values():
        for m in [m for m, v in schedule.items() if v <= 0]:
            del schedule[m]

    return MonthRow(
        month=month,
        kind=kind,
        available=free,
        due=due,
        paid_due=paid_due,
        lump_sum=lump_paid,
        prepaid=prepaid,
        paid_by_debt=dict(paid_by_debt),
        deficit=deficit,
        leftover=max(cash, 0),
        remaining_total=state.total(),
        remaining_by_debt=state.remaining_by_debt(),
    )


def _actual_row(plan: Plan, state: DebtState, month: str, txs: list[Transaction]) -> MonthRow:
    income = sum(t.amount for t in txs if t.type == TX_INCOME)
    fixed = sum(t.amount for t in txs if t.type == TX_FIXED_EXPENSE_PAID)
    allowance = sum(t.amount for t in txs if t.type == TX_ALLOWANCE_EXPENSE)
    available = income - fixed - allowance
    payments = _debt_payments(txs)
    paid_total = sum(payments["by_debt"].values())
    return MonthRow(
        month=month,
        kind=ACTUAL,
        available=available,
        due=payments["due"],
        paid_due=payments["due"],
        lump_sum=payments["lump"],
        prepaid=payments["prepaid"],
        paid_by_debt=payments["by_debt"],
        deficit=0,
        leftover=available - paid_total,
        remaining_total=state.total(),
        remaining_by_debt=state.remaining_by_debt(),
    )


def _current_month_free(plan: Plan, txs: list[Transaction]) -> int:
    """Money still available for debts in the current month.

    Each part uses whichever is larger, the plan or what already happened:
    if the salary has not arrived yet we count on the planned income; if more
    came in, the extra is used. Expenses work the other way (the plan is the
    floor, overspending counts). Debt payments already made this month are
    subtracted because they already reduced the debt.
    """
    income = max(sum(t.amount for t in txs if t.type == TX_INCOME), plan.monthly_income)

    paid_fixed: dict[str, int] = defaultdict(int)
    for t in txs:
        if t.type == TX_FIXED_EXPENSE_PAID:
            paid_fixed[t.fixed_expense_id or ""] += t.amount
    planned_ids = {f.id for f in plan.fixed_expenses}
    fixed = sum(max(paid_fixed.get(f.id, 0), f.amount) for f in plan.fixed_expenses)
    fixed += sum(v for k, v in paid_fixed.items() if k not in planned_ids)

    allowance = max(sum(t.amount for t in txs if t.type == TX_ALLOWANCE_EXPENSE), plan.allowance)
    already_paid = sum(_debt_payments(txs)["by_debt"].values())
    return income - fixed - allowance - already_paid


def _debt_payments(txs: list[Transaction]) -> dict:
    due = 0
    lump: dict[str, int] = defaultdict(int)
    prepaid: dict[str, int] = defaultdict(int)
    by_debt: dict[str, int] = defaultdict(int)
    for t in txs:
        if t.type == TX_INSTALLMENT_PAID:
            due += t.amount
        elif t.type == TX_LUMP_SUM_PAYMENT:
            lump[t.debt_id or ""] += t.amount
        elif t.type == TX_PREPAYMENT:
            prepaid[t.debt_id or ""] += t.amount
        else:
            continue
        by_debt[t.debt_id or ""] += t.amount
    return {"due": due, "lump": dict(lump), "prepaid": dict(prepaid), "by_debt": dict(by_debt)}


def _merge_payments(row: MonthRow, already: dict) -> None:
    """Add payments already made this month to the current-month row."""
    row.available += sum(already["by_debt"].values())
    row.due += already["due"]
    row.paid_due += already["due"]
    for target, source in ((row.lump_sum, already["lump"]), (row.prepaid, already["prepaid"]), (row.paid_by_debt, already["by_debt"])):
        for debt_id, amount in source.items():
            target[debt_id] = target.get(debt_id, 0) + amount


def _payoff_month(rows: list[MonthRow], debt_id: str) -> str | None:
    """First month after which the debt stays at zero."""
    if not rows:
        return None
    last_open = None
    for index, row in enumerate(rows):
        if row.remaining_by_debt.get(debt_id, 0) > 0:
            last_open = index
    if last_open is None:
        return rows[0].month
    if last_open == len(rows) - 1:
        return None  # still owed when the horizon ended
    return rows[last_open + 1].month
