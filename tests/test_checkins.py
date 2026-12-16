"""AI check-ins: the report, reading the feedback block, the diff and applying it."""

from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from freemywallet import feedback as fb
from freemywallet.api.routes import get_now, get_today
from freemywallet.config import DataPaths
from freemywallet.db import repository
from freemywallet.demo import demo_plan_dict
from freemywallet.engine import plan_from_dict, plan_to_dict
from freemywallet.report import HEADER, money

from .support import local_client

TODAY = date(2026, 12, 15)
NOW = datetime(2026, 12, 15, 9, 30)


def block(data: dict | str) -> str:
    body = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return f"Here is my analysis.\n\n```json freemywallet-feedback\n{body}\n```\n"


def feedback(**changes) -> dict:
    return {
        "schema_version": 1,
        "assessment": "worse",
        "summary": "Spend less.",
        "changes": changes,
        "recommendations": ["Cook at home"],
    }


# ---------------------------------------------------------------- extraction


def test_extract_finds_one_valid_block():
    result = fb.extract_feedback(block(feedback(allowance=90_000)))
    assert result.status == "ok"
    assert result.feedback["changes"]["allowance"] == 90_000


def test_extract_reports_missing_double_and_broken_blocks():
    assert fb.extract_feedback("Just text. ```json\n{}\n```").status == "no_block"
    assert fb.extract_feedback(block(feedback()) + block(feedback())).status == "multiple_blocks"
    broken = fb.extract_feedback(block('{"schema_version": 1,'))
    assert broken.status == "invalid_json" and broken.errors


def test_schema_errors_are_listed_not_fixed():
    bad = feedback(
        allowance=900.5,
        allowence=1,
        categories=[{"name": "Lazer"}],
        fixed_expenses=[{"name": "Gym", "action": "add"}],
        debts=[{"name": "Card", "installments": {"May": 100}}, {"name": "Loan", "amount": 1, "installments": {}}],
        priority_order=["A", "a"],
        reset_baseline="yes",
    )
    bad["assessment"] = "great"
    result = fb.extract_feedback(block(bad))
    assert result.status == "invalid"
    text = "\n".join(result.errors)
    for expected in (
        "changes.allowance",
        "changes.allowence: unknown field",
        "assessment",
        "categories[0].limit: required",
        "fixed_expenses[0].amount: required",
        '"May" is not a month',
        "debts[1]: give either",
        "priority_order",
        "reset_baseline",
    ):
        assert expected in text, expected


def test_booleans_are_not_cents():
    assert fb.extract_feedback(block(feedback(allowance=True))).status == "invalid"


# ---------------------------------------------------------------- changes


@pytest.fixture
def demo() -> dict:
    return plan_to_dict(plan_from_dict(demo_plan_dict("pt-BR")))


def test_build_changes_matches_names_without_case_and_skips_no_ops(demo):
    changes, warnings = fb.build_changes(
        demo,
        feedback(
            allowance=90_000,
            categories=[
                {"name": "lazer", "limit": 15_000},
                {"name": "Outros", "limit": None},
                {"name": "Pets", "limit": 1},
            ],
            fixed_expenses=[
                {"name": "INTERNET", "amount": 8_000, "action": "update"},
                {"name": "Celular", "action": "remove"},
                {"name": "Academia", "amount": 9_000, "action": "add"},
                {"name": "Aluguel", "amount": 45_000, "action": "keep"},
                {"name": "Streaming", "action": "remove"},
            ],
            debts=[
                {"name": "Cartão", "installments": {"2030-05": 80_000, "2030-06": 0, "2030-07": 10_000}},
                {"name": "Reserva de emergência a recompor", "amount": 200_000},
                {"name": "Carro", "amount": 1},
            ],
            priority_order=["Cartão"],
            reset_baseline=True,
        ),
    )
    by_key = {c.key: c for c in changes}
    assert by_key["allowance"].after == 90_000
    assert by_key["category:lazer"].name == "Lazer" and by_key["category:lazer"].after == 15_000
    assert "category:outros" not in by_key  # already without a limit
    assert by_key["fixed:internet"].before == 10_000 and by_key["fixed:internet"].after == 8_000
    assert by_key["fixed:celular"].action == "remove"
    assert by_key["fixed:academia"].action == "add"
    card = by_key["debt:cartão"]
    assert card.before == {"2030-05": 90_000, "2030-06": 60_000}
    assert card.after == {"2030-05": 80_000, "2030-07": 10_000}
    assert by_key["debt:reserva de emergência a recompor"].after == 200_000
    assert by_key["priority"].after == ["Cartão", "Reserva de emergência a recompor"]
    assert "reset_baseline" in by_key
    assert {(w["code"], w["name"]) for w in warnings} == {
        ("unknown_category", "Pets"),
        ("unknown_fixed", "Streaming"),
        ("unknown_debt", "Carro"),
    }


