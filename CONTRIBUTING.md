# Contributing

Thanks for wanting to help. FreeMyWallet is small on purpose; these notes keep
it that way.

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux / macOS: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m freemywallet --no-browser   # http://127.0.0.1:8000
```

Set `FREEMYWALLET_DATA_DIR` to a scratch folder so experiments never touch
your real data.

## Before opening a pull request

Run the same checks as CI:

```bash
ruff check .            # lint (add --fix for the automatic fixes)
ruff format .           # format
mypy                    # types (the freemywallet package)
python -m pytest -q --cov
```

- Coverage must stay at 90% or more, and warnings fail the tests.
- Formatting-only changes go in their own commit; add that commit to
  `.git-blame-ignore-revs` so `git blame` skips it.

## Rules of the codebase

- **Money is an integer number of cents.** Floats and booleans are rejected.
  Months are `YYYY-MM`.
- **The engine (`freemywallet/engine/`) is pure**: no database, no HTTP, no
  clock. It receives `today` and returns data. Explain the *why* of every
  calculation rule in a comment and in `docs/ENGINE.md`.
- **Errors are codes, not sentences.** Raise `InputError("code", field=...)`
  (`engine/errors.py`); the UI translates `errors.v.<code>`.
- **Every text on screen lives in `locales/*.json`**, in both languages (a
  test checks the keys match).
- **Writes go through `database.atomic`** (repository functions and service
  operations already do); never call `conn.commit()` by hand.
- **No build step and no new dependencies** without a good reason: the app
  must start with a double click on a machine that only has Python.
- **Never weaken `freemywallet/security.py`** to make something work; the app
  only serves its own page on 127.0.0.1.
- Code, comments and commit messages in English; small commits with
  messages like `fix(db): ...`, `feat: ...`, `docs: ...`.

## Changing the database

Append a new entry to `MIGRATIONS` in `freemywallet/db/database.py`; never
edit an old one. Each migration runs in its own transaction, after the
automatic backup taken on start.

## Screenshots

If the interface changes, regenerate `docs/screenshots/` with the sample data
in English (and `dashboard-pt.png` in Portuguese).
