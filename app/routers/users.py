from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from .. import config
from ..deps import access_email, current_user, get_db, resolve_user

router = APIRouter(prefix="/api/users", tags=["users"])


def _users(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, name, emoji, color, is_household FROM users ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["claimed"] = bool(conn.execute("SELECT 1 FROM user_emails WHERE user_id = ?", (r["id"],)).fetchone())
        out.append(d)
    return out


@router.get("")
def list_users(conn: sqlite3.Connection = Depends(get_db)):
    return _users(conn)


def _can_create(conn: sqlite3.Connection, email: str | None) -> bool:
    """May this login create a household profile? Only on an instance opened for it (FORKR_OPEN_PROFILES),
    only while there is room, and only for a real person's login that has no profile yet."""
    if config.OPEN_PROFILES <= 0:
        return False
    if conn.execute("SELECT count(*) FROM users").fetchone()[0] >= config.OPEN_PROFILES:
        return False
    if config.AUTH_MODE == "off":
        return True
    if not email or "@" not in email:
        return False
    return conn.execute("SELECT 1 FROM user_emails WHERE email = ?", (email,)).fetchone() is None


@router.get("/me")
def whoami(request: Request, x_forkr_user: int | None = Header(default=None), conn: sqlite3.Connection = Depends(get_db)):
    """Who the server thinks you are. `access_email` set + `user` null means: show the chooser and claim."""
    email = access_email(request)
    user = resolve_user(conn, x_forkr_user, email)
    can_create = user is None and _can_create(conn, email)
    mode = "dev" if not email else "password" if config.AUTH_MODE == "password" else "access"
    return {"user": user, "access_email": email, "auth": mode, "can_create": can_create,
            "as_family": can_create and _matchers(conn) >= config.MATCHERS}


def _matchers(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM users WHERE is_household = 1").fetchone()[0]


COLORS = ["#3b82f6", "#ec4899", "#22c55e", "#f59e0b", "#a855f7", "#ef4444", "#14b8a6"]


class NewUser(BaseModel):
    name: str
    emoji: str | None = None


@router.post("")
def create_user(body: NewUser, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    """First login on a new household's Forkr: make your own profile (bound to this login)."""
    email = access_email(request)
    if not _can_create(conn, email):
        raise HTTPException(403, "profiles can't be created here")
    name = " ".join(body.name.split())[:24]
    if not name:
        raise HTTPException(400, "give the profile a name")
    if conn.execute("SELECT 1 FROM users WHERE name = ? COLLATE NOCASE", (name,)).fetchone():
        raise HTTPException(409, "that name is taken")
    n = conn.execute("SELECT count(*) FROM users").fetchone()[0]
    # The first two people decide matches; anyone after them joins as family (changeable in Settings).
    cur = conn.execute("INSERT INTO users (name, emoji, color, is_household) VALUES (?, ?, ?, ?)",
                       (name, (body.emoji or "🍳")[:8], COLORS[n % len(COLORS)], 1 if _matchers(conn) < config.MATCHERS else 0))
    if email:
        conn.execute("INSERT INTO user_emails (email, user_id) VALUES (?, ?)", (email, cur.lastrowid))
    return dict(conn.execute("SELECT id, name, emoji, color, is_household FROM users WHERE id = ?", (cur.lastrowid,)).fetchone())


class Claim(BaseModel):
    user_id: int


@router.post("/claim")
def claim(body: Claim, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    """Bind the current (verified) Access email to an unclaimed profile so it auto-selects from now on."""
    email = access_email(request)
    if not email:
        raise HTTPException(400, "no signed-in identity on this request")
    if not conn.execute("SELECT 1 FROM users WHERE id = ?", (body.user_id,)).fetchone():
        raise HTTPException(404, "no such user")
    if conn.execute("SELECT 1 FROM user_emails WHERE email = ?", (email,)).fetchone():
        raise HTTPException(409, "this login is already bound to a profile")
    if conn.execute("SELECT count(*) FROM user_emails WHERE user_id = ?", (body.user_id,)).fetchone()[0]:
        raise HTTPException(409, "that profile already belongs to someone; switch profiles from Settings instead")
    conn.execute("INSERT INTO user_emails (email, user_id) VALUES (?, ?)", (email, body.user_id))
    return {"ok": True}


class UserPatch(BaseModel):
    name: str | None = None
    emoji: str | None = None
    color: str | None = None
    is_household: bool | None = None   # do my likes count toward matches?


@router.patch("/{user_id}")
def patch_user(user_id: int, body: UserPatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if user_id != user["id"]:
        raise HTTPException(403, "you can only edit your own profile")
    sets, vals = [], []
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "is_household":
            if not v and user["is_household"] and _matchers(conn) <= 1:
                raise HTTPException(400, "someone's likes have to count; turn this on for another person first")
            v = 1 if v else 0
        sets.append(f"{k} = ?"); vals.append(v)
    if sets:
        conn.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", (*vals, user_id))
    row = conn.execute("SELECT id, name, emoji, color, is_household FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such user")
    return dict(row)
