"""Plain data classes used by the calculation engine.

All money values are integers in cents. Never floats: binary floating point
cannot represent most decimal amounts exactly, and rounding errors in a
budgeting tool erode trust quickly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .months import PAYDAY_FIXED_DAY, month_of, payday_for

# Debt kinds
INSTALLMENTS = "installments"  # fixed amounts already committed per month (e.g. a credit card)
LUMP_SUM = "lump_sum"  # a single amount with no fixed schedule (e.g. a family loan)
DEBT_KINDS = (INSTALLMENTS, LUMP_SUM)

# Transaction types
TX_INCOME = "income"
TX_FIXED_EXPENSE_PAID = "fixed_expense_paid"
TX_INSTALLMENT_PAID = "installment_paid"
TX_ALLOWANCE_EXPENSE = "allowance_expense"
TX_LUMP_SUM_PAYMENT = "lump_sum_payment"
TX_PREPAYMENT = "prepayment"
TX_NEW_CARD_PURCHASE = "new_card_purchase"
TX_BALANCE_ADJUSTMENT = "balance_adjustment"
TX_TYPES = (
    TX_INCOME,
    TX_FIXED_EXPENSE_PAID,
    TX_INSTALLMENT_PAID,
    TX_ALLOWANCE_EXPENSE,
    TX_LUMP_SUM_PAYMENT,
    TX_PREPAYMENT,
    TX_NEW_CARD_PURCHASE,
    TX_BALANCE_ADJUSTMENT,
)

PAYMENT_METHODS = ("pix", "debit", "cash", "card")


@dataclass(frozen=True)
class PaydayRule:
    kind: str = PAYDAY_FIXED_DAY
    day: int = 5

    def payday(self, month: str) -> date:
        return payday_for(month, self.kind, self.day)


@dataclass
class FixedExpense:
    id: str
    name: str
    amount: int


@dataclass
class Category:
    name: str
    limit: int | None = None


@dataclass
class Debt:
    id: str
    name: str
    kind: str
    installments: dict[str, int] = field(default_factory=dict)  # only for INSTALLMENTS
    amount: int = 0  # only for LUMP_SUM

    @property
    def original_total(self) -> int:
        if self.kind == INSTALLMENTS:
            return sum(self.installments.values())
        return self.amount


@dataclass
class StatusThresholds:
    # More than this many months late is red; 1..this is yellow.
    red_delay_months: int = 1
    # Allowance spending may exceed the expected pace by this % before turning yellow.
    pace_tolerance_pct: int = 0


@dataclass
class Plan:
    name: str
    start_date: date
    monthly_income: int
    payday: PaydayRule
    fixed_expenses: list[FixedExpense]
    allowance: int
    categories: list[Category]
    debts: list[Debt]
    priority: list[str] = field(default_factory=list)  # debt ids, see priority_order()
    currency: str = "BRL"
    locale: str = "pt-BR"
    thresholds: StatusThresholds = field(default_factory=StatusThresholds)

    @property
    def start_month(self) -> str:
        return month_of(self.start_date)

    @property
    def fixed_total(self) -> int:
        return sum(f.amount for f in self.fixed_expenses)

    @property
    def available(self) -> int:
        """Money left each month for debts: income - fixed expenses - allowance."""
        return self.monthly_income - self.fixed_total - self.allowance

    def debt_by_id(self, debt_id: str) -> Debt | None:
        return next((d for d in self.debts if d.id == debt_id), None)

    def priority_order(self) -> list[str]:
        """Debt ids in the order extra money is applied, after the month's
        installments (which are always paid first).

        A lump-sum debt in this list receives payments until it is paid off;
        an installments debt receives prepayments starting from its most
        distant month. Debts missing from ``priority`` are appended using the
        default rule: lump sums first, then installment debts, each in the
        order they appear in the plan.
        """
        known = {d.id for d in self.debts}
        order: list[str] = []
        for debt_id in self.priority:
            if debt_id in known and debt_id not in order:
                order.append(debt_id)
        for kind in (LUMP_SUM, INSTALLMENTS):
            for debt in self.debts:
                if debt.kind == kind and debt.id not in order:
                    order.append(debt.id)
        return order


@dataclass
class Transaction:
    """Something that actually happened. Which optional fields are used
    depends on ``type`` (see ``serialization.TX_FIELDS``)."""

    type: str
    date: date
    month: str  # competence month, YYYY-MM
    amount: int  # always > 0, except balance_adjustment which is signed
    note: str = ""
    id: int | None = None
    fixed_expense_id: str | None = None
    debt_id: str | None = None
    installment_month: str | None = None
    category: str | None = None
    method: str | None = None
    discount: int = 0  # prepayment: discount obtained
    months: dict[str, int] = field(default_factory=dict)  # prepayment: month -> amount abated
    installments_count: int | None = None  # new_card_purchase
    first_month: str | None = None  # new_card_purchase


@dataclass
class BaselineMonth:
    installments: int  # installments planned to be paid that month
    lump_sum: int  # planned payments to lump-sum debts
    prepaid: int  # planned prepayments
    remaining: int  # total debt left at the end of the month


@dataclass
class Baseline:
    """The schedule projected when a plan version was created: the yardstick
    used to tell whether the user is ahead of or behind the plan."""

    payoff_month: str | None
    debt_payoff: dict[str, str | None]
    months: dict[str, BaselineMonth]

    def remaining_at(self, month: str) -> int:
        if not self.months:
            return 0
        keys = sorted(self.months)
        if month in self.months:
            return self.months[month].remaining
        if month < keys[0]:
            return self.months[keys[0]].remaining
        return self.months[keys[-1]].remaining  # after the last month: stays as it ended
