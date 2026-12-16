"""Application services: glue between the HTTP layer, the database and the engine.

Routes stay thin and the engine stays pure; everything that needs both a
connection and a calculation lives here. Errors meant for the user are raised
as ``InputError`` (bad input, translatable; see ``engine/errors.py``) or
``LookupError`` (missing data).
"""

from __future__ import annotations

import dataclasses
import functools
import json
import re
import sqlite3
import unicodedata
import uuid
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any, TypeVar

from . import feedback as fb
from .config import LOCALES_DIR
from .db import repository
from .db.database import atomic
from .demo import demo_plan_dict, demo_transactions
from .engine import (
    Analysis,
    analyze,
    create_baseline,
    plan_from_dict,
    plan_to_dict,
    project,
    transaction_from_dict,
    transaction_to_dict,
    validate_transaction,
)
from .engine.errors import InputError
from .engine.models import TX_NEW_CARD_PURCHASE, Category, Plan
from .engine.months import add_months, month_of, months_between
from .report import build_report

F = TypeVar("F", bound=Callable[..., Any])


def _atomic(function: F) -> F:
    """Run a service operation (first argument: the connection) as one
    transaction. Inside an HTTP request that writes, it is a savepoint of the
    request's own transaction (see ``api.routes.get_conn``)."""

    @functools.wraps(function)
    def wrapper(conn: sqlite3.Connection, *args: Any, **kwargs: Any) -> Any:
        with atomic(conn):
            return function(conn, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


# ---------------------------------------------------------------- ids


def _slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:24] or "item"


def _assign_ids(items: list[dict]) -> None:
    """Give every debt / fixed expense a stable id. Ids never change after
    creation, so renaming an item keeps its history."""
    for item in items:
        if not item.get("id"):
            item["id"] = f"{_slug(str(item.get('name', '')))}-{uuid.uuid4().hex[:6]}"


# ---------------------------------------------------------------- plans


@dataclasses.dataclass
class ActivePlan:
    id: int
    is_demo: bool
    version: dict  # repository.get_current_version()
    transactions: list

    @property
    def plan(self) -> Plan:
        return self.version["plan"]


def prepare_plan(data: dict) -> Plan:
    """Validate a plan sent by the UI, filling in the ids it does not know."""
    data = dict(data)
    for key in ("debts", "fixed_expenses"):
        data[key] = [dict(item) for item in data.get(key) or []]
        _assign_ids(data[key])
    return plan_from_dict(data)


def preview(data: dict, today: date) -> dict:
    """Projection for a plan that is not saved yet (wizard review step)."""
    plan = prepare_plan(data)
    projection = project(plan, [], today)
    return {
        "plan": plan_to_dict(plan),
        "payoff_month": projection.payoff_month,
        "debt_payoff": projection.debt_payoff,
        "available": plan.available,
        "total_debt": sum(d.original_total for d in plan.debts),
        "months": [
            {"month": r.month, "remaining": r.remaining_total, "deficit": r.deficit}
            for r in projection.rows
            if projection.payoff_month is None or r.month <= projection.payoff_month
        ][:120],
    }


@_atomic
def create_plan(
    conn: sqlite3.Connection,
    data: dict,
    today: date,
    *,
    opening_balance: int = 0,
    source: str = "wizard",
    is_demo: bool = False,
    transactions: list[dict] | None = None,
) -> int:
    plan = prepare_plan(data)
    txs = [transaction_from_dict(t) for t in transactions or []]
    if opening_balance:
        # What is in the account right now, as a signed adjustment dated today.
        txs.insert(
            0,
            transaction_from_dict(
                {
                    "type": "balance_adjustment",
                    "date": today.isoformat(),
                    "month": month_of(today),
                    "amount": opening_balance,
                    "note": "",
                }
            ),
        )
    for tx in txs:
        errors = validate_transaction(tx, plan)
        if errors:
            raise InputError.of(errors)
    # The baseline is the plan as created, before anything happened: it is the
    # yardstick for "ahead / late" from now on.
    baseline = create_baseline(plan, [], today)
    plan_id = repository.create_plan(conn, plan, baseline, source=source, is_demo=is_demo)
    for tx in txs:
        repository.add_transaction(conn, plan_id, tx)
    return plan_id


