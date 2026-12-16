"""Setting up a plan from JSON written by an AI.

The user copies the instructions below into any chat AI, together with
whatever describes their money (statements, bills, screenshots, PDFs). The
AI answers with one JSON block in the format of ``SCHEMA_EXAMPLE``; the user
pastes the answer back and the app reads it here, shows it, and creates the
plan only when the user confirms.

Pure: no database, no clock (``today`` is a parameter). The format is a
friendlier version of the plan: no ids (debts are referred to by name), no
start date (the plan starts in the current month), and an opening balance.
Money is in integer cents, like everywhere else in the app, and parsing is
strict: a value like ``1234.56`` is rejected rather than guessed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date
from typing import Any

from .engine.errors import InputError
from .engine.models import INSTALLMENTS
from .engine.months import first_day, month_of

HEADER = "# FREEMYWALLET PLAN SETUP v1"
BLOCK_TAG = "freemywallet-plan"
SCHEMA_VERSION = 1
MAX_NOTES = 20
MAX_NOTE_CHARS = 500

KNOWN_FIELDS = {
    "schema_version",
    "name",
    "currency",
    "monthly_income",
    "payday",
    "opening_balance",
    "fixed_expenses",
    "allowance",
    "categories",
    "debts",
    "priority",
    "notes",
}


# The format shown to the AI. Placeholders in <angle brackets>; the months
# are filled in with real ones so the AI sees where the plan starts.
def schema_example(today: date) -> dict:
    month = month_of(today)
    year, number = int(month[:4]), int(month[5:])
    following = f"{year + number // 12:04d}-{number % 12 + 1:02d}"
    return {
        "schema_version": SCHEMA_VERSION,
        "name": "<plan name>",
        "currency": "BRL",
        "monthly_income": 400000,
        "payday": {"kind": "fixed_day | business_day", "day": 5},
        "opening_balance": 35000,
        "fixed_expenses": [{"name": "<bill name>", "amount": 45000}],
        "allowance": 100000,
        "categories": [{"name": "<category name>", "limit": 50000}, {"name": "<category name>", "limit": None}],
        "debts": [
            {"name": "<card or loan name>", "kind": "installments", "installments": {month: 180000, following: 150000}},
            {"name": "<debt without dates>", "kind": "lump_sum", "amount": 240000},
        ],
        "priority": ["<debt name>", "<debt name>"],
        "notes": ["<what you assumed or could not find>"],
    }


def build_prompt(texts: dict, today: date) -> str:
    """The text the user pastes into the AI, in the interface language."""
    example = json.dumps(schema_example(today), ensure_ascii=False, indent=2)
    instructions = texts["plan_import"]["instructions"].replace("{month}", month_of(today)).strip()
    return "\n".join(
        [
            HEADER,
            "",
            instructions,
            "",
            f"```json {BLOCK_TAG}\n{example}\n```",
            "",
            texts["plan_import"]["tag_reminder"].replace("{tag}", f"```json {BLOCK_TAG}").strip(),
            "",
        ]
    )


# ---------------------------------------------------------------- reading

_FENCE = re.compile(r"^[ \t]*```[ \t]*([^\n`]*)\r?\n(.*?)\r?\n[ \t]*```[ \t]*$", re.DOTALL | re.MULTILINE)


def extract(text: str) -> Any:
    """Find the JSON in the AI's answer: the block tagged ``freemywallet-plan``,
    else the only ``json`` block, else the whole text when it is JSON."""
    text = (text or "").strip()
    if not text:
        raise InputError("response_empty")
    blocks = [(info.strip().lower(), body) for info, body in _FENCE.findall(text)]
    tagged = [body for info, body in blocks if BLOCK_TAG in info.split()]
    plain = [body for info, body in blocks if info.split()[:1] in (["json"], [])]
    if len(tagged) > 1:
        raise InputError("plan_json_several")
    if tagged:
        body = tagged[0]
    elif len(plain) == 1:
        body = plain[0]
    elif len(plain) > 1:
        raise InputError("plan_json_several")
    elif text.startswith("{"):
        body = text
    else:
        raise InputError("plan_json_missing")
    try:
        return json.loads(body)
    except json.JSONDecodeError as error:
        raise InputError("plan_json_invalid", line=error.lineno, column=error.colno) from None


def _items(data: dict, key: str) -> list:
    value = data.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        raise InputError("not_list", field=key)
    return value


def _object(value: Any, field: str) -> dict:
    if not isinstance(value, dict):
        raise InputError("not_object", field=field)
    return value


def to_plan(
    data: Any, today: date, *, language: str, default_categories: list[str], new_id: Callable[[str], str]
) -> dict:
    """Turn the AI's JSON into what ``POST /api/plans`` takes. Returns
    ``{"plan", "opening_balance", "notes", "ignored"}``; the plan itself is
    validated by the engine when it is previewed or created."""
    data = _object(data, "plan")
    version = data.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise InputError("plan_json_version", value=str(version))

    start = month_of(today)
    issues: list[dict] = []
    debts: list[dict] = []
    for i, raw in enumerate(_items(data, "debts")):
        debt = dict(_object(raw, f"debts[{i}]"))
        debt.pop("id", None)
        if debt.get("kind") == INSTALLMENTS and isinstance(debt.get("installments"), dict):
            for month in debt["installments"]:
                if isinstance(month, str) and len(month) == 7 and month < start:
                    issues.append(
                        {"code": "month_before_start", "field": f"debts[{i}].installments[{month}]", "month": start}
                    )
        debts.append(debt)
    if issues:
        raise InputError.of(issues)

    # Debts are named in "priority"; the plan stores ids. Give the ids here
    # (``new_id`` makes the same kind the wizard gets) so the priority can
    # point at them.
    for debt in debts:
        debt["id"] = new_id(str(debt.get("name", "")))
    by_name = {str(d.get("name", "")).strip().casefold(): d["id"] for d in debts}
    priority: list[str] = []
    for i, name in enumerate(_items(data, "priority")):
        key = str(name).strip().casefold()
        if key not in by_name:
            issues.append({"code": "unknown_priority_debt", "field": f"priority[{i}]", "value": str(name)})
        elif by_name[key] not in priority:
            priority.append(by_name[key])
    if issues:
        raise InputError.of(issues)

    categories = _items(data, "categories") or [{"name": name, "limit": None} for name in default_categories]
    currency = data.get("currency") or ("BRL" if language == "pt-BR" else "USD")
    portuguese = language == "pt-BR" or str(currency).upper() == "BRL"
    plan = {
        "name": data.get("name"),
        "start_date": first_day(start).isoformat(),
        "currency": currency,
        "locale": "pt-BR" if portuguese else "en-US",
        "monthly_income": data.get("monthly_income"),
        "payday": data.get("payday") if data.get("payday") is not None else {"kind": "fixed_day", "day": 5},
        "fixed_expenses": [
            {k: v for k, v in _object(f, f"fixed_expenses[{i}]").items() if k != "id"}
            for i, f in enumerate(_items(data, "fixed_expenses"))
        ],
        "allowance": data.get("allowance"),
        "categories": categories,
        "debts": debts,
        "priority": priority,
    }

    opening = data.get("opening_balance", 0)
    if opening is None:
        opening = 0
    if isinstance(opening, bool) or not isinstance(opening, int):
        raise InputError("not_cents", field="opening_balance")

    notes = data.get("notes") or []
    if not isinstance(notes, list):
        notes = [notes]
    notes = [str(n).strip()[:MAX_NOTE_CHARS] for n in notes if str(n).strip()][:MAX_NOTES]
    ignored = sorted(k for k in data if k not in KNOWN_FIELDS)
    return {"plan": plan, "opening_balance": opening, "notes": notes, "ignored": ignored}
