"""Settings, full JSON backup (export and import) and health."""

from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..config import BACKUPS_TO_KEEP
from ..db import database, repository, transfer
from ..services import editing as editing_service
from ..services.common import ActivePlan, active, plan_info
from .deps import (
    bad_request,
    check_base_version,
    edit_error,
    get_active,
    get_conn,
    get_now,
    get_today,
)

router = APIRouter()

log = logging.getLogger(__name__)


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
    current: ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    check_base_version(current, body.base_version)
    try:
        changed = editing_service.update_settings(
            conn,
            current,
            today,
            currency=body.currency,
            locale=body.locale,
            thresholds={"red_delay_months": body.red_delay_months, "pace_tolerance_pct": body.pace_tolerance_pct},
        )
    except ValueError as error:
        raise edit_error(error) from None
    return plan_info(active(conn)) | {"changed": changed}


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
        raise bad_request(error) from None
    paths = request.app.state.paths
    saved = database.backup_database(paths.database, paths.backups, keep=BACKUPS_TO_KEEP)
    try:
        counts = transfer.import_all(conn, data)
    except ValueError as error:
        raise bad_request(error) from None
    log.info(
        "Backup imported: %d plan(s), %d entries; previous data copied to %s",
        counts["plans"],
        counts["transactions"],
        saved.name if saved else "(no database yet)",
    )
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
