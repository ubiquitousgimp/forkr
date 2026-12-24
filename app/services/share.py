"""Sharing recipes between two Forkr instances (two households, two databases).

Source side ("we share"): `data/share.json` = {"keys": {"<secret>": "<label>"}, "exclude_tags": [...]}.
A caller presenting one of the keys in X-Forkr-Share-Key may read recipes (never notes, likes, the plan
or the grocery list) through /api/share/*.

Pulling side ("we pull"): `data/upstream.json` = {"name": "...", "url": "http://forkr:8000", "key": "<secret>"}.
/api/upstream/* browses the other library and copies chosen recipes, photo included, into this one.

Both files live in the data directory (never in git) and are re-read when they change.
"""
from __future__ import annotations

import hmac
import json
import sqlite3
from pathlib import Path

import httpx

from .. import config
from . import images, recipes

_cache: dict[str, tuple[float, dict | None]] = {}
_client: dict = {"key": None, "client": None}


def _load(path: Path) -> dict | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    hit = _cache.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = None
    _cache[str(path)] = (mtime, data if isinstance(data, dict) else None)
    return _cache[str(path)][1]


# ---------------------------------------------------------------- source side

def share_config() -> dict:
    cfg = _load(config.DATA_DIR / "share.json") or {}
    return {"keys": cfg.get("keys") or {}, "exclude_tags": [t.lower() for t in cfg.get("exclude_tags") or []]}


def check_key(presented: str | None) -> str | None:
    """Label of the household this key belongs to, or None."""
    if not presented:
        return None
    for key, label in share_config()["keys"].items():
        if hmac.compare_digest(key.encode(), presented.encode()):
            return str(label)
    return None


def _excluded_sql(exclude: list[str]) -> tuple[str, list[str]]:
    if not exclude:
        return "", []
    marks = ",".join("?" * len(exclude))
    return f" AND r.id NOT IN (SELECT rt.recipe_id FROM recipe_tags rt JOIN tags t ON t.id = rt.tag_id WHERE t.name IN ({marks}))", list(exclude)


def export_list(conn: sqlite3.Connection, q: str | None = None, page: int = 1, per_page: int = 40) -> dict:
    where, params = recipes._filters(q, [], None, None)
    ex_sql, ex_params = _excluded_sql(share_config()["exclude_tags"])
    where_sql = "WHERE " + " AND ".join(where) + ex_sql
    params = [*params, *ex_params]
    total = conn.execute(f"SELECT count(*) FROM recipes r {where_sql}", params).fetchone()[0]
    rows = conn.execute(
        "SELECT r.id, r.title, r.author, r.total_min, r.rating, r.source_url, r.source_site, r.updated_at, r.image_path IS NOT NULL AS has_image, "
        "(SELECT group_concat(t.name, char(31)) FROM tags t JOIN recipe_tags rt ON rt.tag_id = t.id WHERE rt.recipe_id = r.id) AS tags "
        f"FROM recipes r {where_sql} ORDER BY r.rating DESC NULLS LAST, r.rating_count DESC, r.id LIMIT ? OFFSET ?",
        (*params, per_page, (page - 1) * per_page)).fetchall()
    items = [dict(r) | {"tags": (r["tags"] or "").split(chr(31)) if r["tags"] else [], "has_image": bool(r["has_image"])} for r in rows]
    return {"total": total, "page": page, "per_page": per_page, "items": items}


def export_recipe(conn: sqlite3.Connection, recipe_id: int) -> dict | None:
    r = recipes.get_recipe(conn, recipe_id)
    if r is None or r.get("archived"):
        return None
    exclude = set(share_config()["exclude_tags"])
    if exclude & {t["name"] for t in r["tags"]}:
        return None
    out = {c: r.get(c) for c in recipes._COLUMNS}
    out.update(
        id=r["id"], nutrition=r["nutrition"], instructions=r["instructions"], updated_at=r["updated_at"], has_image=bool(r["image"]),
        # Parsed ingredient rows travel as-is so the receiving side neither re-parses nor loses hand fixes.
        ingredients=[{k: i.get(k) for k in ("raw_text", "qty", "qty_max", "unit", "item", "size", "prep", "note", "group_name")}
                     | {"amounts_json": json.dumps(i["amounts"]) if i.get("amounts") else None} for i in r["ingredients"]],
        tags=[[t["name"], t["kind"]] for t in r["tags"]],
        extras=[x["raw_text"] for x in r["extras"]],
    )
    return out


