from __future__ import annotations

from datetime import date

from freemywallet.demo import DEMO_CARD_ID as CARD
from freemywallet.demo import DEMO_RESERVE_ID as RESERVE
from freemywallet.engine import project
from freemywallet.engine.ledger import build_state, split_purchase
from freemywallet.engine.projection import ACTUAL, CURRENT, PROJECTED

from .conftest import BEFORE_START, make_tx


def reais(value: int) -> int:
    return value * 100


# ---------------------------------------------------------------- acceptance


def test_acceptance_demo_plan_without_transactions(plan):
    assert plan.available == reais(2_400)
    assert sum(d.original_total for d in plan.debts) == reais(9_300)

    p = project(plan, [], BEFORE_START)

    assert [r.month for r in p.rows] == ["2030-01", "2030-02", "2030-03", "2030-04"]
    expected = [
        # month, installment, lump sum, prepayment, remaining
        ("2030-01", 1_800, 600, 0, 6_900),
        ("2030-02", 1_500, 900, 0, 4_500),
        ("2030-03", 1_200, 900, 300, 2_100),
        ("2030-04", 900, 0, 1_200, 0),
    ]
    for row, (month, installment, lump, prepay, remaining) in zip(p.rows, expected, strict=True):
        assert row.month == month
        assert row.paid_due == reais(installment)
        assert row.lump_sum.get(RESERVE, 0) == reais(lump)
        assert row.prepaid.get(CARD, 0) == reais(prepay)
        assert row.remaining_total == reais(remaining)
        assert row.deficit == 0

    assert p.debt_payoff == {CARD: "2030-04", RESERVE: "2030-03"}
    assert p.payoff_month == "2030-04"
    assert p.rows[-1].leftover == reais(300)
    assert not p.has_deficit


def test_acceptance_prepayments_start_from_the_most_distant_month(plan):
    p = project(plan, [], BEFORE_START)
    # March prepays 300 of June; April finishes June (300) and then May (900).
    march, april = p.rows[2], p.rows[3]
    assert march.remaining_by_debt[CARD] == reais(900 + 900 + 300)  # Apr + May + rest of Jun
    assert april.prepaid[CARD] == reais(1_200)


def test_first_row_is_current_and_the_rest_projected(plan):
    p = project(plan, [], BEFORE_START)
    assert p.current_month == "2030-01"
    assert [r.kind for r in p.rows] == [CURRENT, PROJECTED, PROJECTED, PROJECTED]


# ---------------------------------------------------------------- scenarios


def test_deficit_when_available_does_not_cover_installments(plan):
    plan.monthly_income = reais(3_000)  # available = 1.400 < 1.800 due in January
    p = project(plan, [], BEFORE_START)

    jan, feb = p.rows[0], p.rows[1]
    assert jan.deficit == reais(400)
    assert jan.paid_due == reais(1_400)
    # The unpaid 400 carries over: February owes 1.500 + 400.
    assert feb.due == reais(1_900)
    assert feb.deficit == reais(500)
    assert p.has_deficit
    assert p.deficit_months[0] == "2030-01"
    assert p.payoff_month is not None  # paid off eventually once installments end


def test_deficit_when_expenses_exceed_income(plan):
    plan.monthly_income = reais(1_000)  # available is negative
    p = project(plan, [], BEFORE_START, horizon=24)
    assert p.rows[0].deficit == reais(1_800 + 600)  # due + the money missing to cover expenses
    assert p.payoff_month is None  # never paid off


def test_new_card_purchase_delays_payoff(plan):
    purchase = make_tx(
        type="new_card_purchase",
        amount=reais(1_200),
        debt_id=CARD,
        installments_count=3,
        first_month="2030-02",
    )
    p = project(plan, [purchase], date(2030, 1, 20))

    assert p.rows[1].due == reais(1_500 + 400)
    assert p.debt_payoff[RESERVE] == "2030-04"
    assert p.payoff_month == "2030-05"  # one month later than the baseline (2030-04)


def test_prepayment_with_discount_lowers_debt_more_than_cash(plan):
    prepay = make_tx(type="prepayment", amount=reais(500), discount=reais(100), debt_id=CARD)
    p = project(plan, [prepay], date(2030, 1, 20))

    jan = p.rows[0]
    # The 600 abated came from June, the most distant month.
    assert jan.remaining_by_debt[CARD] == reais(6_900 - 1_800 - 600)
    # January still had 1.900 for debts (2.400 - 500 already paid): 1.800 card + 100 reserve.
    assert jan.paid_due == reais(1_800)
    assert jan.lump_sum[RESERVE] == reais(100)
    assert jan.prepaid[CARD] == reais(500)  # the payment already made shows in the month
    assert jan.remaining_total == reais(9_300 - 2_400 - 100)  # 100 saved thanks to the discount
    assert p.payoff_month == "2030-04"
    assert p.rows[-1].leftover == reais(400)  # 300 + the 100 discount


