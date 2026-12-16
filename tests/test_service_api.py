from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from freemywallet.api.deps import get_today
from freemywallet.config import DataPaths
from freemywallet.demo import demo_plan_dict, demo_transactions
from freemywallet.main import create_app

from .support import local_client

TODAY = date(2026, 12, 15)  # payday (5th business day) of 2026-12 is the 7th


@pytest.fixture
def client(tmp_path) -> TestClient:
    app = create_app(DataPaths(tmp_path / "data"))
    app.dependency_overrides[get_today] = lambda: TODAY
    with local_client(app) as test_client:
        yield test_client


def wizard_plan() -> dict:
    """A plan as the wizard sends it: no ids yet."""
    return {
        "name": "Meu plano",
        "start_date": "2026-12-01",
        "monthly_income": 300_000,
        "payday": {"kind": "fixed_day", "day": 5},
        "fixed_expenses": [{"name": "Aluguel", "amount": 100_000}],
        "allowance": 80_000,
        "categories": [{"name": "Alimentação", "limit": None}],
        "debts": [
            {"name": "Cartão", "kind": "installments", "installments": {"2026-12": 60_000, "2027-01": 60_000}},
            {"name": "Empréstimo da família", "kind": "lump_sum", "amount": 100_000},
        ],
    }


# ---------------------------------------------------------------- demo data


def test_demo_plan_can_start_in_any_month():
    data = demo_plan_dict("en", "2026-12")
    assert data["start_date"] == "2026-12-01"
    assert list(data["debts"][0]["installments"]) == ["2026-12", "2027-01", "2027-02", "2027-03", "2027-04", "2027-05"]


def test_demo_transactions_are_never_in_the_future():
    data = demo_plan_dict("pt-BR", "2026-12")
    txs = demo_transactions(data, TODAY)
    assert txs and all(t["date"] <= TODAY.isoformat() for t in txs)
    assert demo_transactions(data, date(2027, 1, 3)) == []  # another month: nothing


@pytest.mark.parametrize("today", [date(2026, 12, 1), date(2026, 12, 7), date(2026, 12, 15), date(2026, 12, 31)])
def test_demo_opens_green_on_any_day(today):
    from freemywallet.db import database
    from freemywallet.services import analysis, plans
    from freemywallet.services.common import active

    conn = database.connect(":memory:")
    database.migrate(conn)
    plans.load_demo(conn, "pt-BR", today)
    result = analysis.analysis_dict(active(conn), today)
    assert result["status"]["level"] == "green", result["status"]
    conn.close()


# ---------------------------------------------------------------- API


def test_no_plan_yet(client):
    assert client.get("/api/health").json()["has_plan"] is False
    assert client.get("/api/plan").status_code == 404
    assert client.get("/api/analysis").status_code == 404


def test_preview_does_not_save(client):
    result = client.post("/api/plans/preview", json=wizard_plan()).json()
    assert result["available"] == 120_000
    assert result["total_debt"] == 220_000
    assert result["payoff_month"] == "2027-01"
    assert client.get("/api/health").json()["has_plan"] is False


def test_create_plan_assigns_ids_and_opening_balance(client):
    created = client.post("/api/plans", json={"plan": wizard_plan(), "opening_balance": 20_000})
    assert created.status_code == 201
    debts = created.json()["plan"]["debts"]
    assert debts[0]["id"].startswith("cartao-")
    assert debts[1]["id"].startswith("emprestimo-da-familia-")

    analysis = client.get("/api/analysis").json()
    assert analysis["balance"] == 20_000
    assert analysis["status"]["level"] in ("green", "yellow", "red")
    assert analysis["payoff_month"] == "2027-01"


def test_invalid_plan_is_rejected(client):
    plan = wizard_plan()
    plan["debts"][1]["name"] = "cartão"  # duplicate name, ignoring case
    response = client.post("/api/plans", json={"plan": plan})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["errors"] == [{"code": "duplicate_debt_name", "value": "cartão"}]
    assert "duplicate debt name" in detail["message"]  # English text for direct API users


def test_demo_load_and_delete(client):
    client.post("/api/plans", json={"plan": wizard_plan()})
    info = client.post("/api/demo", json={"language": "pt-BR"}).json()
    assert info["is_demo"] is True
    assert info["plan"]["start_date"] == "2026-12-01"

    # Loading twice replaces the demo instead of adding a second one.
    client.post("/api/demo", json={"language": "en"})
    analysis = client.get("/api/analysis").json()
    assert analysis["cycle"]["spent"] > 0
    assert analysis["balance"] > 0

    assert client.delete("/api/demo").json() == {"removed": 1, "has_plan": True}
    assert client.get("/api/plan").json()["is_demo"] is False  # the real plan is active again


def test_transactions_crud_and_validation(client):
    client.post("/api/plans", json={"plan": wizard_plan()})
    expense = {
        "type": "allowance_expense",
        "date": "2026-12-15",
        "month": "2026-12",
        "amount": 2_500,
        "category": "Alimentação",
    }
    created = client.post("/api/transactions", json=expense)
    assert created.status_code == 201
    tx_id = created.json()["id"]
    assert created.json()["method"] == "pix"

    assert client.get("/api/analysis").json()["cycle"]["spent"] == 2_500

    unknown = client.post("/api/transactions", json={**expense, "category": "Viagem"})
    assert unknown.status_code == 422
    assert unknown.json()["detail"]["errors"] == [{"code": "unknown_category", "value": "Viagem"}]
    assert client.post("/api/transactions", json={**expense, "amount": 25.0}).status_code == 422

    updated = client.put(f"/api/transactions/{tx_id}", json={**expense, "amount": 3_000})
    assert updated.json()["amount"] == 3_000
    assert [t["amount"] for t in client.get("/api/transactions?limit=5").json()] == [3_000]

    assert client.delete(f"/api/transactions/{tx_id}").status_code == 204
    assert client.delete(f"/api/transactions/{tx_id}").status_code == 404
