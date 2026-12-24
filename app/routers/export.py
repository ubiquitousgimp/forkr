"""Downloads behind Settings → "Run Forkr on your own server" (only when FORKR_MIGRATION=1)."""
from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from .. import config
from ..deps import current_user
from ..services import export as svc

router = APIRouter(prefix="/api/export", tags=["export"])
_one_at_a_time = threading.Lock()


def _enabled() -> None:
    if not config.MIGRATION:
        raise HTTPException(404, f"not offered on this {config.APP_NAME}")


@router.get("/source")
def source(user: dict = Depends(current_user)):
    _enabled()
    return Response(svc.source_archive(), media_type="application/gzip",
                    headers={"Content-Disposition": 'attachment; filename="forkr-app.tar.gz"', "Cache-Control": "no-store"})


@router.get("/data")
def data(user: dict = Depends(current_user)):
    """Everything this household has put in: recipes, photos, likes, plans, lists, notes, profiles."""
    _enabled()
    if not _one_at_a_time.acquire(timeout=5):
        raise HTTPException(429, "an export is already being prepared; try again in a minute")
    try:
        path = svc.data_archive()
    finally:
        _one_at_a_time.release()
    return FileResponse(path, media_type="application/x-tar", filename=f"forkr-data-{time.strftime('%Y-%m-%d')}.tar",
                        headers={"Cache-Control": "no-store"}, background=BackgroundTask(path.unlink, missing_ok=True))
