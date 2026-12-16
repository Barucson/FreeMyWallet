"""Writes are all-or-nothing, writers do not step on each other, and a damaged
database is noticed."""

from __future__ import annotations

import sqlite3
import threading
from datetime import date

import pytest
from fastapi import Depends, HTTPException

from freemywallet.api.deps import get_conn, get_today
from freemywallet.config import DataPaths
from freemywallet.db import database, repository
from freemywallet.engine import create_baseline
from freemywallet.main import create_app
from freemywallet.services import plans as plan_services

from .conftest import BEFORE_START
from .support import local_client
from .test_service_api import wizard_plan

TODAY = date(2026, 12, 15)


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    conn = database.connect(path)
    database.migrate(conn)
    conn.close()
    return path


@pytest.fixture
def conn(db_path):
    connection = database.connect(db_path)
    yield connection
    connection.close()


def goals(conn) -> list[str]:
    return [g["name"] for g in repository.list_goals(conn)]


# ---------------------------------------------------------------- atomic


def test_atomic_saves_everything_or_nothing(conn):
    with database.atomic(conn):
        repository.add_goal(conn, "a", 1)
        repository.add_goal(conn, "b", 2)
    assert goals(conn) == ["a", "b"]

    def add_then_fail() -> None:
        with database.atomic(conn):
            repository.add_goal(conn, "c", 3)
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        add_then_fail()
    assert goals(conn) == ["a", "b"]
    assert not conn.in_transaction


def test_an_inner_failure_can_be_handled_without_losing_the_outer_work(conn):
    with database.atomic(conn):
        repository.add_goal(conn, "kept", 1)
        try:
            with database.atomic(conn):
                repository.add_goal(conn, "undone", 2)
                raise RuntimeError("inner")
        except RuntimeError:
            pass
    assert goals(conn) == ["kept"]


def test_an_outer_failure_undoes_inner_blocks_too(conn):
    def inner_then_fail() -> None:
        with database.atomic(conn):
            with database.atomic(conn):
                repository.add_goal(conn, "inner", 1)
            raise RuntimeError("outer")

    with pytest.raises(RuntimeError):
        inner_then_fail()
    assert goals(conn) == []


def test_a_failed_service_operation_leaves_nothing_behind(conn, monkeypatch):
    # Creating a plan writes the plan, its version and the opening balance.
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(repository, "add_transaction", fail)
    with pytest.raises(sqlite3.OperationalError):
        plan_services.create_plan(conn, wizard_plan(), TODAY, opening_balance=50_000)
    assert repository.list_plans(conn) == []


def test_reloading_the_demo_keeps_the_old_one_if_the_new_one_fails(conn, monkeypatch):
    plan_services.load_demo(conn, "pt-BR", TODAY)
    before = repository.list_plans(conn)

    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(repository, "create_plan", fail)
    with pytest.raises(sqlite3.OperationalError):
        plan_services.load_demo(conn, "en", TODAY)
    assert repository.list_plans(conn) == before


# ---------------------------------------------------------------- concurrent writers


def test_concurrent_writers_wait_for_each_other(db_path, plan):
    # Each new version reads the highest number and adds one. Without a write
    # lock taken up front, two writers read the same number (or one fails
    # with "database is locked").
    setup = database.connect(db_path)
    plan_id = repository.create_plan(setup, plan, create_baseline(plan, [], BEFORE_START))
    setup.close()
    errors: list[Exception] = []

    def writer() -> None:
        connection = database.connect(db_path)
        try:
            for _ in range(5):
                repository.add_version(
                    connection, plan_id, plan, create_baseline(plan, [], BEFORE_START), source="edit"
                )
        except sqlite3.Error as error:  # pragma: no cover - reported below
            errors.append(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=writer) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    check = database.connect(db_path)
    versions = [v["version"] for v in repository.list_versions(check, plan_id)]
    check.close()
    assert sorted(versions) == list(range(1, 22))