@_atomic
def load_demo(conn: sqlite3.Connection, language: str, today: date) -> int:
    """Load the sample plan, shifted to start this month. Replaces any
    previous demo so the button can be pressed twice safely."""
    repository.delete_demo_plans(conn)
    data = demo_plan_dict(language, month_of(today))
    return create_plan(conn, data, today, source="demo", is_demo=True, transactions=demo_transactions(data, today))


@_atomic
def delete_demo(conn: sqlite3.Connection) -> int:
    removed = repository.delete_demo_plans(conn)
    _ensure_one_active(conn)
    return removed


def _ensure_one_active(conn: sqlite3.Connection) -> None:
    if repository.get_active_plan_id(conn) is None:
        plans = repository.list_plans(conn)
        if plans:
            repository.set_active_plan(conn, plans[-1]["id"])


def active(conn: sqlite3.Connection) -> ActivePlan:
    plan_id = repository.get_active_plan_id(conn)
    if plan_id is None:
        raise LookupError("no active plan")
    is_demo = next(p["is_demo"] for p in repository.list_plans(conn) if p["id"] == plan_id)
    return ActivePlan(
        id=plan_id,
        is_demo=is_demo,
        version=repository.get_current_version(conn, plan_id),
        transactions=repository.list_transactions(conn, plan_id),
    )


def plan_info(current: ActivePlan) -> dict:
    v = current.version
    return {
        "id": current.id,
        "is_demo": current.is_demo,
        "version": v["version"],
        "created_at": v["created_at"],
        "plan": plan_to_dict(current.plan),
    }


# ---------------------------------------------------------------- analysis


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


def analysis_dict(current: ActivePlan, today: date) -> dict:
    plan = current.plan
    result: Analysis = analyze(plan, current.version["baseline"], current.transactions, today)
    situation = result.situation

    # Progress per debt: how much of everything ever owed is gone. New card
    # purchases add to what was owed, so the bar does not jump backwards.
    added: dict[str, int] = {}
    for tx in current.transactions:
        if tx.type == TX_NEW_CARD_PURCHASE and tx.debt_id:
            added[tx.debt_id] = added.get(tx.debt_id, 0) + tx.amount
    debts = []
    for debt in plan.debts:
        total = debt.original_total + added.get(debt.id, 0)
        remaining = situation.remaining_by_debt.get(debt.id, 0)
        debts.append(
            {
                "id": debt.id,
                "name": debt.name,
                "kind": debt.kind,
                "total": total,
                "remaining": remaining,
                "payoff_month": result.projection.debt_payoff.get(debt.id),
                "baseline_payoff": current.version["baseline"].debt_payoff.get(debt.id),
            }
        )

    current_row = next((r for r in result.projection.rows if r.month == result.projection.current_month), None)
    return {
        "today": today.isoformat(),
        "status": _jsonable(result.status),
        "comparison": _jsonable(result.comparison),
        "payoff_month": result.projection.payoff_month,
        "balance": situation.balance,
        "remaining_total": situation.remaining_total,
        "total_debt": sum(d["total"] for d in debts),
        "debts": debts,
        "cycle": _jsonable(situation.cycle),
        "upcoming": _jsonable(situation.upcoming),
        "current_month": _jsonable(current_row) if current_row else None,
    }


# ---------------------------------------------------------------- editing


class PlanEditError(ValueError):
    """An edit that the registered entries would not survive, such as removing
    a debt that has payments. ``code`` and ``params`` let the UI translate it."""

    def __init__(self, code: str, **params: str) -> None:
        super().__init__(f"{code}: {params}")
        self.code = code
        self.params = params


