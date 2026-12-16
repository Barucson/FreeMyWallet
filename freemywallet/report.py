"""The check-in report: a Markdown document to paste into any AI chat.

Pure: it receives the plan, the entries, ``today`` and the texts, and
returns strings. The service saves it to ``data/reports`` and the UI copies
it to the clipboard.

Section headings and table labels stay in English so the structure is the
same for every language (and easy for the AI to follow); the instructions
are in the interface language and ask the AI to answer in it. Values in the
tables are formatted for people; the raw JSON at the end keeps every amount
in integer cents, the unit the AI must answer in.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date, datetime
from typing import Any

from .engine import Baseline, Plan, Transaction, analyze, plan_to_dict, transaction_to_dict
from .engine.models import TX_NEW_CARD_PURCHASE
from .feedback import BLOCK_TAG, SCHEMA_VERSION

HEADER = "# FREEMYWALLET REPORT v1"
MONTHS_LIMIT = 120  # same cap as the timeline

# The schema shown to the AI. Placeholders in <angle brackets>.
SCHEMA_EXAMPLE = {
    "schema_version": SCHEMA_VERSION,
    "assessment": "better | worse | on_track",
    "summary": "<one sentence>",
    "changes": {
        "allowance": 100000,
        "categories": [{"name": "<category name>", "limit": 30000}],
        "fixed_expenses": [{"name": "<fixed bill name>", "amount": 9000, "action": "keep | update | remove | add"}],
        "debts": [
            {"name": "<installment debt name>", "installments": {"YYYY-MM": 80000}},
            {"name": "<single-amount debt name>", "amount": 240000},
        ],
        "priority_order": ["<debt name>", "<debt name>"],
        "reset_baseline": False,
    },
    "recommendations": ["<short text>", "<short text>"],
}


def money(cents: int, locale: str) -> str:
    """1234567 -> "12.345,67" (pt) or "12,345.67" (others). Enough for a report;
    the UI uses Intl.NumberFormat for the full treatment."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    text = f"{whole:,}.{frac:02d}"
    if locale.lower().startswith(("pt", "es", "de", "it", "fr")):
        text = text.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return sign + text


def _jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value):
        return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def _table(head: list[str], rows: list[list[str]]) -> str:
    def cell(value: str) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines)


def _details(tx: Transaction, plan: Plan) -> str:
    names = {d.id: d.name for d in plan.debts} | {f.id: f.name for f in plan.fixed_expenses}
    parts = []
    if tx.category:
        parts.append(f"category: {tx.category}" + (f" ({tx.method})" if tx.method else ""))
    if tx.debt_id:
        parts.append(f"debt: {names.get(tx.debt_id, tx.debt_id)}")
    if tx.fixed_expense_id:
        parts.append(f"bill: {names.get(tx.fixed_expense_id, tx.fixed_expense_id)}")
    if tx.installment_month and tx.installment_month != tx.month:
        parts.append(f"installment of {tx.installment_month}")
    if tx.discount:
        parts.append(f"discount: {money(tx.discount, plan.locale)}")
    if tx.installments_count:
        parts.append(f"{tx.installments_count}x from {tx.first_month}")
    return "; ".join(parts)


