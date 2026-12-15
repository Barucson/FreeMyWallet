"""HTTP routes. Thin: validate input, call the repository / engine, return JSON."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import __version__
from ..db import database, repository

router = APIRouter(prefix="/api")


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One short-lived SQLite connection per request (cheap, and thread-safe)."""
    conn = database.connect(request.app.state.paths.database)
    try:
        yield conn
    finally:
        conn.close()


@router.get("/health")
def health(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return {
        "status": "ok",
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
        raise HTTPException(status_code=404, detail="goal not found") from None
    return {"id": goal_id, **goal.model_dump()}


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    try:
        repository.delete_goal(conn, goal_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="goal not found") from None
