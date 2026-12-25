"""Sliding-window rate limits, shared through Redis when there is one."""

from __future__ import annotations

import logging
import math
import time
from collections import defaultdict, deque
from itertools import islice

from fastapi import HTTPException
from starlette.requests import HTTPConnection

from .bus import bus
from .config import settings
from .db import new_id

log = logging.getLogger("cricpulse.limits")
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


LONGEST = 3600  # seconds: no limit looks back further


def forget_old() -> None:
    """The keys hold visitors' addresses. Nothing needs them longer than the longest limit. (Redis does this by itself.)"""
    past = time.time() - LONGEST
    for key in [k for k, hits in _hits.items() if not hits or hits[-1] < past]:
        del _hits[key]


async def _hit(key: str, limit: int, window: float) -> tuple[float, tuple[str, float]]:
    """Record a hit. Returns (0, ticket) if allowed, else (seconds until the next slot, ticket)."""
    now, ticket = time.time(), new_id()
    if bus.redis and bus.connected:
        try:
            oldest = await bus.redis.eval(_LUA, 1, f"cricpulse:limit:{key}", now, window, limit, ticket)
            return (max(0.05, float(oldest) + window - now) if oldest else 0), (ticket, now)
        except Exception as e:
            log.warning("redis limit failed (%s), using this server's own", type(e).__name__)
    if len(_hits) > 50_000:  # somebody is making up names: forget the oldest rather than run out of memory
        for k in list(islice(_hits, 10_000)):
            del _hits[k]
    q = _hits[key]
    while q and q[0] <= now - window:
        q.popleft()
    if len(q) >= limit:
        return max(0.05, q[0] + window - now), (ticket, now)
    q.append(now)
    return 0, (ticket, now)


async def enforce(key: str, limit: int, window: float, message: str) -> tuple[str, float]:
    wait, ticket = await _hit(key, limit, window)
    if wait:
        raise HTTPException(429, message, headers={"Retry-After": str(math.ceil(wait))})
    return ticket


async def forgive(key: str, ticket: tuple[str, float]) -> None:
    """Take a hit back, so only failures count."""
    if bus.redis and bus.connected:
        try:
            await bus.redis.zrem(f"cricpulse:limit:{key}", ticket[0])
        except Exception as e:
            log.warning("redis limit failed (%s)", type(e).__name__)
    if (q := _hits.get(key)) and ticket[1] in q:
        q.remove(ticket[1])


def client_ip(request: HTTPConnection) -> str:
    """The visitor's address, from a place the visitor cannot write to."""
    if settings.client_ip_header and (ip := request.headers.get(settings.client_ip_header)):
        return ip.strip()
    if settings.trust_proxy and (chain := request.headers.get("x-forwarded-for")):
        return chain.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else "unknown"
