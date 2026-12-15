"""Fictitious demo plan. Used by the "load sample data" button and by the tests.

None of these values belong to a real person.
"""

from __future__ import annotations

DEMO_CARD_ID = "demo-card"
DEMO_RESERVE_ID = "demo-reserve"


def demo_plan_dict(language: str = "pt-BR") -> dict:
    pt = language == "pt-BR"
    return {
        "name": "Plano de demonstração" if pt else "Demo plan",
        "start_date": "2030-01-01",
        "currency": "BRL",
        "locale": "pt-BR",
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
                "installments": {
                    "2030-01": 180_000,
                    "2030-02": 150_000,
                    "2030-03": 120_000,
                    "2030-04": 90_000,
                    "2030-05": 90_000,
                    "2030-06": 60_000,
                },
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
