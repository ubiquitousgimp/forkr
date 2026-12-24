"""Deck ordering, swipes, and the household match rule ("every household user liked it")."""
from __future__ import annotations

import sqlite3
from typing import Any

from .. import config
from .recipes import CARD_SQL, fts_query, row_to_card

LIKE = ("like", "super")


def household_ids(conn: sqlite3.Connection) -> list[int]:
    return [r["id"] for r in conn.execute("SELECT id FROM users WHERE is_household = 1 ORDER BY id")]


def pass_expiry_days(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM settings WHERE key = 'pass_expiry_days'").fetchone()
    try:
        return int(row["value"]) if row else config.PASS_EXPIRY_DAYS
    except ValueError:
        return config.PASS_EXPIRY_DAYS


def _swiped_clause(days: int) -> str:
    """Recipes this user has already dealt with: any like/super, or a pass younger than the expiry."""
    return (
        "r.id NOT IN (SELECT recipe_id FROM swipes WHERE user_id = ? AND session_id IS NULL AND "
        f"(direction IN ('like','super') OR created_at > datetime('now', '-{days} days')))"
    )


def deck(conn: sqlite3.Connection, user_id: int, limit: int = 10, q: str | None = None, tags: list[str] | None = None,
         max_min: int | None = None, min_rating: float | None = None, order: str = "smart", only_partner: bool = False) -> list[dict]:
    others = [u for u in household_ids(conn) if u != user_id]
    where_params: list[Any] = [user_id]
    where = ["r.archived = 0", _swiped_clause(pass_expiry_days(conn))]
    if q:
        where.append("r.id IN (SELECT recipe_id FROM recipe_search WHERE recipe_search MATCH ?)"); where_params.append(fts_query(q))
    for t in tags or []:
        where.append("r.id IN (SELECT rt.recipe_id FROM recipe_tags rt JOIN tags t ON t.id = rt.tag_id WHERE t.name = ?)"); where_params.append(t.lower())
    if max_min:
        where.append("r.total_min IS NOT NULL AND r.total_min <= ?"); where_params.append(max_min)
    if min_rating:
        where.append("r.rating >= ?"); where_params.append(min_rating)
    select_params: list[Any] = []
    if others:
        marks = ",".join("?" * len(others))
        partner_sql = f"EXISTS (SELECT 1 FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL AND s.direction IN ('like','super') AND s.user_id IN ({marks}))"
        partner_super = f"EXISTS (SELECT 1 FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL AND s.direction = 'super' AND s.user_id IN ({marks}))"
        select_extra = f", {partner_sql} AS partner_liked, {partner_super} AS partner_super"
        select_params = others + others
        if only_partner:
            where.append(partner_sql); where_params += others
    else:
        select_extra = ", 0 AS partner_liked, 0 AS partner_super"
    # Family members' likes are a signal on the card ("Sam likes this"), never a requirement for a match.
    select_extra += (", (SELECT group_concat(u.name, ', ') FROM swipes s JOIN users u ON u.id = s.user_id WHERE s.recipe_id = r.id AND s.session_id IS NULL "
                     "AND s.direction IN ('like','super') AND u.is_household = 0 AND u.id != ?) AS fans")
    select_params = select_params + [user_id]
    if order == "newest":
        order_sql = "partner_liked DESC, r.added_at DESC, r.id DESC"
    else:
        # bias toward higher ratings while still mixing: score = rating + up to 3 random stars
        order_sql = "partner_liked DESC, (coalesce(r.rating, 3.5) + (abs(random()) % 1000) / 333.0) DESC"
    # SELECT-clause params bind before WHERE-clause params
    params = select_params + where_params
    sql = CARD_SQL.replace("FROM recipes r", f"{select_extra}\nFROM recipes r") + " WHERE " + " AND ".join(where) + f" ORDER BY {order_sql} LIMIT ?"
    rows = conn.execute(sql, (*params, limit)).fetchall()
    out = []
    for r in rows:
        d = row_to_card(r)
        d["partner_liked"] = bool(r["partner_liked"]); d["partner_super"] = bool(r["partner_super"]); d["fans"] = r["fans"]
        out.append(d)
    return out


def deck_remaining(conn: sqlite3.Connection, user_id: int) -> int:
    return conn.execute(f"SELECT count(*) FROM recipes r WHERE r.archived = 0 AND {_swiped_clause(pass_expiry_days(conn))}", (user_id,)).fetchone()[0]


def is_match(conn: sqlite3.Connection, recipe_id: int) -> bool:
    members = household_ids(conn)
    if not members:
        return False
    n = conn.execute(
        f"SELECT count(DISTINCT user_id) FROM swipes WHERE recipe_id = ? AND session_id IS NULL AND direction IN ('like','super') AND user_id IN ({','.join('?' * len(members))})",
        (recipe_id, *members),
    ).fetchone()[0]
    return n == len(members)


def swipe(conn: sqlite3.Connection, user_id: int, recipe_id: int, direction: str) -> dict:
    from ..db import transaction
    with transaction(conn):
        was_match = is_match(conn, recipe_id)
        conn.execute(
            "INSERT INTO swipes (user_id, recipe_id, direction) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, recipe_id) WHERE session_id IS NULL DO UPDATE SET direction = excluded.direction, created_at = datetime('now')",
            (user_id, recipe_id, direction))
        now_match = direction in LIKE and is_match(conn, recipe_id)
    return {"matched": now_match, "new_match": now_match and not was_match}


def undo_last(conn: sqlite3.Connection, user_id: int) -> dict | None:
    from ..db import transaction
    with transaction(conn):
        row = conn.execute("SELECT id, recipe_id, direction FROM swipes WHERE user_id = ? AND session_id IS NULL ORDER BY created_at DESC, id DESC LIMIT 1", (user_id,)).fetchone()
        if not row:
            return None
        conn.execute("DELETE FROM swipes WHERE id = ?", (row["id"],))
    card = conn.execute(CARD_SQL + " WHERE r.id = ?", (row["recipe_id"],)).fetchone()
    return {"direction": row["direction"], "recipe": row_to_card(card) if card else None}


def unswipe(conn: sqlite3.Connection, user_id: int, recipe_id: int) -> dict:
    """Forget this user's household swipe entirely (un-like / un-pass). The recipe goes back into their deck
    and, if the partner likes it, back under "their likes". Distinct from a pass, which hides it."""
    from ..db import transaction
    with transaction(conn):
        was_match = is_match(conn, recipe_id)
        cur = conn.execute("DELETE FROM swipes WHERE user_id = ? AND recipe_id = ? AND session_id IS NULL", (user_id, recipe_id))
        return {"removed": cur.rowcount > 0, "match_ended": was_match and not is_match(conn, recipe_id)}


def mine(conn: sqlite3.Connection, user_id: int, recipe_id: int) -> dict | None:
    row = conn.execute("SELECT direction, created_at FROM swipes WHERE user_id = ? AND recipe_id = ? AND session_id IS NULL", (user_id, recipe_id)).fetchone()
    return dict(row) if row else None


def matches(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    members = household_ids(conn)
    marks = ",".join("?" * len(members))
    sql = CARD_SQL.replace("FROM recipes r", ", (SELECT max(created_at) FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL) AS matched_at, "
                           "(SELECT count(*) FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL AND s.direction = 'super') AS supers\nFROM recipes r") + (
        f" WHERE r.archived = 0 AND (SELECT count(DISTINCT user_id) FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL AND s.direction IN ('like','super') AND s.user_id IN ({marks})) = ? "
        "ORDER BY matched_at DESC")
    out = []
    for r in conn.execute(sql, (*members, len(members))):
        d = row_to_card(r); d["matched_at"] = r["matched_at"]; d["supers"] = r["supers"]
        out.append(d)
    return out


def pending(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    """Recipes the partner(s) liked that this user has not swiped at all."""
    others = [u for u in household_ids(conn) if u != user_id]
    if not others:
        return []
    marks = ",".join("?" * len(others))
    sql = CARD_SQL.replace("FROM recipes r", ", (SELECT max(created_at) FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL) AS liked_at\nFROM recipes r") + (
        f" WHERE r.archived = 0 AND EXISTS (SELECT 1 FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL AND s.direction IN ('like','super') AND s.user_id IN ({marks}))"
        " AND NOT EXISTS (SELECT 1 FROM swipes s WHERE s.recipe_id = r.id AND s.session_id IS NULL AND s.user_id = ?) ORDER BY liked_at DESC")
    out = []
    for r in conn.execute(sql, (*others, user_id)):
        d = row_to_card(r); d["liked_at"] = r["liked_at"]; out.append(d)
    return out


def my_likes(conn: sqlite3.Connection, user_id: int) -> list[dict]:
    sql = CARD_SQL + " JOIN swipes s ON s.recipe_id = r.id AND s.session_id IS NULL AND s.user_id = ? AND s.direction IN ('like','super') WHERE r.archived = 0 ORDER BY s.created_at DESC"
    return [row_to_card(r) for r in conn.execute(sql, (user_id,))]
