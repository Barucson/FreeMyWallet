from __future__ import annotations

from datetime import date

import pytest

from freemywallet.demo import demo_plan_dict
from freemywallet.engine import plan_from_dict, transaction_from_dict
from freemywallet.engine.models import Plan, Transaction


@pytest.fixture
def plan_dict() -> dict:
    return demo_plan_dict("pt-BR")


@pytest.fixture
def plan(plan_dict) -> Plan:
    return plan_from_dict(plan_dict)


def make_tx(**fields) -> Transaction:
    """Build a transaction from keyword arguments, with sensible defaults."""
    data = {"date": "2030-01-10", "month": "2030-01", **fields}
    return transaction_from_dict(data)


BEFORE_START = date(2029, 12, 1)  # "today" before the plan starts: pure projection
