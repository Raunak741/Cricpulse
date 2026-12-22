"""Sliding-window rate limits, shared through Redis when there is one."""
from __future__ import annotations

import math
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from .bus import bus
from .config import settings
from .db import new_id

_LUA = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, ARGV[1] - ARGV[2])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[3]) then
  return tostring(redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')[2])
end
redis.call('ZADD', KEYS[1], ARGV[1], ARGV[4])
redis.call('EXPIRE', KEYS[1], math.ceil(ARGV[2]))
return ''
"""
_hits: dict[str, deque[float]] = defaultdict(deque)


async def retry_after(key: str, limit: int, window: float) -> float:
    """Record a hit. Returns 0 if allowed, else the seconds until the next slot."""
    now = time.time()
    if bus.redis and bus.connected:
        try:
            oldest = await bus.redis.eval(_LUA, 1, f"cricpulse:limit:{key}", now, window, limit, new_id())
            return max(0.05, float(oldest) + window - now) if oldest else 0
        except Exception:
            pass  # fall through to the local window
    if len(_hits) > 50_000:
        for k in [k for k, q in _hits.items() if not q or q[-1] < now - 900]:
            del _hits[k]
    q = _hits[key]
    while q and q[0] <= now - window:
        q.popleft()
    if len(q) >= limit:
        return max(0.05, q[0] + window - now)
    q.append(now)
    return 0


async def enforce(key: str, limit: int, window: float, message: str) -> None:
    wait = await retry_after(key, limit, window)
    if wait:
        raise HTTPException(429, message, headers={"Retry-After": str(math.ceil(wait))})


def client_ip(request: Request) -> str:
    if settings.trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
