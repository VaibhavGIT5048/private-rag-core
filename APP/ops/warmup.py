"""The model warm-up as one declared machine.

  cold     nothing loaded yet (or the last load failed)
  warming  one load is running
  warm     loaded; final

Moves: cold -> warming (begin), warming -> warm | cold (finish). Both are guarded by one lock, so any number of
callers at once start exactly one load, and a failed load returns to cold so a later call can try again.
Kept in memory on purpose: a restart loses the loaded models too, so it correctly starts cold.
"""
from __future__ import annotations

import threading

STATES = ("cold", "warming", "warm")
MOVES = {"cold": ("warming",), "warming": ("warm", "cold"), "warm": ()}


class Warmup:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.state = "cold"

    def _move(self, to: str) -> bool:
        with self._lock:
            if to not in MOVES[self.state]:
                return False
            self.state = to
            return True

    def begin(self) -> bool:
        """True for the one caller that must now load the models."""
        return self._move("warming")

    def finish(self, ok: bool) -> bool:
        return self._move("warm" if ok else "cold")
