"""Read-only recipe export for a linked household's Forkr. Guarded by a share key (see auth.AccessGate),
never by a login: nothing here returns notes, likes, the plan or the grocery list."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from .. import config
from ..deps import get_db
from ..services import share as svc

router = APIRouter(prefix="/api/share", tags=["share"])


@router.get("/info")
def info(conn: sqlite3.Connection = Depends(get_db)):
    return {"name": config.INSTANCE_NAME, "recipes": svc.export_list(conn, per_page=1)["total"]}


@router.get("/recipes")
def list_recipes(q: str | None = None, page: int = 1, per_page: int = 40, conn: sqlite3.Connection = Depends(get_db)):
    return svc.export_list(conn, q, max(1, page), min(max(1, per_page), 100))


@router.get("/recipes/{recipe_id}")
def get_recipe(recipe_id: int, conn: sqlite3.Connection = Depends(get_db)):
    r = svc.export_recipe(conn, recipe_id)
    if r is None:
        raise HTTPException(404, "not shared")
    return r


@router.get("/images/{recipe_id}/{kind}")
def image(recipe_id: int, kind: str, conn: sqlite3.Connection = Depends(get_db)):
    if kind not in ("thumb", "card", "best") or svc.export_recipe(conn, recipe_id) is None:
        raise HTTPException(404, "not shared")
    path = svc.image_file(recipe_id, kind)
    if path is None:
        raise HTTPException(404, "no photo")
    return FileResponse(path)
