from __future__ import annotations

from datetime import date

from freemywallet.demo import DEMO_CARD_ID as CARD
from freemywallet.demo import DEMO_RESERVE_ID as RESERVE
from freemywallet.engine import analyze, create_baseline, current_situation, simulate
from freemywallet.engine.situation import account_balance
from freemywallet.engine.status import AHEAD, GREEN, LATE, ON_TRACK, RED, YELLOW

from .conftest import BEFORE_START, make_tx

# The demo payday is the 5th business day. January 2030 starts on a Tuesday,
# so payday is Mon 2030-01-07; in February it is Thu 2030-02-07.
TODAY = date(2030, 1, 10)


def test_cycle_runs_from_payday_to_next_payday(plan):
    cycle = current_situation(plan, [], TODAY).cycle
    assert cycle.start == date(2030, 1, 7)
    assert cycle.end == date(2030, 2, 7)
    assert cycle.days_total == 31
    assert cycle.days_elapsed == 4
    assert cycle.days_left == 28


def test_cycle_spending_per_category_and_per_day(plan):
    txs = [
        make_tx(type="allowance_expense", category="Alimentação", amount=15_000),
        make_tx(type="allowance_expense", category="Lazer", amount=5_000, method="card"),
        # Before the cycle started: not counted.
        make_tx(type="allowance_expense", category="Lazer", date="2030-01-06", amount=9_999),
    ]
    cycle = current_situation(plan, txs, TODAY).cycle
    assert cycle.spent == 20_000
    assert cycle.remaining == 80_000
    assert cycle.per_day == 80_000 // 28  # 2.857 cents, rounded down
    spent = {c.name: c.spent for c in cycle.categories}
    assert spent == {"Alimentação": 15_000, "Lazer": 5_000, "Transporte": 0, "Outros": 0}
    # Expected after 4 of 31 days: 100.000 * 4 / 31 = 12.903. Spent 20.000: above pace.
    assert cycle.expected_spent == 12_903
    assert cycle.over_pace


def test_pace_tolerance(plan):
    plan.thresholds.pace_tolerance_pct = 60
    txs = [make_tx(type="allowance_expense", category="Lazer", amount=20_000)]
    assert not current_situation(plan, txs, TODAY).cycle.over_pace


def test_overspent_cycle_has_zero_per_day(plan):
    txs = [make_tx(type="allowance_expense", category="Outros", amount=120_000)]
    cycle = current_situation(plan, txs, TODAY).cycle
    assert cycle.remaining == -20_000
    assert cycle.per_day == 0


def test_account_balance():
    txs = [
        make_tx(type="income", amount=400_000),
        make_tx(type="fixed_expense_paid", fixed_expense_id="demo-rent", amount=45_000),
        make_tx(type="allowance_expense", category="Lazer", amount=1_000, method="card"),
        make_tx(type="installment_paid", debt_id=CARD, amount=180_000),
        make_tx(type="lump_sum_payment", debt_id=RESERVE, amount=10_000),
        make_tx(type="prepayment", debt_id=CARD, amount=5_000),
        make_tx(type="new_card_purchase", debt_id=CARD, amount=99_999, installments_count=3, first_month="2030-02"),
        make_tx(type="balance_adjustment", amount=-2_000),
    ]
    assert account_balance(txs) == 400_000 - 45_000 - 1_000 - 180_000 - 10_000 - 5_000 - 2_000


def test_upcoming_lists_unpaid_bills_and_next_payday(plan):
    txs = [make_tx(type="fixed_expense_paid", fixed_expense_id="demo-rent", amount=45_000)]
    upcoming = current_situation(plan, txs, TODAY).upcoming
    kinds = [(u.kind, u.ref, u.amount) for u in upcoming]
    assert ("installment", CARD, 180_000) in kinds
    assert ("fixed", "demo-internet", 10_000) in kinds
    assert all(ref != "demo-rent" for _, ref, _ in kinds)
    assert upcoming[-1].kind == "payday" and upcoming[-1].due == "2030-02-07"


