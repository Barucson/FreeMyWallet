# AI feedback format

FreeMyWallet talks to AI assistants by copy and paste: no API key, no
network call. The **AI review** screen builds a report, you paste it into any
chat AI, and you paste the answer back. The answer can say anything, but the
app only reads **one** fenced code block tagged `json freemywallet-feedback`.

The report already includes these rules (in the interface language) and the
schema, so you normally do not need to explain anything to the AI.

## The report

It starts with `# FREEMYWALLET REPORT v1` and has these sections:

| Section | Contents |
|---|---|
| Instructions for the AI | how to answer, the rules below and the schema |
| Summary | status, projected vs baseline payoff, debt left, balance, income, bills, allowance, debts in priority order |
| Current cycle | the allowance cycle (payday to payday): spent, expected pace, left, per day, by category |
| Plan vs actual (monthly) | per month: installments planned / paid, lump sum planned / real, prepaid, debt left in the baseline and in reality / projection |
| Transactions since last check-in | entries typed in after the last report that got an answer (all entries the first time) |
| New card purchases | every installment purchase registered |
| Raw data (JSON) | the same data in machine form, every amount in integer cents |

Each report is copied to the clipboard and saved as
`data/reports/YYYY-MM-DD_HHMM.md`. **Copy only the data** copies just the
raw JSON.

## The feedback block

````markdown
```json freemywallet-feedback
{
  "schema_version": 1,
  "assessment": "worse",
  "summary": "Leisure spending is ahead of pace; trim it to keep March.",
  "changes": {
    "allowance": 95000,
    "categories": [{"name": "Lazer", "limit": 15000}],
    "fixed_expenses": [
      {"name": "Celular", "action": "remove"},
      {"name": "Internet", "amount": 8000, "action": "update"}
    ],
    "debts": [
      {"name": "Cartão", "installments": {"2030-05": 80000, "2030-06": 0}},
      {"name": "Reserva de emergência a recompor", "amount": 200000}
    ],
    "priority_order": ["Cartão", "Reserva de emergência a recompor"],
    "reset_baseline": false
  },
  "recommendations": ["Cook at home on weekdays", "Renegotiate the phone plan"]
}
```
````

### Fields

| Field | Required | Meaning |
|---|---|---|
| `schema_version` | yes | always `1` |
| `assessment` | yes | `better`, `worse` or `on_track`, compared with the plan |
| `summary` | no | one sentence; also used as the note of the plan version it creates |
| `recommendations` | no | list of short texts, shown as a list |
| `changes` | no | what to change in the plan; every key inside is optional |

Inside `changes`:

| Key | Format | Effect |
|---|---|---|
| `allowance` | cents | new monthly allowance |
| `categories` | `[{"name", "limit"}]` | new limit of an existing category; `null` = no limit (`limit` is required) |
| `fixed_expenses` | `[{"name", "amount", "action"}]` | `update` (default; new amount), `remove`, `add` (new bill, needs `amount`), `keep` (no change) |
| `debts` | `[{"name", "installments"}]` or `[{"name", "amount"}]` | installment debt: only the months given change (`{"YYYY-MM": cents}`, `0` removes the month); single-amount debt: the new plan total |
| `priority_order` | list of debt names | where extra money goes first; debts not listed keep their order after the listed ones. The month's installments are always paid first |
| `reset_baseline` | `true` / `false` | `true` makes the projection of the changed plan the new yardstick for "ahead / late" |

## Rules

- **Money is integer cents.** `12.34` is `1234`. Decimals, strings and
  booleans are rejected.
- **Names, not ids.** Debts, bills and categories are matched by name,
  ignoring case. Names are unique in a plan, so the match is unambiguous.
- **Amounts are plan values, not balances.** A debt's `amount` is its total
  in the plan; what was already paid comes from the entries.
- **Nothing is created except fixed bills.** New debts and categories have to
  be added by the user on the Plan screen; the AI can suggest them in the text.

## What the app does with the answer

| Situation | Result |
|---|---|
| No block | the text is saved and shown; nothing changes ("text only") |
| More than one block | nothing is applied; keep a single block and import again |
| Invalid JSON | nothing is applied; the line and column are shown |
| Wrong schema (unknown key, wrong type, bad month…) | nothing is applied; every problem is listed with its path, e.g. `changes.allowance` |
| Unknown name | a warning; that suggestion is skipped, the rest still works |
| `add` for a bill that exists | a warning; treated as `update` |
| Wrong shape for the debt's kind | a warning; that suggestion is skipped |
| Same value as today | dropped silently: every change listed really changes something |

Valid changes are listed **before → after**, all ticked. Untick what you do
not want; the new payoff ("moves from X to Y") updates as you go. Then:

- **Apply all / Apply selected** creates a new plan version (source `llm`).
  The check-in is marked `applied` or `partial`.
- **Reject** closes it without touching the plan (`rejected`).

A change that would orphan registered entries (for example removing a bill
that has payments) is refused with a clear message, exactly as when editing
the plan by hand. Every check-in (report, answer, result and the plan
version it created) stays in the history.