def _check_entries(old: Plan, new: Plan, transactions: list) -> None:
    for tx in transactions:
        if tx.debt_id is not None:
            debt = new.debt_by_id(tx.debt_id)
            before = old.debt_by_id(tx.debt_id)
            name = before.name if before else tx.debt_id
            if debt is None:
                raise PlanEditError("debt_in_use", name=name)
            if validate_transaction(tx, new):
                raise PlanEditError("debt_kind_in_use", name=name)
        if tx.fixed_expense_id is not None and not any(f.id == tx.fixed_expense_id for f in new.fixed_expenses):
            old_fixed = next((f for f in old.fixed_expenses if f.id == tx.fixed_expense_id), None)
            raise PlanEditError("fixed_in_use", name=old_fixed.name if old_fixed else tx.fixed_expense_id)
        if tx.category is not None and not any(c.name == tx.category for c in new.categories):
            raise PlanEditError("category_in_use", name=tx.category)


def _edited(current: ActivePlan, data: dict, category_renames: dict[str, str] | None) -> tuple[Plan, list]:
    """The edited plan plus the entries as they will look after the edit."""
    plan = prepare_plan(data)
    renames = {k: v for k, v in (category_renames or {}).items() if k != v}
    old_names = {c.name for c in current.plan.categories}
    new_names = {c.name for c in plan.categories}
    for old, new in renames.items():
        if not isinstance(old, str) or not isinstance(new, str) or old not in old_names or new not in new_names:
            raise InputError("invalid_rename", old=str(old), new=str(new))
    txs = [
        dataclasses.replace(tx, category=renames[tx.category]) if tx.category in renames else tx
        for tx in current.transactions
    ]
    _check_entries(current.plan, plan, txs)
    return plan, txs


def _summary(result: Analysis) -> dict:
    return {
        "payoff_month": result.projection.payoff_month,
        "baseline_payoff": result.comparison.baseline_payoff,
        "delay_months": result.comparison.delay_months,
        "remaining_total": result.situation.remaining_total,
        "deficit_months": result.projection.deficit_months[:12],
        "status": _jsonable(result.status),
    }


def simulate_edit(
    current: ActivePlan,
    data: dict,
    today: date,
    *,
    reset_baseline: bool = False,
    category_renames: dict[str, str] | None = None,
) -> dict:
    """Before / after of an edit, without saving anything."""
    plan, txs = _edited(current, data, category_renames)
    baseline = create_baseline(plan, txs, today) if reset_baseline else current.version["baseline"]
    before = analyze(current.plan, current.version["baseline"], current.transactions, today)
    after = analyze(plan, baseline, txs, today)
    return {"before": _summary(before), "after": _summary(after)}


@_atomic
def update_plan(
    conn: sqlite3.Connection,
    current: ActivePlan,
    data: dict,
    today: date,
    *,
    reset_baseline: bool = False,
    category_renames: dict[str, str] | None = None,
    note: str = "",
) -> None:
    """Save an edit as a new version. The baseline is carried over unless
    the user asks to reset it (see docs/ENGINE.md, "Baseline and status")."""
    plan, txs = _edited(current, data, category_renames)
    baseline = create_baseline(plan, txs, today) if reset_baseline else current.version["baseline"]
    repository.add_version(
        conn,
        current.id,
        plan,
        baseline,
        source="edit",
        note=note,
        category_renames={k: v for k, v in (category_renames or {}).items() if k != v},
    )


def list_versions(conn: sqlite3.Connection, current: ActivePlan) -> list[dict]:
    return repository.list_versions(conn, current.id)


@_atomic
def revert(conn: sqlite3.Connection, current: ActivePlan, version_id: int) -> int:
    """Go back to an older version by copying it (plan and baseline) into a
    new version, so the history is never rewritten."""
    target = repository.get_version(conn, version_id)
    if target["plan_id"] != current.id:
        raise LookupError(f"plan version {version_id} not found")
    plan: Plan = target["plan"]
    # Categories renamed or added after that version still have entries:
    # keep them (without a limit) instead of refusing the revert.
    known = {c.name for c in plan.categories}
    for tx in current.transactions:
        if tx.category is not None and tx.category not in known:
            plan.categories.append(Category(name=tx.category))
            known.add(tx.category)
    _check_entries(current.plan, plan, current.transactions)
    return repository.add_version(
        conn, current.id, plan, target["baseline"], source="revert", note=str(target["version"])
    )


