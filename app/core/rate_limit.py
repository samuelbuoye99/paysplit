"""Small in-memory sliding-window rate limiter.

Good enough for a single instance (free hosting). For several instances,
move the counters to Redis.
"""
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request, status

_hits: dict[str, deque] = defaultdict(deque)
_lock = Lock()


def rate_limit(name: str, limit: int, window_seconds: int):
    def dependency(request: Request):
        client = request.client.host if request.client else "unknown"
        key = f"{name}:{client}"
        now = time.monotonic()

        with _lock:
            hits = _hits[key]

            while hits and now - hits[0] > window_seconds:
                hits.popleft()

            if len(hits) >= limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please try again later."
                )

            hits.append(now)

    return dependency


def reset_rate_limits():
    with _lock:
        _hits.clear()