def test_prepayment_with_explicit_months(plan):
    prepay = make_tx(type="prepayment", amount=reais(900), debt_id=CARD, months={"2030-05": reais(900)})
    state = build_state(plan, [prepay])
    assert "2030-05" not in state.schedules[CARD]
    assert state.schedules[CARD]["2030-06"] == reais(600)  # untouched: the month was chosen
    assert plan.debts[0].installments["2030-05"] == reais(900)  # the plan itself is not modified


def test_paying_more_than_the_installment_prepays_the_rest(plan):
    paid = make_tx(type="installment_paid", debt_id=CARD, installment_month="2030-01", amount=reais(2_000))
    state = build_state(plan, [paid])
    assert "2030-01" not in state.schedules[CARD]
    assert state.schedules[CARD]["2030-06"] == reais(400)


def test_purchase_split_puts_odd_cents_in_the_first_installment():
    assert split_purchase(10_000, 3, "2030-11") == {"2030-11": 3_334, "2030-12": 3_333, "2031-01": 3_333}


def test_changing_priority_order(plan):
    plan.priority = [CARD, RESERVE]  # prepay the card before rebuilding the reserve
    p = project(plan, [], BEFORE_START)

    assert p.rows[0].prepaid == {CARD: reais(600)}  # June
    assert p.rows[1].prepaid == {CARD: reais(900)}  # May
    assert p.rows[2].prepaid == {CARD: reais(900)}  # April
    assert p.rows[2].lump_sum == {RESERVE: reais(300)}
    assert p.debt_payoff == {CARD: "2030-03", RESERVE: "2030-04"}
    assert p.payoff_month == "2030-04"
    assert p.rows[-1].leftover == reais(300)


def test_priority_defaults_to_lump_sums_first(plan):
    plan.priority = []
    assert plan.priority_order() == [RESERVE, CARD]


# ---------------------------------------------------------------- history


def january_as_planned() -> list:
    return [
        make_tx(type="income", date="2030-01-07", amount=reais(4_000)),
        make_tx(type="fixed_expense_paid", fixed_expense_id="demo-rent", amount=reais(450)),
        make_tx(type="fixed_expense_paid", fixed_expense_id="demo-internet", amount=reais(100)),
        make_tx(type="fixed_expense_paid", fixed_expense_id="demo-phone", amount=reais(50)),
        make_tx(type="allowance_expense", category="Alimentação", amount=reais(1_000)),
        make_tx(type="installment_paid", debt_id=CARD, installment_month="2030-01", amount=reais(1_800)),
        make_tx(type="lump_sum_payment", debt_id=RESERVE, amount=reais(600)),
    ]


def test_past_month_shows_what_actually_happened(plan):
    p = project(plan, january_as_planned(), date(2030, 2, 10))

    jan = p.rows[0]
    assert jan.kind == ACTUAL
    assert jan.available == reais(2_400)
    assert jan.paid_due == reais(1_800)
    assert jan.lump_sum == {RESERVE: reais(600)}
    assert jan.leftover == 0
    assert jan.remaining_total == reais(6_900)
    assert p.rows[1].kind == CURRENT
    assert p.payoff_month == "2030-04"


def test_unregistered_installment_comes_back_as_overdue(plan):
    txs = [t for t in january_as_planned() if t.type != "installment_paid"]
    p = project(plan, txs, date(2030, 2, 10))
    feb = p.rows[1]
    assert feb.due == reais(1_800 + 1_500)
    assert feb.deficit == reais(1_800 + 1_500 - 2_400)


def test_current_month_uses_payments_already_made(plan):
    txs = [make_tx(type="installment_paid", debt_id=CARD, installment_month="2030-01", amount=reais(1_800))]
    p = project(plan, txs, date(2030, 1, 20))
    jan = p.rows[0]
    assert jan.paid_due == reais(1_800)
    assert jan.lump_sum == {RESERVE: reais(600)}
    assert jan.remaining_total == reais(6_900)


def test_extra_income_in_current_month_is_used(plan):
    txs = [make_tx(type="income", amount=reais(4_500))]  # 500 more than planned
    p = project(plan, txs, date(2030, 1, 20))
    assert p.rows[0].lump_sum == {RESERVE: reais(1_100)}


def test_no_debts(plan):
    plan.debts = []
    plan.priority = []
    p = project(plan, [], BEFORE_START)
    assert p.payoff_month == "2030-01"
    assert len(p.rows) == 1
