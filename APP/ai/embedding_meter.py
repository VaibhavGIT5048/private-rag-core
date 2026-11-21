"""What an upload's embedding calls really billed (Epic 03, story 3.2, T3.2.6 part b1). Pure Python, no database.

The caller wraps the work in `watch(...)`; the embedding provider calls `starting()` just before the paid requests of one
`embed_documents` call and `report()` once when that call is over, from the calling thread (never from the provider's pool
threads: a context variable does not follow them). A report outside any watch does nothing. A watch started inside another
passes everything it sees on to the outer one, so the service can total a document's tokens while the route records each call."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable


class Meter:
    def __init__(self, on_start: Callable[[], None] | None = None, on_call: Callable[[int, bool], None] | None = None,
                 parent: "Meter | None" = None):
        self.on_start, self.on_call, self.parent = on_start, on_call, parent
        self.calls, self.billed, self.measured = 0, 0, True      # measured: every call so far reported its billed amount

    def starting(self) -> None:
        if self.on_start:
            self.on_start()
        if self.parent:
            self.parent.starting()

    def report(self, tokens: int, measured: bool) -> None:
        self.calls, self.billed, self.measured = self.calls + 1, self.billed + tokens, self.measured and measured
        if self.on_call:
            self.on_call(tokens, measured)
        if self.parent:
            self.parent.report(tokens, measured)


_current: ContextVar[Meter | None] = ContextVar("citely_embedding_meter", default=None)


@contextmanager
def watch(on_start: Callable[[], None] | None = None, on_call: Callable[[int, bool], None] | None = None):
    """`on_start()` runs before each embed_documents call goes out (it may raise to stop it); `on_call(tokens, measured)` runs
    after each, with the billed tokens (an unreported request counted at its estimate) and whether all were reported."""
    meter = Meter(on_start, on_call, _current.get())
    token = _current.set(meter)
    try:
        yield meter
    finally:
        _current.reset(token)


def starting() -> None:
    meter = _current.get()
    if meter:
        meter.starting()


def report(tokens: int, measured: bool) -> None:
    meter = _current.get()
    if meter:
        meter.report(tokens, measured)
