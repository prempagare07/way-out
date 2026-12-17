"""Per-user write limits, held in memory (Render free runs one instance; a restart forgets them).

`check("join:user_123", 10, 60)` allows 10 calls a minute for that key and raises 429 with Retry-After after.
"""

import math
import time
from collections import deque

from fastapi import HTTPException, status

_hits: dict[str, deque[float]] = {}
_window: dict[str, int] = {}  # each key's per_s, so a sweep can prune keys nobody is checking any more
_last_sweep = 0.0
SWEEP_EVERY_S = 60


def _prune(key: str, now: float) -> deque[float] | None:
    """Drop hits older than the key's window; delete the key from both maps once none are left (or when one map
    has it without the other, which shouldn't happen). → the deque, or None."""
    q, per_s = _hits.get(key), _window.get(key)
    if q is None or per_s is None:
        _hits.pop(key, None)
        _window.pop(key, None)
        return None
    while q and q[0] <= now - per_s:
        q.popleft()
    if not q:
        del _hits[key], _window[key]
        return None
    return q


def check(key: str, limit: int, per_s: int) -> None:
    global _last_sweep
    now = time.monotonic()
    if now - _last_sweep >= SWEEP_EVERY_S:  # at most once a minute, every key: forget people who went quiet
        _last_sweep = now
        for k in set(_hits) | set(_window):
            _prune(k, now)
    q = _prune(key, now)
    if q is None:
        q = _hits[key] = deque()
    _window[key] = per_s  # after pruning: the key exists in both maps from here on
    if len(q) >= limit:
        retry = max(1, math.ceil(q[0] + per_s - now))
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many requests", headers={"Retry-After": str(retry)})
    q.append(now)


def reset() -> None:
    """Tests start with no hits."""
    global _last_sweep
    _hits.clear()
    _window.clear()
    _last_sweep = 0.0
