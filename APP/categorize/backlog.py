"""Tags documents that were uploaded before automatic tagging existed (or that
could not be tagged at the time), once, in the background after startup."""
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


def classifier_configured() -> bool:
    return bool(os.getenv("TYPESAFE_API_KEY", "").strip()
                or (os.getenv("AZURE_OPENAI_API_KEY") and os.getenv("AZURE_OPENAI_ENDPOINT"))
                or os.getenv("OPENAI_API_KEY"))


class Backlog:
    def __init__(self, service) -> None:
        self.service = service
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self.run, name="categorize-backlog", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def run(self) -> None:
        with db.as_service():                  # a system job over every owner's documents
            self._run()

    def _run(self) -> None:
        tried: set[str] = set()      # each document at most once per run: a failure waits for the next start
        tagged = 0
        while not self._stop.is_set():
            batch = [row for row in db.documents_to_categorize(limit=len(tried) + 50) if row["id"] not in tried]
            if not batch:
                break
            for row in batch:
                if self._stop.is_set():
                    break
                tried.add(row["id"])
                if self.service.categorize_document(row["owner_id"], row["id"], row["filename"]):
                    tagged += 1
                self._stop.wait(PAUSE_SECONDS)
        if tried:
            logger.info("categorize_backlog_done", tried=len(tried), tagged=tagged)


def start(service) -> Backlog | None:
    """Starts the backlog when tagging is on and a classifier is configured."""
    if not (categorize.enabled() and classifier_configured()):
        return None
    backlog = Backlog(service)
    backlog.start()
    return backlog
