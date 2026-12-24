"""Shared FastAPI dependencies: the process-wide SQLite connection and the current user."""
from __future__ import annotations

import sqlite3

from fastapi import Header, HTTPException, Request

from . import config, db


def get_db(request: Request) -> sqlite3.Connection:
    return db.conn()


def resolve_user(conn: sqlite3.Connection, user_id: int | None, access_email: str | None) -> dict | None:
    """The verified Access email selects the profile. X-Forkr-User is honoured only with FORKR_AUTH=off."""
    if access_email:
        row = conn.execute(
            "SELECT u.* FROM users u JOIN user_emails e ON e.user_id = u.id WHERE e.email = ?", (access_email.lower(),)
        ).fetchone()
        if row:
            return dict(row)
    if user_id and config.AUTH_MODE == "off":
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row:
            return dict(row)
    return None


def access_email(request: Request) -> str | None:
    return getattr(request.state, "access_email", None)


def current_user(request: Request, x_forkr_user: int | None = Header(default=None)) -> dict:
    user = resolve_user(db.conn(), x_forkr_user, access_email(request))
    if user is None:
        raise HTTPException(401, "choose a profile first")
    return user
