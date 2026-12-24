"""Recipe persistence: insert/update from the normalised shape, search, and read models."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..db import transaction
from . import ingredients as ingredient_svc


SORTS = {
    "rating": "r.rating DESC NULLS LAST, r.rating_count DESC",
    "time": "r.total_min ASC NULLS LAST",
    "added": "r.added_at DESC, r.id DESC",
    "title": "r.title COLLATE NOCASE ASC",
    "newest": "r.published_at DESC NULLS LAST",
}


def _tag_id(conn: sqlite3.Connection, name: str, kind: str) -> int:
    row = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO tags (name, kind) VALUES (?, ?)", (name, kind)).lastrowid


def reindex(conn: sqlite3.Connection, recipe_id: int) -> None:
    r = conn.execute("SELECT title, description, author FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if r is None:
        conn.execute("DELETE FROM recipe_search WHERE recipe_id = ?", (recipe_id,))
        return
    ings = " ".join(x["raw_text"] for x in conn.execute("SELECT raw_text FROM recipe_ingredients WHERE recipe_id = ? ORDER BY position", (recipe_id,)))
    tags = " ".join(x["name"] for x in conn.execute("SELECT t.name FROM tags t JOIN recipe_tags rt ON rt.tag_id = t.id WHERE rt.recipe_id = ?", (recipe_id,)))
    conn.execute("DELETE FROM recipe_search WHERE recipe_id = ?", (recipe_id,))
    conn.execute(
        "INSERT INTO recipe_search (recipe_id, title, description, author, ingredients, tags) VALUES (?, ?, ?, ?, ?, ?)",
        (recipe_id, r["title"], r["description"] or "", r["author"] or "", ings, tags),
    )


def reindex_all(conn: sqlite3.Connection) -> int:
    """Rebuild the FTS table from scratch (after migrations or manual SQL edits)."""
    conn.execute("DELETE FROM recipe_search")
    ids = [r["id"] for r in conn.execute("SELECT id FROM recipes")]
    for rid in ids:
        reindex(conn, rid)
    return len(ids)


def _write_children(conn: sqlite3.Connection, recipe_id: int, data: dict, parse: bool) -> None:
    conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id = ?", (recipe_id,))
    for pos, line in enumerate(data.get("ingredients") or []):
        if isinstance(line, dict):
            parsed = line
        else:
            parsed = ingredient_svc.parse_line(line) if parse else {"raw_text": line, "item": line.lower()}
        conn.execute(
            "INSERT INTO recipe_ingredients (recipe_id, position, raw_text, qty, qty_max, unit, item, size, prep, note, amounts_json, group_name) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (recipe_id, pos, parsed.get("raw_text") or line, parsed.get("qty"), parsed.get("qty_max"), parsed.get("unit"),
             parsed.get("item"), parsed.get("size"), parsed.get("prep"), parsed.get("note"), parsed.get("amounts_json"), parsed.get("group_name")),
        )
    conn.execute("DELETE FROM recipe_tags WHERE recipe_id = ?", (recipe_id,))
    tags = list(data.get("tags") or [])
    for name, kind in tags:
        conn.execute("INSERT OR IGNORE INTO recipe_tags (recipe_id, tag_id) VALUES (?, ?)", (recipe_id, _tag_id(conn, name, kind)))
    reindex(conn, recipe_id)


_COLUMNS = ("source_url", "source_site", "title", "description", "author", "image_source_url", "prep_min", "cook_min",
            "total_min", "yield_text", "servings", "rating", "rating_count", "cuisine", "published_at")


def _safe_links(data: dict) -> dict:
    """Every way a recipe gets saved passes through here: keep only real web addresses in the link fields."""
    from .normalize import web_url
    out = dict(data)
    for col in ("source_url", "image_source_url"):
        if col in out:
            out[col] = web_url(out[col])
    if "source_url" in out and out["source_url"] is None:
        out["source_site"] = None
    return out


def insert_recipe(conn: sqlite3.Connection, data: dict, added_by: int | None = None, parse_ingredients: bool = True) -> int:
    """Insert a normalised recipe (see services.normalize). Returns the new id. Does not touch images."""
    data = _safe_links(data)
    with transaction(conn):
        cur = conn.execute(
            f"INSERT INTO recipes ({', '.join(_COLUMNS)}, nutrition_json, instructions_json, added_by, needs_review) VALUES ({', '.join('?' * len(_COLUMNS))}, ?, ?, ?, ?)",
            tuple(data.get(c) for c in _COLUMNS) + (
                json.dumps(data["nutrition"]) if data.get("nutrition") else None,
                json.dumps(data.get("instructions") or []),
                added_by,
                1 if data.get("needs_review") else 0,
            ),
        )
        recipe_id = cur.lastrowid
        _write_children(conn, recipe_id, data, parse_ingredients)
    return recipe_id


def update_recipe(conn: sqlite3.Connection, recipe_id: int, data: dict, parse_ingredients: bool = True) -> None:
    """Replace the editable fields of a recipe with those present in `data` (partial update)."""
    data = _safe_links(data)
    with transaction(conn):
        cols = [c for c in _COLUMNS if c in data]
        sets = [f"{c} = ?" for c in cols]
        vals: list[Any] = [data[c] for c in cols]
        if "nutrition" in data:
            sets.append("nutrition_json = ?"); vals.append(json.dumps(data["nutrition"]) if data["nutrition"] else None)
        if "instructions" in data:
            sets.append("instructions_json = ?"); vals.append(json.dumps(data["instructions"] or []))
        if "needs_review" in data:
            sets.append("needs_review = ?"); vals.append(1 if data["needs_review"] else 0)
        if "archived" in data:
            sets.append("archived = ?"); vals.append(1 if data["archived"] else 0)
        sets.append("updated_at = datetime('now')")
        conn.execute(f"UPDATE recipes SET {', '.join(sets)} WHERE id = ?", (*vals, recipe_id))
        if "ingredients" in data or "tags" in data:
            current = get_recipe(conn, recipe_id)
            merged = {"ingredients": data.get("ingredients", [i["raw_text"] for i in current["ingredients"]]),
                      "tags": data.get("tags", [(t["name"], t["kind"]) for t in current["tags"]])}
            _write_children(conn, recipe_id, merged, parse_ingredients)
        else:
            reindex(conn, recipe_id)


def set_image(conn: sqlite3.Connection, recipe_id: int, image_path: str | None) -> None:
    conn.execute("UPDATE recipes SET image_path = ?, updated_at = datetime('now') WHERE id = ?", (image_path, recipe_id))


def _v(r) -> str:
    """Cache-buster from updated_at so a replaced photo shows up everywhere immediately."""
    try:
        return "?v=" + "".join(ch for ch in (r["updated_at"] or "") if ch.isdigit())[:14]
    except (IndexError, KeyError):
        return ""


def row_to_card(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["image"] = f"/images/{r['id']}/card.webp{_v(r)}" if r["image_path"] else None
    d["thumb"] = f"/images/{r['id']}/thumb.webp{_v(r)}" if r["image_path"] else None
    d.pop("image_path", None)
    if "tags" in d and isinstance(d["tags"], str):
        d["tags"] = [t for t in d["tags"].split("\x1f") if t]
    return d


CARD_SQL = """
SELECT r.id, r.title, r.author, r.image_path, r.total_min, r.rating, r.rating_count, r.servings, r.yield_text,
       r.source_site, r.needs_review, r.added_at, r.updated_at, r.cuisine,
       (SELECT group_concat(t.name, char(31)) FROM (SELECT t.name FROM tags t JOIN recipe_tags rt ON rt.tag_id = t.id WHERE rt.recipe_id = r.id ORDER BY t.kind, t.name) t) AS tags
