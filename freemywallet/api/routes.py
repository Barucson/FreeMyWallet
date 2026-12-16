"""HTTP routes. Thin: validate input, call the repository / engine, return JSON."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import __version__, service
from ..config import BACKUPS_TO_KEEP
from ..db import database, repository, transfer
from ..engine.errors import InputError

router = APIRouter(prefix="/api")


WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One short-lived SQLite connection per request (cheap, and thread-safe).

    A request that writes runs as a single transaction, from the first read
    (the active plan, the checks) to the last write: it is saved entirely or
    not at all, and a second write request waits for it instead of acting on
    data that is about to change. An error anywhere, including an
    ``HTTPException``, undoes it.
    """
    conn = database.connect(request.app.state.paths.database)
    try:
        if request.method in WRITE_METHODS:
            with database.atomic(conn):
                yield conn
        else:
            yield conn
    finally:
        conn.close()


def get_today() -> date:
    """The engine never reads the clock itself; tests override this."""
    return date.today()


def get_now() -> datetime:
    """Wall-clock time, for report file names and check-in dates."""
    return datetime.now()


def get_active(conn: sqlite3.Connection = Depends(get_conn)) -> service.ActivePlan:
    try:
        return service.active(conn)
    except LookupError:
        raise _not_found("no_active_plan", "no active plan") from None


def _bad_request(error: ValueError) -> HTTPException:
    # Input errors carry translatable issues; the English message is kept for
    # anyone reading the API directly.
    if isinstance(error, InputError):
        return HTTPException(status_code=422, detail=invalid_detail(error.issues, str(error)))
    return HTTPException(status_code=422, detail=str(error))


def invalid_detail(issues: list[dict], message: str) -> dict:
    return {"code": "invalid", "message": message, "errors": issues}


def _not_found(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": code, "message": message})


# ---------------------------------------------------------------- plans


class PlanIn(BaseModel):
    plan: dict[str, Any]
    opening_balance: int = Field(default=0, strict=True)  # cents, signed


class DemoIn(BaseModel):
    language: str = "pt-BR"


@router.post("/plans/preview")
def preview_plan(plan: dict[str, Any] = Body(...), today: date = Depends(get_today)) -> dict:
    try:
        return service.preview(plan, today)
    except ValueError as error:
        raise _bad_request(error) from None


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, conn=Depends(get_conn), today: date = Depends(get_today)) -> dict:
    try:
        plan_id = service.create_plan(conn, body.plan, today, opening_balance=body.opening_balance)
    except ValueError as error:
        raise _bad_request(error) from None
    return service.plan_info(service.active(conn)) | {"id": plan_id}


@router.get("/plan")
def active_plan(current: service.ActivePlan = Depends(get_active)) -> dict:
    return service.plan_info(current)


@router.get("/analysis")
def analysis(current: service.ActivePlan = Depends(get_active), today: date = Depends(get_today)) -> dict:
    return service.analysis_dict(current, today)


class PlanEditIn(BaseModel):
    plan: dict[str, Any]
    reset_baseline: bool = Field(default=False, strict=True)
    category_renames: dict[str, str] = Field(default_factory=dict)  # old name -> new name
    note: str = Field(default="", max_length=500)
    # The version the edit was made from. When given and the plan has moved
    # on since (another tab saved first), the save is refused instead of
    # silently undoing the other change.
    base_version: int | None = Field(default=None, strict=True)


def _check_base_version(current: service.ActivePlan, base_version: int | None) -> None:
    if base_version is not None and base_version != current.version["version"]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "plan_changed",
                "version": current.version["version"],
                "message": "the plan changed since this edit started",
            },
        )


def _edit_error(error: ValueError) -> HTTPException:
    # Edit errors carry a code so the UI can explain them in its own language.
    if isinstance(error, service.PlanEditError):
        return HTTPException(status_code=422, detail={"code": error.code, **error.params})
    return _bad_request(error)


@router.post("/plan/simulate")
def simulate_edit(
    body: PlanEditIn, current: service.ActivePlan = Depends(get_active), today: date = Depends(get_today)
) -> dict:
    try:
        return service.simulate_edit(
            current, body.plan, today, reset_baseline=body.reset_baseline, category_renames=body.category_renames
        )
    except ValueError as error:
        raise _edit_error(error) from None


