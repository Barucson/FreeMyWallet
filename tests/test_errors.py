"""Input errors: codes the UI translates, in every way the API can send them."""

from __future__ import annotations

import copy
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from freemywallet.api.routes import get_today
from freemywallet.config import LOCALES_DIR, DataPaths
from freemywallet.engine import plan_from_dict
from freemywallet.engine.errors import MESSAGES, InputError
from freemywallet.main import create_app

from .support import local_client
from .test_service_api import wizard_plan

TODAY = date(2026, 12, 15)
NOT_FOUND_CODES = [
    "no_active_plan",
    "plan_not_found",
    "version_not_found",
    "checkin_not_found",
    "transaction_not_found",
    "goal_not_found",
]


@pytest.fixture
def client(tmp_path) -> TestClient:
    app = create_app(DataPaths(tmp_path / "data"), backup_on_start=False)
    app.dependency_overrides[get_today] = lambda: TODAY
    with local_client(app) as test_client:
        yield test_client


# ---------------------------------------------------------------- the error type


def test_input_error_keeps_an_english_message():
    error = InputError("not_cents", field="allowance")
    assert isinstance(error, ValueError)
    assert str(error) == "allowance must be an integer number of cents"
    assert error.issues == [{"code": "not_cents", "field": "allowance"}]


def test_several_issues_and_where_they_belong():
    error = InputError.of([{"code": "unknown_category", "value": "Viagem"}, {"code": "months_sum"}])
    assert str(error) == "unknown category: Viagem; months must add up to amount + discount"
    nested = error.inside("data").inside("plan_versions[0]")
    assert {i["where"] for i in nested.issues} == {"plan_versions[0].data"}
    assert str(nested).startswith("plan_versions[0].data: unknown category")


def test_plan_errors_name_the_field(plan_dict):
    plan_dict["debts"][0]["installments"]["2030-13"] = 100
    with pytest.raises(InputError) as caught:
        plan_from_dict(plan_dict)
    assert caught.value.issues == [{"code": "not_month", "field": "debts[0].installments[2030-13]"}]


# ---------------------------------------------------------------- translations


def _locale(name: str) -> dict:
    return json.loads((LOCALES_DIR / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["pt-BR.json", "en.json"])
def test_every_code_has_a_translation(name):
    errors = _locale(name)["errors"]
    assert set(errors["v"]) == set(MESSAGES)
    for code in NOT_FOUND_CODES:
        assert code in errors


@pytest.mark.parametrize("name", ["pt-BR.json", "en.json"])
def test_translations_use_only_known_parameters(name):
    # A placeholder the server never sends would show up as "{name}" on screen.
    import re

    for code, text in _locale(name)["errors"]["v"].items():
        used = set(re.findall(r"\{(\w+)\}", text))
        sent = set(re.findall(r"\{(\w+)\}", MESSAGES[code]))
        assert used <= sent, (code, used - sent)


# ---------------------------------------------------------------- over HTTP


def test_bad_input_returns_issues(client):
    plan = wizard_plan() | {"allowance": 10.5}
    detail = client.post("/api/plans", json={"plan": plan}).json()["detail"]
    assert detail == {
        "code": "invalid",
        "message": "allowance must be an integer number of cents",
        "errors": [{"code": "not_cents", "field": "allowance"}],
    }


def test_request_shape_errors_use_the_same_format(client):
    response = client.post("/api/goals", json={"name": "Viagem", "amount": 10.5})
    assert response.status_code == 422
    assert response.json()["detail"]["errors"] == [{"code": "not_integer", "field": "amount"}]

    client.post("/api/plans", json={"plan": wizard_plan()})
    settings = {"currency": "BRL", "locale": "pt-BR", "red_delay_months": 99, "pace_tolerance_pct": 0}
    detail = client.put("/api/settings", json=settings).json()["detail"]
    assert detail["errors"] == [{"code": "too_large", "field": "red_delay_months", "maximum": 24}]


def test_missing_things_have_a_code(client):
    assert client.get("/api/plan").json()["detail"]["code"] == "no_active_plan"
    client.post("/api/plans", json={"plan": wizard_plan()})
    assert client.delete("/api/transactions/999").json()["detail"]["code"] == "transaction_not_found"
    assert client.delete("/api/goals/999").json()["detail"]["code"] == "goal_not_found"


def test_backup_errors_say_which_record(client):
    client.post("/api/plans", json={"plan": wizard_plan()})
    expense = {
        "type": "allowance_expense",
        "date": "2026-12-15",
        "month": "2026-12",
        "amount": 2_500,
        "category": "Alimentação",
    }
    client.post("/api/transactions", json=expense)
    backup = copy.deepcopy(client.get("/api/backup").json())
    backup["transactions"][0]["details"]["category"] = "Viagem"
    detail = client.post("/api/backup", json=backup).json()["detail"]
    assert detail["errors"] == [{"code": "unknown_category", "value": "Viagem", "where": "transactions[0]"}]
