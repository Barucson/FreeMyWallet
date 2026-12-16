# Architecture

```
freemywallet/
  engine/      pure calculation (no I/O): months, models, ledger, projection,
               situation, status, analysis, serialization
  db/          SQLite: schema + migrations, backups, repository functions,
               transfer.py (full JSON export / validated import)
  services/    glue between db and engine, one module per subject:
               common (active plan, @transactional), plans (create, sample
               data, switch, delete), editing (versions, revert, settings),
               analysis (dashboard, timeline), transactions, checkins (AI)
  api/         FastAPI routers, thin (parse input, call a service, return
               JSON): deps (connection, clock, active plan, error answers),
               plans, checkins, transactions, settings (+ backup, health),
               goals; api/__init__.py mounts them all under /api
  security.py  ASGI middleware: local host only, same-origin JSON writes,
               size limit, security headers
  report.py    the Markdown report pasted into an AI chat (pure)
  plan_import.py  a plan written by an AI from the user's documents: the
               instructions, finding the JSON, turning it into a plan (pure)
  feedback.py  reads the AI's answer: finds and validates the feedback
               block, builds the change list, applies the chosen changes (pure)
  main.py      app factory: startup backup, migrations, integrity check,
               error handlers, static files
  demo.py      fictitious sample plan and transactions
static/        HTML + CSS + vanilla JS (no build step)
  index.html   app shell: sidebar (desktop), top bar + bottom tab bar (phone)
  css/app.css  the design system: tokens for dark and light, components,
               then one section per screen
  js/app.js    hash router, toasts (with undo), keyboard shortcuts;
               js/views/*.js one module per screen
               (planform.js: the plan form shared by the wizard and Plan > Edit;
               entries.js: the entry row shared by Home and New entry)
  js/theme.js  classic script loaded in <head>: applies the saved theme
               (system / light / dark) before the first paint
  js/icons.js  icon() helper over icons.svg, entry-type and category icons
  js/format.js money, dates and the chart series palette
  js/markdown.js  small, escape-first Markdown renderer for the AI's answer
  vendor/      Chart.js 4.6.3 (MIT, chart.umd.min.js), served locally
  fonts/       Inter (variable) and Instrument Serif, woff2, OFL 1.1
  icons.svg    sprite of the Lucide icons the app uses (ISC)
locales/       UI texts (pt-BR.json, en.json)
tests/         pytest
data/          user data, created at runtime, git-ignored
```

## Decisions

- **Logging without personal data.** `python -m freemywallet` logs the app's
  own events to the console (start, data folder, schema version, backups,
  plans created, versions saved, check-ins, backup imports). Only ids,
  counts, sources and file names: never amounts, names or notes, and
  uvicorn's access log is off. `--verbose` adds debug detail. A test checks
  that no personal value reaches the log. An unexpected exception is logged
  with its traceback, its request's transaction is undone, and the page
  gets `500 {"code": "internal"}`, which it translates.

- **Local only.** The server binds to `127.0.0.1`. No accounts, no cloud.
- **Only its own page can use it** (`freemywallet/security.py`, an ASGI
  middleware in front of everything). Binding to 127.0.0.1 keeps other
  computers out but not other *websites* open in the same browser, so:
  - requests whose `Host` is not `127.0.0.1` / `localhost` get `421`
    (stops DNS rebinding, where an attacker's domain resolves to 127.0.0.1
    and their page reads the answers);
  - writes (`POST`, `PUT`, `PATCH`, `DELETE`) from another origin
    (`Origin`, `Sec-Fetch-Site`) get `403`, and a write body must be
    `application/json` (`415`): a form or `no-cors` fetch on another site
    can only send `text/plain`, and JSON needs a CORS preflight this server
    never approves;
  - bodies over 20 MB get `413`; bodies without a length get `411`;
  - every response has a content security policy (scripts only from this
    server), `X-Frame-Options: DENY`, `nosniff` and `no-referrer`; API
    answers are `Cache-Control: no-store`.

  Tests talk to the app as `http://127.0.0.1:8000` (`tests/support.py`).
