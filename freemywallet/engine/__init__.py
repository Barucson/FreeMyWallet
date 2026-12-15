"""Pure calculation engine: no database, no HTTP, no clock.

Everything here takes the plan, the transactions and ``today`` as arguments
and returns plain data, so it can be tested in isolation.
"""

from .analysis import Analysis, Simulation, analyze, create_baseline, simulate
from .models import Baseline, Plan, Transaction
from .projection import Projection, project
from .serialization import (
    baseline_from_dict,
    baseline_to_dict,
    plan_from_dict,
    plan_to_dict,
    transaction_from_dict,
    transaction_to_dict,
    validate_transaction,
)
from .situation import Situation, current_situation

__all__ = [
    "Analysis",
    "Baseline",
    "Plan",
    "Projection",
    "Simulation",
    "Situation",
    "Transaction",
    "analyze",
    "baseline_from_dict",
    "baseline_to_dict",
    "create_baseline",
    "current_situation",
    "plan_from_dict",
    "plan_to_dict",
    "project",
    "simulate",
    "transaction_from_dict",
    "transaction_to_dict",
    "validate_transaction",
]
