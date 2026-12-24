from __future__ import annotations

import logging
import sqlite3
import threading

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import events
from ..deps import current_user, get_db
from ..services import images, recipes
from ..services.scrape import ScrapeError, scrape_url

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/import", tags=["import"])


class UrlIn(BaseModel):
    url: str


@router.post("/url")
def preview(body: UrlIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    url = body.url.strip()
    if not url:
        raise HTTPException(400, "empty url")
    try:
        data, warnings = scrape_url(url)
    except ScrapeError as exc:
        raise HTTPException(422, str(exc))
    except Exception as exc:
        log.exception("import failed for %s", url)
        raise HTTPException(500, f"import failed: {exc.__class__.__name__}")
    existing = None
    for candidate in {data.get("source_url"), url}:
        if candidate:
            row = conn.execute("SELECT id, title FROM recipes WHERE source_url = ?", (candidate,)).fetchone()
            if row:
                existing = {"id": row["id"], "title": row["title"]}
                break
    return {"recipe": data, "warnings": warnings, "existing": existing}


class RecipeIn(BaseModel):
    """Editable recipe payload (preview -> confirm, manual create, and edit)."""
    title: str
    description: str | None = None
    author: str | None = None
    source_url: str | None = None
    image_source_url: str | None = None
    prep_min: int | None = None
    cook_min: int | None = None
    total_min: int | None = None
    yield_text: str | None = None
    servings: int | None = None
    rating: float | None = None
    rating_count: int | None = None
    nutrition: dict | None = None
    instructions: list[dict] = []
    ingredients: list[str] = []
    tags: list[str] = []
    cuisine: str | None = None
    published_at: str | None = None


class ConfirmIn(BaseModel):
    recipe: RecipeIn
    update_id: int | None = None
    download_image: bool = True


def _to_data(r: RecipeIn) -> dict:
    from ..services.normalize import site_from_url, web_url
    d = r.model_dump()
    d["title"] = d["title"].strip() or "Untitled recipe"
    d["source_url"] = web_url(d["source_url"], typed=True)
    d["source_site"] = site_from_url(d["source_url"])
    d["ingredients"] = [i.strip() for i in d["ingredients"] if i and i.strip()]
    d["instructions"] = [{"heading": (s.get("heading") or None), "text": s.get("text", "").strip()} for s in d["instructions"] if s.get("text", "").strip()]
    seen: set[str] = set()
    tags = []
    for t in d["tags"]:
        t = t.strip().lower()
        if t and t not in seen:
            seen.add(t); tags.append((t, "user"))
    d["tags"] = tags
    d["needs_review"] = not d["ingredients"] or not d["instructions"]
    return d


def _fetch_image(conn: sqlite3.Connection, recipe_id: int, url: str | None) -> str | None:
    if not url:
        return None
    try:
        path = images.fetch_and_store(recipe_id, url)
        recipes.set_image(conn, recipe_id, path)
        return None
    except Exception as exc:
        log.warning("image download failed for #%s: %s", recipe_id, exc)
        conn.execute("UPDATE recipes SET needs_review = 1 WHERE id = ?", (recipe_id,))
        return "photo could not be downloaded; add one manually"   # the cause stays in the server log


@router.post("/confirm")
def confirm(body: ConfirmIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    data = _to_data(body.recipe)
    warnings: list[str] = []
    if body.update_id:
        current = recipes.get_recipe(conn, body.update_id)
        if not current:
            raise HTTPException(404, "no such recipe to update")
        recipes.update_recipe(conn, body.update_id, data)
        recipe_id = body.update_id
        if body.download_image and data.get("image_source_url") and data["image_source_url"] != current.get("image_source_url"):
            w = _fetch_image(conn, recipe_id, data["image_source_url"])
            if w: warnings.append(w)
    else:
        if data["source_url"]:
            dup = conn.execute("SELECT id FROM recipes WHERE source_url = ?", (data["source_url"],)).fetchone()
            if dup:
                raise HTTPException(409, f"already imported as recipe {dup['id']}; choose 'update existing'")
        recipe_id = recipes.insert_recipe(conn, data, added_by=user["id"])
        if body.download_image:
            w = _fetch_image(conn, recipe_id, data.get("image_source_url"))
            if w: warnings.append(w)
    events.publish("import_done", {"recipe_id": recipe_id, "by_user_id": user["id"]})
    return {"recipe": recipes.get_recipe(conn, recipe_id), "warnings": warnings}


# One-call import for lists of links (the Add page's "Paste several links", and agents working through a
# saved-recipes list). At most two run at once so a runaway loop can't starve the app's worker threads.
_quick_slots = threading.BoundedSemaphore(2)


class QuickIn(BaseModel):
    url: str
    tags: list[str] = []


@router.post("/quick")
def quick(body: QuickIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Fetch a recipe page and save it in one step. Returns status "added" | "exists" | "failed" (never
    raises for a bad page, so a batch keeps going). Safe to repeat: known URLs come back as "exists"."""
    url = body.url.strip()
    if not url:
        raise HTTPException(400, "empty url")
    hit = recipes.find_by_url(conn, url)
    if hit:
        return {"status": "exists", "recipe_id": hit["id"], "title": hit["title"], "warnings": []}
    if not _quick_slots.acquire(timeout=20):
        raise HTTPException(429, "two imports are already running; send them one at a time")
    try:
        try:
            data, warnings = scrape_url(url)
        except ScrapeError as exc:
            return {"status": "failed", "recipe_id": None, "title": None, "warnings": [str(exc)]}
        except Exception as exc:
            log.exception("quick import failed for %s", url)
            return {"status": "failed", "recipe_id": None, "title": None, "warnings": [f"import failed: {exc.__class__.__name__}"]}
        hit = recipes.find_by_url(conn, data.get("source_url") or url)   # the page may redirect to a URL we already have
        if hit:
            return {"status": "exists", "recipe_id": hit["id"], "title": hit["title"], "warnings": []}
        seen = {name for name, _ in data.get("tags") or []}
        data["tags"] = list(data.get("tags") or []) + [(t.strip().lower(), "user") for t in body.tags if t.strip() and t.strip().lower() not in seen]
        recipe_id = recipes.insert_recipe(conn, data, added_by=user["id"])
        w = _fetch_image(conn, recipe_id, data.get("image_source_url"))
        if w:
            warnings.append(w)
    finally:
        _quick_slots.release()
    events.publish("import_done", {"recipe_id": recipe_id, "by_user_id": user["id"]})
    return {"status": "added", "recipe_id": recipe_id, "title": data.get("title"), "warnings": warnings}