FROM recipes r
"""


def _filters(q: str | None, tags: list[str], max_min: int | None, min_rating: float | None, include_archived: bool = False):
    where = [] if include_archived else ["r.archived = 0"]
    params: list[Any] = []
    if q and fts_query(q):
        where.append("r.id IN (SELECT recipe_id FROM recipe_search WHERE recipe_search MATCH ?)")
        params.append(fts_query(q))
    for tag in tags:
        where.append("r.id IN (SELECT rt.recipe_id FROM recipe_tags rt JOIN tags t ON t.id = rt.tag_id WHERE t.name = ?)")
        params.append(tag.lower())
    if max_min:
        where.append("r.total_min IS NOT NULL AND r.total_min <= ?")
        params.append(max_min)
    if min_rating:
        where.append("r.rating >= ?")
        params.append(min_rating)
    return where, params


def fts_query(q: str) -> str:
    """Turn free text into a safe prefix-match FTS5 query: each word -> "word"*."""
    words = [w.replace('"', "") for w in q.split()]
    return " ".join(f'"{w}"*' for w in words if w)


def search(conn: sqlite3.Connection, q: str | None = None, tags: list[str] | None = None, max_min: int | None = None,
           min_rating: float | None = None, sort: str = "rating", page: int = 1, per_page: int = 40, include_archived: bool = False) -> dict:
    where, params = _filters(q, tags or [], max_min, min_rating, include_archived)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT count(*) FROM recipes r {where_sql}", params).fetchone()[0]
    order = SORTS.get(sort, SORTS["rating"])
    if q:
        # Exact tag / title hits (household nicknames like "spa chicken salad") rank above prefix matches
        # ("spa" → spaghetti, spinach). Ties fall through to the chosen sort.
        needle = q.strip().lower()
        order = (
            "(CASE WHEN r.id IN (SELECT rt.recipe_id FROM recipe_tags rt JOIN tags t ON t.id = rt.tag_id WHERE t.name = ?) THEN 0 "
            "WHEN lower(r.title) = ? THEN 0 WHEN lower(r.title) LIKE ? THEN 1 "
            "WHEN r.id IN (SELECT rt.recipe_id FROM recipe_tags rt JOIN tags t ON t.id = rt.tag_id WHERE t.name LIKE ?) THEN 2 ELSE 3 END), "
            + order
        )
        params = [*params, needle, needle, f"%{needle}%", f"%{needle}%"]
    rows = conn.execute(
        f"{CARD_SQL} {where_sql} ORDER BY {order} LIMIT ? OFFSET ?", (*params, per_page, (page - 1) * per_page)
    ).fetchall()
    return {"total": total, "page": page, "per_page": per_page, "items": [row_to_card(r) for r in rows]}


def get_recipe(conn: sqlite3.Connection, recipe_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if r is None:
        return None
    d = dict(r)
    d["image"] = f"/images/{r['id']}/card.webp{_v(r)}" if r["image_path"] else None
    d["thumb"] = f"/images/{r['id']}/thumb.webp{_v(r)}" if r["image_path"] else None
    d["nutrition"] = json.loads(r["nutrition_json"]) if r["nutrition_json"] else None
    d["instructions"] = json.loads(r["instructions_json"] or "[]")
    d.pop("nutrition_json"); d.pop("instructions_json"); d.pop("image_path")
    d["ingredients"] = [dict(x) | {"amounts": json.loads(x["amounts_json"]) if x["amounts_json"] else []}
                        for x in conn.execute("SELECT id, position, raw_text, qty, qty_max, unit, item, size, prep, note, amounts_json, group_name FROM recipe_ingredients WHERE recipe_id = ? ORDER BY position", (recipe_id,))]
    for ing in d["ingredients"]:
        ing.pop("amounts_json")
    d["tags"] = [dict(x) for x in conn.execute("SELECT t.id, t.name, t.kind FROM tags t JOIN recipe_tags rt ON rt.tag_id = t.id WHERE rt.recipe_id = ? ORDER BY t.kind, t.name", (recipe_id,))]
    d["fans"] = [x["name"] for x in conn.execute(
        "SELECT u.name FROM swipes s JOIN users u ON u.id = s.user_id WHERE s.recipe_id = ? AND s.session_id IS NULL AND s.direction IN ('like','super') AND u.is_household = 0 ORDER BY u.name", (recipe_id,))]
    d["extras"] = list_extras(conn, recipe_id)
    d["notes"] = [dict(x) for x in conn.execute("SELECT n.id, n.user_id, u.name AS user_name, n.body, n.created_at FROM recipe_notes n LEFT JOIN users u ON u.id = n.user_id WHERE n.recipe_id = ? ORDER BY n.created_at", (recipe_id,))]
    return d


def find_by_url(conn: sqlite3.Connection, url: str) -> dict | None:
    """Is this source URL already in the library? NYT recipes match by numeric id, so renamed slugs still hit."""
    import re
    url = url.strip().split("?")[0].split("#")[0].rstrip("/")
    row = conn.execute("SELECT id, title FROM recipes WHERE source_url = ? OR source_url = ?", (url, url + "/")).fetchone()
    if not row:
        m = re.search(r"cooking\.nytimes\.com/recipes/(\d+)", url)
        if m:
            row = conn.execute("SELECT id, title FROM recipes WHERE source_url LIKE ?", (f"%cooking.nytimes.com/recipes/{m.group(1)}-%",)).fetchone() \
                or conn.execute("SELECT id, title FROM recipes WHERE source_url LIKE ?", (f"%cooking.nytimes.com/recipes/{m.group(1)}",)).fetchone()
    return {"id": row["id"], "title": row["title"]} if row else None


def delete_recipe(conn: sqlite3.Connection, recipe_id: int) -> None:
    from . import images
    with transaction(conn):
        title = conn.execute("SELECT title FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
        if title:
            conn.execute("UPDATE meal_plan SET label = ? WHERE recipe_id = ? AND label IS NULL", (title["title"] + " (deleted)", recipe_id))
        conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        conn.execute("DELETE FROM recipe_search WHERE recipe_id = ?", (recipe_id,))
    images.remove(recipe_id)


def all_tags(conn: sqlite3.Connection, min_count: int = 1) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT t.id, t.name, t.kind, count(rt.recipe_id) AS count FROM tags t LEFT JOIN recipe_tags rt ON rt.tag_id = t.id "
        "JOIN recipes r ON r.id = rt.recipe_id AND r.archived = 0 GROUP BY t.id HAVING count >= ? ORDER BY count DESC, t.name", (min_count,))]


def list_extras(conn: sqlite3.Connection, recipe_id: int) -> list[dict]:
    out = []
    for x in conn.execute("SELECT e.id, e.raw_text, e.qty, e.qty_max, e.unit, e.item, e.size, e.prep, e.note, e.amounts_json, e.added_by, u.name AS added_by_name, e.created_at "
                          "FROM recipe_extras e LEFT JOIN users u ON u.id = e.added_by WHERE e.recipe_id = ? ORDER BY e.id", (recipe_id,)):
        d = dict(x); d["amounts"] = json.loads(x["amounts_json"]) if x["amounts_json"] else []; d.pop("amounts_json"); out.append(d)
    return out


def add_extra(conn: sqlite3.Connection, recipe_id: int, text: str, user_id: int | None) -> dict:
    from .normalize import normalize_fractions
    text = normalize_fractions(" ".join(text.split()))
    parsed = ingredient_svc.parse_line(text)
    cur = conn.execute(
        "INSERT INTO recipe_extras (recipe_id, raw_text, qty, qty_max, unit, item, size, prep, note, amounts_json, added_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (recipe_id, text, parsed.get("qty"), parsed.get("qty_max"), parsed.get("unit"), parsed.get("item"), parsed.get("size"), parsed.get("prep"), parsed.get("note"), parsed.get("amounts_json"), user_id),
    )
    return next(e for e in list_extras(conn, recipe_id) if e["id"] == cur.lastrowid)


def delete_extra(conn: sqlite3.Connection, recipe_id: int, extra_id: int) -> None:
    conn.execute("DELETE FROM recipe_extras WHERE id = ? AND recipe_id = ?", (extra_id, recipe_id))