def test_kind_mismatch_and_existing_fixed_are_warnings(demo):
    changes, warnings = fb.build_changes(
        demo,
        feedback(
            debts=[
                {"name": "Cartão", "amount": 1},
                {"name": "Reserva de emergência a recompor", "installments": {"2030-01": 1}},
            ],
            fixed_expenses=[{"name": "Internet", "amount": 12_000, "action": "add"}],
            priority_order=["Reserva de emergência a recompor", "Cartão"],  # the current order
        ),
    )
    assert [c.key for c in changes] == ["fixed:internet"]
    assert changes[0].action == "update"
    assert [w["code"] for w in warnings] == ["fixed_exists", "debt_kind_mismatch", "debt_kind_mismatch"]


def test_apply_only_the_chosen_changes(demo):
    changes, _ = fb.build_changes(
        demo,
        feedback(
            allowance=90_000,
            fixed_expenses=[
                {"name": "Celular", "action": "remove"},
                {"name": "Academia", "amount": 9_000, "action": "add"},
            ],
            debts=[{"name": "Cartão", "installments": {"2030-05": 80_000, "2030-06": 0}}],
            priority_order=["Cartão"],
        ),
    )
    result, reset = fb.apply_changes(demo, changes, {"fixed:celular", "fixed:academia", "debt:cartão", "priority"})
    assert reset is False
    assert result["allowance"] == 100_000  # not chosen
    assert [f["name"] for f in result["fixed_expenses"]] == ["Aluguel", "Internet", "Academia"]
    card = next(d for d in result["debts"] if d["id"] == "demo-card")
    assert card["installments"]["2030-05"] == 80_000 and "2030-06" not in card["installments"]
    assert result["priority"] == ["demo-card", "demo-reserve"]
    assert demo["allowance"] == 100_000 and len(demo["fixed_expenses"]) == 3  # input untouched
    with pytest.raises(ValueError, match="unknown change"):
        fb.apply_changes(demo, changes, {"nope"})


def test_money_format_in_the_report():
    assert money(123_456_78, "pt-BR") == "123.456,78"
    assert money(-5, "en") == "-0.05"


# ---------------------------------------------------------------- API


@pytest.fixture
def app_and_client(tmp_path):
    from freemywallet.main import create_app

    app = create_app(DataPaths(tmp_path / "data"))
    app.dependency_overrides[get_today] = lambda: TODAY
    app.dependency_overrides[get_now] = lambda: NOW
    with local_client(app) as test_client:
        yield app, test_client


@pytest.fixture
def client(app_and_client) -> TestClient:
    return app_and_client[1]