# ---------------------------------------------------------------- migrations


def test_a_failing_migration_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "m.db"
    conn = database.connect(path)
    database.migrate(conn)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    broken = "CREATE TABLE extra (id INTEGER); INSERT INTO no_such_table VALUES (1);"
    monkeypatch.setattr(database, "MIGRATIONS", [*database.MIGRATIONS, broken])
    with pytest.raises(sqlite3.OperationalError):
        database.migrate(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == version
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'extra'").fetchone() is None
    assert not conn.in_transaction
    conn.close()


# ---------------------------------------------------------------- integrity check


def test_integrity_check(conn):
    assert database.check_integrity(conn) == []
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        "INSERT INTO transactions (plan_id, type, date, month, amount, created_at)"
        " VALUES (999, 'income', '2030-01-01', '2030-01', 1, 'x')"
    )
    conn.execute("PRAGMA foreign_keys = ON")
    assert database.check_integrity(conn) == ["transactions row 1 points to a missing plans"]


def test_startup_reports_integrity_problems(tmp_path, caplog):
    paths = DataPaths(tmp_path / "data")
    paths.ensure()
    conn = database.connect(paths.database)
    database.migrate(conn)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        "INSERT INTO plan_versions (plan_id, version, created_at, source, data, baseline)"
        " VALUES (7, 1, 'x', 'wizard', '{}', '{}')"
    )
    conn.close()
    with caplog.at_level("ERROR"), local_client(create_app(paths, backup_on_start=False)) as client:
        health = client.get("/api/health").json()
    assert health["status"] == "integrity_problems" and health["integrity_problems"] == 1
    assert "integrity problem" in caplog.text


# ---------------------------------------------------------------- requests


@pytest.fixture
def client(tmp_path):
    app = create_app(DataPaths(tmp_path / "data"), backup_on_start=False)
    app.dependency_overrides[get_today] = lambda: TODAY

    # A route that writes and then fails, like a check that runs after a save.
    @app.post("/api/test/write-then-fail")
    def write_then_fail(conn=Depends(get_conn)) -> None:
        repository.add_goal(conn, "half-done", 1)
        raise HTTPException(status_code=422, detail="refused after writing")

    with local_client(app) as test_client:
        yield test_client


def test_a_request_that_fails_after_writing_saves_nothing(client):
    assert client.post("/api/test/write-then-fail").status_code == 422
    assert client.get("/api/goals").json() == []


def test_a_successful_request_is_saved_before_the_answer(client):
    assert client.post("/api/goals", json={"name": "Viagem", "amount": 1}).status_code == 201
    assert [g["name"] for g in client.get("/api/goals").json()] == ["Viagem"]


def test_an_edit_made_on_an_old_version_is_refused(client):
    info = client.post("/api/plans", json={"plan": wizard_plan()}).json()
    first = {"plan": info["plan"] | {"allowance": 70_000}, "base_version": 1}
    assert client.put("/api/plan", json=first).json()["version"] == 2

    # A second tab still showing version 1 tries to save its own edit.
    second = {"plan": info["plan"] | {"allowance": 90_000}, "base_version": 1}
    response = client.put("/api/plan", json=second)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "plan_changed"
    assert response.json()["detail"]["version"] == 2
    current = client.get("/api/plan").json()
    assert current["version"] == 2 and current["plan"]["allowance"] == 70_000


def test_settings_made_on_an_old_version_are_refused(client):
    client.post("/api/plans", json={"plan": wizard_plan()})
    settings = {"currency": "USD", "locale": "en-US", "red_delay_months": 1, "pace_tolerance_pct": 0}
    assert client.put("/api/settings", json=settings | {"base_version": 1}).status_code == 200
    assert client.put("/api/settings", json=settings | {"currency": "EUR", "base_version": 1}).status_code == 409
    assert client.get("/api/plan").json()["plan"]["currency"] == "USD"
