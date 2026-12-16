"""SQLite connection, schema migrations and backups (standard library only)."""

from __future__ import annotations

import itertools
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

# Each entry is one migration. The database stores how many were applied in
# PRAGMA user_version, so new migrations are appended, never edited.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE plans (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 0,
        is_demo INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );

    -- Every approved change creates a new version; the newest one is current.
    -- The plan and its baseline are stored as JSON because they are always
    -- read and written as a whole, and the engine owns their structure.
    CREATE TABLE plan_versions (
        id INTEGER PRIMARY KEY,
        plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
        version INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        source TEXT NOT NULL,          -- wizard | demo | edit | llm | revert
        note TEXT NOT NULL DEFAULT '',
        data TEXT NOT NULL,            -- plan JSON
        baseline TEXT NOT NULL,        -- baseline JSON
        UNIQUE (plan_id, version)
    );

    CREATE TABLE transactions (
        id INTEGER PRIMARY KEY,
        plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
        type TEXT NOT NULL,
        date TEXT NOT NULL,            -- YYYY-MM-DD
        month TEXT NOT NULL,           -- competence month, YYYY-MM
        amount INTEGER NOT NULL,       -- cents
        note TEXT NOT NULL DEFAULT '',
        details TEXT NOT NULL DEFAULT '{}',  -- type-specific fields (JSON)
        created_at TEXT NOT NULL
    );
    CREATE INDEX ix_transactions_plan_month ON transactions(plan_id, month);

    CREATE TABLE goals (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        amount INTEGER NOT NULL,       -- cents
        priority INTEGER NOT NULL DEFAULT 0,
        note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE checkins (
        id INTEGER PRIMARY KEY,
        plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        report TEXT NOT NULL DEFAULT '',
        response TEXT NOT NULL DEFAULT '',
        feedback_json TEXT,
        result TEXT NOT NULL DEFAULT 'none',   -- applied | partial | rejected | none
        plan_version_id INTEGER REFERENCES plan_versions(id) ON DELETE SET NULL
    );

    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
]


def connect(path: Path | str) -> sqlite3.Connection:
    # FastAPI may open the connection (a dependency) in one worker thread and
    # use it in another. Each request still has its own connection, used by
    # one request at a time, so sharing it across threads is safe.
    # A timeout waits for a concurrent writer instead of failing at once.
    # isolation_level=None: Python's sqlite3 does not open transactions
    # behind our back; ``atomic`` decides where they start and end.
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


_savepoints = itertools.count(1)


@contextmanager
def atomic(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run the block as one unit: all of its writes are saved, or none.

    The outermost block starts the transaction with ``BEGIN IMMEDIATE``,
    which takes the write lock at once: a second writer waits (up to the
    connection's timeout) instead of reading data that is about to change.
    Blocks inside it become savepoints, so a function that is atomic on its
    own can also be part of a larger unit (a whole request, for example).
    """
    if conn.in_transaction:
        name = f"sp{next(_savepoints)}"
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield conn
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each one entirely or not at all. Returns the
    schema version."""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for index in range(current, len(MIGRATIONS)):
        # executescript cannot run inside ``atomic`` (it would commit the
        # open transaction first), so the script carries its own BEGIN and
        # COMMIT. user_version lives in the database header and is part of
        # the same transaction.
        try:
            conn.executescript(
                f"BEGIN IMMEDIATE;\n{MIGRATIONS[index]}\nPRAGMA user_version = {index + 1};\nCOMMIT;"
            )
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return len(MIGRATIONS)


def check_integrity(conn: sqlite3.Connection) -> list[str]:
    """Problems found in the database file and its references (empty list:
    healthy). Cheap enough to run on every start."""
    problems = [row[0] for row in conn.execute("PRAGMA quick_check") if row[0] != "ok"]
    for table, rowid, parent, _ in conn.execute("PRAGMA foreign_key_check"):
        problems.append(f"{table} row {rowid} points to a missing {parent}")
    return problems


def backup_database(db_path: Path, backup_dir: Path, keep: int = 10) -> Path | None:
    """Copy the database to ``backup_dir`` and keep only the ``keep`` newest backups.

    Uses SQLite's online backup API instead of a file copy, so the backup is
    consistent even if the file is open elsewhere.
    """
    if not db_path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = backup_dir / f"freemywallet-{stamp}.db"
    source = sqlite3.connect(db_path)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    backups = sorted(backup_dir.glob("freemywallet-*.db"))
    for old in backups[:-keep] if keep > 0 else backups:
        old.unlink()
    return target
