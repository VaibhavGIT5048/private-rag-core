"""Upload jobs: an explicit state machine kept in PostgreSQL (table ingest_jobs).

Why jobs exist: a long document takes minutes to ingest, longer than any HTTP request should wait, so an upload
returns a job id at once and the client polls it.

    queued -> running -> succeeded
    queued -> failed,  running -> failed

TRANSITIONS is the whole machine and `mark` the only way to move a job: a compare-and-set on the current status, so
a job never goes backwards and never leaves succeeded or failed. Every non-terminal state has an exit:
recover_interrupted (at startup) fails the jobs the previous process left and gives their uploads back, and a job
still unfinished after JOB_STALE_SECONDS is failed when it is next read. Jobs live in the database, so a restart
never turns a job a client is polling into a 404.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from APP import db

QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"
TERMINAL = {SUCCEEDED, FAILED}
# target -> the statuses it may come from.
TRANSITIONS = {RUNNING: (QUEUED,), SUCCEEDED: (RUNNING,), FAILED: (QUEUED, RUNNING)}

# Finished jobs are kept long enough for a client to read the result (and for a reload to find it), then dropped.
RETENTION_SECONDS = 24 * 3600
# No ingest runs this long; a job still unfinished after it was stopped by something no code path saw.
JOB_STALE_SECONDS = 2 * 3600
INTERRUPTED = "This upload stopped before it finished (the server restarted). Please upload it again."


@dataclass
class Job:
    id: str
    owner_id: str
    filename: str
    client_key: str | None
    status: str
    result: dict[str, Any] | None
    error: str | None
    created_at: float
    updated_at: float
    space_id: str | None = None         # where the upload is to land in the folder catalog (docs/EPIC3-3.1-DESIGN.md, section 16)
    folder_id: str | None = None
    collection_ids: tuple[str, ...] = ()   # the collections this upload joins when it is ready

    @classmethod
    def from_row(cls, row) -> "Job":
        return cls(id=row["id"], owner_id=row["owner_id"], filename=row["filename"], client_key=row["client_key"],
                   status=row["status"], result=json.loads(row["result"]) if row["result"] else None, error=row["error"],
                   created_at=row["created_at"], updated_at=row["updated_at"], space_id=row["space_id"], folder_id=row["folder_id"],
                   collection_ids=tuple(json.loads(row["collection_ids"])) if row["collection_ids"] else ())

    def to_dict(self) -> dict[str, Any]:
        return {"job_id": self.id, "status": self.status, "filename": self.filename, "result": self.result,
                "error": self.error, "created_at": self.created_at, "updated_at": self.updated_at}


def _row(conn, job_id: str):
    return conn.execute("SELECT * FROM ingest_jobs WHERE id = ?", (job_id,)).fetchone()


class JobStore:
    def create(self, owner_id: str, filename: str) -> Job:
        return self.create_once(owner_id, filename, None)[0]

    def create_once(self, owner_id: str, filename: str, client_key: str | None, *,
                    destination: tuple[str | None, str | None] = (None, None), collection_ids: tuple[str, ...] = (),
                    reservation_id: str | None = None, job_id: str | None = None, admit=None) -> tuple[Job, bool]:
        """Returns (job, created). With a client_key this owner already used, returns that job instead, unless it
        failed (a retry of a failed upload is a genuine new attempt). A unique index keeps two requests with one key,
        arriving together, to one job. `reservation_id`
        is the storage the upload holds, so every exit of the job can give it back. `job_id` lets the caller choose the id (it keys the
        upload's ledger entry). `admit(conn)` runs inside the transaction that inserts the job, just before the insert, and may
        raise to refuse the upload: a check and the job it allows are one step."""
        now = time.time()
        with db._connect() as conn:
            conn.execute("DELETE FROM ingest_jobs WHERE status IN ('succeeded', 'failed') AND updated_at < ?",
                         (now - RETENTION_SECONDS,))
        if client_key:
            existing = self._live_with_key(owner_id, client_key)
            if existing is not None:
                return existing, False
        job_id = job_id or str(uuid4())
        try:
            with db._connect() as conn:
                if admit is not None:
                    admit(conn)
                conn.execute("INSERT INTO ingest_jobs (id, owner_id, filename, client_key, status, created_at, updated_at, space_id, folder_id, reservation_id, collection_ids) "
                             "VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)",
                             (job_id, owner_id, filename, client_key, now, now, *destination, reservation_id, json.dumps(list(collection_ids)) if collection_ids else None))
                return Job.from_row(_row(conn, job_id)), True
        except db.IntegrityError:          # the same key, created a moment ago by a request arriving together
            existing = self._live_with_key(owner_id, client_key) if client_key else None
            if existing is None:
                raise
            return existing, False

    def live_with_key(self, owner_id: str, client_key: str) -> Job | None:
        """The job an earlier request with this key made, unless it failed (a retry of a failed upload is a new attempt)."""
        return self._live_with_key(owner_id, client_key)

    @staticmethod
    def _live_with_key(owner_id: str, client_key: str) -> Job | None:
        with db._connect() as conn:
            row = conn.execute("SELECT * FROM ingest_jobs WHERE owner_id = ? AND client_key = ? AND status <> 'failed'",
                               (owner_id, client_key)).fetchone()
        return Job.from_row(row) if row else None

    def get(self, job_id: str, owner_id: str) -> Job | None:
        """Owner-scoped on purpose: a job id must not be a capability that leaks another user's filenames or results.
        A job left unfinished for too long is failed here, so a client never polls it forever."""
        with db._connect() as conn:
            row = conn.execute("SELECT * FROM ingest_jobs WHERE id = ? AND owner_id = ?", (job_id, owner_id)).fetchone()
        if row is None:
            return None
        if row["status"] not in TERMINAL and row["updated_at"] < time.time() - JOB_STALE_SECONDS:
            _fail_and_refund(row)
            with db._connect() as conn:
                row = _row(conn, job_id)
        return Job.from_row(row)

    def mark(self, job_id: str, status: str, *, result: dict | None = None, error: str | None = None) -> bool:
        with db._connect() as conn:
            return move_in(conn, "ingest_jobs", job_id, status, result=result, error=error)


def move_in(conn, table: str, job_id: str, status: str, *, result: dict | None = None, error: str | None = None) -> bool:
    """The existing job transitions apply to both document ingestion and organization exports."""
    if table not in {"ingest_jobs", "org_exports"}:
        raise ValueError("Unknown job table")
    sources = TRANSITIONS.get(status, ())
    if not sources:
        return False
    marks = ", ".join("?" for _ in sources)
    moved = conn.execute(
        f"UPDATE {table} SET status = ?, result = COALESCE(?, result), error = COALESCE(?, error), updated_at = ? "
        f"WHERE id = ? AND status IN ({marks})",
        (status, json.dumps(result) if result is not None else None, error, time.time(), job_id, *sources),
    ).rowcount
    return moved == 1


def _fail_and_refund(row) -> bool:
    """Fails one unfinished job and gives its upload and its storage reservation back (the person got no document for it)."""
    with db._connect() as conn:
        moved = conn.execute("UPDATE ingest_jobs SET status = 'failed', error = ?, updated_at = ? "
                             "WHERE id = ? AND status IN ('queued', 'running')", (INTERRUPTED, time.time(), row["id"])).rowcount
        if moved == 1:
            db.finish_interrupted_upload(conn, row["tenant_id"], row["id"])
    if moved == 1 and row["reservation_id"]:
        db.release_reservation(row["reservation_id"])
    return moved == 1


def recover_interrupted(started_at: float) -> int:
    """At startup: every job the previous process left queued or running can never finish (its worker is gone), so it
    fails and its upload is given back. Jobs of this process (touched since `started_at`) are left alone. Returns how
    many were failed; a second run finds none."""
    with db._connect() as conn:
        rows = conn.execute("SELECT * FROM ingest_jobs WHERE status IN ('queued', 'running') AND updated_at < ?",
                            (started_at,)).fetchall()
    return sum(_fail_and_refund(row) for row in rows)


job_store = JobStore()
