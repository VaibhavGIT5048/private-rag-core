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
import threading
from contextlib import nullcontext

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


def count(name: str, key: str, expiry: int) -> int:
    """Adds one to the counter `name`/`key` (it starts at zero and is forgotten `expiry` seconds after its first use) and returns the
    new value. A single INCR in the shared store: callers decide on the returned value, never by reading first. For counting that
    raises an alert, not for a limit: `key` must already be a hash (private()) when it stands for a person or an address."""
    return _storage.incr(f"{_NAMESPACE}:{name}:{key}", expiry)


def peek(name: str, key: str) -> int:
    """The counter `name`/`key` as it stands (zero when unused or forgotten), without changing it."""
    return int(_storage.get(f"{_NAMESPACE}:{name}:{key}") or 0)


def forget(name: str, key: str) -> None:
    """Deletes the counter `name`/`key`."""
    _storage.clear(f"{_NAMESPACE}:{name}:{key}")


def allowed(rule: str, *key: str) -> bool:
    """Whether `take` would succeed now, without using anything."""
    return _window.test(parse(rule), _NAMESPACE, *key)


_local_lock = threading.Lock()


def take_all(rules: list[tuple[str, tuple[str, ...]]]) -> int | None:
    """Uses one of each rule's allowance, all or none, atomically: returns None
    when all were taken, or the index of the first rule with none left (then
    nothing was used). Serialised by a lock in this process and, when the store
    is Redis, a lock in Redis, so checks and takes from any API process never
    interleave. (give_back clears a key's uses, it cannot return one, so
    all-or-none must not depend on it.)"""
    client = getattr(_storage, "storage", None)          # the Redis client (the in-memory store has no lock)
    shared = client.lock(f"{_NAMESPACE}:take-all", timeout=5, blocking_timeout=5) if hasattr(client, "lock") else nullcontext()
    with _local_lock, shared:
        for index, (rule, key) in enumerate(rules):
            if not allowed(rule, *key):
                return index
        for rule, key in rules:
            take(rule, *key)
    return None


def give_back(rule: str, *key: str) -> None:
    """Forgets ALL of this key's uses under `rule` (it cannot return just one):
    for a key whose uses mean one claim (a cooldown) or that a success should
    clear (wrong passwords or codes, once the right one is given). Never for
    returning one use of a shared allowance."""
    _window.clear(parse(rule), _NAMESPACE, *key)


def healthy() -> bool:
    """Whether the store answers (a Redis ping; memory is always fine)."""
    return bool(_storage.check())


def reset() -> None:
    """Clears every count. Tests only."""
    _storage.reset()
