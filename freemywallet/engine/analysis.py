"""Entry points that put the engine pieces together."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .models import Baseline, Plan, Transaction
from .months import months_between
from .projection import Projection, project
from .situation import Situation, current_situation
from .status import Comparison, Status, build_baseline, compare, evaluate_status


@dataclass
class Analysis:
    situation: Situation
    projection: Projection
    comparison: Comparison
    status: Status


@dataclass
class Simulation:
    before: Analysis
    after: Analysis
    payoff_shift_months: int | None  # > 0: the payoff moves later; None if not measurable
    extra_debt: int  # change in total debt caused by the hypothetical transaction


def create_baseline(plan: Plan, transactions: list[Transaction], today: date) -> Baseline:
    return build_baseline(project(plan, transactions, today))


def analyze(plan: Plan, baseline: Baseline, transactions: list[Transaction], today: date) -> Analysis:
    situation = current_situation(plan, transactions, today)
    projection = project(plan, transactions, today)
    comparison = compare(projection, baseline)
    status = evaluate_status(comparison, projection, situation.cycle, plan.thresholds)
    return Analysis(situation, projection, comparison, status)


def simulate(
    plan: Plan,
    baseline: Baseline,
    transactions: list[Transaction],
    hypothetical: Transaction,
    today: date,
) -> Simulation:
    """Run the analysis as if ``hypothetical`` had been registered. Nothing is saved."""
    before = analyze(plan, baseline, transactions, today)
    after = analyze(plan, baseline, [*transactions, hypothetical], today)
    p1, p2 = before.projection.payoff_month, after.projection.payoff_month
    shift = months_between(p1, p2) if p1 and p2 else None
    return Simulation(
        before=before,
        after=after,
        payoff_shift_months=shift,
        extra_debt=after.situation.remaining_total - before.situation.remaining_total,
    )
