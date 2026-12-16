"""Full backup as JSON: export everything, or replace everything with a file.

The JSON keeps the same shape as the tables (ids included), so an import is
an exact restore. Every plan, baseline and entry is validated with the
engine's own parsers before anything is written, and the replacement runs in
one database transaction: a bad file changes nothing.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime
from typing import Any, TypeVar

from ..engine.errors import InputError
from ..engine.serialization import (
    baseline_from_dict,
    baseline_to_dict,
    plan_from_dict,
    plan_to_dict,
    transaction_from_dict,
    transaction_to_dict,
    validate_transaction,
)
from .database import atomic
from .repository import _details

FORMAT = "freemywallet-backup"
FORMAT_VERSION = 1
CHECKIN_RESULTS = ("none", "applied", "partial", "rejected")


def export_all(conn: sqlite3.Connection, app_version: str) -> dict:
    def rows(sql: str) -> list[dict]:
        return [dict(r) for r in conn.execute(sql)]

    plans = rows("SELECT id, name, is_active, is_demo, created_at FROM plans ORDER BY id")
    for p in plans:
        p["is_active"], p["is_demo"] = bool(p["is_active"]), bool(p["is_demo"])
    versions = rows("SELECT * FROM plan_versions ORDER BY id")
    for v in versions:
        v["data"], v["baseline"] = json.loads(v["data"]), json.loads(v["baseline"])
    transactions = rows("SELECT * FROM transactions ORDER BY id")
    for t in transactions:
        t["details"] = json.loads(t["details"])
    checkins = rows("SELECT * FROM checkins ORDER BY id")
    for c in checkins:
        raw = c.pop("feedback_json")
        c["feedback"] = json.loads(raw) if raw else None
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "app_version": app_version,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "plans": plans,
        "plan_versions": versions,
        "transactions": transactions,
        "checkins": checkins,
        "goals": rows("SELECT * FROM goals ORDER BY id"),
        "settings": {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM settings")},
    }


# ---------------------------------------------------------------- import


T = TypeVar("T")


class _Reader:
    """Small helpers that raise ``InputError`` with the path of the bad field."""

    def __init__(self, item: Any, path: str) -> None:
        if not isinstance(item, dict):
            raise InputError("not_object", field=path)
        self.item, self.path = item, path

    def integer(self, key: str, *, minimum: int | None = None) -> int:
        value = self.item.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or (minimum is not None and value < minimum):
            raise InputError("not_integer", field=f"{self.path}.{key}")
        return value

    def optional_integer(self, key: str) -> int | None:
        return None if self.item.get(key) is None else self.integer(key)

    def text(self, key: str, *, default: str | None = None) -> str:
        value = self.item.get(key, default)
        if not isinstance(value, str):
            raise InputError("not_text", field=f"{self.path}.{key}")
        return value

    def flag(self, key: str) -> bool:
        value = self.item.get(key, False)
        if not isinstance(value, bool):
            raise InputError("not_bool", field=f"{self.path}.{key}")
        return value

    def obj(self, key: str) -> dict:
        value = self.item.get(key)
        if not isinstance(value, dict):
            raise InputError("not_object", field=f"{self.path}.{key}")
        return value

    def parse(self, key: str, parser: Callable[[dict], T]) -> T:
        try:
            return parser(self.obj(key))
        except InputError as error:
            raise error.inside(f"{self.path}.{key}") from None
        except ValueError:
            raise InputError("invalid_value", field=f"{self.path}.{key}") from None


def _list(data: dict, key: str) -> list:
    value = data.get(key, [])
    if not isinstance(value, list):
        raise InputError("not_list", field=key)
    return value


def read_backup(data: Any) -> dict:
    """Validate a backup and return it normalized (ready to insert).
    Raises ``InputError`` naming the first problem found."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise InputError("not_backup")
    if data.get("format_version") != FORMAT_VERSION:
        raise InputError("backup_version", value=str(data.get("format_version")))

    plans: list[dict[str, Any]] = []
    for i, item in enumerate(_list(data, "plans")):
        r = _Reader(item, f"plans[{i}]")
        plans.append(
            {
                "id": r.integer("id", minimum=1),
                "name": r.text("name"),
                "is_active": r.flag("is_active"),
                "is_demo": r.flag("is_demo"),
                "created_at": r.text("created_at"),
            }
        )
    plan_ids = {p["id"] for p in plans}
    if len(plan_ids) != len(plans):
        raise InputError("repeated_id", field="plans")
    if sum(p["is_active"] for p in plans) > 1:
        raise InputError("several_active_plans", field="plans")
    if plans and not any(p["is_active"] for p in plans):
        plans[-1]["is_active"] = True

    versions: list[dict[str, Any]] = []
    latest: dict[int, dict[str, Any]] = {}
    for i, item in enumerate(_list(data, "plan_versions")):
        r = _Reader(item, f"plan_versions[{i}]")
        version: dict[str, Any] = {
            "id": r.integer("id", minimum=1),
            "plan_id": r.integer("plan_id"),
            "version": r.integer("version", minimum=1),
            "created_at": r.text("created_at"),
            "source": r.text("source"),
            "note": r.text("note", default=""),
            "plan": r.parse("data", plan_from_dict),
            "baseline": r.parse("baseline", baseline_from_dict),
        }
        if version["plan_id"] not in plan_ids:
            raise InputError("no_such_plan", field=f"plan_versions[{i}].plan_id")
        versions.append(version)
        if version["version"] >= latest.get(version["plan_id"], {"version": 0})["version"]:
            latest[version["plan_id"]] = version
    if len({v["id"] for v in versions}) != len(versions) or len(
        {(v["plan_id"], v["version"]) for v in versions}
    ) != len(versions):
        raise InputError("repeated_version", field="plan_versions")
    missing = plan_ids - set(latest)
    if missing:
        raise InputError("plans_without_version", value=", ".join(map(str, sorted(missing))))

    transactions = []
    for i, item in enumerate(_list(data, "transactions")):
        r = _Reader(item, f"transactions[{i}]")
        plan_id = r.integer("plan_id")
        if plan_id not in plan_ids:
            raise InputError("no_such_plan", field=f"transactions[{i}].plan_id")
        fields = {
            **(r.obj("details") or {}),
            "type": r.text("type"),
            "date": r.text("date"),
            "month": r.text("month"),
            "amount": r.integer("amount"),
            "note": r.text("note", default=""),
        }
        try:
            tx = transaction_from_dict(fields)
        except InputError as error:
            raise error.inside(f"transactions[{i}]") from None
        errors = validate_transaction(tx, latest[plan_id]["plan"])
        if errors:
            raise InputError.of(errors).inside(f"transactions[{i}]")
        transactions.append(
            {"id": r.integer("id", minimum=1), "plan_id": plan_id, "tx": tx, "created_at": r.text("created_at")}
        )
    if len({t["id"] for t in transactions}) != len(transactions):
        raise InputError("repeated_id", field="transactions")

    version_ids = {v["id"] for v in versions}
    checkins = []
    for i, item in enumerate(_list(data, "checkins")):
        r = _Reader(item, f"checkins[{i}]")
        checkin = {
            "id": r.integer("id", minimum=1),
            "plan_id": r.integer("plan_id"),
            "created_at": r.text("created_at"),
            "report": r.text("report", default=""),
            "response": r.text("response", default=""),
            "feedback": None if item.get("feedback") is None else r.obj("feedback"),
            "result": r.text("result", default="none"),
            "plan_version_id": r.optional_integer("plan_version_id"),
        }
        if checkin["plan_id"] not in plan_ids:
            raise InputError("no_such_plan", field=f"checkins[{i}].plan_id")
        if checkin["result"] not in CHECKIN_RESULTS:
            raise InputError("not_one_of", field=f"checkins[{i}].result", options=", ".join(CHECKIN_RESULTS))
        if checkin["plan_version_id"] is not None and checkin["plan_version_id"] not in version_ids:
            checkin["plan_version_id"] = None
        checkins.append(checkin)

    goals = []
    for i, item in enumerate(_list(data, "goals")):
        r = _Reader(item, f"goals[{i}]")
        goals.append(
            {
                "id": r.integer("id", minimum=1),
                "name": r.text("name"),
                "amount": r.integer("amount", minimum=0),
                "priority": r.integer("priority"),
                "note": r.text("note", default=""),
                "created_at": r.text("created_at"),
            }
        )

    settings = data.get("settings", {})
    if not isinstance(settings, dict):
        raise InputError("not_object", field="settings")

    return {
        "plans": plans,
        "versions": versions,
        "transactions": transactions,
        "checkins": checkins,
        "goals": goals,
        "settings": settings,
    }


