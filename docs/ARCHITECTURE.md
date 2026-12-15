# Architecture

```
freemywallet/
  engine/      pure calculation (no I/O): months, models, ledger, projection,
               situation, status, analysis, serialization
  db/          SQLite: schema + migrations, backups, repository functions
  api/         FastAPI routes (thin: validate, call db/engine, return JSON)
  main.py      app factory: startup backup, migrations, static files
  demo.py      fictitious sample plan
static/        HTML + CSS + vanilla JS (no build step)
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
- **Engine first.** All business rules live in `engine/` and are covered by
  tests; see [ENGINE.md](ENGINE.md).
