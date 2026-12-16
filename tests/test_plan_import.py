"""Setting up a plan from JSON an AI wrote: the instructions, reading the
answer, turning it into a plan, and the API round trip."""

from __future__ import annotations

import json
from datetime import date

import pytest

from freemywallet import plan_import as pi
from freemywallet.api.deps import get_today
from freemywallet.config import DataPaths
from freemywallet.engine.errors import InputError
from freemywallet.services.common import locale_texts

from .support import local_client

TODAY = date(2026, 12, 16)


def setup(**overrides) -> dict:
    data = {
        "schema_version": 1,
        "name": "Meu plano",
        "currency": "BRL",
        "monthly_income": 500_000,
        "payday": {"kind": "business_day", "day": 5},
        "opening_balance": -12_000,
        "fixed_expenses": [{"name": "Aluguel", "amount": 150_000}],
        "allowance": 120_000,
        "categories": [{"name": "Mercado", "limit": 80_000}, {"name": "Outros", "limit": None}],
        "debts": [
            {"name": "Cartão", "kind": "installments", "installments": {"2026-12": 90_000, "2027-01": 60_000}},
            {"name": "Cheque especial", "kind": "lump_sum", "amount": 200_000},
        ],
        "priority": ["Cheque especial", "Cartão"],
        "notes": ["Estimei a cota pelos últimos 3 meses."],
    }
    return data | overrides


def block(data: dict | str, tag: str = pi.BLOCK_TAG) -> str:
    body = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    return f"Aqui está o seu plano.\n\n```json {tag}\n{body}\n```\n\nQualquer dúvida, me avise."


def ids(n: int = 0):
    counter = iter(range(n, 1000))
    return lambda name: f"{name.lower()}-{next(counter)}"


def convert(data, language: str = "pt-BR") -> dict:
    return pi.to_plan(data, TODAY, language=language, default_categories=["A", "B"], new_id=ids())


def codes(error: pytest.ExceptionInfo[InputError]) -> list[str]:
    return [i["code"] for i in error.value.issues]


# ---------------------------------------------------------------- instructions


@pytest.mark.parametrize("language", ["pt-BR", "en"])
def test_prompt_shows_the_format_and_the_start_month(language):
    text = pi.build_prompt(locale_texts(language), TODAY)
    assert text.startswith(pi.HEADER)
    assert f"```json {pi.BLOCK_TAG}" in text
    assert "2026-12" in text and "{month}" not in text and "{tag}" not in text
    example = text.split(f"```json {pi.BLOCK_TAG}\n")[1].split("\n```")[0]
    assert json.loads(example)["debts"][0]["installments"] == {"2026-12": 180000, "2027-01": 150000}


def test_prompt_example_rolls_over_the_year():
    example = pi.schema_example(date(2026, 12, 1))["debts"][0]["installments"]
    assert list(example) == ["2026-12", "2027-01"]


# ---------------------------------------------------------------- extraction


def test_extract_reads_the_tagged_block_among_others():
    text = '```json\n{"other": 1}\n```\n' + block(setup())
    assert pi.extract(text)["name"] == "Meu plano"


def test_extract_accepts_one_plain_json_block_or_bare_json():
    assert pi.extract(block(setup(), tag=""))["name"] == "Meu plano"
    assert pi.extract('```\n{"name": "x"}\n```')["name"] == "x"
    assert pi.extract('  {"name": "bare"}  ')["name"] == "bare"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "response_empty"),
        ("Sorry, I could not read the PDF.", "plan_json_missing"),
        (block(setup()) + block(setup()), "plan_json_several"),
        ("```json\n{}\n```\n```json\n{}\n```", "plan_json_several"),
        (block('{"name": "x",}'), "plan_json_invalid"),
    ],
)
def test_extract_explains_what_is_wrong(text, code):
    with pytest.raises(InputError) as error:
        pi.extract(text)
    assert codes(error) == [code]


def test_invalid_json_says_where():
    with pytest.raises(InputError) as error:
        pi.extract(block('{\n  "name": "x",\n  "allowance": ,\n  "debts": []\n}'))
    assert error.value.issues[0]["line"] == 3  # counted inside the block


# ---------------------------------------------------------------- conversion


def test_converts_names_to_ids_and_starts_this_month():
    result = convert(setup())
    plan = result["plan"]
    assert plan["start_date"] == "2026-12-01" and plan["locale"] == "pt-BR"
    assert [d["id"] for d in plan["debts"]] == ["cartão-0", "cheque especial-1"]
    assert plan["priority"] == ["cheque especial-1", "cartão-0"]
    assert result["opening_balance"] == -12_000
    assert result["notes"] == ["Estimei a cota pelos últimos 3 meses."]
    assert result["ignored"] == []