- **SQLite via `sqlite3`** (standard library). No ORM: the schema is small,
  and plain SQL is easy to read.
- **Plans are versioned.** Each approved change inserts a row in
  `plan_versions` with the full plan and its baseline as JSON. Reverting
  creates a new version that copies an old one, so history is never lost.
- **Transactions** keep common fields in columns (type, date, month, amount)
  and type-specific fields in a JSON `details` column.
- **Migrations** are an append-only list; `PRAGMA user_version` records how
  many ran. Each one runs in its own transaction with the version bump, so
  a failing migration leaves the database as it was. The database is backed
  up on every start (newest 10 kept) **before** migrations run, and then
  checked (`PRAGMA quick_check` and `foreign_key_check`); problems are
  logged and reported by `/api/health`, never repaired silently.
- **Writes are all-or-nothing.** Connections are opened with
  `isolation_level=None`, so transactions start only where the code says:
  `database.atomic(conn)`. The outermost block runs `BEGIN IMMEDIATE`,
  which takes the write lock at once (a second writer waits, up to 10 s,
  instead of reading data that is about to change or failing with
  "database is locked"); inner blocks are savepoints. Three layers use it:
  - every request that writes (`POST`/`PUT`/`PATCH`/`DELETE`) is one
    transaction in `api.deps.get_conn`, including its reads and checks; any
    error, an `HTTPException` included, undoes it;
  - every service operation that writes (`@transactional`), so it
    is safe to call outside a request too;
  - every repository function that writes.
- **No lost updates between tabs.** The plan editor and the settings screen
  send `base_version`, the version they were opened on. If the plan has a
  newer version, the save gets `409 plan_changed` instead of quietly
  undoing the other change.
- **No clock in the engine.** Routes get `today` from the `get_today`
  dependency, which tests override to pin the date.
- **Sample data** is the same fictitious plan the tests use, shifted to start
  in the current month so the dashboard is meaningful on any day.
- **Errors are codes, not sentences.** Bad input raises `InputError`
  (`freemywallet/engine/errors.py`, a `ValueError`) holding one or more
  issues such as `{"code": "not_cents", "field": "debts[1].amount"}`. The API
  answers `422` with `{"code": "invalid", "errors": [...], "message": ...}`;
  FastAPI's own request errors are converted to the same shape, and a `404`
  carries a code such as `transaction_not_found`. The UI writes the sentence
  from `errors.v.<code>` and turns the field path into a label from
  `fields.*` ("Debt 2 › Amount"). `message` is the English text, for people
  calling the API directly. A test checks every code has a translation in
  both languages.