def import_all(conn: sqlite3.Connection, data: Any) -> dict:
    """Replace every table with the backup's contents. Returns counts."""
    backup = read_backup(data)
    try:
        with atomic(conn):
            for table in ("checkins", "transactions", "plan_versions", "plans", "goals", "settings"):
                conn.execute(f"DELETE FROM {table}")  # noqa: S608 (fixed table names)
            conn.executemany(
                "INSERT INTO plans (id, name, is_active, is_demo, created_at) VALUES (?, ?, ?, ?, ?)",
                [
                    (p["id"], p["name"], int(p["is_active"]), int(p["is_demo"]), p["created_at"])
                    for p in backup["plans"]
                ],
            )
            conn.executemany(
                "INSERT INTO plan_versions (id, plan_id, version, created_at, source, note, data, baseline)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        v["id"],
                        v["plan_id"],
                        v["version"],
                        v["created_at"],
                        v["source"],
                        v["note"],
                        json.dumps(plan_to_dict(v["plan"]), ensure_ascii=False),
                        json.dumps(baseline_to_dict(v["baseline"]), ensure_ascii=False),
                    )
                    for v in backup["versions"]
                ],
            )
            rows = []
            for t in backup["transactions"]:
                tx = t["tx"]
                as_dict = transaction_to_dict(tx)
                rows.append(
                    (
                        t["id"],
                        t["plan_id"],
                        tx.type,
                        as_dict["date"],
                        tx.month,
                        tx.amount,
                        tx.note,
                        _details(as_dict),
                        t["created_at"],
                    )
                )
            conn.executemany(
                "INSERT INTO transactions (id, plan_id, type, date, month, amount, note, details, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.executemany(
                "INSERT INTO checkins"
                " (id, plan_id, created_at, report, response, feedback_json, result, plan_version_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        c["id"],
                        c["plan_id"],
                        c["created_at"],
                        c["report"],
                        c["response"],
                        json.dumps(c["feedback"], ensure_ascii=False) if c["feedback"] is not None else None,
                        c["result"],
                        c["plan_version_id"],
                    )
                    for c in backup["checkins"]
                ],
            )
            conn.executemany(
                "INSERT INTO goals (id, name, amount, priority, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                [(g["id"], g["name"], g["amount"], g["priority"], g["note"], g["created_at"]) for g in backup["goals"]],
            )
            conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?)",
                [(k, json.dumps(v, ensure_ascii=False)) for k, v in backup["settings"].items()],
            )
    except sqlite3.IntegrityError as error:
        raise InputError("backup_inconsistent", value=str(error)) from None
    return {"plans": len(backup["plans"]), "transactions": len(backup["transactions"])}
