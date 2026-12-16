"""Month and payday helpers.

Months are always ``"YYYY-MM"`` strings. They sort correctly as plain strings,
which keeps the rest of the engine simple (``"2030-02" < "2030-10"``).
"""

from __future__ import annotations

import calendar
import re
from datetime import date

_MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

PAYDAY_FIXED_DAY = "fixed_day"
PAYDAY_BUSINESS_DAY = "business_day"
PAYDAY_KINDS = (PAYDAY_FIXED_DAY, PAYDAY_BUSINESS_DAY)


def is_month(value: object) -> bool:
    return isinstance(value, str) and _MONTH_RE.match(value) is not None


def parse_month(month: str) -> tuple[int, int]:
    match = _MONTH_RE.match(month) if isinstance(month, str) else None
    if not match:
        raise ValueError(f"invalid month {month!r}, expected YYYY-MM")
    return int(match.group(1)), int(match.group(2))


def month_of(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def add_months(month: str, count: int) -> str:
    year, mon = parse_month(month)
    index = year * 12 + (mon - 1) + count
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def months_between(first: str, last: str) -> int:
    """How many months ``last`` is after ``first`` (negative if before)."""
    y1, m1 = parse_month(first)
    y2, m2 = parse_month(last)
    return (y2 * 12 + m2) - (y1 * 12 + m1)


def month_range(first: str, last: str) -> list[str]:
    """Inclusive list of months from ``first`` to ``last`` (empty if last < first)."""
    return [add_months(first, i) for i in range(months_between(first, last) + 1)]


def first_day(month: str) -> date:
    year, mon = parse_month(month)
    return date(year, mon, 1)


def days_in_month(month: str) -> int:
    year, mon = parse_month(month)
    return calendar.monthrange(year, mon)[1]


def payday_for(month: str, kind: str, day: int) -> date:
    """The payday of ``month`` under the given rule.

    * ``fixed_day``: that day of the month. Short months clamp to their last
      day (day 31 in February becomes the 28th/29th), because salaries are not
      skipped in short months.
    * ``business_day``: the N-th weekday (Mon-Fri) of the month. Public
      holidays are NOT considered: they vary by country and city, and keeping
      a holiday calendar is out of scope. If N is larger than the number of
      weekdays in the month, the last weekday is used.
    """
    year, mon = parse_month(month)
    last = days_in_month(month)
    if kind == PAYDAY_FIXED_DAY:
        return date(year, mon, min(day, last))
    if kind == PAYDAY_BUSINESS_DAY:
        found = 0
        last_weekday = None
        for d in range(1, last + 1):
            current = date(year, mon, d)
            if current.weekday() < 5:
                found += 1
                last_weekday = current
                if found == day:
                    return current
        if last_weekday is None:  # impossible: every month has weekdays
            raise RuntimeError(f"no weekday in {month}")
        return last_weekday
    raise ValueError(f"unknown payday kind {kind!r}")


def cycle_bounds(today: date, kind: str, day: int) -> tuple[date, date]:
    """The allowance cycle containing ``today``: [last payday, next payday).

    The cycle runs from one payday to the next, because that is when the
    money for the allowance actually arrives.
    """
    this_month = month_of(today)
    payday = payday_for(this_month, kind, day)
    if payday <= today:
        return payday, payday_for(add_months(this_month, 1), kind, day)
    return payday_for(add_months(this_month, -1), kind, day), payday
