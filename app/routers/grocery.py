from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from .. import events
from ..deps import current_user, get_db
from ..services import grocery as svc
from ..services.weeks import parse_week

router = APIRouter(prefix="/api/grocery", tags=["grocery"])


@router.get("")
def get_list(week: str | None = None, conn: sqlite3.Connection = Depends(get_db)):
    return svc.get_list(conn, parse_week(week))


@router.post("/generate")
def generate(week: str | None = None, span: int | None = None, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Regenerate the list for the shopping window starting today (or Monday for another week).
    `span` = days per trip (1, 2, 3, or 0 for the rest of the week); when given it becomes the household default."""
    if span is not None:
        try:
            svc.set_shop_span(conn, span)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    try:
        data = svc.generate(conn, parse_week(week))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    events.publish("grocery_changed", {"week_start": data["week_start"], "by_user_id": user["id"]})
    return data


class ItemIn(BaseModel):
    week: str | None = None
    item: str
    qty: float | None = None
    unit: str | None = None
    section: str | None = None


@router.post("/items")
def add_item(body: ItemIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if not body.item.strip():
        raise HTTPException(400, "empty item")
    if body.section and body.section not in svc.SECTIONS:
        raise HTTPException(400, "unknown section")
    it = svc.add_manual(conn, parse_week(body.week), body.item, body.qty, body.unit, body.section)
    events.publish("grocery_changed", {"week_start": parse_week(body.week).isoformat(), "by_user_id": user["id"], "item_id": it["id"]})
    return it


class ItemPatch(BaseModel):
    checked: bool | None = None
    section: str | None = None
    item: str | None = None
    display: str | None = None


@router.patch("/items/{item_id}")
def patch_item(item_id: int, body: ItemPatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    fields = body.model_dump(exclude_none=True)
    if "checked" in fields:
        fields["checked"] = 1 if fields["checked"] else 0
    if "section" in fields and fields["section"] not in svc.SECTIONS:
        raise HTTPException(400, "unknown section")
    it = svc.update_item(conn, item_id, fields)
    if not it:
        raise HTTPException(404, "no such item")
    events.publish("grocery_item", {"item": it, "by_user_id": user["id"]})
    return it


@router.delete("/items/{item_id}")
def delete_item(item_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    conn.execute("DELETE FROM grocery_items WHERE id = ?", (item_id,))
    events.publish("grocery_changed", {"by_user_id": user["id"], "item_id": item_id})
    return {"ok": True}


@router.get("/export", response_class=PlainTextResponse)
def export(week: str | None = None, include_checked: bool = False, conn: sqlite3.Connection = Depends(get_db)):
    return svc.export_text(conn, parse_week(week), include_checked)


@router.get("/sections")
def get_sections(conn: sqlite3.Connection = Depends(get_db)):
    return svc.section_order(conn)


class SectionsIn(BaseModel):
    order: list[str]


@router.put("/sections")
def put_sections(body: SectionsIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    order = svc.set_section_order(conn, body.order)
    events.publish("grocery_changed", {"by_user_id": user["id"]})
    return order


@router.get("/pantry")
def pantry(conn: sqlite3.Connection = Depends(get_db)):
    return [dict(r) for r in conn.execute("SELECT id, item_pattern, active FROM pantry_staples ORDER BY item_pattern")]


class PantryIn(BaseModel):
    item: str


@router.post("/pantry")
def add_pantry(body: PantryIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    conn.execute("INSERT OR IGNORE INTO pantry_staples (item_pattern) VALUES (?)", (body.item.strip().lower(),))
    conn.execute("UPDATE pantry_staples SET active = 1 WHERE item_pattern = ?", (body.item.strip().lower(),))
    return dict(conn.execute("SELECT id, item_pattern, active FROM pantry_staples WHERE item_pattern = ?", (body.item.strip().lower(),)).fetchone())


@router.delete("/pantry/{staple_id}")
def del_pantry(staple_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    conn.execute("DELETE FROM pantry_staples WHERE id = ?", (staple_id,))
    return {"ok": True}