def list_plans(conn: sqlite3.Connection) -> list[dict]:
    return repository.list_plans(conn)


@_atomic
def activate_plan(conn: sqlite3.Connection, plan_id: int) -> None:
    repository.set_active_plan(conn, plan_id)


@_atomic
def delete_plan(conn: sqlite3.Connection, plan_id: int) -> None:
    if not any(p["id"] == plan_id for p in repository.list_plans(conn)):
        raise LookupError(f"plan {plan_id} not found")
    repository.delete_plan(conn, plan_id)
    _ensure_one_active(conn)


@_atomic
def update_settings(
    conn: sqlite3.Connection, current: ActivePlan, today: date, *, currency: str, locale: str, thresholds: dict
) -> bool:
    """Currency, number format and status limits live in the plan, so a
    change is saved as a new version (source "settings") like any edit. The
    baseline is kept. Returns False when nothing changed."""
    data = plan_to_dict(current.plan)
    new = data | {"currency": currency.upper(), "locale": locale, "thresholds": thresholds}
    if new == data:
        return False
    plan, _ = _edited(current, new, None)  # also refuses a change the entries would not survive
    repository.add_version(conn, current.id, plan, current.version["baseline"], source="settings")
    return True


# ---------------------------------------------------------------- timeline

TIMELINE_MAX_MONTHS = 120


def timeline_dict(current: ActivePlan, today: date) -> dict:
    """Month by month: baseline vs actual / projected debt, and payments per debt."""
    plan = current.plan
    baseline = current.version["baseline"]
    projection = project(plan, current.transactions, today)
    rows = {r.month: r for r in projection.rows}

    last = max([*rows, *baseline.months] or [plan.start_month])
    first = min([plan.start_month, *baseline.months])
    months: list[dict[str, Any]] = []
    month = first
    while month <= last and len(months) < TIMELINE_MAX_MONTHS:
        row = rows.get(month)
        planned = baseline.months.get(month)
        months.append(
            {
                "month": month,
                "kind": row.kind if row else ("actual" if month < projection.current_month else "projected"),
                # The baseline only exists from the month it was created on.
                "baseline_remaining": baseline.remaining_at(month)
                if baseline.months and month >= min(baseline.months)
                else None,
                "baseline_paid": (planned.installments + planned.lump_sum + planned.prepaid) if planned else 0,
                "remaining": row.remaining_total if row else 0,
                "remaining_by_debt": row.remaining_by_debt if row else {},
                "paid_by_debt": row.paid_by_debt if row else {},
                "paid": sum(row.paid_by_debt.values()) if row else 0,
                "deficit": row.deficit if row else 0,
                "leftover": row.leftover if row else 0,
            }
        )
        month = add_months(month, 1)

    return {
        "current_month": projection.current_month,
        "payoff_month": projection.payoff_month,
        "baseline_payoff": baseline.payoff_month,
        "truncated": month <= last,
        "debts": [{"id": d.id, "name": d.name, "kind": d.kind} for d in plan.debts],
        "months": months,
    }


# ---------------------------------------------------------------- AI check-ins
# Copy and paste, no API: the app writes a report, the user pastes it into
# any AI chat and pastes the answer back. Nothing from the answer touches the
# plan until the user approves it, change by change.

REPORT_LANGUAGES = ("pt-BR", "en")
MAX_RESPONSE_CHARS = 200_000
FINISHED = ("applied", "partial", "rejected")