def image_file(recipe_id: int, kind: str) -> Path | None:
    d = images.recipe_dir(recipe_id)
    if kind == "thumb":
        p = d / "thumb.webp"
        return p if p.is_file() else None
    if kind == "best":  # the original when it is a sane size, so the copy isn't a re-encode of a re-encode
        for p in sorted(d.glob("original.*")):
            if p.is_file() and p.stat().st_size <= 8 * 1024 * 1024:
                return p
    p = d / "card.webp"
    return p if p.is_file() else None


# --------------------------------------------------------------- pulling side

class UpstreamError(Exception):
    pass


def upstream_config() -> dict | None:
    cfg = _load(config.DATA_DIR / "upstream.json")
    if not cfg or not cfg.get("url") or not cfg.get("key"):
        return None
    return {"name": cfg.get("name") or "the other household", "url": str(cfg["url"]).rstrip("/"), "key": str(cfg["key"])}


def client() -> httpx.Client:
    cfg = upstream_config()
    if cfg is None:
        raise UpstreamError(f"no other household is linked to this {config.APP_NAME}")
    ident = (cfg["url"], cfg["key"])
    if _client["key"] != ident:
        _client.update(key=ident, client=httpx.Client(base_url=cfg["url"], headers={"X-Forkr-Share-Key": cfg["key"]}, timeout=httpx.Timeout(20, connect=5)))
    return _client["client"]


def _get(path: str, **params) -> httpx.Response:
    name = (upstream_config() or {}).get("name", "the other household")
    try:
        resp = client().get(path, params={k: v for k, v in params.items() if v not in (None, "")})
    except httpx.HTTPError as exc:
        raise UpstreamError(f"Can't reach {name}'s Forkr right now ({exc.__class__.__name__})")
    if resp.status_code == 404:
        raise UpstreamError("That recipe is no longer shared")
    if resp.status_code >= 400:
        raise UpstreamError(f"{name}'s Forkr answered {resp.status_code}")
    return resp


def already_here(conn: sqlite3.Connection, upstream_id: int, source_url: str | None) -> int | None:
    row = conn.execute("SELECT id FROM recipes WHERE origin = ?", (f"upstream:{upstream_id}",)).fetchone()
    if row is None and source_url:
        row = conn.execute("SELECT id FROM recipes WHERE source_url = ?", (source_url,)).fetchone()
    return row["id"] if row else None


def browse(conn: sqlite3.Connection, q: str | None, page: int, per_page: int) -> dict:
    data = _get("/api/share/recipes", q=q, page=page, per_page=per_page).json()
    for it in data["items"]:
        it["local_id"] = already_here(conn, it["id"], it.get("source_url"))
    return data


def thumb(upstream_id: int) -> tuple[bytes, str]:
    resp = _get(f"/api/share/images/{upstream_id}/thumb")
    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
    # Served from this app's own address, so it must only ever be a picture, whatever the other server says.
    return resp.content, ctype if ctype in ("image/webp", "image/jpeg", "image/png", "image/gif", "image/avif") else "image/webp"


def pull(conn: sqlite3.Connection, upstream_id: int, user_id: int | None) -> dict:
    """Copy one recipe (and its photo) from the linked household into this library. Idempotent."""
    data = _get(f"/api/share/recipes/{upstream_id}").json()
    existing = already_here(conn, upstream_id, data.get("source_url"))
    if existing:
        conn.execute("UPDATE recipes SET origin = coalesce(origin, ?) WHERE id = ?", (f"upstream:{upstream_id}", existing))
        return {"recipe_id": existing, "created": False}
    data["tags"] = [tuple(t) for t in data.get("tags") or []]
    data["needs_review"] = not data.get("ingredients") or not data.get("instructions")
    recipe_id = recipes.insert_recipe(conn, data, added_by=user_id, parse_ingredients=False)
    conn.execute("UPDATE recipes SET origin = ? WHERE id = ?", (f"upstream:{upstream_id}", recipe_id))
    for text in data.get("extras") or []:
        recipes.add_extra(conn, recipe_id, text, user_id)
    warning = None
    if data.get("has_image"):
        try:
            img = _get(f"/api/share/images/{upstream_id}/best").content
            recipes.set_image(conn, recipe_id, images.store_bytes(recipe_id, img))
        except Exception as exc:  # the recipe is still worth having without its photo
            warning = f"photo could not be copied ({exc.__class__.__name__})"
    return {"recipe_id": recipe_id, "created": True, "warning": warning}
