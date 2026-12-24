from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from .recipes import row_to_card

ENTRY_SQL = """
SELECT p.id, p.week_start, p.day, p.slot, p.recipe_id, p.label, p.servings, p.position, p.created_by, p.held,
       r.title, r.image_path, r.total_min, r.rating, r.servings AS recipe_servings, r.yield_text, r.updated_at
FROM meal_plan p LEFT JOIN recipes r ON r.id = p.recipe_id
"""


def _entry(row: sqlite3.Row) -> dict:
    d = dict(row)
    from .recipes import _v
    d["thumb"] = f"/images/{row['recipe_id']}/thumb.webp{_v(row)}" if row["image_path"] else None
    d.pop("image_path"); d.pop("updated_at", None)
    return d


def get_week(conn: sqlite3.Connection, monday: date) -> dict:
    rows = conn.execute(ENTRY_SQL + " WHERE p.week_start = ? ORDER BY p.day, p.slot, p.position, p.id", (monday.isoformat(),)).fetchall()
    days = [{"day": i, "date": (monday + timedelta(days=i)).isoformat(), "entries": []} for i in range(7)]
    for r in rows:
        days[r["day"]]["entries"].append(_entry(r))
    return {"week_start": monday.isoformat(), "prev": (monday - timedelta(days=7)).isoformat(), "next": (monday + timedelta(days=7)).isoformat(), "days": days}


def add_entry(conn: sqlite3.Connection, week_start: date, day: int, slot: str, recipe_id: int | None, label: str | None,
              servings: int | None, created_by: int | None) -> dict:
    if recipe_id is not None and servings is None:
        row = conn.execute("SELECT servings FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
        servings = row["servings"] if row else None
    pos = conn.execute("SELECT coalesce(max(position), -1) + 1 FROM meal_plan WHERE week_start = ? AND day = ? AND slot = ?", (week_start.isoformat(), day, slot)).fetchone()[0]
    cur = conn.execute(
        "INSERT INTO meal_plan (week_start, day, slot, recipe_id, label, servings, position, created_by) VALUES (?,?,?,?,?,?,?,?)",
        (week_start.isoformat(), day, slot, recipe_id, label, servings, pos, created_by),
    )
    return get_entry(conn, cur.lastrowid)


def get_entry(conn: sqlite3.Connection, entry_id: int) -> dict | None:
    row = conn.execute(ENTRY_SQL + " WHERE p.id = ?", (entry_id,)).fetchone()
    return _entry(row) if row else None


def update_entry(conn: sqlite3.Connection, entry_id: int, fields: dict) -> dict | None:
    allowed = {k: v for k, v in fields.items() if k in ("day", "slot", "servings", "label", "position", "week_start", "held")}
    if allowed:
        sets = ", ".join(f"{k} = ?" for k in allowed)
        conn.execute(f"UPDATE meal_plan SET {sets} WHERE id = ?", (*allowed.values(), entry_id))
    return get_entry(conn, entry_id)


def delete_entry(conn: sqlite3.Connection, entry_id: int) -> None:
    conn.execute("DELETE FROM meal_plan WHERE id = ?", (entry_id,))


def recipe_weeks(conn: sqlite3.Connection, recipe_id: int) -> list[str]:
    return [r["week_start"] for r in conn.execute("SELECT DISTINCT week_start FROM meal_plan WHERE recipe_id = ? ORDER BY week_start DESC LIMIT 5", (recipe_id,))]
