"""The log tells what happened without telling anyone's finances."""

from __future__ import annotations

import logging
from datetime import date

import pytest
from fastapi import Depends

from freemywallet.api.deps import get_conn, get_today
from freemywallet.config import DataPaths
from freemywallet.db import repository
from freemywallet.main import create_app

from .support import local_client
from .test_service_api import wizard_plan

TODAY = date(2026, 12, 15)


@pytest.fixture
def client(tmp_path):
    app = create_app(DataPaths(tmp_path / "data"), backup_on_start=False)
    app.dependency_overrides[get_today] = lambda: TODAY

    @app.post("/api/test/bug")
    def bug(conn=Depends(get_conn)) -> None:
        repository.add_goal(conn, "half-done", 1)
        raise RuntimeError("a bug")

    # raise_server_exceptions=False: see the answer the browser would get.
    with local_client(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_events_are_logged_without_personal_data(client, caplog):
    plan = wizard_plan() | {"name": "Plano secreto da Maria", "monthly_income": 987_654}
    with caplog.at_level(logging.INFO, logger="freemywallet"):
        client.post("/api/plans", json={"plan": plan, "opening_balance": 123_456})
        client.put("/api/plan", json={"plan": client.get("/api/plan").json()["plan"] | {"allowance": 55_555}})
        client.post(
            "/api/transactions",
            json={
                "type": "income",
                "date": "2026-12-15",
                "month": "2026-12",
                "amount": 424_242,
                "note": "bonus da Maria",
            },
        )
    assert "Plan 1 created (source: wizard)" in caplog.text
    assert "Plan 1: version 2 saved (source: edit)" in caplog.text
    for private in ("Maria", "secreto", "987654", "987_654", "123456", "55555", "424242", "Aluguel", "Cartão"):
        assert private not in caplog.text, private


def test_an_unexpected_error_is_logged_and_undone(client, caplog):
    with caplog.at_level(logging.ERROR, logger="freemywallet"):
        response = client.post("/api/test/bug")
    assert response.status_code == 500
    assert response.json() == {"detail": {"code": "internal", "message": "unexpected error"}}
    assert "Unexpected error on POST /api/test/bug" in caplog.text
    assert "RuntimeError: a bug" in caplog.text  # the traceback is there for whoever debugs it
    assert client.get("/api/goals").json() == []  # the half-done write was undone
