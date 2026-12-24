"""Browse and pull recipes from the household this Forkr is linked to (see services.share)."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from .. import config, events
from ..deps import current_user, get_db
from ..services import share as svc

router = APIRouter(prefix="/api/upstream", tags=["upstream"])


@router.get("")
def status():
    """No network call: just what is configured. `sharing_with` lists who may read OUR recipes."""
    up = svc.upstream_config()
    return {"configured": up is not None, "name": up["name"] if up else None,
            "sharing_with": sorted(set(svc.share_config()["keys"].values())), "migration": config.MIGRATION}


@router.get("/recipes")
def browse(q: str | None = None, page: int = 1, per_page: int = 40, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    try:
        return svc.browse(conn, q, max(1, page), min(max(1, per_page), 100))
    except svc.UpstreamError as exc:
        raise HTTPException(503, str(exc))  # not 502: Cloudflare replaces an origin 502 with its own page


@router.get("/thumb/{upstream_id}")
def thumb(upstream_id: int):
    # No current_user: <img> requests can't carry the dev profile header. The Access gate still applies.
    try:
        body, ctype = svc.thumb(upstream_id)
    except svc.UpstreamError:
        raise HTTPException(404)
    return Response(body, media_type=ctype, headers={"Cache-Control": "private, max-age=604800"})


@router.post("/recipes/{upstream_id}/import")
def pull(upstream_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    try:
        res = svc.pull(conn, upstream_id, user["id"])
    except svc.UpstreamError as exc:
        raise HTTPException(503, str(exc))  # not 502: Cloudflare replaces an origin 502 with its own page
    if res["created"]:
        events.publish("import_done", {"recipe_id": res["recipe_id"], "by_user_id": user["id"]})
    return res