def new_plan() -> dict:
    # 300k - 100k fixed - 80k allowance = 120k a month for debts: paid off 2027-01.
    return {
        "name": "Meu plano",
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


def create(client) -> dict:
    response = client.post("/api/plans", json={"plan": new_plan()})
    assert response.status_code == 201, response.text
    return response.json()


def test_report_is_copied_saved_and_stored(app_and_client):
    app, client = app_and_client
    create(client)
    client.post(
        "/api/transactions",
        json={
            "type": "allowance_expense",
            "date": "2026-12-10",
            "month": "2026-12",
            "amount": 4_500,
            "category": "Lazer",
            "note": "Cinema",
        },
    )
    response = client.post("/api/checkins/report", json={"language": "pt-BR"})
    assert response.status_code == 201, response.text
    report = response.json()
    text = report["report"]
    assert text.startswith(HEADER)
    for section in (
        "## Instructions for the AI",
        "## Summary",
        "## Current cycle",
        "## Plan vs actual (monthly)",
        "## Transactions since last check-in",
        "## New card purchases",
        "## Raw data (JSON)",
    ):
        assert section in text, section
    assert "Você está me ajudando" in text and "```json freemywallet-feedback" in text
    assert "Cinema" in text and "First check-in" in text
    assert "| 2026-12 | current |" in text
    data = json.loads(report["data"])
    assert data["plan"]["allowance"] == 80_000 and data["remaining_total"] == 220_000
    assert data["transactions_since_last_checkin"][0]["amount"] == 4_500
    # A file, named after the minute it was made; the same minute does not overwrite.
    assert report["file"] == "2026-12-15_0930.md"
    folder = app.state.paths.reports
    assert (folder / report["file"]).read_text(encoding="utf-8") == text
    assert client.post("/api/checkins/report", json={"language": "en"}).json()["file"] == "2026-12-15_0930_2.md"
    assert "You are helping me" in (folder / "2026-12-15_0930_2.md").read_text(encoding="utf-8")
    history = client.get("/api/checkins").json()
    assert [c["state"] for c in history] == ["waiting", "waiting"]


def test_report_lists_only_entries_since_the_last_answered_check_in(app_and_client, monkeypatch):
    _, client = app_and_client
    clock = {"now": "2026-12-15T08:00:00"}
    monkeypatch.setattr(repository, "_now", lambda: clock["now"])
    create(client)
    entry = {"type": "allowance_expense", "date": "2026-12-10", "month": "2026-12", "category": "Lazer"}
    client.post("/api/transactions", json=entry | {"amount": 1_111, "note": "old"})
    client.post("/api/checkins/report", json={})  # check-in at 09:30 (NOW)
    client.post("/api/checkins/import", json={"response": "Looks fine."})
    clock["now"] = "2026-12-15T10:00:00"
    client.post("/api/transactions", json=entry | {"amount": 2_222, "note": "new"})
    text = client.post("/api/checkins/report", json={}).json()["report"]
    section = text.split("## Transactions since last check-in")[1].split("## New card purchases")[0]
    assert "Last check-in: 2026-12-15T09:30:00" in section
    assert "new" in section and "old" not in section


def test_import_goes_with_the_waiting_report(client):
    create(client)
    report = client.post("/api/checkins/report", json={}).json()
    response = client.post("/api/checkins/import", json={"response": block(feedback(allowance=130_000))})
    assert response.status_code == 201, response.text
    detail = response.json()
    assert detail["id"] == report["checkin_id"]
    assert detail["has_report"] and detail["state"] == "ready"
    assert detail["assessment"] == "worse" and detail["summary"] == "Spend less."
    assert detail["recommendations"] == ["Cook at home"]
    assert detail["changes"] == [
        {"key": "allowance", "kind": "allowance", "action": "update", "name": "", "before": 80_000, "after": 130_000}
    ]
    # The next answer has no report waiting: it starts a check-in of its own.
    other = client.post("/api/checkins/import", json={"response": "Only words."}).json()
    assert other["id"] != report["checkin_id"] and not other["has_report"]


def test_answers_without_a_valid_block_are_kept_but_change_nothing(client):
    create(client)
    no_block = client.post("/api/checkins/import", json={"response": "You are doing great!"}).json()
    assert no_block["state"] == "no_block" and no_block["response"] == "You are doing great!"
    broken = client.post("/api/checkins/import", json={"response": block('{"schema_version": 1')}).json()
    assert broken["state"] == "invalid_json" and broken["errors"]
    invalid = client.post("/api/checkins/import", json={"response": block(feedback(allowance=-1))}).json()
    assert invalid["state"] == "invalid" and "changes.allowance" in invalid["errors"][0]
    for checkin in (no_block, broken, invalid):
        assert client.post(f"/api/checkins/{checkin['id']}/apply", json={"keys": ["allowance"]}).status_code == 422
    assert client.get("/api/plan").json()["version"] == 1
    assert client.post("/api/checkins/import", json={"response": "   "}).status_code == 422


def test_preview_then_apply_part_of_the_changes(client):
    info = create(client)
    text = block(feedback(allowance=130_000, categories=[{"name": "Lazer", "limit": 20_000}]))
    checkin = client.post("/api/checkins/import", json={"response": text}).json()
    keys = [c["key"] for c in checkin["changes"]]
    assert keys == ["allowance", "category:lazer"]

    preview = client.post(f"/api/checkins/{checkin['id']}/preview", json={"keys": ["allowance"]}).json()
    assert preview["before"]["payoff_month"] == "2027-01"
    assert preview["after"]["payoff_month"] == "2027-03"
    assert client.get("/api/plan").json()["version"] == 1  # nothing saved
    assert client.post(f"/api/checkins/{checkin['id']}/preview", json={"keys": []}).status_code == 422

    applied = client.post(f"/api/checkins/{checkin['id']}/apply", json={"keys": ["allowance"]})
    assert applied.status_code == 200, applied.text
    after = applied.json()
    assert after["result"] == "partial" and after["version"] == 2
    assert after["plan"]["allowance"] == 130_000
    assert after["plan"]["categories"][1]["limit"] is None
    assert [d["id"] for d in after["plan"]["debts"]] == [d["id"] for d in info["plan"]["debts"]]
    version = client.get("/api/plan/versions").json()[0]
    assert version["source"] == "llm" and version["note"] == "Spend less."
    # The baseline was kept, so the delay shows.
    assert client.get("/api/analysis").json()["comparison"]["delay_months"] == 2

    detail = client.get(f"/api/checkins/{checkin['id']}").json()
    assert detail["state"] == "partial" and detail["plan_version"] == 2 and detail["changes"] == []
    assert client.post(f"/api/checkins/{checkin['id']}/apply", json={"keys": ["allowance"]}).status_code == 422
    assert client.post(f"/api/checkins/{checkin['id']}/reject").status_code == 422


def test_apply_everything_with_a_new_baseline(client):
    create(client)
    text = block(feedback(allowance=130_000, priority_order=["Cartão"], reset_baseline=True))
    checkin = client.post("/api/checkins/import", json={"response": text}).json()
    keys = [c["key"] for c in checkin["changes"]]
    assert keys == ["allowance", "priority", "reset_baseline"]
    result = client.post(f"/api/checkins/{checkin['id']}/apply", json={"keys": keys}).json()
    assert result["result"] == "applied"
    comparison = client.get("/api/analysis").json()["comparison"]
    assert comparison["baseline_payoff"] == comparison["projected_payoff"] == "2027-03"


def test_changes_that_break_entries_are_refused(client):
    info = create(client)
    client.post(
        "/api/transactions",
        json={
            "type": "fixed_expense_paid",
            "date": "2026-12-05",
            "month": "2026-12",
            "amount": 100_000,
            "fixed_expense_id": info["plan"]["fixed_expenses"][0]["id"],
        },
    )
    text = block(feedback(fixed_expenses=[{"name": "Aluguel", "action": "remove"}]))
    checkin = client.post("/api/checkins/import", json={"response": text}).json()
    response = client.post(f"/api/checkins/{checkin['id']}/apply", json={"keys": ["fixed:aluguel"]})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "fixed_in_use", "name": "Aluguel"}
    assert client.get(f"/api/checkins/{checkin['id']}").json()["state"] == "ready"  # still pending


def test_unknown_keys_and_reject(client):
    create(client)
    checkin = client.post("/api/checkins/import", json={"response": block(feedback(allowance=1))}).json()
    assert client.post(f"/api/checkins/{checkin['id']}/apply", json={"keys": ["debt:x"]}).status_code == 422
    rejected = client.post(f"/api/checkins/{checkin['id']}/reject").json()
    assert rejected["state"] == "rejected" and rejected["result"] == "rejected"
    assert client.get("/api/plan").json()["version"] == 1
    assert client.get("/api/checkins").json()[0]["state"] == "rejected"


def test_check_ins_belong_to_their_plan(client):
    create(client)
    checkin = client.post("/api/checkins/import", json={"response": "text"}).json()
    client.post("/api/plans", json={"plan": new_plan() | {"name": "Outro"}})  # becomes active
    assert client.get(f"/api/checkins/{checkin['id']}").status_code == 404
    assert client.get("/api/checkins").json() == []
