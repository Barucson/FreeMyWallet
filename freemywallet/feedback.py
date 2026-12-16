"""Reading the AI's answer: find the feedback block, validate it, and turn it
into a list of changes the user can approve one by one.

Pure functions: no database, no clock. The format is documented in
docs/LLM_FEEDBACK_FORMAT.md.

Flow:

1. ``extract_feedback(text)`` finds the single ```json freemywallet-feedback
   block and validates it against the schema. Nothing is guessed: a missing
   block, two blocks, broken JSON or a wrong type are reported, not fixed.
2. ``build_changes(plan, feedback)`` compares the suggestions with the
   current plan. Names are matched without case; unknown names become
   warnings and are skipped. Suggestions equal to the current value are
   dropped, so every change listed really changes something.
3. ``apply_changes(plan, changes, keys)`` returns the plan dict with only
   the chosen changes applied (partial approval).
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from typing import Any

from .engine.errors import InputError
from .engine.months import is_month

SCHEMA_VERSION = 1
BLOCK_TAG = "freemywallet-feedback"
ASSESSMENTS = ("better", "worse", "on_track")
FIXED_ACTIONS = ("keep", "update", "remove", "add")

# ```json freemywallet-feedback ... ``` (spaces around the tag are tolerated).
_BLOCK = re.compile(
    r"^[ \t]*```[ \t]*json[ \t]+" + re.escape(BLOCK_TAG) + r"[ \t]*\r?\n(.*?)\r?\n[ \t]*```[ \t]*$",
    re.DOTALL | re.MULTILINE,
)

_TOP_KEYS = {"schema_version", "assessment", "summary", "changes", "recommendations"}
_CHANGE_KEYS = {"allowance", "categories", "fixed_expenses", "debts", "priority_order", "reset_baseline"}


@dataclass
class Extraction:
    status: str  # ok | no_block | multiple_blocks | invalid_json | invalid
    feedback: dict | None = None
    errors: list[str] = field(default_factory=list)


def extract_feedback(text: str) -> Extraction:
    blocks = _BLOCK.findall(text or "")
    if not blocks:
        return Extraction("no_block")
    if len(blocks) > 1:
        # Which one would be the real answer? Rather than guess, ask the user
        # to keep only one.
        return Extraction("multiple_blocks")
    try:
        data = json.loads(blocks[0])
    except json.JSONDecodeError as error:
        return Extraction("invalid_json", errors=[f"line {error.lineno}, column {error.colno}: {error.msg}"])
    errors = validate_feedback(data)
    if errors:
        return Extraction("invalid", errors=errors)
    return Extraction("ok", feedback=data)


# ---------------------------------------------------------------- schema


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _cents(value: Any, path: str, errors: list[str]) -> None:
    if not _is_int(value) or value < 0:
        errors.append(f"{path}: must be a whole number of cents, 0 or more")


def _name(value: Any, path: str, errors: list[str]) -> None:
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{path}: must be a non-empty text")


def _no_duplicates(items: list, path: str, errors: list[str]) -> None:
    seen: set[str] = set()
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        if isinstance(name, str):
            key = name.strip().casefold()
            if key in seen:
                errors.append(f'{path}: "{name}" appears more than once')
            seen.add(key)


def validate_feedback(data: Any) -> list[str]:
    """Return the problems found (empty list: valid). Unknown keys are errors
    too: a typo such as "allowence" would otherwise be silently ignored."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["the block must contain a JSON object"]
    for key in sorted(set(data) - _TOP_KEYS):
        errors.append(f"{key}: unknown field")
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version: must be {SCHEMA_VERSION}")
    if data.get("assessment") not in ASSESSMENTS:
        errors.append(f"assessment: must be one of {', '.join(ASSESSMENTS)}")
    if "summary" in data and not isinstance(data["summary"], str):
        errors.append("summary: must be a text")
    recommendations = data.get("recommendations", [])
    if not isinstance(recommendations, list) or not all(isinstance(r, str) for r in recommendations):
        errors.append("recommendations: must be a list of texts")

    changes = data.get("changes", {})
    if not isinstance(changes, dict):
        errors.append("changes: must be an object")
        return errors
    for key in sorted(set(changes) - _CHANGE_KEYS):
        errors.append(f"changes.{key}: unknown field")

    if "allowance" in changes:
        _cents(changes["allowance"], "changes.allowance", errors)
    if "reset_baseline" in changes and not isinstance(changes["reset_baseline"], bool):
        errors.append("changes.reset_baseline: must be true or false")

    for key, check in (("categories", _check_category), ("fixed_expenses", _check_fixed), ("debts", _check_debt)):
        if key not in changes:
            continue
        items = changes[key]
        if not isinstance(items, list):
            errors.append(f"changes.{key}: must be a list")
            continue
        for i, item in enumerate(items):
            path = f"changes.{key}[{i}]"
            if not isinstance(item, dict):
                errors.append(f"{path}: must be an object")
                continue
            check(item, path, errors)
        _no_duplicates(items, f"changes.{key}", errors)

    if "priority_order" in changes:
        order = changes["priority_order"]
        if not isinstance(order, list) or not all(isinstance(n, str) and n.strip() for n in order):
            errors.append("changes.priority_order: must be a list of debt names")
        elif len({n.strip().casefold() for n in order}) != len(order):
            errors.append("changes.priority_order: a debt appears more than once")
    return errors


