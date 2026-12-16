"""AI check-ins: generate the report, import the answer, review, apply or reject."""

from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..services import checkins as checkins_service
from ..services.common import ActivePlan, active, plan_info
from .deps import (
    bad_request,
    edit_error,
    get_active,
    get_conn,
    get_now,
    get_today,
    not_found,
)

router = APIRouter()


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
    current: ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
    now: datetime = Depends(get_now),
) -> dict:
    return checkins_service.create_report(conn, current, today, now, request.app.state.paths.reports, body.language)


@router.get("/checkins")
def list_checkins(conn=Depends(get_conn), current: ActivePlan = Depends(get_active)) -> list[dict]:
    return checkins_service.list_checkins(conn, current)


@router.post("/checkins/import", status_code=201)
def import_response(
    body: ResponseIn,
    conn=Depends(get_conn),
    current: ActivePlan = Depends(get_active),
    now: datetime = Depends(get_now),
) -> dict:
    try:
        checkin_id = checkins_service.import_response(conn, current, body.response, now)
    except ValueError as error:
        raise bad_request(error) from None
    return checkins_service.checkin_detail(conn, current, checkin_id)


@router.get("/checkins/{checkin_id}")
def checkin_detail(checkin_id: int, conn=Depends(get_conn), current: ActivePlan = Depends(get_active)) -> dict:
    try:
        return checkins_service.checkin_detail(conn, current, checkin_id)
    except LookupError:
        raise not_found("checkin_not_found", "check-in not found") from None


@router.post("/checkins/{checkin_id}/preview")
def preview_checkin(
    checkin_id: int,
    body: ChangesIn,
    conn=Depends(get_conn),
    current: ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    try:
        return checkins_service.preview_checkin(conn, current, checkin_id, body.keys, today)
    except LookupError:
        raise not_found("checkin_not_found", "check-in not found") from None
    except ValueError as error:
        raise edit_error(error) from None


@router.post("/checkins/{checkin_id}/apply")
def apply_checkin(
    checkin_id: int,
    body: ChangesIn,
    conn=Depends(get_conn),
    current: ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    try:
        result = checkins_service.apply_checkin(conn, current, checkin_id, body.keys, today)
    except LookupError:
        raise not_found("checkin_not_found", "check-in not found") from None
    except ValueError as error:
        raise edit_error(error) from None
    return plan_info(active(conn)) | {"result": result}


@router.post("/checkins/{checkin_id}/reject")
def reject_checkin(checkin_id: int, conn=Depends(get_conn), current: ActivePlan = Depends(get_active)) -> dict:
    try:
        checkins_service.reject_checkin(conn, current, checkin_id)
    except LookupError:
        raise not_found("checkin_not_found", "check-in not found") from None
    except ValueError as error:
        raise bad_request(error) from None
    return checkins_service.checkin_detail(conn, current, checkin_id)
