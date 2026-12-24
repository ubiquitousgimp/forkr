from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .. import events
from ..deps import current_user, get_db
from ..services import swipes as svc

router = APIRouter(prefix="/api", tags=["swipes"])


@router.get("/deck")
def get_deck(
    q: str | None = None, tags: str | None = None, max_min: int | None = None, min_rating: float | None = None,
    order: str = "smart", only_partner: bool = False, limit: int = Query(default=10, ge=1, le=50),
    user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db),
):
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
    cards = svc.deck(conn, user["id"], limit=limit, q=q, tags=tag_list, max_min=max_min, min_rating=min_rating, order=order, only_partner=only_partner)
    return {"items": cards, "remaining": svc.deck_remaining(conn, user["id"]), "pending": len(svc.pending(conn, user["id"]))}


class SwipeIn(BaseModel):
    recipe_id: int
    direction: str


@router.post("/swipes")
def post_swipe(body: SwipeIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if body.direction not in ("like", "pass", "super"):
        raise HTTPException(400, "direction must be like, pass or super")
    r = conn.execute("SELECT id, title FROM recipes WHERE id = ?", (body.recipe_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such recipe")
    res = svc.swipe(conn, user["id"], body.recipe_id, body.direction)
    if res["new_match"]:
        events.publish("match", {"recipe_id": r["id"], "title": r["title"], "by_user_id": user["id"], "by_name": user["name"]})
    elif body.direction in svc.LIKE:
        events.publish("like", {"recipe_id": r["id"], "title": r["title"], "by_user_id": user["id"], "by_name": user["name"]})
    return res


@router.delete("/swipes/last")
def undo(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    res = svc.undo_last(conn, user["id"])
    if res is None:
        raise HTTPException(404, "nothing to undo")
    return res


@router.delete("/swipes/{recipe_id}")
def unswipe(recipe_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Remove my swipe on a recipe (un-like): it returns to my deck and to the partner's pending list."""
    r = conn.execute("SELECT id, title FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not r:
        raise HTTPException(404, "no such recipe")
    res = svc.unswipe(conn, user["id"], recipe_id)
    if res["removed"]:
        events.publish("like", {"recipe_id": r["id"], "title": r["title"], "by_user_id": user["id"], "by_name": user["name"], "removed": True})
    return res


@router.get("/swipes/mine/{recipe_id}")
def mine(recipe_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return svc.mine(conn, user["id"], recipe_id)


@router.get("/swipes/likes")
def likes(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return svc.my_likes(conn, user["id"])


@router.get("/matches")
def get_matches(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return svc.matches(conn, user["id"])


@router.get("/matches/pending")
def get_pending(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return svc.pending(conn, user["id"])
