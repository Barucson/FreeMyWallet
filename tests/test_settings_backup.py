"""Stage 5: purchase impact warning, settings and the JSON backup."""

from __future__ import annotations

import copy
from datetime import date

import pytest
from fastapi.testclient import TestClient

from freemywallet.api.routes import get_today
from freemywallet.config import DataPaths
from freemywallet.main import create_app

from .support import local_client

TODAY = date(2026, 12, 15)


@pytest.fixture
def app_and_client(tmp_path):
    app = create_app(DataPaths(tmp_path / "data"))
    app.dependency_overrides[get_today] = lambda: TODAY
    with local_client(app) as test_client:
        yield app, test_client


@pytest.fixture
def client(app_and_client) -> TestClient:
    return app_and_client[1]


def new_plan(name: str = "Meu plano") -> dict:
    # 120k a month for debts: card 60k + 60k, loan 100k -> paid off 2027-01.
    return {
        "name": name,
        "start_date": "2026-12-01",
        "monthly_income": 300_000,
        "payday": {"kind": "fixed_day", "day": 5},
        "fixed_expenses": [{"name": "Aluguel", "amount": 100_000}],
        "allowance": 80_000,
        "categories": [{"name": "Alimentação", "limit": None}],
        "debts": [
            {"name": "Cartão", "kind": "installments", "installments": {"2026-12": 60_000, "2027-01": 60_000}},
            {"name": "Empréstimo", "kind": "lump_sum", "amount": 100_000},
        ],
    }


def create(client, name: str = "Meu plano") -> dict:
    response = client.post("/api/plans", json={"plan": new_plan(name)})
    assert response.status_code == 201, response.text
    return response.json()


def purchase(card_id: str, amount: int = 90_000, count: int = 3) -> dict:
    return {
        "type": "new_card_purchase",
        "date": "2026-12-14",
        "month": "2026-12",
        "amount": amount,
        "debt_id": card_id,
        "installments_count": count,
        "first_month": "2027-01",
    }


# ---------------------------------------------------------------- purchase impact


def test_purchase_simulation_shows_the_payoff_shift(client):
    info = create(client)
    card = info["plan"]["debts"][0]["id"]
    result = client.post("/api/transactions/simulate", json=purchase(card, 300_000))
    assert result.status_code == 200, result.text
    sim = result.json()
    assert sim["before_payoff"] == "2027-01"
    assert sim["after_payoff"] == "2027-04"
    assert sim["shift_months"] == 3
    assert sim["extra_debt"] == 300_000
    assert client.get("/api/transactions").json() == []  # nothing saved


def test_small_purchase_may_not_move_the_payoff(client):
    info = create(client)
    card = info["plan"]["debts"][0]["id"]
    sim = client.post("/api/transactions/simulate", json=purchase(card, 1_000, 1)).json()
    assert sim["shift_months"] == 0 and sim["extra_debt"] == 1_000


def test_simulating_an_edit_replaces_the_old_entry(client):
    info = create(client)
    card = info["plan"]["debts"][0]["id"]
    saved = client.post("/api/transactions", json=purchase(card, 300_000)).json()
    sim = client.post(f"/api/transactions/simulate?replace_id={saved['id']}", json=purchase(card, 330_000)).json()
    assert sim["extra_debt"] == 30_000
    assert client.post("/api/transactions/simulate", json=purchase("nope")).status_code == 422


# ---------------------------------------------------------------- settings


def test_settings_save_a_new_version_and_keep_the_baseline(client):
    create(client)
    body = {"currency": "usd", "locale": "en-US", "red_delay_months": 3, "pace_tolerance_pct": 10}
    result = client.put("/api/settings", json=body).json()
    assert result["changed"] is True and result["version"] == 2
    plan = result["plan"]
    assert (plan["currency"], plan["locale"]) == ("USD", "en-US")
    assert plan["thresholds"] == {"red_delay_months": 3, "pace_tolerance_pct": 10}
    assert client.get("/api/plan/versions").json()[0]["source"] == "settings"
    again = client.put("/api/settings", json=body).json()
    assert again["changed"] is False and again["version"] == 2  # no empty versions