def _check_category(item: dict, path: str, errors: list[str]) -> None:
    for key in sorted(set(item) - {"name", "limit"}):
        errors.append(f"{path}.{key}: unknown field")
    _name(item.get("name"), f"{path}.name", errors)
    if "limit" not in item:
        errors.append(f"{path}.limit: required (cents, or null for no limit)")
    elif item["limit"] is not None:
        _cents(item["limit"], f"{path}.limit", errors)


def _check_fixed(item: dict, path: str, errors: list[str]) -> None:
    for key in sorted(set(item) - {"name", "amount", "action"}):
        errors.append(f"{path}.{key}: unknown field")
    _name(item.get("name"), f"{path}.name", errors)
    action = item.get("action", "update")
    if action not in FIXED_ACTIONS:
        errors.append(f"{path}.action: must be one of {', '.join(FIXED_ACTIONS)}")
    elif action in ("update", "add"):
        if "amount" not in item:
            errors.append(f"{path}.amount: required when action is {action}")
        else:
            _cents(item["amount"], f"{path}.amount", errors)


def _check_debt(item: dict, path: str, errors: list[str]) -> None:
    for key in sorted(set(item) - {"name", "installments", "amount"}):
        errors.append(f"{path}.{key}: unknown field")
    _name(item.get("name"), f"{path}.name", errors)
    has_installments, has_amount = "installments" in item, "amount" in item
    if has_installments == has_amount:
        errors.append(f"{path}: give either installments (installment debts) or amount (single-amount debts)")
    if has_amount:
        _cents(item["amount"], f"{path}.amount", errors)
    if has_installments:
        schedule = item["installments"]
        if not isinstance(schedule, dict) or not schedule:
            errors.append(f'{path}.installments: must be an object like {{"2030-05": 80000}}')
            return
        for month, value in schedule.items():
            if not is_month(month):
                errors.append(f'{path}.installments: "{month}" is not a month (YYYY-MM)')
            _cents(value, f"{path}.installments.{month}", errors)


# ---------------------------------------------------------------- changes


@dataclass
class Change:
    key: str  # stable id used to approve this change
    kind: str  # allowance | category | fixed | debt | priority | reset_baseline
    action: str  # update | add | remove
    name: str = ""
    before: Any = None
    after: Any = None
    ref: str = ""  # id of the debt / fixed expense it applies to
    order: list[str] = field(default_factory=list)  # priority: the new order of debt ids

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "kind": self.kind,
            "action": self.action,
            "name": self.name,
            "before": self.before,
            "after": self.after,
        }


def _find(items: list[dict], name: str) -> dict | None:
    key = name.strip().casefold()
    return next((item for item in items if item["name"].casefold() == key), None)


