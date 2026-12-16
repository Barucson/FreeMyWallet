"""Database reads and writes. Plain functions that take a connection.

This layer only stores and loads; it does not compute anything. Engine
objects go in and out through the serialization helpers.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime

from ..engine.models import Baseline, Plan, Transaction
from ..engine.serialization import (
    TX_FIELDS,
    baseline_from_dict,
    baseline_to_dict,
    plan_from_dict,
    plan_to_dict,
    transaction_from_dict,
    transaction_to_dict,
)
from .database import atomic

log = logging.getLogger(__name__)


def _rowid(cur: sqlite3.Cursor) -> int:
    # Always set after a successful INSERT; the check keeps the type exact.
    if cur.lastrowid is None:
        raise RuntimeError("INSERT did not return a row id")
    return cur.lastrowid


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- plans


def create_plan(
    conn: sqlite3.Connection,
    plan: Plan,
    baseline: Baseline,
    *,
    source: str = "wizard",
    is_demo: bool = False,
    activate: bool = True,
) -> int:
    with atomic(conn):
        cur = conn.execute(
            "INSERT INTO plans (name, is_active, is_demo, created_at) VALUES (?, 0, ?, ?)",
            (plan.name, int(is_demo), _now()),
        )
        plan_id = _rowid(cur)
        _insert_version(conn, plan_id, 1, plan, baseline, source, "")
        if activate:
            conn.execute("UPDATE plans SET is_active = (id = ?)", (plan_id,))
    log.info("Plan %d created (source: %s)", plan_id, source)
    return plan_id


def add_version(
    conn: sqlite3.Connection,
    plan_id: int,
    plan: Plan,
    baseline: Baseline,
    *,
    source: str,
    note: str = "",
    category_renames: dict[str, str] | None = None,
) -> int:
    """Store a new version. Renamed categories are carried over to the
    allowance expenses in the same database transaction, so the entries
    never point to a category the plan no longer has."""
    with atomic(conn):
        last = conn.execute("SELECT MAX(version) FROM plan_versions WHERE plan_id = ?", (plan_id,)).fetchone()[0]
        if last is None:
            raise LookupError(f"plan {plan_id} not found")
        conn.execute("UPDATE plans SET name = ? WHERE id = ?", (plan.name, plan_id))
        if category_renames:
            _rename_categories(conn, plan_id, category_renames)
        version_id = _insert_version(conn, plan_id, last + 1, plan, baseline, source, note)
    log.info("Plan %d: version %d saved (source: %s)", plan_id, last + 1, source)
    return version_id


def _rename_categories(conn: sqlite3.Connection, plan_id: int, renames: dict[str, str]) -> None:
    # Done row by row in Python (not one UPDATE per rename) so that swapping
    # two names (A -> B, B -> A) works.
    rows = conn.execute(
        "SELECT id, details FROM transactions WHERE plan_id = ? AND type = 'allowance_expense'", (plan_id,)
    ).fetchall()
    for row in rows:
        details = json.loads(row["details"])
        new = renames.get(details.get("category"))
        if new is not None and new != details.get("category"):
            details["category"] = new
            conn.execute(
                "UPDATE transactions SET details = ? WHERE id = ?",
                (json.dumps(details, ensure_ascii=False), row["id"]),
            )


def _insert_version(conn, plan_id, version, plan, baseline, source, note) -> int:
    cur = conn.execute(
        "INSERT INTO plan_versions (plan_id, version, created_at, source, note, data, baseline)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            plan_id,
            version,
            _now(),
            source,
            note,
            json.dumps(plan_to_dict(plan), ensure_ascii=False),
            json.dumps(baseline_to_dict(baseline), ensure_ascii=False),
        ),
    )
    return _rowid(cur)


def list_plans(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT p.id, p.name, p.is_active, p.is_demo, p.created_at,"
        " (SELECT MAX(version) FROM plan_versions v WHERE v.plan_id = p.id) AS version"
        " FROM plans p ORDER BY p.id"
    ).fetchall()
    return [{**dict(r), "is_active": bool(r["is_active"]), "is_demo": bool(r["is_demo"])} for r in rows]


def get_active_plan_id(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT id FROM plans WHERE is_active = 1").fetchone()
    return row["id"] if row else None


def set_active_plan(conn: sqlite3.Connection, plan_id: int) -> None:
    with atomic(conn):
        if conn.execute("SELECT 1 FROM plans WHERE id = ?", (plan_id,)).fetchone() is None:
            raise LookupError(f"plan {plan_id} not found")
        conn.execute("UPDATE plans SET is_active = (id = ?)", (plan_id,))


def delete_plan(conn: sqlite3.Connection, plan_id: int) -> None:
    with atomic(conn):
        conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,))


def delete_demo_plans(conn: sqlite3.Connection) -> int:
    with atomic(conn):
        return conn.execute("DELETE FROM plans WHERE is_demo = 1").rowcount


def get_current_version(conn: sqlite3.Connection, plan_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM plan_versions WHERE plan_id = ? ORDER BY version DESC LIMIT 1", (plan_id,)
    ).fetchone()
    if row is None:
        raise LookupError(f"plan {plan_id} not found")
    return _version_dict(row)


def get_version(conn: sqlite3.Connection, version_id: int) -> dict:
    row = conn.execute("SELECT * FROM plan_versions WHERE id = ?", (version_id,)).fetchone()
    if row is None:
        raise LookupError(f"plan version {version_id} not found")
    return _version_dict(row)


def list_versions(conn: sqlite3.Connection, plan_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id, plan_id, version, created_at, source, note FROM plan_versions"
        " WHERE plan_id = ? ORDER BY version DESC",
        (plan_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _version_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "plan_id": row["plan_id"],
        "version": row["version"],
        "created_at": row["created_at"],
        "source": row["source"],
        "note": row["note"],
        "plan": plan_from_dict(json.loads(row["data"])),
        "baseline": baseline_from_dict(json.loads(row["baseline"])),
    }


# ---------------------------------------------------------------- transactions


def add_transaction(conn: sqlite3.Connection, plan_id: int, tx: Transaction) -> int:
    data = transaction_to_dict(tx)
    with atomic(conn):
        cur = conn.execute(
            "INSERT INTO transactions (plan_id, type, date, month, amount, note, details, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (plan_id, tx.type, data["date"], tx.month, tx.amount, tx.note, _details(data), _now()),
        )
    return _rowid(cur)


def update_transaction(conn: sqlite3.Connection, plan_id: int, tx_id: int, tx: Transaction) -> None:
    data = transaction_to_dict(tx)
    with atomic(conn):
        cur = conn.execute(
            "UPDATE transactions SET type = ?, date = ?, month = ?, amount = ?, note = ?, details = ?"
            " WHERE id = ? AND plan_id = ?",
            (tx.type, data["date"], tx.month, tx.amount, tx.note, _details(data), tx_id, plan_id),
        )
    if cur.rowcount == 0:
        raise LookupError(f"transaction {tx_id} not found")


def delete_transaction(conn: sqlite3.Connection, plan_id: int, tx_id: int) -> None:
    with atomic(conn):
        cur = conn.execute("DELETE FROM transactions WHERE id = ? AND plan_id = ?", (tx_id, plan_id))
    if cur.rowcount == 0:
        raise LookupError(f"transaction {tx_id} not found")


def list_transactions(conn: sqlite3.Connection, plan_id: int) -> list[Transaction]:
    rows = conn.execute("SELECT * FROM transactions WHERE plan_id = ? ORDER BY date, id", (plan_id,)).fetchall()
    return [_transaction(r) for r in rows]


def _details(data: dict) -> str:
    return json.dumps({k: data[k] for k in TX_FIELDS[data["type"]]}, ensure_ascii=False)


def _transaction(row: sqlite3.Row) -> Transaction:
    data = {
        "id": row["id"],
        "type": row["type"],
        "date": row["date"],
        "month": row["month"],
        "amount": row["amount"],
        "note": row["note"],
        **json.loads(row["details"]),
    }
    return transaction_from_dict(data)


def transaction_ids_created_after(conn: sqlite3.Connection, plan_id: int, since: str) -> set[int]:
    """Entries registered after ``since`` (by when they were typed in, not by
    their date: a late entry for last week still counts as new)."""
    rows = conn.execute("SELECT id FROM transactions WHERE plan_id = ? AND created_at > ?", (plan_id, since)).fetchall()
    return {r["id"] for r in rows}


# ---------------------------------------------------------------- check-ins
# One check-in = the report sent to the AI + its answer + what was done with it.


def add_checkin(conn: sqlite3.Connection, plan_id: int, created_at: str, report: str = "") -> int:
    with atomic(conn):
        cur = conn.execute(
            "INSERT INTO checkins (plan_id, created_at, report) VALUES (?, ?, ?)", (plan_id, created_at, report)
        )
    return _rowid(cur)


def set_checkin_response(conn: sqlite3.Connection, checkin_id: int, response: str, feedback: dict | None) -> None:
    with atomic(conn):
        conn.execute(
            "UPDATE checkins SET response = ?, feedback_json = ? WHERE id = ?",
            (response, json.dumps(feedback, ensure_ascii=False) if feedback is not None else None, checkin_id),
        )


def finish_checkin(conn: sqlite3.Connection, checkin_id: int, result: str, plan_version_id: int | None = None) -> None:
    with atomic(conn):
        conn.execute(
            "UPDATE checkins SET result = ?, plan_version_id = ? WHERE id = ?", (result, plan_version_id, checkin_id)
        )


def _checkin_dict(row: sqlite3.Row) -> dict:
    data = dict(row)
    data["feedback"] = json.loads(data.pop("feedback_json")) if row["feedback_json"] else None
    return data


_CHECKIN_SELECT = (
    "SELECT c.*, v.version AS plan_version FROM checkins c LEFT JOIN plan_versions v ON v.id = c.plan_version_id"
)


def get_checkin(conn: sqlite3.Connection, plan_id: int, checkin_id: int) -> dict:
    row = conn.execute(f"{_CHECKIN_SELECT} WHERE c.id = ? AND c.plan_id = ?", (checkin_id, plan_id)).fetchone()
    if row is None:
        raise LookupError(f"check-in {checkin_id} not found")
    return _checkin_dict(row)


def list_checkins(conn: sqlite3.Connection, plan_id: int) -> list[dict]:
    rows = conn.execute(f"{_CHECKIN_SELECT} WHERE c.plan_id = ? ORDER BY c.id DESC", (plan_id,)).fetchall()
    return [_checkin_dict(r) for r in rows]


# ---------------------------------------------------------------- goals


def add_goal(conn: sqlite3.Connection, name: str, amount: int, priority: int = 0, note: str = "") -> int:
    with atomic(conn):
        cur = conn.execute(
            "INSERT INTO goals (name, amount, priority, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (name, amount, priority, note, _now()),
        )
    return _rowid(cur)


def list_goals(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, name, amount, priority, note FROM goals ORDER BY priority, id").fetchall()
    return [dict(r) for r in rows]


def update_goal(conn: sqlite3.Connection, goal_id: int, name: str, amount: int, priority: int, note: str) -> None:
    with atomic(conn):
        cur = conn.execute(
            "UPDATE goals SET name = ?, amount = ?, priority = ?, note = ? WHERE id = ?",
            (name, amount, priority, note, goal_id),
        )
    if cur.rowcount == 0:
        raise LookupError(f"goal {goal_id} not found")


def delete_goal(conn: sqlite3.Connection, goal_id: int) -> None:
    with atomic(conn):
        cur = conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
    if cur.rowcount == 0:
        raise LookupError(f"goal {goal_id} not found")


# ---------------------------------------------------------------- settings


def get_settings(conn: sqlite3.Connection) -> dict[str, object]:
    return {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM settings")}


def set_setting(conn: sqlite3.Connection, key: str, value: object) -> None:
    with atomic(conn):
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )
