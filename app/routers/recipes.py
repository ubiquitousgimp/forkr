from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel

from ..deps import current_user, get_db
from ..services import images, recipes as svc

router = APIRouter(prefix="/api/recipes", tags=["recipes"])
MAX_UPLOAD = 25 * 1024 * 1024


@router.get("")
def list_recipes(
    q: str | None = None,
    tags: str | None = Query(default=None, description="comma-separated tag names"),
    max_min: int | None = None,
    min_rating: float | None = None,
    sort: str = "rating",
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=40, ge=1, le=200),
    conn: sqlite3.Connection = Depends(get_db),
):
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
    return svc.search(conn, q=q, tags=tag_list, max_min=max_min, min_rating=min_rating, sort=sort, page=page, per_page=per_page)


@router.get("/lookup")
def lookup(url: str, conn: sqlite3.Connection = Depends(get_db)):
    """Is this source URL already imported? Matches NYT recipes by numeric id so renamed slugs still hit."""
    return svc.find_by_url(conn, url)


@router.get("/tags")
def list_tags(min_count: int = 1, conn: sqlite3.Connection = Depends(get_db)):
    return svc.all_tags(conn, min_count)


@router.get("/{recipe_id}")
def get_recipe(recipe_id: int, conn: sqlite3.Connection = Depends(get_db)):
    r = svc.get_recipe(conn, recipe_id)
    if r is None:
        raise HTTPException(404, "no such recipe")
    return r


@router.get("/{recipe_id}/pdf")
def recipe_pdf(recipe_id: int, servings: int | None = None, conn: sqlite3.Connection = Depends(get_db)):
    """Printable one-page card (photo, ingredients, method, notes). ?servings=N scales the ingredients."""
    from urllib.parse import quote
    from fastapi.responses import Response
    from ..services import pdf
    r = svc.get_recipe(conn, recipe_id)
    if r is None:
        raise HTTPException(404, "no such recipe")
    data = pdf.build(r, servings)
    name = pdf.filename(r["title"])
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=\"{name}\"; filename*=UTF-8''{quote(name)}"})


@router.post("/{recipe_id}/image")
def upload_image(recipe_id: int, file: UploadFile = File(...), user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Replace the photo with an uploaded file (camera roll on iPhone)."""
    if not conn.execute("SELECT 1 FROM recipes WHERE id = ?", (recipe_id,)).fetchone():
        raise HTTPException(404, "no such recipe")
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "image too large (25 MB max)")
    try:
        path = images.store_bytes(recipe_id, data)
    except Exception as exc:
        raise HTTPException(422, f"not a usable image: {exc}")
    svc.set_image(conn, recipe_id, path)
    conn.execute("UPDATE recipes SET image_source_url = NULL WHERE id = ?", (recipe_id,))
    return {"image": f"/images/{recipe_id}/card.webp?v={int(__import__('time').time())}"}


@router.delete("/{recipe_id}")
def delete_recipe(recipe_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if not conn.execute("SELECT 1 FROM recipes WHERE id = ?", (recipe_id,)).fetchone():
        raise HTTPException(404, "no such recipe")
    svc.delete_recipe(conn, recipe_id)
    return {"ok": True}


class ExtraIn(BaseModel):
    text: str


@router.post("/{recipe_id}/extras")
def add_extra(recipe_id: int, body: ExtraIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """'Also buy' item kept with the recipe and added to the grocery list whenever it is planned."""
    if not conn.execute("SELECT 1 FROM recipes WHERE id = ?", (recipe_id,)).fetchone():
        raise HTTPException(404, "no such recipe")
    if not body.text.strip():
        raise HTTPException(400, "empty item")
    return svc.add_extra(conn, recipe_id, body.text, user["id"])


@router.delete("/{recipe_id}/extras/{extra_id}")
def delete_extra(recipe_id: int, extra_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    svc.delete_extra(conn, recipe_id, extra_id)
    return {"ok": True}


class NoteIn(BaseModel):
    body: str


@router.post("/{recipe_id}/notes")
def add_note(recipe_id: int, note: NoteIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if not conn.execute("SELECT 1 FROM recipes WHERE id = ?", (recipe_id,)).fetchone():
        raise HTTPException(404, "no such recipe")
    cur = conn.execute("INSERT INTO recipe_notes (recipe_id, user_id, body) VALUES (?, ?, ?)", (recipe_id, user["id"], note.body.strip()))
    return dict(conn.execute("SELECT n.id, n.user_id, u.name AS user_name, n.body, n.created_at FROM recipe_notes n LEFT JOIN users u ON u.id = n.user_id WHERE n.id = ?", (cur.lastrowid,)).fetchone())


@router.delete("/{recipe_id}/notes/{note_id}")
def delete_note(recipe_id: int, note_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    conn.execute("DELETE FROM recipe_notes WHERE id = ? AND recipe_id = ?", (note_id, recipe_id))
    return {"ok": True}