def test_upcoming_installment_flags_months_left_unpaid(plan):
    card = next(u for u in current_situation(plan, [], TODAY).upcoming if u.ref == CARD)
    assert not card.overdue
    # A month later, January's installment was never paid: it is still due.
    later = next(u for u in current_situation(plan, [], date(2030, 2, 10)).upcoming if u.ref == CARD)
    assert later.overdue
    assert later.amount == card.amount + plan.debts[0].installments["2030-02"]
    # Paying January clears the flag.
    paid = make_tx(type="installment_paid", debt_id=CARD, amount=card.amount, installment_month="2030-01")
    after = next(u for u in current_situation(plan, [paid], date(2030, 2, 10)).upcoming if u.ref == CARD)
    assert not after.overdue


def test_situation_debt_remaining(plan):
    txs = [make_tx(type="lump_sum_payment", debt_id=RESERVE, amount=60_000)]
    situation = current_situation(plan, txs, TODAY)
    assert situation.remaining_by_debt == {CARD: 690_000, RESERVE: 180_000}
    assert situation.remaining_total == 870_000


# ---------------------------------------------------------------- status


def test_following_the_plan_is_green(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    result = analyze(plan, baseline, [], TODAY)
    assert result.comparison.standing == ON_TRACK
    assert result.comparison.delay_months == 0
    assert result.comparison.value_ahead == 0
    assert result.status.level == GREEN
    assert result.status.reasons == []


def test_one_month_late_is_yellow(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    purchase = make_tx(
        type="new_card_purchase", debt_id=CARD, amount=120_000, installments_count=3, first_month="2030-02"
    )
    result = analyze(plan, baseline, [purchase], TODAY)
    assert result.comparison.standing == LATE
    assert result.comparison.delay_months == 1
    assert result.comparison.value_ahead == -120_000
    assert result.status.level == YELLOW
    assert result.status.reasons == ["slightly_late"]


def test_more_than_one_month_late_is_red(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    purchase = make_tx(
        type="new_card_purchase", debt_id=CARD, amount=600_000, installments_count=6, first_month="2030-02"
    )
    result = analyze(plan, baseline, [purchase], TODAY)
    assert result.comparison.delay_months >= 2
    assert result.status.level == RED
    assert "late" in result.status.reasons


def test_deficit_is_red(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    plan.monthly_income = 300_000
    result = analyze(plan, baseline, [], TODAY)
    assert result.status.level == RED
    assert "deficit" in result.status.reasons


def test_over_pace_is_yellow(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    txs = [make_tx(type="allowance_expense", category="Lazer", amount=20_000)]
    result = analyze(plan, baseline, txs, TODAY)
    assert result.status.level == YELLOW
    assert result.status.reasons == ["over_pace"]


def test_extra_payment_is_ahead(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    txs = [make_tx(type="income", amount=400_000 + 240_000)]  # a bonus pays the reserve this month
    result = analyze(plan, baseline, txs, TODAY)
    assert result.comparison.value_ahead == 240_000
    assert result.status.level == GREEN
    # Payoff month may stay the same (card installments are fixed), but never later.
    assert result.comparison.standing in (AHEAD, ON_TRACK)


def test_simulation_does_not_change_inputs(plan):
    baseline = create_baseline(plan, [], BEFORE_START)
    txs: list = []
    purchase = make_tx(
        type="new_card_purchase", debt_id=CARD, amount=120_000, installments_count=3, first_month="2030-02"
    )
    sim = simulate(plan, baseline, txs, purchase, TODAY)
    assert sim.before.projection.payoff_month == "2030-04"
    assert sim.after.projection.payoff_month == "2030-05"
    assert sim.payoff_shift_months == 1
    assert sim.extra_debt == 120_000
    assert txs == []
