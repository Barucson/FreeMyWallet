"""Goals. Only storage and API for now; there is no screen for goals yet."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..db import repository
from .deps import (
    get_conn,
    not_found,
)

router = APIRouter()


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
        raise not_found("goal_not_found", "goal not found") from None
    return {"id": goal_id, **goal.model_dump()}


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    try:
        repository.delete_goal(conn, goal_id)
    except LookupError:
        raise not_found("goal_not_found", "goal not found") from None