def test_settings_are_validated(client):
    create(client)
    good = {"currency": "BRL", "locale": "pt-BR", "red_delay_months": 1, "pace_tolerance_pct": 0}
    for bad in (
        {"currency": "R$"},
        {"locale": "portuguese"},
        {"red_delay_months": -1},
        {"pace_tolerance_pct": 101},
        {"pace_tolerance_pct": 1.5},
    ):
        assert client.put("/api/settings", json=good | bad).status_code == 422, bad


def test_thresholds_change_the_status(client):
    info = create(client)
    card = info["plan"]["debts"][0]["id"]
    client.post("/api/transactions", json=purchase(card, 240_000, 6))  # 40k a month: late, no deficit
    status = client.get("/api/analysis").json()["status"]
    assert status == {"level": "red", "reasons": ["late"]}, status
    client.put(
        "/api/settings", json={"currency": "BRL", "locale": "pt-BR", "red_delay_months": 3, "pace_tolerance_pct": 0}
    )
    assert client.get("/api/analysis").json()["status"]["level"] == "yellow"


# ---------------------------------------------------------------- backup


def fill(client) -> None:
    info = create(client)
    client.post("/api/plans", json={"plan": new_plan("Segundo")})
    client.post(f"/api/plans/{info['id']}/activate")
    client.post(
        "/api/transactions",
        json={
            "type": "allowance_expense",
            "date": "2026-12-10",
            "month": "2026-12",
            "amount": 4_500,
            "category": "Alimentação",
            "note": "Feira",
        },
    )
    client.post("/api/checkins/import", json={"response": "Tudo certo."})
    client.post("/api/goals", json={"name": "Viagem", "amount": 500_000})


def test_export_then_import_restores_everything(app_and_client):
    app, client = app_and_client
    fill(client)
    response = client.get("/api/backup")
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith('attachment; filename="freemywallet-backup-')
    backup = response.json()
    assert backup["format"] == "freemywallet-backup" and len(backup["plans"]) == 2
    before = {
        path: client.get(path).json()
        for path in ("/api/plan", "/api/analysis", "/api/transactions", "/api/checkins", "/api/goals", "/api/plans")
    }

    client.delete(f"/api/plans/{before['/api/plan']['id']}")  # change things after the export
    result = client.post("/api/backup", json=backup)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["plans"] == 2 and body["transactions"] == 1 and body["has_plan"]
    assert body["safety_copy"] and (app.state.paths.backups / body["safety_copy"]).exists()
    for path, value in before.items():
        assert client.get(path).json() == value, path


def test_a_bad_backup_changes_nothing(client):
    fill(client)
    backup = client.get("/api/backup").json()
    plans_before = client.get("/api/plans").json()

    def broken(change) -> dict:
        data = copy.deepcopy(backup)
        change(data)
        return data

    cases = [
        {"format": "something-else"},
        broken(lambda d: d.update(format_version=99)),
        broken(lambda d: d["plan_versions"][0]["data"].update(allowance=-5)),
        broken(lambda d: d["transactions"][0].update(plan_id=999)),
        broken(lambda d: d["transactions"][0]["details"].update(category="Não existe")),
        broken(lambda d: d["plans"].append(dict(d["plans"][0]))),
        broken(lambda d: [p.update(is_active=True) for p in d["plans"]]),
        broken(lambda d: d["plan_versions"].pop()),
        broken(lambda d: d["checkins"][0].update(result="maybe")),
    ]
    for case in cases:
        response = client.post("/api/backup", json=case)
        assert response.status_code == 422, case.get("format")
    assert client.get("/api/plans").json() == plans_before


def test_import_into_an_empty_install_activates_a_plan(app_and_client, tmp_path):
    _, client = app_and_client
    fill(client)
    backup = client.get("/api/backup").json()
    for p in backup["plans"]:
        p["is_active"] = False
    other = create_app(DataPaths(tmp_path / "other"))
    other.dependency_overrides[get_today] = lambda: TODAY
    with local_client(other) as fresh:
        assert fresh.get("/api/health").json()["has_plan"] is False
        result = fresh.post("/api/backup", json=backup).json()
        assert result["has_plan"] and result["safety_copy"]
        assert fresh.get("/api/plan").json()["plan"]["name"] == "Segundo"