- **Editing never breaks entries.** An edit that would orphan registered
  entries (removing a debt, fixed bill or category that has entries, or
  changing a debt's kind) is refused with a code the UI translates. Renaming
  a category moves its entries in the same database transaction. Reverting
  keeps categories that have entries even if the old version lacked them.
- **Design system in one stylesheet.** Colors, radii, shadows and motion are
  CSS variables; `[data-theme="light"]` swaps the color tokens. The accent is
  mint/teal and doubles as "on track"; amber and red are reserved for status
  and always come with an icon and a label. Inter is used for the interface
  and numbers (tabular figures); Instrument Serif only for the debt-free date
  and the welcome title. Chart series use a fixed order of six hues checked
  for color-blind separation on both themes (`SERIES` in `format.js`).
  Motion respects `prefers-reduced-motion`.
- **Fonts and icons are vendored** like Chart.js: woff2 files in
  `static/fonts/` with their licenses, and one SVG sprite (`icons.svg`) with
  only the Lucide symbols in use. To add an icon, copy its `<symbol>` from
  Lucide into the sprite with the id `i-<name>`.
- **Undo instead of confirmation.** Saving, deleting and marking a bill as
  paid act at once and show a toast with Undo; destructive actions on whole
  plans keep a second click.
- **Chart.js is vendored** in `static/vendor/` (no CDN at runtime, works
  offline) and loaded only by the timeline screen. SHA-256 of
  `chart.umd.min.js` 4.6.3: `aa7281a46b2bee72d57d87f710ff7d4e085b6c44681b0eb79556dd2513c96ea8`.
- **AI by copy and paste, approval per change.** No API keys and no network
  calls: the app writes a report, the user pastes it into any chat AI and
  pastes the answer back. Only one fenced block tagged
  `json freemywallet-feedback` is read, validated strictly (nothing is
  guessed or fixed), and shown as a list of changes with the new payoff. The
  user applies all, some or none; applying creates a plan version with
  source `llm`. The answer is always stored, and rendered with an
  escape-first renderer, so no HTML from it reaches the page. Format:
  [LLM_FEEDBACK_FORMAT.md](LLM_FEEDBACK_FORMAT.md).
- **Purchases are confirmed with their impact.** Saving a new card purchase
  takes two steps: the first shows how it moves the payoff (a simulation,
  nothing saved); only the same entry, unchanged, is saved on the second.
- **Settings live in the plan.** Currency, number format and status limits
  are plan fields, so changing them is a new version (source `settings`),
  with the baseline kept. The interface language is a browser preference.
- **JSON backup is an exact restore.** The export mirrors the tables (ids
  included). An import is validated with the engine's own parsers first,
  the current database is copied to `data/backups/`, and the replacement
  runs in one database transaction, so a bad file changes nothing.
- **Engine first.** All business rules live in `engine/` and are covered by
  tests; see [ENGINE.md](ENGINE.md).

## HTTP API (interactive docs at `/api/docs`)

| Method | Path | What it does |
|---|---|---|
| GET | `/api/health` | version and whether a plan exists |
| POST | `/api/plans/preview` | projection for an unsaved plan (wizard review) |
| GET | `/api/plans/import/prompt?language=` | instructions for an AI to write a plan from the user's documents |
| POST | `/api/plans/import/read` | read the AI's JSON and preview the plan; saves nothing |
| POST | `/api/plans` | create a plan (+ optional opening balance) and make it active |
| GET | `/api/plan` | active plan |
| GET | `/api/analysis` | status, comparison, debts, allowance cycle, balance, what is due |
| POST | `/api/plan/simulate` | payoff and status before / after an edit, nothing saved |
| PUT | `/api/plan` | save an edit as a new version (`reset_baseline`, `category_renames`, `note`) |
| GET | `/api/plan/versions` | version history of the active plan |
| POST | `/api/plan/versions/{id}/revert` | copy an old version as the newest one |
| GET | `/api/plans` | every plan stored |
| POST | `/api/plans/{id}/activate` | switch the active plan |
| DELETE | `/api/plans/{id}` | delete a plan (another one becomes active) |
| GET | `/api/timeline` | month by month: baseline vs actual / projected, payments per debt |
| POST | `/api/checkins/report` | build the AI report, save it to `data/reports/`, start a check-in |
| GET | `/api/checkins` | check-ins of the active plan, newest first |
| POST | `/api/checkins/import` | store an AI answer and return its review (state, changes, warnings) |
| GET | `/api/checkins/{id}` | one check-in: report, answer, review |
| POST | `/api/checkins/{id}/preview` | payoff before / after the chosen changes, nothing saved |
| POST | `/api/checkins/{id}/apply` | apply the chosen changes as a new plan version |
| POST | `/api/checkins/{id}/reject` | close the check-in without changing the plan |
| POST / DELETE | `/api/demo` | load / delete the sample plan |
| POST | `/api/transactions/simulate` | payoff before / after an entry (`?replace_id=` when editing), nothing saved |
| PUT | `/api/settings` | currency, number format and status limits of the active plan (new version) |
| GET / POST | `/api/backup` | download everything as JSON / replace everything with a backup file |
| GET / POST | `/api/transactions` | list (newest first, `?limit=`) / add |
| PUT / DELETE | `/api/transactions/{id}` | edit / delete |
| CRUD | `/api/goals` | goals (no screen yet) |
