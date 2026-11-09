"""Shared rate limits and cooldowns.

Counted in REDIS_STATE_URL: a Redis kept for state, which never evicts a key
and saves to disk (deploy/oracle/compose.app.yml, service `redis-state`). So a
limit holds across restarts, deploys and any number of API processes, and a
burst of document caching can never push a counter out. That is why this is
not the document cache's Redis (REDIS_URL), which drops the least recently
used keys when full.

Without REDIS_STATE_URL (local runs and tests) the counts live in this
process's memory. Every deployed environment sets it
(tests/test_oracle_deploy.py).

A Redis error is not swallowed: the request fails visibly rather than
passing unlimited.
"""

from __future__ import annotations

import hashlib
import hmac
import os

from limits import parse
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter

STORAGE_URI = os.getenv("REDIS_STATE_URL", "").strip() or "memory://"
_NAMESPACE = "citely"

_storage = storage_from_string(STORAGE_URI)
_window = MovingWindowRateLimiter(_storage)


def private(value: str) -> str:
    """What a key holds instead of an email address or IP: a keyed hash, so
    the store (saved to disk) never contains either, while one inbox or one
    visitor still maps to one counter. Keyed with the server's secret so a
    list of known addresses cannot be hashed and matched against it."""
    secret = os.getenv("JWT_SECRET_KEY", "").encode("utf-8")
    return hmac.new(secret, b"citely-throttle-key|" + value.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def take(rule: str, *key: str) -> bool:
    """Uses one of `rule`'s allowance (for example "1 per 60 seconds") for
    this key. False when none is left: the caller refuses or skips."""
    return _window.hit(parse(rule), _NAMESPACE, *key)


def allowed(rule: str, *key: str) -> bool:
    """Whether `take` would succeed now, without using anything."""
    return _window.test(parse(rule), _NAMESPACE, *key)


def give_back(rule: str, *key: str) -> None:
    """Forgets this key's uses under `rule`, for work that was claimed and
    then never happened (an email that failed to send)."""
    _window.clear(parse(rule), _NAMESPACE, *key)


def healthy() -> bool:
    """Whether the store answers (a Redis ping; memory is always fine)."""
    return bool(_storage.check())


def reset() -> None:
    """Clears every count. Tests only."""
    _storage.reset()
