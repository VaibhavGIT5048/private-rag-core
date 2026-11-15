"""Tags documents that were uploaded before automatic tagging existed (or that could not be tagged at the time), in
the background after startup, and retries the ones that hit an outage, with a bounded backoff."""
from __future__ import annotations

import os
import threading

import structlog

from APP import db
from APP import categorize

logger = structlog.get_logger("categorize")

# A pause between documents keeps the backlog from competing with live uploads
# or hitting the classifiers' rate limits.
PAUSE_SECONDS = float(os.getenv("CATEGORIZE_BACKLOG_PAUSE_SECONDS", "1"))
# The longest the worker sleeps before looking again, so a retry queued meanwhile is picked up within this long.
MAX_WAIT_SECONDS = float(os.getenv("CATEGORIZE_BACKLOG_MAX_WAIT_SECONDS", "30"))


def classifier_configured() -> bool:
    return bool(os.getenv("TYPESAFE_API_KEY", "").strip()
                or (os.getenv("AZURE_OPENAI_API_KEY") and os.getenv("AZURE_OPENAI_ENDPOINT"))
                or os.getenv("OPENAI_API_KEY"))


class Backlog:
    """Works through the documents still to tag, then waits for retries to fall due, and ends when none is left.
    State lives in the database (attempts, the next time, the lease), so a restart resumes where it was: it never
    starts a document over, and failed and uncategorized documents are never asked again until an admin retries them."""

    def __init__(self, service) -> None:
        self.service = service
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self.run, name="categorize-backlog", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def alive(self) -> bool:
        return self._thread.is_alive()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)

    def run(self) -> None:
        with db.as_service():                  # a system job over every owner's documents
            tagged = 0
            tried = 0
            while not self._stop.is_set() and categorize.enabled():
                done, wins = self._pass()
                tried += done; tagged += wins
                if done:
                    continue
                wait = db.seconds_until_next_category_attempt()
                if wait is None:
                    break                       # nothing is todo any more
                self._stop.wait(min(max(wait, 1.0), MAX_WAIT_SECONDS))
            if tried:
                logger.info("categorize_backlog_done", tried=tried, tagged=tagged)

    def run_once(self) -> None:
        """One pass over what is due now, no waiting (tests, and a quick look after a restart)."""
        with db.as_service():
            self._pass()

    def _pass(self) -> tuple[int, int]:
        tried = tagged = 0
        try:
            for row in db.documents_to_categorize():
                if self._stop.is_set():
                    break
                tried += 1
                if self.service.categorize_document(row["owner_id"], row["id"], row["filename"]):
                    tagged += 1
                self._stop.wait(PAUSE_SECONDS)
        except Exception:  # noqa: BLE001 — a database hiccup must not end the worker: leased attempts come back by themselves
            logger.exception("categorize_backlog_pass_failed")
            self._stop.wait(MAX_WAIT_SECONDS)
        return tried, tagged


_current: Backlog | None = None
_lock = threading.Lock()


def ensure_running(service) -> bool:
    """Starts the worker unless one is running here. True if it started one. A running worker finds new todo
    documents (an admin retry) on its next look, so a retry never starts a second worker."""
    global _current
    if not (categorize.enabled() and classifier_configured()):
        return False
    with _lock:
        if _current is not None and _current.alive():
            return False
        _current = Backlog(service)
        _current.start()
        return True


def start(service) -> Backlog | None:
    """Starts the backlog when tagging is on and a classifier is configured."""
    if not ensure_running(service):
        return None
    return _current
