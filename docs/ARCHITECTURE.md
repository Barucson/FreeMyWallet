# Architecture

```
freemywallet/
  engine/      pure calculation (no I/O): months, models, ledger, projection,
               situation, status, analysis, serialization
  db/          SQLite: schema + migrations, backups, repository functions
  api/         FastAPI routes (thin: parse input, call the service, return JSON)
  service.py   glue between db and engine: create plans (ids, baseline),
               analysis for the UI, validated transactions, sample data
  main.py      app factory: startup backup, migrations, static files
  demo.py      fictitious sample plan and transactions
static/        HTML + CSS + vanilla JS (no build step)
  js/app.js    hash router; js/views/*.js one module per screen
locales/       UI texts (pt-BR.json, en.json)
tests/         pytest
data/          user data, created at runtime, git-ignored
```

## Decisions

- **Local only.** The server binds to `127.0.0.1`. No accounts, no cloud.
- **SQLite via `sqlite3`** (standard library). No ORM: the schema is small,
  and plain SQL is easy to read.
- **Plans are versioned.** Each approved change inserts a row in
  `plan_versions` with the full plan and its baseline as JSON. Reverting
  creates a new version that copies an old one, so history is never lost.
- **Transactions** keep common fields in columns (type, date, month, amount)
  and type-specific fields in a JSON `details` column.
- **Migrations** are an append-only list; `PRAGMA user_version` records how
  many ran. The database is backed up on every start (newest 10 kept)
  **before** migrations run.
- **No clock in the engine.** Routes get `today` from the `get_today`
  dependency, which tests override to pin the date.
- **Sample data** is the same fictitious plan the tests use, shifted to start
  in the current month so the dashboard is meaningful on any day.
- **Engine first.** All business rules live in `engine/` and are covered by
  tests; see [ENGINE.md](ENGINE.md).

## HTTP API (interactive docs at `/api/docs`)

| Method | Path | What it does |
|---|---|---|
| GET | `/api/health` | version and whether a plan exists |
| POST | `/api/plans/preview` | projection for an unsaved plan (wizard review) |
| POST | `/api/plans` | create a plan (+ optional opening balance) and make it active |
| GET | `/api/plan` | active plan |
| GET | `/api/analysis` | status, comparison, debts, allowance cycle, balance, what is due |
| POST / DELETE | `/api/demo` | load / delete the sample plan |
| GET / POST | `/api/transactions` | list (newest first, `?limit=`) / add |
| PUT / DELETE | `/api/transactions/{id}` | edit / delete |
| CRUD | `/api/goals` | goals (no screen yet) |
