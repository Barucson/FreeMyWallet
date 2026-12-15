# Calculation engine: rules and decisions

The engine (`freemywallet/engine/`) is pure Python: it receives the plan, the
transactions and `today`, and returns plain data. No database, no HTTP, no
clock. That makes every rule below testable in isolation (`tests/test_engine_*.py`).

## Money and months

- Money is always an **integer number of cents**. Floats are rejected at the
  boundary (`serialization.py`).
- Months are `YYYY-MM` strings. They sort correctly as text.

## Payday and the allowance cycle

- `fixed_day`: day N of the month; short months clamp to their last day.
- `business_day`: the N-th weekday (Mon–Fri). **Public holidays are not
  considered.** If N exceeds the weekdays of the month, the last weekday is used.
- The allowance cycle runs from one payday (inclusive) to the next (exclusive).
- **Per day** = remaining allowance ÷ days left including today, rounded down.
- **Expected pace** = allowance × days elapsed (including today) ÷ cycle length.
  Spending above it (plus `pace_tolerance_pct`) turns the status yellow.

## Debt state

- `installments` debts hold a schedule `{month: amount}`; `lump_sum` debts a single amount.
- `installment_paid` reduces that month; paying more than the month's amount
  is treated as a prepayment (excess goes to the most distant months).
- `prepayment` abates `amount + discount` from the months given, or from the
  most distant months if none are given. A discount lowers the debt by more
  than the cash paid.
- `new_card_purchase` splits the total into N installments starting at the
  first month; leftover cents go to the first installment.

## Projection

`disponível` (available) = income − fixed expenses − allowance. Each month:

1. Installments due this month, plus overdue ones (oldest first). Mandatory.
2. Then each debt in the **priority order**: lump sums are paid down;
   installment debts are prepaid from their **most distant** month.
3. Whatever remains is **leftover** and stays in the account.

If the available money does not cover step 1, the month has a **deficit**
(`due − available`) and the unpaid part carries to the next month as overdue.

Timeline rows:

| kind | months | what it shows |
|---|---|---|
| `actual` | before the current month | only registered transactions |
| `current` | this month | payments already made + projection of the rest |
| `projected` | future | the plan |

Decisions worth knowing:

- **Unregistered installments count as unpaid.** If a past month's installment
  was never registered, it reappears as overdue in the current month.
- **Current month money**: for income the larger of planned and received is
  used (the salary may not have arrived yet; extra income is used). For fixed
  expenses and allowance the larger of planned and spent is used (overspending
  counts). Payments already made this month are subtracted.
- **Leftover money from past months is not assumed to go to debts.** It shows
  in the account balance; the user decides by registering a payment.
- The projection stops after 360 months; a debt still open then has payoff `None`.

## Account balance

Income adds; fixed expenses, installments, allowance expenses, lump-sum
payments and prepayments subtract; `balance_adjustment` adds its signed
amount. **Every allowance expense subtracts, whatever the payment method.**
The allowance is money set aside, so a small card purchase is assumed to be
covered by it. A purchase that should become debt goes in as `new_card_purchase`.

## Baseline and status

- The baseline is the projection saved when a plan version is created:
  payoff month per debt, total payoff month and, per month, planned
  installments / lump sum / prepayments / remaining debt.
- A new version **keeps the previous baseline** unless it is explicitly reset
  (`reset_baseline: true` in LLM feedback, or the "reset baseline" option when
  editing the plan). Why: the baseline is the yardstick for "ahead / late";
  recomputing it on every edit would hide drift. The first version (wizard or
  demo) always creates one.
- Comparison: delay in months (projected payoff − baseline payoff) and
  value ahead (baseline remaining − projected remaining at the end of the
  current month).
- Status:
  - 🔴 red: delay > `red_delay_months` (default 1), never paid off, or any deficit;
  - 🟡 yellow: 1..`red_delay_months` months late, or allowance above the expected pace;
  - 🟢 green: otherwise.