@router.put("/plan")
def update_plan(
    body: PlanEditIn,
    conn=Depends(get_conn),
    current: service.ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    _check_base_version(current, body.base_version)
    try:
        service.update_plan(
            conn,
            current,
            body.plan,
            today,
            reset_baseline=body.reset_baseline,
            category_renames=body.category_renames,
            note=body.note,
        )
    except ValueError as error:
        raise _edit_error(error) from None
    return service.plan_info(service.active(conn))


@router.get("/plan/versions")
def list_versions(conn=Depends(get_conn), current: service.ActivePlan = Depends(get_active)) -> list[dict]:
    return service.list_versions(conn, current)


@router.post("/plan/versions/{version_id}/revert")
def revert_version(version_id: int, conn=Depends(get_conn), current: service.ActivePlan = Depends(get_active)) -> dict:
    try:
        service.revert(conn, current, version_id)
    except ValueError as error:
        raise _edit_error(error) from None
    except LookupError:
        raise _not_found("version_not_found", "plan version not found") from None
    return service.plan_info(service.active(conn))


@router.get("/timeline")
def timeline(current: service.ActivePlan = Depends(get_active), today: date = Depends(get_today)) -> dict:
    return service.timeline_dict(current, today)


@router.get("/plans")
def list_plans(conn=Depends(get_conn)) -> list[dict]:
    return service.list_plans(conn)


@router.post("/plans/{plan_id}/activate")
def activate_plan(plan_id: int, conn=Depends(get_conn)) -> dict:
    try:
        service.activate_plan(conn, plan_id)
    except LookupError:
        raise _not_found("plan_not_found", "plan not found") from None
    return service.plan_info(service.active(conn))


@router.delete("/plans/{plan_id}")
def delete_plan(plan_id: int, conn=Depends(get_conn)) -> dict:
    try:
        service.delete_plan(conn, plan_id)
    except LookupError:
        raise _not_found("plan_not_found", "plan not found") from None
    return {"has_plan": repository.get_active_plan_id(conn) is not None}


@router.post("/demo", status_code=201)
def load_demo(body: DemoIn, conn=Depends(get_conn), today: date = Depends(get_today)) -> dict:
    service.load_demo(conn, body.language, today)
    return service.plan_info(service.active(conn))


@router.delete("/demo")
def delete_demo(conn=Depends(get_conn)) -> dict:
    return {"removed": service.delete_demo(conn), "has_plan": repository.get_active_plan_id(conn) is not None}


# ---------------------------------------------------------------- AI check-ins


class ReportIn(BaseModel):
    language: str = "pt-BR"


class ResponseIn(BaseModel):
    response: str


class ChangesIn(BaseModel):
    keys: list[str] = Field(default_factory=list)  # the changes the user approved


@router.post("/checkins/report", status_code=201)
def create_report(
    body: ReportIn,
    request: Request,
    conn=Depends(get_conn),
    current: service.ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
    now: datetime = Depends(get_now),
) -> dict:
    return service.create_report(conn, current, today, now, request.app.state.paths.reports, body.language)


@router.get("/checkins")
def list_checkins(conn=Depends(get_conn), current: service.ActivePlan = Depends(get_active)) -> list[dict]:
    return service.list_checkins(conn, current)


@router.post("/checkins/import", status_code=201)
def import_response(
    body: ResponseIn,
    conn=Depends(get_conn),
    current: service.ActivePlan = Depends(get_active),
    now: datetime = Depends(get_now),
) -> dict:
    try:
        checkin_id = service.import_response(conn, current, body.response, now)
    except ValueError as error:
        raise _bad_request(error) from None
    return service.checkin_detail(conn, current, checkin_id)


@router.get("/checkins/{checkin_id}")
def checkin_detail(checkin_id: int, conn=Depends(get_conn), current: service.ActivePlan = Depends(get_active)) -> dict:
    try:
        return service.checkin_detail(conn, current, checkin_id)
    except LookupError:
        raise _not_found("checkin_not_found", "check-in not found") from None


@router.post("/checkins/{checkin_id}/preview")
def preview_checkin(
    checkin_id: int,
    body: ChangesIn,
    conn=Depends(get_conn),
    current: service.ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    try:
        return service.preview_checkin(conn, current, checkin_id, body.keys, today)
    except LookupError:
        raise _not_found("checkin_not_found", "check-in not found") from None
    except ValueError as error:
        raise _edit_error(error) from None


@router.post("/checkins/{checkin_id}/apply")
def apply_checkin(
    checkin_id: int,
    body: ChangesIn,
    conn=Depends(get_conn),
    current: service.ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    try:
        result = service.apply_checkin(conn, current, checkin_id, body.keys, today)
    except LookupError:
        raise _not_found("checkin_not_found", "check-in not found") from None
    except ValueError as error:
        raise _edit_error(error) from None
    return service.plan_info(service.active(conn)) | {"result": result}


@router.post("/checkins/{checkin_id}/reject")
def reject_checkin(checkin_id: int, conn=Depends(get_conn), current: service.ActivePlan = Depends(get_active)) -> dict:
    try:
        service.reject_checkin(conn, current, checkin_id)
    except LookupError:
        raise _not_found("checkin_not_found", "check-in not found") from None
    except ValueError as error:
        raise _bad_request(error) from None
    return service.checkin_detail(conn, current, checkin_id)


# ---------------------------------------------------------------- transactions


@router.get("/transactions")
def list_transactions(
    current: service.ActivePlan = Depends(get_active), limit: int | None = Query(default=None, ge=1)
) -> list[dict]:
    return service.list_transactions(current, limit)


@router.post("/transactions/simulate")
def simulate_transaction(
    tx: dict[str, Any] = Body(...),
    replace_id: int | None = Query(default=None),
    current: service.ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    try:
        return service.simulate_transaction(current, tx, today, replace_id)
    except ValueError as error:
        raise _bad_request(error) from None


@router.post("/transactions", status_code=201)
def add_transaction(
    tx: dict[str, Any] = Body(...), conn=Depends(get_conn), current: service.ActivePlan = Depends(get_active)
) -> dict:
    try:
        return service.add_transaction(conn, current, tx)
    except ValueError as error:
        raise _bad_request(error) from None


@router.put("/transactions/{tx_id}")
def update_transaction(
    tx_id: int,
    tx: dict[str, Any] = Body(...),
    conn=Depends(get_conn),
    current: service.ActivePlan = Depends(get_active),
) -> dict:
    try:
        return service.update_transaction(conn, current, tx_id, tx)
    except ValueError as error:
        raise _bad_request(error) from None
    except LookupError:
        raise _not_found("transaction_not_found", "transaction not found") from None


@router.delete("/transactions/{tx_id}", status_code=204)
def delete_transaction(tx_id: int, conn=Depends(get_conn), current: service.ActivePlan = Depends(get_active)) -> None:
    try:
        service.delete_transaction(conn, current, tx_id)
    except LookupError:
        raise _not_found("transaction_not_found", "transaction not found") from None


# ---------------------------------------------------------------- settings and backup


class SettingsIn(BaseModel):
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    locale: str = Field(pattern=r"^[a-z]{2}-[A-Z]{2}$")
    red_delay_months: int = Field(ge=0, le=24, strict=True)
    pace_tolerance_pct: int = Field(ge=0, le=100, strict=True)
    base_version: int | None = Field(default=None, strict=True)  # see PlanEditIn


@router.put("/settings")
def update_settings(
    body: SettingsIn,
    conn=Depends(get_conn),
    current: service.ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    _check_base_version(current, body.base_version)
    try:
        changed = service.update_settings(
            conn,
            current,
            today,
            currency=body.currency,
            locale=body.locale,
            thresholds={"red_delay_months": body.red_delay_months, "pace_tolerance_pct": body.pace_tolerance_pct},
        )
    except ValueError as error:
        raise _edit_error(error) from None
    return service.plan_info(service.active(conn)) | {"changed": changed}


@router.get("/backup")
def export_backup(conn=Depends(get_conn), now: datetime = Depends(get_now)) -> JSONResponse:
    name = f"freemywallet-backup-{now.strftime('%Y-%m-%d_%H%M')}.json"
    return JSONResponse(
        transfer.export_all(conn, __version__),
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/backup")
def import_backup(request: Request, data: Any = Body(...), conn=Depends(get_conn)) -> dict:
    """Replace ALL data with the file's contents. The current database is
    copied to the backups folder first, so the import can be undone."""
    try:
        transfer.read_backup(data)  # validate before taking a copy
    except ValueError as error:
        raise _bad_request(error) from None
    paths = request.app.state.paths
    saved = database.backup_database(paths.database, paths.backups, keep=BACKUPS_TO_KEEP)
    try:
        counts = transfer.import_all(conn, data)
    except ValueError as error:
        raise _bad_request(error) from None
    return counts | {
        "safety_copy": saved.name if saved else None,
        "has_plan": repository.get_active_plan_id(conn) is not None,
    }


@router.get("/health")
def health(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    problems = request.app.state.integrity_problems
    return {
        "status": "ok" if not problems else "integrity_problems",
        "integrity_problems": len(problems),
        "version": __version__,
        "has_plan": repository.get_active_plan_id(conn) is not None,
    }


# ---------------------------------------------------------------- goals
# Only storage and API for now; there is no screen for goals yet.


class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    amount: int = Field(ge=0, strict=True)  # cents
    priority: int = Field(default=0, strict=True)
    note: str = Field(default="", max_length=2000)


@router.get("/goals")
def list_goals(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return repository.list_goals(conn)


@router.post("/goals", status_code=201)
def create_goal(goal: GoalIn, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    goal_id = repository.add_goal(conn, goal.name.strip(), goal.amount, goal.priority, goal.note)
    return {"id": goal_id, **goal.model_dump()}


@router.put("/goals/{goal_id}")
def update_goal(goal_id: int, goal: GoalIn, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        repository.update_goal(conn, goal_id, goal.name.strip(), goal.amount, goal.priority, goal.note)
    except LookupError:
        raise _not_found("goal_not_found", "goal not found") from None
    return {"id": goal_id, **goal.model_dump()}


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    try:
        repository.delete_goal(conn, goal_id)
    except LookupError:
        raise _not_found("goal_not_found", "goal not found") from None
