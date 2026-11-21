"""A per-request meter of real chat token usage (Epic 03, story 3.2, T3.2.4). Pure Python, no database.

The route calls `start()` once per request; the chat provider adds one record per completion to `current()` (APP/providers/chat.py),
and the caller reads `totals(...)` to settle the question at what it really used. The meter lives in a contextvar, so it follows the
request's own thread or task and is not seen by threads started without a copied context."""
from __future__ import annotations

import threading
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import NamedTuple

PURPOSES = ("answer", "rewrite", "repair", "categorize", "other")
MAX_LEDGER_TOKENS = 2**31 - 1  # ledger_entries stores each token total as a PostgreSQL INTEGER


class Record(NamedTuple):
    purpose: str
    prompt_tokens: int
    completion_tokens: int
    measured: bool


class Totals(NamedTuple):
    prompt_tokens: int
    completion_tokens: int
    measured: bool          # True only when at least one call was recorded and every recorded call came from the provider's own usage


def _count(name: str, value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a whole number of at least 0")
    return value


def _purpose(purpose: str) -> str:
    if purpose not in PURPOSES:
        raise ValueError(f"unknown purpose: {purpose!r}")
    return purpose


@dataclass
class Meter:
    byo: bool = False       # set by the caller: the request uses the user's own key, so it is not charged
    records: list[Record] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, purpose: str, prompt_tokens: int, completion_tokens: int, measured: bool) -> None:
        record = Record(_purpose(purpose), _count("prompt_tokens", prompt_tokens), _count("completion_tokens", completion_tokens),
                        bool(measured))
        with self._lock:
            self.records.append(record)

    def totals(self, purposes) -> Totals:
        wanted = {_purpose(p) for p in purposes}
        with self._lock:
            found = [r for r in self.records if r.purpose in wanted]
        prompt = sum(r.prompt_tokens for r in found)
        completion = sum(r.completion_tokens for r in found)
        fits_ledger = max(prompt, completion) <= MAX_LEDGER_TOKENS
        return Totals(min(prompt, MAX_LEDGER_TOKENS), min(completion, MAX_LEDGER_TOKENS),
                      fits_ledger and bool(found) and all(r.measured for r in found))


_current: ContextVar[Meter | None] = ContextVar("citely_chat_meter", default=None)


def start() -> Meter:
    """A new meter, current for the calling thread's context."""
    meter = Meter()
    _current.set(meter)
    return meter


def current() -> Meter | None:
    return _current.get()
