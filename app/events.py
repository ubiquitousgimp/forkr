"""In-process pub/sub for Server-Sent Events. One process, one household: a list of asyncio queues."""
from __future__ import annotations

import asyncio
import json
from typing import Any

_subscribers: list[tuple[asyncio.Queue, asyncio.AbstractEventLoop]] = []
_MAX_SUBSCRIBERS = 50


def _put(q: asyncio.Queue, payload: dict) -> None:
    try:
        q.put_nowait(payload)
    except asyncio.QueueFull:
        pass  # a stalled subscriber misses one; the client refreshes on reconnect


def publish(event: str, data: Any) -> None:
    """Safe to call from worker threads: hands the put to each subscriber's loop."""
    payload = {"event": event, "data": json.dumps(data)}
    for q, loop in list(_subscribers):
        loop.call_soon_threadsafe(_put, q, payload)


def subscribe() -> asyncio.Queue:
    if len(_subscribers) >= _MAX_SUBSCRIBERS:
        q_old, _ = _subscribers.pop(0)  # drop the oldest stream; its client will reconnect
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers.append((q, asyncio.get_running_loop()))
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _subscribers[:] = [(qq, l) for qq, l in _subscribers if qq is not q]