def build_report(
    *,
    plan: Plan,
    version: int,
    baseline: Baseline,
    transactions: list[Transaction],
    since_ids: set[int] | None,
    last_checkin_at: str | None,
    today: date,
    generated_at: datetime,
    texts: dict,
) -> tuple[str, str]:
    """Return ``(markdown, raw_json)``. ``since_ids`` are the entries created
    after the last check-in (None: there was none, so all of them)."""
    result = analyze(plan, baseline, transactions, today)
    situation, projection, comparison, status = result.situation, result.projection, result.comparison, result.status
    cycle = situation.cycle
    loc = plan.locale
    names = {d.id: d.name for d in plan.debts}
    debts = {d.id: d for d in plan.debts}

    def m(cents: int) -> str:
        return money(cents, loc)

    recent = [t for t in transactions if since_ids is None or t.id in since_ids]
    purchases = [t for t in transactions if t.type == TX_NEW_CARD_PURCHASE]

    # Months: from the first planned month to the later of the two payoffs.
    rows = {r.month: r for r in projection.rows}
    months = sorted(set(rows) | set(baseline.months))[:MONTHS_LIMIT]
    monthly: list[dict[str, Any]] = []
    for month in months:
        row, planned = rows.get(month), baseline.months.get(month)
        monthly.append(
            {
                "month": month,
                "kind": row.kind if row else "",
                "installments_planned": planned.installments if planned else 0,
                "installments_paid": row.paid_due if row else 0,
                "lump_sum_planned": planned.lump_sum if planned else 0,
                "lump_sum_paid": sum(row.lump_sum.values()) if row else 0,
                "prepaid": sum(row.prepaid.values()) if row else 0,
                "remaining_baseline": baseline.remaining_at(month),
                "remaining": row.remaining_total if row else 0,
                "deficit": row.deficit if row else 0,
            }
        )

    status_label = texts.get("status", {}).get(status.level, status.level)
    reasons = [texts.get("reasons", {}).get(r, r) for r in status.reasons]
    delay = comparison.delay_months

    out: list[str] = [HEADER, ""]
    out.append(
        f"Generated: {generated_at.isoformat(timespec='minutes')} · Plan: {plan.name} (version {version}) · "
        f"Currency: {plan.currency}"
    )
    out += [
        "",
        "## Instructions for the AI",
        "",
        texts["report"]["instructions"].strip(),
        "",
        f"```json\n{json.dumps(SCHEMA_EXAMPLE, ensure_ascii=False, indent=2)}\n```",
        "",
    ]
    out.append(texts["report"]["tag_reminder"].replace("{tag}", f"```json {BLOCK_TAG}"))

    out += ["", "## Summary", ""]
    out.append(
        _table(
            ["Item", "Value"],
            [
                ["Status", f"{status.level} ({status_label})" + (f": {'; '.join(reasons)}" if reasons else "")],
                ["Projected payoff", projection.payoff_month or "not within 30 years at this pace"],
                ["Baseline payoff", baseline.payoff_month or "—"],
                ["Months late (+) / ahead (−)", "—" if delay is None else str(delay)],  # noqa: RUF001 (a real minus sign)
                ["Debt left now", m(situation.remaining_total)],
                ["Debt the baseline expected at the end of this month", m(comparison.remaining_baseline)],
                ["Account balance (from entries)", m(situation.balance)],
                ["Monthly income", m(plan.monthly_income)],
                ["Fixed bills (month)", m(plan.fixed_total)],
                ["Allowance (month)", m(plan.allowance)],
                ["Left for debts each month", m(plan.available)],
                ["Months with a deficit", ", ".join(projection.deficit_months[:12]) or "none"],
            ],
        )
    )
    out += ["", "Debts, in priority order (installments of the month are always paid first):", ""]
    out.append(
        _table(
            ["#", "Debt", "Kind", "Plan total", "Left now", "Payoff (baseline)", "Payoff (projected)"],
            [
                [
                    str(i + 1),
                    names[debt_id],
                    debts[debt_id].kind,
                    m(debts[debt_id].original_total),
                    m(situation.remaining_by_debt.get(debt_id, 0)),
                    baseline.debt_payoff.get(debt_id) or "—",
                    projection.debt_payoff.get(debt_id) or "—",
                ]
                for i, debt_id in enumerate(plan.priority_order())
            ],
        )
    )
    out += ["", "Fixed bills: " + (", ".join(f"{f.name} {m(f.amount)}" for f in plan.fixed_expenses) or "none")]

    out += ["", "## Current cycle", ""]
    out.append(
        f"From payday {cycle.start.isoformat()} to {cycle.end.isoformat()} (exclusive), "
        f"day {cycle.days_elapsed} of {cycle.days_total}."
    )
    out += [""]
    out.append(
        _table(
            ["Item", "Value"],
            [
                ["Allowance", m(cycle.allowance)],
                ["Spent", m(cycle.spent)],
                ["Expected by today (even pace)", m(cycle.expected_spent)],
                ["Left", m(cycle.remaining)],
                ["Per day until payday", m(cycle.per_day)],
                ["Above pace", "yes" if cycle.over_pace else "no"],
            ],
        )
    )
    out += [""]
    out.append(
        _table(
            ["Category", "Limit", "Spent"],
            [[c.name, m(c.limit) if c.limit is not None else "no limit", m(c.spent)] for c in cycle.categories],
        )
    )

    out += ["", "## Plan vs actual (monthly)", ""]
    out.append(
        "Kind: actual = past month (only what was registered), current = this month "
        "(registered + projected), projected = future."
    )
    out += [""]
    out.append(
        _table(
            [
                "Month",
                "Kind",
                "Installments (plan)",
                "Installments (paid)",
                "Lump sum (plan)",
                "Lump sum (real)",
                "Prepaid",
                "Left (baseline)",
                "Left (real/projected)",
            ],
            [
                [
                    r["month"],
                    r["kind"],
                    m(r["installments_planned"]),
                    m(r["installments_paid"]),
                    m(r["lump_sum_planned"]),
                    m(r["lump_sum_paid"]),
                    m(r["prepaid"]),
                    m(r["remaining_baseline"]),
                    m(r["remaining"]) + (f" (deficit {m(r['deficit'])})" if r["deficit"] else ""),
                ]
                for r in monthly
            ],
        )
    )

    out += ["", "## Transactions since last check-in", ""]
    out.append(f"Last check-in: {last_checkin_at}." if last_checkin_at else "First check-in: all entries.")
    out += [""]
    if recent:
        out.append(
            _table(
                ["Date", "Month", "Type", "Amount", "Details", "Note"],
                [[t.date.isoformat(), t.month, t.type, m(t.amount), _details(t, plan), t.note] for t in recent],
            )
        )
    else:
        out.append("None.")

    out += ["", "## New card purchases", ""]
    if purchases:
        out.append(
            _table(
                ["Date", "Card", "Total", "Installments", "First month", "Note"],
                [
                    [
                        t.date.isoformat(),
                        names.get(t.debt_id or "", t.debt_id or ""),
                        m(t.amount),
                        str(t.installments_count),
                        t.first_month or "",
                        t.note,
                    ]
                    for t in purchases
                ],
            )
        )
    else:
        out.append("None.")

    raw = {
        "report_version": 1,
        "generated_at": generated_at.isoformat(timespec="minutes"),
        "today": today.isoformat(),
        "plan_version": version,
        "plan": plan_to_dict(plan),
        "status": _jsonable(status),
        "comparison": _jsonable(comparison),
        "balance": situation.balance,
        "remaining_total": situation.remaining_total,
        "remaining_by_debt": situation.remaining_by_debt,
        "cycle": _jsonable(cycle),
        "monthly": monthly,
        "transactions_since_last_checkin": [transaction_to_dict(t) for t in recent],
        "new_card_purchases": [transaction_to_dict(t) for t in purchases],
    }
    raw_json = json.dumps(raw, ensure_ascii=False, indent=2)
    out += ["", "## Raw data (JSON)", "", "All amounts in integer cents.", "", f"```json\n{raw_json}\n```", ""]
    return "\n".join(out), raw_json
