from __future__ import annotations

import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import events
from ..deps import current_user, get_db
from ..services import plan as svc
from ..services.weeks import parse_week

router = APIRouter(prefix="/api/plan", tags=["plan"])


@router.get("")
def get_plan(week: str | None = None, conn: sqlite3.Connection = Depends(get_db)):
    return svc.get_week(conn, parse_week(week))


class EntryIn(BaseModel):
    week_start: str
    day: int
    slot: str = "dinner"
    recipe_id: int | None = None
    label: str | None = None
    servings: int | None = None


@router.put("/entries")
def add_entry(body: EntryIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if body.recipe_id is None and not body.label:
        raise HTTPException(400, "need a recipe_id or a label")
    if body.slot not in ("breakfast", "lunch", "dinner") or not 0 <= body.day <= 6:
        raise HTTPException(400, "bad slot/day")
    e = svc.add_entry(conn, parse_week(body.week_start), body.day, body.slot, body.recipe_id, body.label, body.servings, user["id"])
    events.publish("plan_changed", {"week_start": e["week_start"], "by_user_id": user["id"]})
    return e


class EntryPatch(BaseModel):
    held: bool | None = None
    day: int | None = None
    slot: str | None = None
    servings: int | None = None
    label: str | None = None
    week_start: str | None = None


@router.patch("/entries/{entry_id}")
def patch_entry(entry_id: int, body: EntryPatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    fields = body.model_dump(exclude_none=True)
    if "held" in fields:
        fields["held"] = 1 if fields["held"] else 0
    if "week_start" in fields:
        fields["week_start"] = parse_week(fields["week_start"]).isoformat()
    e = svc.update_entry(conn, entry_id, fields)
    if not e:
        raise HTTPException(404, "no such entry")
    events.publish("plan_changed", {"week_start": e["week_start"], "by_user_id": user["id"]})
    return e


@router.delete("/entries/{entry_id}")
def delete_entry(entry_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    e = svc.get_entry(conn, entry_id)
    if not e:
        raise HTTPException(404, "no such entry")
    svc.delete_entry(conn, entry_id)
    events.publish("plan_changed", {"week_start": e["week_start"], "by_user_id": user["id"]})
    return {"ok": True}


SLOTS = ("breakfast", "lunch", "dinner")


@router.get("/slots")
def get_slots(conn: sqlite3.Connection = Depends(get_db)):
    import json
    row = conn.execute("SELECT value FROM settings WHERE key = 'slots'").fetchone()
    try:
        saved = [x for x in json.loads(row["value"]) if x in SLOTS] if row else []
    except (ValueError, TypeError):
        saved = []
    return [x for x in SLOTS if x in saved] or ["dinner"]


class SlotsIn(BaseModel):
    slots: list[str]


@router.put("/slots")
def put_slots(body: SlotsIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    import json
    slots = [x for x in SLOTS if x in body.slots] or ["dinner"]
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('slots', ?)", (json.dumps(slots),))
    events.publish("plan_changed", {"week_start": None, "by_user_id": user["id"], "slots": slots})
    return slots


@router.get("/today")
def today(conn: sqlite3.Connection = Depends(get_db)):
    """Tonight's dinner (for a kitchen dashboard / Home Assistant later)."""
    from ..services.weeks import today as _today
    d = _today()
    week = svc.get_week(conn, parse_week(d.isoformat()))
    return {"date": d.isoformat(), "entries": week["days"][d.weekday()]["entries"]}
