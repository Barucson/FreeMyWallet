"""Entries of the active plan."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Body, Depends, Query

from ..services import transactions as transactions_service
from ..services.common import ActivePlan
from .deps import (
    bad_request,
    get_active,
    get_conn,
    get_today,
    not_found,
)

router = APIRouter()


@router.get("/transactions")
def list_transactions(
    current: ActivePlan = Depends(get_active), limit: int | None = Query(default=None, ge=1)
) -> list[dict]:
    return transactions_service.list_transactions(current, limit)


@router.post("/transactions/simulate")
def simulate_transaction(
    tx: dict[str, Any] = Body(...),
    replace_id: int | None = Query(default=None),
    current: ActivePlan = Depends(get_active),
    today: date = Depends(get_today),
) -> dict:
    try:
        return transactions_service.simulate_transaction(current, tx, today, replace_id)
    except ValueError as error:
        raise bad_request(error) from None


@router.post("/transactions", status_code=201)
def add_transaction(
    tx: dict[str, Any] = Body(...), conn=Depends(get_conn), current: ActivePlan = Depends(get_active)
) -> dict:
    try:
        return transactions_service.add_transaction(conn, current, tx)
    except ValueError as error:
        raise bad_request(error) from None


@router.put("/transactions/{tx_id}")
def update_transaction(
    tx_id: int,
    tx: dict[str, Any] = Body(...),
    conn=Depends(get_conn),
    current: ActivePlan = Depends(get_active),
) -> dict:
    try:
        return transactions_service.update_transaction(conn, current, tx_id, tx)
    except ValueError as error:
        raise bad_request(error) from None
    except LookupError:
        raise not_found("transaction_not_found", "transaction not found") from None


@router.delete("/transactions/{tx_id}", status_code=204)
def delete_transaction(tx_id: int, conn=Depends(get_conn), current: ActivePlan = Depends(get_active)) -> None:
    try:
        transactions_service.delete_transaction(conn, current, tx_id)
    except LookupError:
        raise not_found("transaction_not_found", "transaction not found") from None
