from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

from .. import events

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("")
async def stream(request: Request):
    q = events.subscribe()

    async def gen():
        try:
            yield {"event": "hello", "data": "{}"}
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(q.get(), timeout=25)
                    yield item
                except asyncio.TimeoutError:
                    yield {"comment": "keepalive"}
        finally:
            events.unsubscribe(q)

    return EventSourceResponse(gen(), headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
