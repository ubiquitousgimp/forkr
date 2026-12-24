"""SQLite connection handling and the numbered-SQL migration runner."""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

from . import config

_local = threading.local()


def conn() -> sqlite3.Connection:
    """Per-thread connection. FastAPI runs sync endpoints in a thread pool, and a sqlite3
    connection must not be used from two threads at once; WAL mode makes many readers cheap."""
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "path", None) != config.DB_PATH:
        c = connect()
        _local.conn = c
        _local.path = config.DB_PATH
    return c


def connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not config.DB_PATH.exists():            # it holds the household's data and password hashes: owner only
        os.close(os.open(config.DB_PATH, os.O_WRONLY | os.O_CREAT, 0o600))
    conn = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def migrate(conn: sqlite3.Connection) -> list[str]:
    """Apply every migrations/NNN_*.sql not yet recorded in schema_migrations. Returns names applied."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
    applied = []
    for path in sorted(config.MIGRATIONS_DIR.glob("*.sql")):
        if path.name in done:
            continue
        # executescript() commits any open transaction first, so the script carries its own BEGIN/COMMIT
        # to make each migration atomic.
        conn.executescript(
            "BEGIN;\n" + path.read_text() + "\nINSERT INTO schema_migrations (name) VALUES ("
            + "'" + path.name.replace("'", "''") + "');\nCOMMIT;"
        )
        applied.append(path.name)
    return applied


def seed_users(conn: sqlite3.Connection) -> None:
    """Ensure the household profiles exist (idempotent)."""
    for u in config.HOUSEHOLD:
        row = conn.execute("SELECT id FROM users WHERE name = ?", (u["name"],)).fetchone()
        if row is None:
            cur = conn.execute(
                "INSERT INTO users (name, emoji, color, is_household) VALUES (?, ?, ?, 1)",
                (u["name"], u["emoji"], u["color"]),
            )
            user_id = cur.lastrowid
        else:
            user_id = row["id"]
        for email in u["emails"]:
            conn.execute(
                "INSERT OR IGNORE INTO user_emails (email, user_id) VALUES (?, ?)", (email.lower(), user_id)
            )
