"""The AI check-in cycle: report out, answer in, review, apply or reject."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, datetime
from pathlib import Path

from .. import feedback as fb
from ..config import LOCALES_DIR
from ..db import repository
from ..engine import create_baseline, plan_to_dict
from ..engine.errors import InputError
from ..engine.models import Plan
from ..report import build_report
from .common import ActivePlan, transactional
from .editing import edited, simulate_edit

log = logging.getLogger(__name__)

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


@transactional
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
    log.info("AI report saved as %s (check-in %d)", path.name, checkin_id)
    return {"checkin_id": checkin_id, "report": markdown, "data": raw, "file": path.name}


@transactional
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
    extraction = fb.extract_feedback(text)
    repository.set_checkin_response(conn, checkin_id, text, extraction.feedback)
    log.info("AI answer stored in check-in %d (feedback block: %s)", checkin_id, extraction.status)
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


@transactional
def apply_checkin(conn: sqlite3.Connection, current: ActivePlan, checkin_id: int, keys: list[str], today: date) -> str:
    """Apply the chosen changes as a new plan version. Returns the result:
    ``applied`` (all of them) or ``partial``."""
    checkin, changes, data, reset = _chosen(conn, current, checkin_id, keys)
    plan, txs = edited(current, data, None)
    baseline = create_baseline(plan, txs, today) if reset else current.version["baseline"]
    note = (checkin["feedback"] or {}).get("summary", "")[:500]
    version_id = repository.add_version(conn, current.id, plan, baseline, source="llm", note=note)
    result = "applied" if set(keys) == {c.key for c in changes} else "partial"
    repository.finish_checkin(conn, checkin_id, result, version_id)
    log.info("Check-in %d %s (%d of %d changes)", checkin_id, result, len(keys), len(changes))
    return result


@transactional
def reject_checkin(conn: sqlite3.Connection, current: ActivePlan, checkin_id: int) -> None:
    checkin = repository.get_checkin(conn, current.id, checkin_id)
    if checkin["result"] in FINISHED:
        raise InputError("checkin_closed")
    if not checkin["response"]:
        raise InputError("checkin_without_response")
    repository.finish_checkin(conn, checkin_id, "rejected")
    log.info("Check-in %d rejected", checkin_id)