def build_changes(plan: dict, feedback: dict) -> tuple[list[Change], list[dict]]:
    """Compare the suggestions with ``plan`` (a plan dict, see
    serialization.plan_to_dict). Returns the changes and the warnings; each
    warning is ``{"code": ..., "name": ...}`` so the UI can translate it."""
    suggested = feedback.get("changes") or {}
    changes: list[Change] = []
    warnings: list[dict] = []

    if "allowance" in suggested and suggested["allowance"] != plan["allowance"]:
        changes.append(
            Change("allowance", "allowance", "update", before=plan["allowance"], after=suggested["allowance"])
        )

    for item in suggested.get("categories", []):
        category = _find(plan["categories"], item["name"])
        if category is None:
            warnings.append({"code": "unknown_category", "name": item["name"]})
        elif category["limit"] != item["limit"]:
            changes.append(
                Change(
                    f"category:{category['name'].casefold()}",
                    "category",
                    "update",
                    name=category["name"],
                    before=category["limit"],
                    after=item["limit"],
                )
            )

    for item in suggested.get("fixed_expenses", []):
        fixed = _find(plan["fixed_expenses"], item["name"])
        action = item.get("action", "update")
        if action == "keep":
            continue
        if fixed is not None and action == "add":
            # Already there: treat it as an update rather than a duplicate.
            warnings.append({"code": "fixed_exists", "name": fixed["name"]})
            action = "update"
        if action == "add":
            changes.append(
                Change(
                    f"fixed:{item['name'].strip().casefold()}",
                    "fixed",
                    "add",
                    name=item["name"].strip(),
                    before=None,
                    after=item["amount"],
                )
            )
            continue
        if fixed is None:  # "update" or "remove" of a bill the plan does not have
            warnings.append({"code": "unknown_fixed", "name": item["name"]})
            continue
        if action == "remove":
            changes.append(
                Change(
                    f"fixed:{fixed['name'].casefold()}",
                    "fixed",
                    "remove",
                    name=fixed["name"],
                    before=fixed["amount"],
                    after=None,
                    ref=fixed["id"],
                )
            )
        elif fixed["amount"] != item["amount"]:
            changes.append(
                Change(
                    f"fixed:{fixed['name'].casefold()}",
                    "fixed",
                    "update",
                    name=fixed["name"],
                    before=fixed["amount"],
                    after=item["amount"],
                    ref=fixed["id"],
                )
            )

    for item in suggested.get("debts", []):
        debt = _find(plan["debts"], item["name"])
        if debt is None:
            warnings.append({"code": "unknown_debt", "name": item["name"]})
            continue
        key = f"debt:{debt['name'].casefold()}"
        if "amount" in item:
            if debt["kind"] != "lump_sum":
                warnings.append({"code": "debt_kind_mismatch", "name": debt["name"]})
            elif debt["amount"] != item["amount"]:
                changes.append(
                    Change(
                        key,
                        "debt",
                        "update",
                        name=debt["name"],
                        before=debt["amount"],
                        after=item["amount"],
                        ref=debt["id"],
                    )
                )
            continue
        if debt["kind"] != "installments":
            warnings.append({"code": "debt_kind_mismatch", "name": debt["name"]})
            continue
        # Only the months mentioned change; 0 removes a month.
        old = debt["installments"]
        new = {m: v for m, v in {**old, **item["installments"]}.items() if v > 0}
        if new != old:
            months = sorted(set(old) | set(new))
            changes.append(
                Change(
                    key,
                    "debt",
                    "update",
                    name=debt["name"],
                    ref=debt["id"],
                    before={m: old[m] for m in months if old.get(m) != new.get(m) and m in old},
                    after={m: new[m] for m in months if old.get(m) != new.get(m) and m in new},
                )
            )

    if "priority_order" in suggested:
        names = {d["id"]: d["name"] for d in plan["debts"]}
        ids: list[str] = []
        for name in suggested["priority_order"]:
            debt = _find(plan["debts"], name)
            if debt is None:
                warnings.append({"code": "unknown_priority_debt", "name": name})
            else:
                ids.append(debt["id"])
        # Debts the AI did not mention keep their current relative order, after the ones it did.
        current = list(plan["priority"])
        new_order = ids + [i for i in current if i not in ids]
        if ids and new_order != current:
            changes.append(
                Change(
                    "priority",
                    "priority",
                    "update",
                    before=[names[i] for i in current],
                    after=[names[i] for i in new_order],
                    order=new_order,
                )
            )

    if suggested.get("reset_baseline") is True:
        changes.append(Change("reset_baseline", "reset_baseline", "update", before=False, after=True))

    return changes, warnings


def apply_changes(plan: dict, changes: list[Change], keys: set[str]) -> tuple[dict, bool]:
    """The plan dict with the chosen changes applied, and whether the
    baseline should be reset. ``keys`` must all belong to ``changes``."""
    known = {c.key for c in changes}
    unknown = keys - known
    if unknown:
        raise InputError("unknown_change", value=", ".join(sorted(unknown)))
    result = copy.deepcopy(plan)
    reset = False
    for change in changes:
        if change.key not in keys:
            continue
        if change.kind == "allowance":
            result["allowance"] = change.after
        elif change.kind == "category":
            for category in result["categories"]:
                if category["name"] == change.name:
                    category["limit"] = change.after
        elif change.kind == "fixed":
            if change.action == "add":
                # No id: the service gives it a new stable one.
                result["fixed_expenses"].append({"name": change.name, "amount": change.after})
            elif change.action == "remove":
                result["fixed_expenses"] = [f for f in result["fixed_expenses"] if f.get("id") != change.ref]
            else:
                for fixed in result["fixed_expenses"]:
                    if fixed.get("id") == change.ref:
                        fixed["amount"] = change.after
        elif change.kind == "debt":
            for debt in result["debts"]:
                if debt["id"] != change.ref:
                    continue
                if debt["kind"] == "lump_sum":
                    debt["amount"] = change.after
                else:
                    schedule = {m: v for m, v in debt["installments"].items() if m not in change.before}
                    schedule.update(change.after)
                    debt["installments"] = dict(sorted(schedule.items()))
        elif change.kind == "priority":
            result["priority"] = list(change.order)
        elif change.kind == "reset_baseline":
            reset = True
    return result, reset
