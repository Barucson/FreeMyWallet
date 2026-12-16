from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from freemywallet.config import DataPaths
from freemywallet.db import database, repository
from freemywallet.engine import create_baseline
from freemywallet.main import create_app

from .conftest import BEFORE_START, make_tx
from .support import local_client


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = database.connect(":memory:")
    database.migrate(connection)
    yield connection
    connection.close()


# ---------------------------------------------------------------- database


def test_migrate_is_idempotent(conn):
    assert database.migrate(conn) == len(database.MIGRATIONS)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(database.MIGRATIONS)


def test_plan_versions(conn, plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    plan_id = repository.create_plan(conn, plan, baseline, source="demo", is_demo=True)
    assert repository.get_active_plan_id(conn) == plan_id

    current = repository.get_current_version(conn, plan_id)
    assert current["version"] == 1
    assert current["plan"] == plan
    assert current["baseline"] == baseline

    plan.allowance = 90_000
    repository.add_version(conn, plan_id, plan, baseline, source="edit", note="less allowance")
    assert repository.get_current_version(conn, plan_id)["plan"].allowance == 90_000
    assert [v["version"] for v in repository.list_versions(conn, plan_id)] == [2, 1]


def test_only_one_active_plan(conn, plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    first = repository.create_plan(conn, plan, baseline)
    second = repository.create_plan(conn, plan, baseline)
    assert repository.get_active_plan_id(conn) == second
    repository.set_active_plan(conn, first)
    assert [p["is_active"] for p in repository.list_plans(conn)] == [True, False]


def test_delete_demo_plans_removes_their_transactions(conn, plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    demo = repository.create_plan(conn, plan, baseline, is_demo=True)
    real = repository.create_plan(conn, plan, baseline, activate=False)
    repository.add_transaction(conn, demo, make_tx(type="income", amount=1))
    assert repository.delete_demo_plans(conn) == 1
    assert [p["id"] for p in repository.list_plans(conn)] == [real]
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


def test_transactions_crud(conn, plan):
    plan_id = repository.create_plan(conn, plan, create_baseline(plan, [], BEFORE_START))
    tx = make_tx(type="prepayment", debt_id="demo-card", amount=50_000, discount=5_000, note="bônus")
    tx_id = repository.add_transaction(conn, plan_id, tx)

    [stored] = repository.list_transactions(conn, plan_id)
    assert stored.id == tx_id
    assert (stored.amount, stored.discount, stored.note) == (50_000, 5_000, "bônus")

    repository.update_transaction(conn, plan_id, tx_id, make_tx(type="income", amount=1_000))
    assert repository.list_transactions(conn, plan_id)[0].type == "income"

    repository.delete_transaction(conn, plan_id, tx_id)
    assert repository.list_transactions(conn, plan_id) == []
    with pytest.raises(LookupError):
        repository.delete_transaction(conn, plan_id, tx_id)


def test_connection_can_be_used_from_another_thread(tmp_path):
    # FastAPI may open a request's connection in one worker thread and run the
    # endpoint in another; this used to fail with sqlite3.ProgrammingError.
    import threading

    connection = database.connect(tmp_path / "x.db")
    errors = []

    def use():
        try:
            database.migrate(connection)
        except Exception as error:  # noqa: BLE001 - surfaced by the assert below
            errors.append(error)

    worker = threading.Thread(target=use)
    worker.start()
    worker.join()
    connection.close()
    assert errors == []


def test_settings(conn):
    repository.set_setting(conn, "language", "en")
    repository.set_setting(conn, "language", "pt-BR")
    assert repository.get_settings(conn) == {"language": "pt-BR"}


def test_backup_keeps_the_newest(tmp_path):
    db = tmp_path / "freemywallet.db"
    connection = database.connect(db)
    database.migrate(connection)
    connection.close()
    backups = tmp_path / "backups"
    for _ in range(12):
        database.backup_database(db, backups, keep=10)
    assert len(list(backups.glob("*.db"))) == 10


def test_backup_skips_missing_database(tmp_path):
    assert database.backup_database(tmp_path / "nope.db", tmp_path / "backups") is None


# ---------------------------------------------------------------- API


@pytest.fixture
def client(tmp_path) -> TestClient:
    with local_client(create_app(DataPaths(tmp_path / "data"))) as test_client:
        yield test_client


def test_health_and_static_files(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/").status_code == 200
    assert client.get("/locales/en.json").json()["common"]["language"] == "Language"


def test_startup_creates_data_folders_and_backups(tmp_path):
    paths = DataPaths(tmp_path / "data")
    with local_client(create_app(paths)):
        pass
    assert paths.database.exists() and paths.reports.is_dir()
    with local_client(create_app(paths)):
        pass
    assert len(list(paths.backups.glob("*.db"))) == 1


def test_goals_crud(client):
    created = client.post("/api/goals", json={"name": "Viagem", "amount": 500_000, "priority": 1})
    assert created.status_code == 201
    goal_id = created.json()["id"]

    assert client.put(f"/api/goals/{goal_id}", json={"name": "Viagem", "amount": 600_000}).status_code == 200
    assert client.get("/api/goals").json()[0]["amount"] == 600_000

    assert client.post("/api/goals", json={"name": "X", "amount": 10.5}).status_code == 422
    assert client.delete(f"/api/goals/{goal_id}").status_code == 204
    assert client.delete(f"/api/goals/{goal_id}").status_code == 404


def test_locales_have_the_same_keys():
    import json

    from freemywallet.config import LOCALES_DIR

    def keys(node, prefix=""):
        result = set()
        for k, v in node.items():
            result |= keys(v, f"{prefix}{k}.") if isinstance(v, dict) else {prefix + k}
        return result

    pt = json.loads((LOCALES_DIR / "pt-BR.json").read_text(encoding="utf-8"))
    en = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    assert keys(pt) == keys(en)