def test_priority_matches_names_loosely_and_once():
    plan = convert(setup(priority=["  cartão ", "CARTÃO"]))["plan"]
    assert plan["priority"] == ["cartão-0"]


def test_optional_parts_get_defaults():
    data = setup()
    for key in ("schema_version", "currency", "payday", "opening_balance", "categories", "priority", "notes"):
        del data[key]
    result = convert(data, language="en")
    plan = result["plan"]
    assert plan["currency"] == "USD" and plan["locale"] == "en-US"
    assert plan["payday"] == {"kind": "fixed_day", "day": 5}
    assert plan["categories"] == [{"name": "A", "limit": None}, {"name": "B", "limit": None}]
    assert plan["priority"] == [] and result["opening_balance"] == 0 and result["notes"] == []


def test_ids_from_the_ai_are_ignored_and_unknown_fields_reported():
    data = setup(extra_field=1, debts=[{"id": "x", "name": "D", "kind": "lump_sum", "amount": 1}], priority=[])
    data["fixed_expenses"][0]["id"] = "y"
    result = convert(data)
    assert result["plan"]["debts"][0]["id"] == "d-0"
    assert "id" not in result["plan"]["fixed_expenses"][0]
    assert result["ignored"] == ["extra_field"]


def test_notes_are_trimmed_and_capped():
    result = convert(setup(notes=["  a  ", "", "b" * 900] + ["c"] * 30))
    assert result["notes"][0] == "a" and len(result["notes"][1]) == pi.MAX_NOTE_CHARS
    assert len(result["notes"]) == pi.MAX_NOTES


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (setup(schema_version=2), "plan_json_version"),
        ([], "not_object"),
        (setup(debts={}), "not_list"),
        (setup(opening_balance=1234.5), "not_cents"),
        (setup(priority=["Unknown"]), "unknown_priority_debt"),
    ],
)
def test_conversion_errors(data, code):
    with pytest.raises(InputError) as error:
        convert(data)
    assert codes(error) == [code]


def test_months_already_past_are_refused_with_the_path():
    debts = [{"name": "C", "kind": "installments", "installments": {"2026-11": 1, "2026-12": 2}}]
    with pytest.raises(InputError) as error:
        convert(setup(debts=debts, priority=[]))
    assert error.value.issues == [
        {"code": "month_before_start", "field": "debts[0].installments[2026-11]", "month": "2026-12"}
    ]


# ---------------------------------------------------------------- API


@pytest.fixture
def client(tmp_path):
    from freemywallet.main import create_app

    app = create_app(DataPaths(tmp_path / "data"))
    app.dependency_overrides[get_today] = lambda: TODAY
    with local_client(app) as test_client:
        yield test_client


def test_api_prompt_read_and_create(client):
    prompt = client.get("/api/plans/import/prompt", params={"language": "en"}).json()["prompt"]
    assert prompt.startswith(pi.HEADER) and "You are going to help me" in prompt

    response = client.post("/api/plans/import/read", json={"response": block(setup()), "language": "pt-BR"})
    assert response.status_code == 200, response.text
    read = response.json()
    assert read["payoff_month"] and read["total_debt"] == 350_000
    assert read["opening_balance"] == -12_000 and read["notes"]
    # Nothing is saved until the plan is created.
    assert client.get("/api/plans").json() == []

    created = client.post("/api/plans", json={"plan": read["plan"], "opening_balance": read["opening_balance"]})
    assert created.status_code == 201, created.text
    plan = client.get("/api/plan").json()
    assert plan["plan"]["name"] == "Meu plano"
    assert [d["name"] for d in plan["plan"]["debts"]] == ["Cartão", "Cheque especial"]
    balance = client.get("/api/analysis").json()["balance"]
    assert balance == -12_000


def test_api_read_reports_engine_errors_with_paths(client):
    data = setup(fixed_expenses=[{"name": "A", "amount": 1}, {"name": "a", "amount": 2}], monthly_income="5000")
    response = client.post("/api/plans/import/read", json={"response": block(data)})
    assert response.status_code == 422
    issues = response.json()["detail"]["errors"]
    assert {"code": "not_cents", "field": "monthly_income"} in issues


def test_api_read_refuses_huge_answers(client):
    response = client.post("/api/plans/import/read", json={"response": "x" * 200_001})
    assert response.status_code == 422
    assert response.json()["detail"]["errors"][0]["code"] == "response_too_long"
