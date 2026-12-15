"""Per-user write limits, held in memory (Render free runs one instance; a restart forgets them).

`check("join:user_123", 10, 60)` allows 10 calls a minute for that key and raises 429 with Retry-After after.
"""

import math
import time
from collections import deque

from fastapi import HTTPException, status

_hits: dict[str, deque[float]] = {}


def check(key: str, limit: int, per_s: int) -> None:
    now = time.monotonic()
    q = _hits.setdefault(key, deque())
    while q and q[0] <= now - per_s:
        q.popleft()
    if len(q) >= limit:
        retry = max(1, math.ceil(q[0] + per_s - now))
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many requests", headers={"Retry-After": str(retry)})
    q.append(now)


def reset() -> None:
    """Tests start with no hits."""
    _hits.clear()
