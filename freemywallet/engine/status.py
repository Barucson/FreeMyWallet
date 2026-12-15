"""Baseline comparison and the green / yellow / red status."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Baseline, BaselineMonth, StatusThresholds
from .months import months_between
from .projection import Projection
from .situation import Cycle

AHEAD = "ahead"
ON_TRACK = "on_track"
LATE = "late"

GREEN = "green"
YELLOW = "yellow"
RED = "red"


@dataclass
class Comparison:
    baseline_payoff: str | None
    projected_payoff: str | None
    delay_months: int | None  # > 0 late, < 0 ahead; None when it cannot be measured
    remaining_baseline: int  # debt the baseline expected at the end of the current month
    remaining_projected: int  # debt now projected for the end of the current month
    value_ahead: int  # remaining_baseline - remaining_projected (> 0 means ahead)
    standing: str  # ahead | on_track | late


@dataclass
class Status:
    level: str  # green | yellow | red
    reasons: list[str] = field(default_factory=list)  # codes, translated by the UI


def build_baseline(projection: Projection) -> Baseline:
    return Baseline(
        payoff_month=projection.payoff_month,
        debt_payoff=dict(projection.debt_payoff),
        months={
            r.month: BaselineMonth(
                installments=r.paid_due,
                lump_sum=sum(r.lump_sum.values()),
                prepaid=sum(r.prepaid.values()),
                remaining=r.remaining_total,
            )
            for r in projection.rows
        },
    )


def compare(projection: Projection, baseline: Baseline) -> Comparison:
    current = projection.current_month
    row = projection.row(current)
    remaining_projected = row.remaining_total if row else 0
    remaining_baseline = baseline.remaining_at(current)
    projected, planned = projection.payoff_month, baseline.payoff_month

    if projected is None:
        delay = None
        standing = ON_TRACK if planned is None else LATE
    elif planned is None:
        delay = None
        standing = AHEAD  # the baseline never paid off, now it does
    else:
        delay = months_between(planned, projected)
        standing = LATE if delay > 0 else AHEAD if delay < 0 else ON_TRACK

    return Comparison(
        baseline_payoff=planned,
        projected_payoff=projected,
        delay_months=delay,
        remaining_baseline=remaining_baseline,
        remaining_projected=remaining_projected,
        value_ahead=remaining_baseline - remaining_projected,
        standing=standing,
    )


def evaluate_status(
    comparison: Comparison,
    projection: Projection,
    cycle: Cycle,
    thresholds: StatusThresholds,
) -> Status:
    """Rules (thresholds configurable):

    * red: more than ``red_delay_months`` late, debts never paid off at this
      pace, or a deficit projected in any month;
    * yellow: late by up to ``red_delay_months``, or allowance spending above
      the expected pace for this point of the cycle;
    * green: on track or ahead.
    """
    reasons: list[str] = []
    red = yellow = False

    if comparison.projected_payoff is None and projection.rows:
        red = True
        reasons.append("never_pays_off")
    elif comparison.delay_months is not None and comparison.delay_months > thresholds.red_delay_months:
        red = True
        reasons.append("late")
    elif comparison.delay_months is not None and comparison.delay_months > 0:
        yellow = True
        reasons.append("slightly_late")

    if projection.has_deficit:
        red = True
        reasons.append("deficit")
    if cycle.over_pace:
        yellow = True
        reasons.append("over_pace")

    level = RED if red else YELLOW if yellow else GREEN
    return Status(level=level, reasons=reasons)