def _texts(language: str) -> dict:
    lang = language if language in REPORT_LANGUAGES else "en"
    return json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def _save_report(folder: Path, now: datetime, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stem = now.strftime("%Y-%m-%d_%H%M")
    path, n = folder / f"{stem}.md", 2
    while path.exists():  # two reports in the same minute keep both files
        path, n = folder / f"{stem}_{n}.md", n + 1
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@_atomic
def create_report(
    conn: sqlite3.Connection, current: ActivePlan, today: date, now: datetime, reports_dir: Path, language: str
) -> dict:
    """Build the report, store it as a new check-in and save it as a file."""
    # "Since the last check-in" means since the last report that got an
    # answer: a report generated and never used does not count.
    last = next((c for c in repository.list_checkins(conn, current.id) if c["response"] and c["report"]), None)
    since_ids = repository.transaction_ids_created_after(conn, current.id, last["created_at"]) if last else None
    markdown, raw = build_report(
        plan=current.plan,
        version=current.version["version"],
        baseline=current.version["baseline"],
        transactions=current.transactions,
        since_ids=since_ids,
        last_checkin_at=last["created_at"] if last else None,
        today=today,
        generated_at=now,
        texts=_texts(language),
    )
    checkin_id = repository.add_checkin(conn, current.id, now.isoformat(timespec="seconds"), markdown)
    path = _save_report(reports_dir, now, markdown)
    return {"checkin_id": checkin_id, "report": markdown, "data": raw, "file": path.name}


@_atomic
def import_response(conn: sqlite3.Connection, current: ActivePlan, text: str, now: datetime) -> int:
    """Store the AI's answer. It goes with the latest report still waiting
    for one; without such a report it starts a check-in of its own. The text
    is always kept, even when it has no valid feedback block."""
    text = (text or "").strip()
    if not text:
        raise InputError("response_empty")
    if len(text) > MAX_RESPONSE_CHARS:
        raise InputError("response_too_long", maximum=MAX_RESPONSE_CHARS)
    checkins = repository.list_checkins(conn, current.id)
    if checkins and not checkins[0]["response"] and checkins[0]["result"] == "none":
        checkin_id = checkins[0]["id"]
    else:
        checkin_id = repository.add_checkin(conn, current.id, now.isoformat(timespec="seconds"))
    repository.set_checkin_response(conn, checkin_id, text, fb.extract_feedback(text).feedback)
    return checkin_id


def _review(checkin: dict, plan: Plan) -> dict:
    """Where a check-in stands, and the changes it would make to ``plan``."""
    review: dict = {"state": checkin["result"], "errors": [], "changes": [], "warnings": []}
    if checkin["result"] in FINISHED:
        return review
    if not checkin["response"]:
        review["state"] = "waiting"
        return review
    extraction = fb.extract_feedback(checkin["response"])
    if extraction.status != "ok" or extraction.feedback is None:
        review["state"] = extraction.status
        review["errors"] = extraction.errors
        return review
    changes, warnings = fb.build_changes(plan_to_dict(plan), extraction.feedback)
    review["state"] = "ready" if changes else "no_changes"
    review["changes"] = changes
    review["warnings"] = warnings
    return review


def _checkin_out(checkin: dict, review: dict, *, full: bool) -> dict:
    feedback = checkin["feedback"] or {}
    out = {
        "id": checkin["id"],
        "created_at": checkin["created_at"],
        "has_report": bool(checkin["report"]),
        "has_response": bool(checkin["response"]),
        "result": checkin["result"],
        "plan_version": checkin["plan_version"],
        "state": review["state"],
        "assessment": feedback.get("assessment"),
        "summary": feedback.get("summary", ""),
    }
    if full:
        out |= {
            "report": checkin["report"],
            "response": checkin["response"],
            "recommendations": feedback.get("recommendations", []),
            "errors": review["errors"],
            "changes": [c.to_dict() for c in review["changes"]],
            "warnings": review["warnings"],
        }
    return out


def list_checkins(conn: sqlite3.Connection, current: ActivePlan) -> list[dict]:
    return [_checkin_out(c, _review(c, current.plan), full=False) for c in repository.list_checkins(conn, current.id)]


def checkin_detail(conn: sqlite3.Connection, current: ActivePlan, checkin_id: int) -> dict:
    checkin = repository.get_checkin(conn, current.id, checkin_id)
    return _checkin_out(checkin, _review(checkin, current.plan), full=True)


def _chosen(
    conn: sqlite3.Connection, current: ActivePlan, checkin_id: int, keys: list[str]
) -> tuple[dict, list, dict, bool]:
    checkin = repository.get_checkin(conn, current.id, checkin_id)
    review = _review(checkin, current.plan)
    if review["state"] != "ready":
        raise InputError("nothing_to_apply", state=review["state"])
    if not keys:
        raise InputError("no_change_chosen")
    data, reset = fb.apply_changes(plan_to_dict(current.plan), review["changes"], set(keys))
    return checkin, review["changes"], data, reset


def preview_checkin(
    conn: sqlite3.Connection, current: ActivePlan, checkin_id: int, keys: list[str], today: date
) -> dict:
    """Before / after of applying the chosen changes. Nothing is saved."""
    _, _, data, reset = _chosen(conn, current, checkin_id, keys)
    return simulate_edit(current, data, today, reset_baseline=reset)


@_atomic
def apply_checkin(conn: sqlite3.Connection, current: ActivePlan, checkin_id: int, keys: list[str], today: date) -> str:
    """Apply the chosen changes as a new plan version. Returns the result:
    ``applied`` (all of them) or ``partial``."""
    checkin, changes, data, reset = _chosen(conn, current, checkin_id, keys)
    plan, txs = _edited(current, data, None)
    baseline = create_baseline(plan, txs, today) if reset else current.version["baseline"]
    note = (checkin["feedback"] or {}).get("summary", "")[:500]
    version_id = repository.add_version(conn, current.id, plan, baseline, source="llm", note=note)
    result = "applied" if set(keys) == {c.key for c in changes} else "partial"
    repository.finish_checkin(conn, checkin_id, result, version_id)
    return result


@_atomic
def reject_checkin(conn: sqlite3.Connection, current: ActivePlan, checkin_id: int) -> None:
    checkin = repository.get_checkin(conn, current.id, checkin_id)
    if checkin["result"] in FINISHED:
        raise InputError("checkin_closed")
    if not checkin["response"]:
        raise InputError("checkin_without_response")
    repository.finish_checkin(conn, checkin_id, "rejected")


# ---------------------------------------------------------------- transactions


def _parse_transaction(plan: Plan, data: dict) -> Any:
    data = dict(data)
    data.pop("id", None)
    tx = transaction_from_dict(data)
    errors = validate_transaction(tx, plan)
    if errors:
        raise InputError.of(errors)
    return tx


def simulate_transaction(current: ActivePlan, data: dict, today: date, replace_id: int | None = None) -> dict:
    """What an entry would do to the payoff, before it is saved (used to
    warn about new card purchases). ``replace_id``: the entry being edited,
    left out of the "after" picture."""
    tx = _parse_transaction(current.plan, data)
    baseline = current.version["baseline"]
    before = analyze(current.plan, baseline, current.transactions, today)
    others = [t for t in current.transactions if replace_id is None or t.id != replace_id]
    after = analyze(current.plan, baseline, [*others, tx], today)
    p1, p2 = before.projection.payoff_month, after.projection.payoff_month
    return {
        "before_payoff": p1,
        "after_payoff": p2,
        "shift_months": months_between(p1, p2) if p1 and p2 else None,
        "extra_debt": after.situation.remaining_total - before.situation.remaining_total,
        "after_status": _jsonable(after.status),
    }


def list_transactions(current: ActivePlan, limit: int | None = None) -> list[dict]:
    # Newest first: the UI shows the latest entries at the top.
    txs = sorted(current.transactions, key=lambda t: (t.date, t.id or 0), reverse=True)
    return [transaction_to_dict(t) for t in txs[:limit]]


@_atomic
def add_transaction(conn: sqlite3.Connection, current: ActivePlan, data: dict) -> dict:
    tx = _parse_transaction(current.plan, data)
    tx.id = repository.add_transaction(conn, current.id, tx)
    return transaction_to_dict(tx)


@_atomic
def update_transaction(conn: sqlite3.Connection, current: ActivePlan, tx_id: int, data: dict) -> dict:
    tx = _parse_transaction(current.plan, data)
    repository.update_transaction(conn, current.id, tx_id, tx)
    tx.id = tx_id
    return transaction_to_dict(tx)


@_atomic
def delete_transaction(conn: sqlite3.Connection, current: ActivePlan, tx_id: int) -> None:
    repository.delete_transaction(conn, current.id, tx_id)
