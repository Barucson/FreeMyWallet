"""Conversion between engine objects and plain JSON-friendly dicts, with validation.

Parsing is strict on purpose: money must be an integer number of cents
(``True`` and ``12.5`` are rejected), months must be ``YYYY-MM``. Errors are
raised as ``ValueError`` with a message that names the offending field.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any

from .models import (
    DEBT_KINDS,
    INSTALLMENTS,
    LUMP_SUM,
    PAYMENT_METHODS,
    TX_ALLOWANCE_EXPENSE,
    TX_BALANCE_ADJUSTMENT,
    TX_FIXED_EXPENSE_PAID,
    TX_INCOME,
    TX_INSTALLMENT_PAID,
    TX_LUMP_SUM_PAYMENT,
    TX_NEW_CARD_PURCHASE,
    TX_PREPAYMENT,
    TX_TYPES,
    Baseline,
    BaselineMonth,
    Category,
    Debt,
    FixedExpense,
    PaydayRule,
    Plan,
    StatusThresholds,
    Transaction,
)
from .months import PAYDAY_BUSINESS_DAY, PAYDAY_FIXED_DAY, PAYDAY_KINDS, is_month

# Type-specific transaction fields (on top of type, date, month, amount, note, id).
TX_FIELDS: dict[str, tuple[str, ...]] = {
    TX_INCOME: (),
    TX_FIXED_EXPENSE_PAID: ("fixed_expense_id",),
    TX_INSTALLMENT_PAID: ("debt_id", "installment_month"),
    TX_ALLOWANCE_EXPENSE: ("category", "method"),
    TX_LUMP_SUM_PAYMENT: ("debt_id",),
    TX_PREPAYMENT: ("debt_id", "discount", "months"),
    TX_NEW_CARD_PURCHASE: ("debt_id", "installments_count", "first_month"),
    TX_BALANCE_ADJUSTMENT: (),
}


# ---------------------------------------------------------------- primitives


def _integer(value: Any, name: str, *, minimum: int | None = 0, what: str = "an integer") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be {what}")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _cents(value: Any, name: str, *, minimum: int | None = 0) -> int:
    return _integer(value, name, minimum=minimum, what="an integer number of cents")


def _text(value: Any, name: str, *, required: bool = True) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{name} must not be empty")
    return value


def _month(value: Any, name: str) -> str:
    if not is_month(value):
        raise ValueError(f"{name} must be a month in the format YYYY-MM")
    return value


def _date(value: Any, name: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a date in the format YYYY-MM-DD") from None


def _dict(value: Any, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def _list(value: Any, name: str) -> list:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list")
    return value


# ---------------------------------------------------------------- plan


def plan_from_dict(data: dict) -> Plan:
    data = _dict(data, "plan")
    payday_data = _dict(data.get("payday", {}), "payday")
    kind = payday_data.get("kind", PAYDAY_FIXED_DAY)
    if kind not in PAYDAY_KINDS:
        raise ValueError(f"payday.kind must be one of {', '.join(PAYDAY_KINDS)}")
    day = _integer(payday_data.get("day"), "payday.day", minimum=1)
    if kind == PAYDAY_FIXED_DAY and day > 31:
        raise ValueError("payday.day must be between 1 and 31")
    if kind == PAYDAY_BUSINESS_DAY and day > 23:
        raise ValueError("payday.day must be between 1 and 23 for a business-day rule")

    fixed = [
        FixedExpense(
            id=_text(f.get("id"), f"fixed_expenses[{i}].id"),
            name=_text(f.get("name"), f"fixed_expenses[{i}].name"),
            amount=_cents(f.get("amount"), f"fixed_expenses[{i}].amount"),
        )
        for i, f in enumerate(_list(data.get("fixed_expenses", []), "fixed_expenses"))
    ]
    categories = [
        Category(
            name=_text(c.get("name"), f"categories[{i}].name"),
            limit=None if c.get("limit") is None else _cents(c.get("limit"), f"categories[{i}].limit"),
        )
        for i, c in enumerate(_list(data.get("categories", []), "categories"))
    ]
    debts = [_debt_from_dict(d, i) for i, d in enumerate(_list(data.get("debts", []), "debts"))]
    thresholds_data = _dict(data.get("thresholds", {}), "thresholds")
    defaults = StatusThresholds()
    thresholds = StatusThresholds(
        red_delay_months=_integer(
            thresholds_data.get("red_delay_months", defaults.red_delay_months), "thresholds.red_delay_months"
        ),
        pace_tolerance_pct=_integer(
            thresholds_data.get("pace_tolerance_pct", defaults.pace_tolerance_pct), "thresholds.pace_tolerance_pct"
        ),
    )
    currency = _text(data.get("currency", "BRL"), "currency").upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValueError("currency must be a 3-letter ISO 4217 code (e.g. BRL, USD)")

    plan = Plan(
        name=_text(data.get("name"), "name"),
        start_date=_date(data.get("start_date"), "start_date"),
        monthly_income=_cents(data.get("monthly_income"), "monthly_income"),
        payday=PaydayRule(kind=kind, day=day),
        fixed_expenses=fixed,
        allowance=_cents(data.get("allowance"), "allowance"),
        categories=categories,
        debts=debts,
        priority=[_text(p, "priority[]") for p in _list(data.get("priority", []), "priority")],
        currency=currency,
        locale=_text(data.get("locale", "pt-BR"), "locale"),
        thresholds=thresholds,
    )
    errors = validate_plan(plan)
    if errors:
        raise ValueError("; ".join(errors))
    return plan


def _debt_from_dict(d: Any, i: int) -> Debt:
    d = _dict(d, f"debts[{i}]")
    kind = d.get("kind")
    if kind not in DEBT_KINDS:
        raise ValueError(f"debts[{i}].kind must be one of {', '.join(DEBT_KINDS)}")
    installments: dict[str, int] = {}
    amount = 0
    if kind == INSTALLMENTS:
        for month, value in _dict(d.get("installments", {}), f"debts[{i}].installments").items():
            installments[_month(month, f"debts[{i}].installments key")] = _cents(
                value, f"debts[{i}].installments[{month}]"
            )
    else:
        amount = _cents(d.get("amount"), f"debts[{i}].amount")
    return Debt(
        id=_text(d.get("id"), f"debts[{i}].id"),
        name=_text(d.get("name"), f"debts[{i}].name"),
        kind=kind,
        installments=dict(sorted(installments.items())),
        amount=amount,
    )


def validate_plan(plan: Plan) -> list[str]:
    """Rules that involve more than one field. Returns a list of error messages."""
    errors: list[str] = []

    def unique(values: list[str], label: str) -> None:
        seen: set[str] = set()
        for v in values:
            key = v.casefold()
            if key in seen:
                errors.append(f"duplicate {label}: {v}")
            seen.add(key)

    # Names must be unique because the LLM feedback refers to debts and fixed
    # expenses by name.
    unique([d.id for d in plan.debts], "debt id")
    unique([d.name for d in plan.debts], "debt name")
    unique([f.id for f in plan.fixed_expenses], "fixed expense id")
    unique([f.name for f in plan.fixed_expenses], "fixed expense name")
    unique([c.name for c in plan.categories], "category name")
    known = {d.id for d in plan.debts}
    for debt_id in plan.priority:
        if debt_id not in known:
            errors.append(f"priority refers to unknown debt id: {debt_id}")
    return errors


def plan_to_dict(plan: Plan) -> dict:
    return {
        "name": plan.name,
        "start_date": plan.start_date.isoformat(),
        "currency": plan.currency,
        "locale": plan.locale,
        "monthly_income": plan.monthly_income,
        "payday": {"kind": plan.payday.kind, "day": plan.payday.day},
        "fixed_expenses": [{"id": f.id, "name": f.name, "amount": f.amount} for f in plan.fixed_expenses],
        "allowance": plan.allowance,
        "categories": [{"name": c.name, "limit": c.limit} for c in plan.categories],
        "debts": [
            {"id": d.id, "name": d.name, "kind": d.kind, "installments": dict(d.installments)}
            if d.kind == INSTALLMENTS
            else {"id": d.id, "name": d.name, "kind": d.kind, "amount": d.amount}
            for d in plan.debts
        ],
        "priority": plan.priority_order(),
        "thresholds": dataclasses.asdict(plan.thresholds),
    }


# ---------------------------------------------------------------- transactions


def transaction_from_dict(data: dict) -> Transaction:
    """Parse a transaction. Checks the shape only; use ``validate_transaction``
    to check it against a plan (debts, fixed expenses and categories exist)."""
    data = _dict(data, "transaction")
    tx_type = data.get("type")
    if tx_type not in TX_TYPES:
        raise ValueError(f"type must be one of {', '.join(TX_TYPES)}")
    if tx_type == TX_BALANCE_ADJUSTMENT:
        amount = _cents(data.get("amount"), "amount", minimum=None)
        if amount == 0:
            raise ValueError("amount must not be zero")
    else:
        amount = _cents(data.get("amount"), "amount", minimum=1)

    tx = Transaction(
        type=tx_type,
        date=_date(data.get("date"), "date"),
        month=_month(data.get("month"), "month"),
        amount=amount,
        note=_text(data.get("note"), "note", required=False),
        id=data.get("id"),
    )
    fields = TX_FIELDS[tx_type]
    if "fixed_expense_id" in fields:
        tx.fixed_expense_id = _text(data.get("fixed_expense_id"), "fixed_expense_id")
    if "debt_id" in fields:
        tx.debt_id = _text(data.get("debt_id"), "debt_id")
    if "installment_month" in fields:
        tx.installment_month = _month(data.get("installment_month", tx.month), "installment_month")
    if "category" in fields:
        tx.category = _text(data.get("category"), "category")
    if "method" in fields:
        method = data.get("method", "pix")
        if method not in PAYMENT_METHODS:
            raise ValueError(f"method must be one of {', '.join(PAYMENT_METHODS)}")
        tx.method = method
    if "discount" in fields:
        tx.discount = _cents(data.get("discount", 0), "discount")
    if "months" in fields:
        months = _dict(data.get("months") or {}, "months")
        tx.months = {_month(m, "months key"): _cents(v, f"months[{m}]", minimum=1) for m, v in sorted(months.items())}
        if tx.months and sum(tx.months.values()) != tx.amount + tx.discount:
            raise ValueError("months must add up to amount + discount")
    if "installments_count" in fields:
        tx.installments_count = _integer(data.get("installments_count"), "installments_count", minimum=1)
        if tx.installments_count > 120:
            raise ValueError("installments_count must be at most 120")
    if "first_month" in fields:
        tx.first_month = _month(data.get("first_month"), "first_month")
    return tx


def validate_transaction(tx: Transaction, plan: Plan) -> list[str]:
    errors: list[str] = []
    if tx.debt_id is not None:
        debt = plan.debt_by_id(tx.debt_id)
        if debt is None:
            errors.append(f"unknown debt: {tx.debt_id}")
        elif tx.type in (TX_INSTALLMENT_PAID, TX_PREPAYMENT, TX_NEW_CARD_PURCHASE) and debt.kind != INSTALLMENTS:
            errors.append(f"{tx.type} needs an installments debt")
        elif tx.type == TX_LUMP_SUM_PAYMENT and debt.kind != LUMP_SUM:
            errors.append("lump_sum_payment needs a lump_sum debt")
    if tx.fixed_expense_id is not None and not any(f.id == tx.fixed_expense_id for f in plan.fixed_expenses):
        errors.append(f"unknown fixed expense: {tx.fixed_expense_id}")
    if tx.category is not None and not any(c.name == tx.category for c in plan.categories):
        errors.append(f"unknown category: {tx.category}")
    return errors


def transaction_to_dict(tx: Transaction) -> dict:
    result: dict[str, Any] = {
        "id": tx.id,
        "type": tx.type,
        "date": tx.date.isoformat(),
        "month": tx.month,
        "amount": tx.amount,
        "note": tx.note,
    }
    for name in TX_FIELDS[tx.type]:
        value = getattr(tx, name)
        result[name] = dict(value) if isinstance(value, dict) else value
    return result


# ---------------------------------------------------------------- baseline


def baseline_to_dict(baseline: Baseline) -> dict:
    return {
        "payoff_month": baseline.payoff_month,
        "debt_payoff": dict(baseline.debt_payoff),
        "months": {m: dataclasses.asdict(v) for m, v in baseline.months.items()},
    }


def baseline_from_dict(data: dict) -> Baseline:
    return Baseline(
        payoff_month=data.get("payoff_month"),
        debt_payoff=dict(data.get("debt_payoff", {})),
        months={m: BaselineMonth(**v) for m, v in data.get("months", {}).items()},
    )
