from __future__ import annotations

from datetime import date

import pytest

from freemywallet.engine import (
    baseline_from_dict,
    baseline_to_dict,
    create_baseline,
    plan_from_dict,
    plan_to_dict,
    transaction_from_dict,
    transaction_to_dict,
    validate_transaction,
)
from freemywallet.engine.months import (
    add_months,
    cycle_bounds,
    month_range,
    months_between,
    payday_for,
)

from .conftest import BEFORE_START


# ---------------------------------------------------------------- months


def test_month_arithmetic():
    assert add_months("2030-11", 3) == "2031-02"
    assert add_months("2030-01", -1) == "2029-12"
    assert months_between("2030-04", "2030-06") == 2
    assert months_between("2030-06", "2030-04") == -2
    assert month_range("2030-11", "2031-01") == ["2030-11", "2030-12", "2031-01"]
    assert month_range("2030-02", "2030-01") == []


def test_fixed_payday_clamps_to_short_months():
    assert payday_for("2030-02", "fixed_day", 31) == date(2030, 2, 28)
    assert payday_for("2032-02", "fixed_day", 30) == date(2032, 2, 29)  # leap year
    assert payday_for("2030-03", "fixed_day", 10) == date(2030, 3, 10)


def test_business_day_payday_skips_weekends():
    # June 2030: Sat 1, Sun 2, Mon 3 ... 5th business day is Fri 7.
    assert payday_for("2030-06", "business_day", 5) == date(2030, 6, 7)
    assert payday_for("2030-06", "business_day", 1) == date(2030, 6, 3)
    # More than the weekdays in the month: last weekday (Fri 28 June 2030).
    assert payday_for("2030-06", "business_day", 23) == date(2030, 6, 28)


def test_cycle_before_and_after_payday():
    assert cycle_bounds(date(2030, 3, 9), "fixed_day", 10) == (date(2030, 2, 10), date(2030, 3, 10))
    assert cycle_bounds(date(2030, 3, 10), "fixed_day", 10) == (date(2030, 3, 10), date(2030, 4, 10))
    assert cycle_bounds(date(2030, 12, 20), "fixed_day", 10) == (date(2030, 12, 10), date(2031, 1, 10))


# ---------------------------------------------------------------- plan


def test_plan_round_trip(plan_dict):
    plan = plan_from_dict(plan_dict)
    assert plan_from_dict(plan_to_dict(plan)) == plan


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("monthly_income",), 4000.5, "integer number of cents"),
        (("monthly_income",), True, "integer number of cents"),
        (("allowance",), -1, ">= 0"),
        (("payday", "day"), 24, "between 1 and 23"),  # demo uses the business-day rule
        (("payday", "day"), 0, ">= 1"),
        (("payday", "kind"), "weekly", "payday.kind"),
        (("start_date",), "2030-13-01", "YYYY-MM-DD"),
        (("currency",), "REAL", "3-letter"),
    ],
)
def test_plan_rejects_invalid_values(plan_dict, path, value, message):
    target = plan_dict
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValueError, match=message):
        plan_from_dict(plan_dict)


def test_plan_rejects_bad_installment_month(plan_dict):
    plan_dict["debts"][0]["installments"]["2030-1"] = 100
    with pytest.raises(ValueError, match="YYYY-MM"):
        plan_from_dict(plan_dict)


def test_plan_rejects_duplicate_debt_names(plan_dict):
    plan_dict["debts"][1]["name"] = plan_dict["debts"][0]["name"].upper()
    with pytest.raises(ValueError, match="duplicate debt name"):
        plan_from_dict(plan_dict)


def test_plan_rejects_unknown_priority(plan_dict):
    plan_dict["priority"].append("nope")
    with pytest.raises(ValueError, match="unknown debt id"):
        plan_from_dict(plan_dict)


def test_baseline_round_trip(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    assert baseline_from_dict(baseline_to_dict(baseline)) == baseline
    assert baseline.payoff_month == "2030-04"
    assert baseline.remaining_at("2030-02") == 450_000
    assert baseline.remaining_at("2031-01") == 0


# ---------------------------------------------------------------- transactions


def test_transaction_round_trip():
    data = {
        "id": 7,
        "type": "prepayment",
        "date": "2030-03-15",
        "month": "2030-03",
        "amount": 50_000,
        "note": "bonus",
        "debt_id": "demo-card",
        "discount": 10_000,
        "months": {"2030-06": 60_000},
    }
    tx = transaction_from_dict(data)
    assert transaction_to_dict(tx) == data


def test_transaction_rejects_bad_values():
    base = {"type": "income", "date": "2030-01-10", "month": "2030-01"}
    with pytest.raises(ValueError, match="cents"):
        transaction_from_dict({**base, "amount": 10.5})
    with pytest.raises(ValueError, match=">= 1"):
        transaction_from_dict({**base, "amount": 0})
    with pytest.raises(ValueError, match="type"):
        transaction_from_dict({**base, "type": "gift", "amount": 1})
    with pytest.raises(ValueError, match="amount \\+ discount"):
        transaction_from_dict(
            {**base, "type": "prepayment", "amount": 100, "debt_id": "x", "months": {"2030-06": 50}}
        )
    # Balance adjustments are signed but cannot be zero.
    assert transaction_from_dict({**base, "type": "balance_adjustment", "amount": -500}).amount == -500
    with pytest.raises(ValueError, match="zero"):
        transaction_from_dict({**base, "type": "balance_adjustment", "amount": 0})


def test_validate_transaction_against_plan(plan):
    base = {"date": "2030-01-10", "month": "2030-01", "amount": 100}
    ok = transaction_from_dict({**base, "type": "lump_sum_payment", "debt_id": "demo-reserve"})
    assert validate_transaction(ok, plan) == []
    wrong_kind = transaction_from_dict({**base, "type": "lump_sum_payment", "debt_id": "demo-card"})
    assert validate_transaction(wrong_kind, plan) == [{"code": "needs_lump_sum_debt", "type": "lump_sum_payment"}]
    unknown = transaction_from_dict({**base, "type": "allowance_expense", "category": "Viagem"})
    assert validate_transaction(unknown, plan) == [{"code": "unknown_category", "value": "Viagem"}]
    missing_fixed = transaction_from_dict({**base, "type": "fixed_expense_paid", "fixed_expense_id": "gym"})
    assert validate_transaction(missing_fixed, plan) == [{"code": "unknown_fixed_expense", "value": "gym"}]
