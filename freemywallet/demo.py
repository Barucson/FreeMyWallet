"""Fictitious demo plan. Used by the "load sample data" button and by the tests.

None of these values belong to a real person.

The tests use the fixed start month 2030-01, so the expected numbers never
change. The UI shifts the same plan to start in the current month, otherwise
the dashboard would show a plan that has not started yet.
"""

from __future__ import annotations

from datetime import date, timedelta

from .engine.months import add_months, cycle_bounds, first_day, month_of, months_between, payday_for

DEMO_CARD_ID = "demo-card"
DEMO_RESERVE_ID = "demo-reserve"
DEMO_START_MONTH = "2030-01"

_CARD_SCHEDULE = [180_000, 150_000, 120_000, 90_000, 90_000, 60_000]


def demo_plan_dict(language: str = "pt-BR", start_month: str = DEMO_START_MONTH) -> dict:
    pt = language == "pt-BR"
    return {
        "name": "Plano de demonstração" if pt else "Demo plan",
        "start_date": first_day(start_month).isoformat(),
        # English speakers get dollars and their number format; the amounts
        # are the same fictitious ones.
        "currency": "BRL" if pt else "USD",
        "locale": "pt-BR" if pt else "en-US",
        "monthly_income": 400_000,
        "payday": {"kind": "business_day", "day": 5},
        "fixed_expenses": [
            {"id": "demo-rent", "name": "Aluguel" if pt else "Rent", "amount": 45_000},
            {"id": "demo-internet", "name": "Internet", "amount": 10_000},
            {"id": "demo-phone", "name": "Celular" if pt else "Phone", "amount": 5_000},
        ],
        "allowance": 100_000,
        "categories": [
            {"name": "Alimentação" if pt else "Food", "limit": 50_000},
            {"name": "Lazer" if pt else "Leisure", "limit": 20_000},
            {"name": "Transporte" if pt else "Transport", "limit": 20_000},
            {"name": "Outros" if pt else "Other", "limit": None},
        ],
        "debts": [
            {
                "id": DEMO_CARD_ID,
                "name": "Cartão" if pt else "Card",
                "kind": "installments",
                "installments": {add_months(start_month, i): v for i, v in enumerate(_CARD_SCHEDULE)},
            },
            {
                "id": DEMO_RESERVE_ID,
                "name": "Reserva de emergência a recompor" if pt else "Emergency fund to rebuild",
                "kind": "lump_sum",
                "amount": 240_000,
            },
        ],
        "priority": [DEMO_RESERVE_ID, DEMO_CARD_ID],
    }


def demo_transactions(plan: dict, today: date) -> list[dict]:
    """A few believable transactions for the current month, so the dashboard
    is not empty. Nothing is dated in the future."""
    month = month_of(today)
    if months_between(plan["start_date"][:7], month) != 0:
        return []
    pt = plan["locale"] == "pt-BR"
    food, leisure, transport = (c["name"] for c in plan["categories"][:3])
    start = first_day(month)
    txs: list[dict] = [
        {
            "type": "balance_adjustment",
            "date": start.isoformat(),
            "month": month,
            "amount": 35_000,
            "note": "Saldo inicial" if pt else "Opening balance",
        },
    ]
    payday = payday_for(month, plan["payday"]["kind"], plan["payday"]["day"])
    spend_from = start
    if payday <= today:
        paid_on = payday.isoformat()
        txs += [
            {
                "type": "income",
                "date": paid_on,
                "month": month,
                "amount": 400_000,
                "note": "Salário" if pt else "Salary",
            },
            {
                "type": "fixed_expense_paid",
                "date": paid_on,
                "month": month,
                "amount": 45_000,
                "fixed_expense_id": "demo-rent",
            },
            {"type": "installment_paid", "date": paid_on, "month": month, "amount": 180_000, "debt_id": DEMO_CARD_ID},
        ]
        spend_from = payday
    # Allowance spending spread between the cycle start and today, at about
    # 80% of the expected pace, so the demo opens in a calm "on track" state.
    cycle_start, cycle_end = cycle_bounds(today, plan["payday"]["kind"], plan["payday"]["day"])
    elapsed = (today - cycle_start).days + 1
    budget = plan["allowance"] * elapsed * 8 // (10 * (cycle_end - cycle_start).days)
    span = max((today - spend_from).days, 0)
    for offset, share, category, note in (
        (0, 60, food, "Mercado" if pt else "Groceries"),
        (span // 2, 15, transport, "Ônibus" if pt else "Bus"),
        (span, 25, leisure, "Cinema" if pt else "Movies"),
    ):
        amount = budget * share // 100
        if amount <= 0:
            continue
        day = spend_from + timedelta(days=offset)
        txs.append(
            {
                "type": "allowance_expense",
                "date": day.isoformat(),
                "month": month_of(day),
                "amount": amount,
                "category": category,
                "method": "pix",
                "note": note,
            }
        )
    return txs
