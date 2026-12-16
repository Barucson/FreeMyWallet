"""Plan screen: editing, versions, reverting, switching plans and the timeline."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from freemywallet.api.routes import get_today
from freemywallet.config import DataPaths
from freemywallet.main import create_app

from .support import local_client

TODAY = date(2026, 12, 15)


@pytest.fixture
def client(tmp_path) -> TestClient:
    app = create_app(DataPaths(tmp_path / "data"))
    app.dependency_overrides[get_today] = lambda: TODAY
    with local_client(app) as test_client:
        yield test_client


def new_plan(name: str = "Meu plano") -> dict:
    # 300k income - 100k fixed - 80k allowance = 120k a month for debts:
    # December pays the card (60k) and 60k of the loan, January the rest.
    return {
        "name": name,
        "start_date": "2026-12-01",
        "monthly_income": 300_000,
        "payday": {"kind": "fixed_day", "day": 5},
        "fixed_expenses": [{"name": "Aluguel", "amount": 100_000}],
        "allowance": 80_000,
        "categories": [{"name": "Alimentação", "limit": None}, {"name": "Lazer", "limit": None}],
        "debts": [
            {"name": "Cartão", "kind": "installments", "installments": {"2026-12": 60_000, "2027-01": 60_000}},
            {"name": "Empréstimo", "kind": "lump_sum", "amount": 100_000},
        ],
    }


def create(client: TestClient, name: str = "Meu plano") -> dict:
    response = client.post("/api/plans", json={"plan": new_plan(name)})
    assert response.status_code == 201, response.text
    return response.json()


def debt_id(info: dict, name: str) -> str:
    return next(d["id"] for d in info["plan"]["debts"] if d["name"] == name)


# ---------------------------------------------------------------- editing


def test_simulate_shows_before_and_after_without_saving(client):
    info = create(client)
    edited = info["plan"] | {"allowance": 130_000}  # 50k less a month for debts
    result = client.post("/api/plan/simulate", json={"plan": edited}).json()
    assert result["before"]["payoff_month"] == "2027-01"
    assert result["after"]["payoff_month"] == "2027-03"
    assert result["after"]["delay_months"] == 2
    assert result["after"]["status"]["level"] == "red"
    assert client.get("/api/plan").json()["version"] == 1  # nothing saved


def test_edit_creates_a_version_and_keeps_ids_and_baseline(client):
    info = create(client)
    edited = info["plan"] | {"allowance": 130_000}
    response = client.put("/api/plan", json={"plan": edited, "note": "less for debts"})
    assert response.status_code == 200, response.text
    after = response.json()
    assert after["version"] == 2
    assert [d["id"] for d in after["plan"]["debts"]] == [d["id"] for d in info["plan"]["debts"]]
    comparison = client.get("/api/analysis").json()["comparison"]
    assert comparison["baseline_payoff"] == "2027-01"  # the yardstick did not move
    assert comparison["projected_payoff"] == "2027-03"


def test_edit_can_reset_the_baseline(client):
    info = create(client)
    edited = info["plan"] | {"allowance": 130_000}
    client.put("/api/plan", json={"plan": edited, "reset_baseline": True})
    analysis = client.get("/api/analysis").json()
    assert analysis["comparison"]["baseline_payoff"] == "2027-03"
    assert analysis["status"]["level"] == "green"


def test_edit_can_add_a_debt_and_reorder_priority(client):
    info = create(client)
    plan = info["plan"]
    card, loan = debt_id(info, "Cartão"), debt_id(info, "Empréstimo")
    new = {"id": "tio-abc123", "name": "Tio", "kind": "lump_sum", "amount": 10_000}
    edited = plan | {"debts": [*plan["debts"], new], "priority": ["tio-abc123", card, loan]}
    saved = client.put("/api/plan", json={"plan": edited}).json()
    assert saved["plan"]["priority"] == ["tio-abc123", card, loan]
    debts = {d["id"]: d for d in client.get("/api/analysis").json()["debts"]}
    assert debts["tio-abc123"]["payoff_month"] == "2026-12"  # first in line: paid in December
    assert debts[loan]["payoff_month"] == "2027-01"


def test_cannot_remove_a_debt_that_has_payments(client):
    info = create(client)
    card = debt_id(info, "Cartão")
    client.post(
        "/api/transactions",
        json={
            "type": "installment_paid",
            "date": "2026-12-07",
            "month": "2026-12",
            "amount": 60_000,
            "debt_id": card,
        },
    )
    plan = info["plan"]
    edited = plan | {"debts": [d for d in plan["debts"] if d["id"] != card], "priority": []}
    response = client.put("/api/plan", json={"plan": edited})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "debt_in_use", "name": "Cartão"}


def test_renaming_a_category_moves_its_entries(client):
    info = create(client)
    client.post(
        "/api/transactions",
        json={
            "type": "allowance_expense",
            "date": "2026-12-10",
            "month": "2026-12",
            "amount": 3_000,
            "category": "Alimentação",
        },
    )
    plan = info["plan"]
    edited = plan | {"categories": [{"name": "Mercado", "limit": None}, {"name": "Lazer", "limit": None}]}

    response = client.put("/api/plan", json={"plan": edited})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "category_in_use", "name": "Alimentação"}

    response = client.put("/api/plan", json={"plan": edited, "category_renames": {"Alimentação": "Mercado"}})
    assert response.status_code == 200, response.text
    assert client.get("/api/transactions").json()[0]["category"] == "Mercado"


def test_swapping_two_category_names(client):
    info = create(client)
    client.post(
        "/api/transactions",
        json={
            "type": "allowance_expense",
            "date": "2026-12-10",
            "month": "2026-12",
            "amount": 3_000,
            "category": "Lazer",
        },
    )
    edited = info["plan"] | {"categories": [{"name": "Lazer", "limit": None}, {"name": "Alimentação", "limit": None}]}
    renames = {"Alimentação": "Lazer", "Lazer": "Alimentação"}
    assert client.put("/api/plan", json={"plan": edited, "category_renames": renames}).status_code == 200
    assert client.get("/api/transactions").json()[0]["category"] == "Alimentação"


def test_invalid_plan_is_rejected(client):
    info = create(client)
    response = client.put("/api/plan", json={"plan": info["plan"] | {"allowance": 1.5}})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "invalid"
    assert detail["errors"] == [{"code": "not_cents", "field": "allowance"}]


# ---------------------------------------------------------------- versions


def test_versions_and_revert(client):
    info = create(client)
    client.put("/api/plan", json={"plan": info["plan"] | {"allowance": 130_000}, "reset_baseline": True})
    versions = client.get("/api/plan/versions").json()
    assert [v["version"] for v in versions] == [2, 1]
    assert [v["source"] for v in versions] == ["edit", "wizard"]

    first = versions[-1]["id"]
    reverted = client.post(f"/api/plan/versions/{first}/revert").json()
    assert reverted["version"] == 3
    assert reverted["plan"]["allowance"] == 80_000
    latest = client.get("/api/plan/versions").json()[0]
    assert (latest["source"], latest["note"]) == ("revert", "1")
    # The baseline comes back with the version.
    assert client.get("/api/analysis").json()["comparison"]["baseline_payoff"] == "2027-01"


def test_revert_keeps_categories_that_have_entries(client):
    info = create(client)
    client.post(
        "/api/transactions",
        json={
            "type": "allowance_expense",
            "date": "2026-12-10",
            "month": "2026-12",
            "amount": 3_000,
            "category": "Alimentação",
        },
    )
    edited = info["plan"] | {"categories": [{"name": "Mercado", "limit": None}, {"name": "Lazer", "limit": None}]}
    client.put("/api/plan", json={"plan": edited, "category_renames": {"Alimentação": "Mercado"}})
    first = client.get("/api/plan/versions").json()[-1]["id"]
    response = client.post(f"/api/plan/versions/{first}/revert")
    assert response.status_code == 200, response.text
    names = [c["name"] for c in response.json()["plan"]["categories"]]
    assert names == ["Alimentação", "Lazer", "Mercado"]


def test_revert_refuses_when_a_debt_with_entries_would_disappear(client):
    info = create(client)
    plan = info["plan"]
    new = {"id": "tio-abc123", "name": "Tio", "kind": "lump_sum", "amount": 10_000}
    client.put("/api/plan", json={"plan": plan | {"debts": [*plan["debts"], new]}})
    client.post(
        "/api/transactions",
        json={
            "type": "lump_sum_payment",
            "date": "2026-12-10",
            "month": "2026-12",
            "amount": 5_000,
            "debt_id": "tio-abc123",
        },
    )
    first = client.get("/api/plan/versions").json()[-1]["id"]
    response = client.post(f"/api/plan/versions/{first}/revert")
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "debt_in_use", "name": "Tio"}


def test_revert_to_a_version_of_another_plan_is_not_found(client):
    create(client, "A")
    other_version = client.get("/api/plan/versions").json()[0]["id"]
    create(client, "B")
    assert client.post(f"/api/plan/versions/{other_version}/revert").status_code == 404


# ---------------------------------------------------------------- plans


def test_switch_and_delete_plans(client):
    a = create(client, "A")
    b = create(client, "B")
    plans = client.get("/api/plans").json()
    assert [(p["name"], p["is_active"], p["version"]) for p in plans] == [("A", False, 1), ("B", True, 1)]

    assert client.post(f"/api/plans/{a['id']}/activate").json()["plan"]["name"] == "A"
    # Deleting the active plan activates the one that is left.
    assert client.delete(f"/api/plans/{a['id']}").json() == {"has_plan": True}
    assert client.get("/api/plan").json()["id"] == b["id"]
    assert client.delete(f"/api/plans/{b['id']}").json() == {"has_plan": False}
    assert client.post("/api/plans/999/activate").status_code == 404
    assert client.delete("/api/plans/999").status_code == 404


# ---------------------------------------------------------------- timeline


def test_timeline(client):
    info = create(client)
    timeline = client.get("/api/timeline").json()
    assert timeline["current_month"] == "2026-12"
    assert timeline["payoff_month"] == timeline["baseline_payoff"] == "2027-01"
    assert [d["name"] for d in timeline["debts"]] == ["Cartão", "Empréstimo"]
    months = timeline["months"]
    assert [m["month"] for m in months] == ["2026-12", "2027-01"]
    assert [m["kind"] for m in months] == ["current", "projected"]
    assert [m["remaining"] for m in months] == [100_000, 0]
    assert [m["baseline_remaining"] for m in months] == [100_000, 0]
    card = debt_id(info, "Cartão")
    assert months[0]["paid_by_debt"][card] == 60_000
    assert months[0]["paid"] == 120_000


def test_timeline_runs_past_the_baseline_when_late(client):
    info = create(client)
    client.put("/api/plan", json={"plan": info["plan"] | {"allowance": 130_000}})
    months = client.get("/api/timeline").json()["months"]
    assert [m["month"] for m in months] == ["2026-12", "2027-01", "2027-02", "2027-03"]
    # After the baseline paid off it stays at zero.
    assert [m["baseline_remaining"] for m in months] == [100_000, 0, 0, 0]
    assert months[-1]["remaining"] == 0
