"""Plans: create (wizard, sample data), read, edit, versions, switch, delete;
also the analysis and the timeline of the active plan.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field

from ..db import repository
from ..services import analysis as analysis_service
from ..services import editing as editing_service
from ..services import plans as plans_service
from ..services.common import ActivePlan, active, plan_info
from .deps import (
    bad_request,
    check_base_version,
    edit_error,
    get_active,
    get_conn,
    get_today,
    not_found,
)

router = APIRouter()


class PlanIn(BaseModel):
    plan: dict[str, Any]
    opening_balance: int = Field(default=0, strict=True)  # cents, signed


class DemoIn(BaseModel):
    language: str = "pt-BR"


class ImportIn(BaseModel):
    response: str
    language: str = "pt-BR"


@router.get("/plans/import/prompt")
def import_prompt(language: str = "pt-BR", today: date = Depends(get_today)) -> dict:
    return {"prompt": plans_service.import_prompt(language, today)}


@router.post("/plans/import/read")
def read_import(body: ImportIn, today: date = Depends(get_today)) -> dict:
    """Read a plan an AI wrote and preview it. Nothing is saved: the UI then
    creates the plan with ``POST /api/plans`` once the user confirms."""
    try:
        return plans_service.read_import(body.response, body.language, today)
    except ValueError as error:
        raise bad_request(error) from None


@router.post("/plans/preview")
def preview_plan(plan: dict[str, Any] = Body(...), today: date = Depends(get_today)) -> dict:
    try:
        return plans_service.preview(plan, today)
    except ValueError as error:
        raise bad_request(error) from None


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, conn=Depends(get_conn), today: date = Depends(get_today)) -> dict:
    try:
        plan_id = plans_service.create_plan(conn, body.plan, today, opening_balance=body.opening_balance)
    except ValueError as error:
        raise bad_request(error) from None
    return plan_info(active(conn)) | {"id": plan_id}


@router.get("/plan")
def active_plan(current: ActivePlan = Depends(get_active)) -> dict:
    return plan_info(current)


@router.get("/analysis")
def analysis(current: ActivePlan = Depends(get_active), today: date = Depends(get_today)) -> dict:
    return analysis_service.analysis_dict(current, today)


class PlanEditIn(BaseModel):
    plan: dict[str, Any]
    reset_baseline: bool = Field(default=False, strict=True)
    category_renames: dict[str, str] = Field(default_factory=dict)  # old name -> new name
    note: str = Field(default="", max_length=500)
    # The version the edit was made from. When given and the plan has moved
    # on since (another tab saved first), the save is refused instead of
    # silently undoing the other change.
    base_version: int | None = Field(default=None, strict=True)


@router.post("/plan/simulate")
def simulate_edit(
    body: PlanEditIn, current: ActivePlan = Depends(get_active), today: date = Depends(get_today)
) -> dict:
    try:
        return editing_service.simulate_edit(
            current, body.plan, today, reset_baseline=body.reset_baseline, category_renames=body.category_renames
        )
    except ValueError as error:
        raise edit_error(error) from None


@router.put("/plan")
def update_plan(
    body: PlanEditIn,
    conn=Depends(get_conn),
    current: ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    check_base_version(current, body.base_version)
    try:
        editing_service.update_plan(
            conn,
            current,
            body.plan,
            today,
            reset_baseline=body.reset_baseline,
            category_renames=body.category_renames,
            note=body.note,
        )
    except ValueError as error:
        raise edit_error(error) from None
    return plan_info(active(conn))


@router.get("/plan/versions")
def list_versions(conn=Depends(get_conn), current: ActivePlan = Depends(get_active)) -> list[dict]:
    return editing_service.list_versions(conn, current)


@router.post("/plan/versions/{version_id}/revert")
def revert_version(version_id: int, conn=Depends(get_conn), current: ActivePlan = Depends(get_active)) -> dict:
    try:
        editing_service.revert(conn, current, version_id)
    except ValueError as error:
        raise edit_error(error) from None
    except LookupError:
        raise not_found("version_not_found", "plan version not found") from None
    return plan_info(active(conn))


@router.get("/timeline")
def timeline(current: ActivePlan = Depends(get_active), today: date = Depends(get_today)) -> dict:
    return analysis_service.timeline_dict(current, today)


@router.get("/plans")
def list_plans(conn=Depends(get_conn)) -> list[dict]:
    return plans_service.list_plans(conn)


@router.post("/plans/{plan_id}/activate")
def activate_plan(plan_id: int, conn=Depends(get_conn)) -> dict:
    try:
        plans_service.activate_plan(conn, plan_id)
    except LookupError:
        raise not_found("plan_not_found", "plan not found") from None
    return plan_info(active(conn))


@router.delete("/plans/{plan_id}")
def delete_plan(plan_id: int, conn=Depends(get_conn)) -> dict:
    try:
        plans_service.delete_plan(conn, plan_id)
    except LookupError:
        raise not_found("plan_not_found", "plan not found") from None
    return {"has_plan": repository.get_active_plan_id(conn) is not None}


@router.post("/demo", status_code=201)
def load_demo(body: DemoIn, conn=Depends(get_conn), today: date = Depends(get_today)) -> dict:
    plans_service.load_demo(conn, body.language, today)
    return plan_info(active(conn))


@router.delete("/demo")
def delete_demo(conn=Depends(get_conn)) -> dict:
    return {"removed": plans_service.delete_demo(conn), "has_plan": repository.get_active_plan_id(conn) is not None}
