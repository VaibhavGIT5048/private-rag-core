"""Build immutable, account-owned ZIP exports using the existing job lifecycle."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import time
from pathlib import Path
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

import structlog
from fastapi.encoders import jsonable_encoder

from APP import db
from APP.auth import email
from APP.ops import jobs
from APP.rag.vector_store import document_index_dir

log = structlog.get_logger(__name__)


def export_path(export_id: str, suffix: str = ".zip") -> Path:
    return Path(os.getenv("CITELY_ORG_EXPORT_DIR", "data/org-exports")) / (str(UUID(export_id)) + suffix)


def public(export: dict) -> dict:
    ready = export["status"] == jobs.SUCCEEDED and export["updated_at"] + db.ORG_EXPORT_RETENTION > time.time()
    status = "ready" if ready else ("expired" if export["status"] == jobs.SUCCEEDED else export["status"])
    if status in {jobs.QUEUED, jobs.RUNNING} and export["created_at"] + db.ORG_EXPORT_TIMEOUT <= time.time():
        status = jobs.FAILED
    return {
        "id": export["id"], "org_id": export["org_id"], "org_name": export["org_name"],
        "status": status, "created_at": export["created_at"], "error": export["error"],
        "expires_at": export["updated_at"] + db.ORG_EXPORT_RETENTION if ready else None,
        **(json.loads(export["result"]) if ready and export["result"] else {}),
    }


def _csv(rows: list, fields: tuple[str, ...]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        values = {key: "" if value is None else str(value) for key, value in row.items()}
        for key, value in values.items():
            if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
                values[key] = "'" + value
        writer.writerow(values)
    return output.getvalue().encode()


def _json(value) -> bytes:
    return json.dumps(jsonable_encoder(value), ensure_ascii=False, separators=(",", ":")).encode()


def _add(archive, path: str, reader, deadline: float, manifest: dict, written: int) -> int:
    checksum = hashlib.sha256()
    with archive.open(path, "w") as entry:
        while chunk := reader.read(256 * 1024):
            written += len(chunk)
            if written > db.ORG_EXPORT_CAP_BYTES or time.time() >= deadline:
                raise ValueError("The export exceeded its size or time limit.")
            checksum.update(chunk)
            entry.write(chunk)
    manifest[path] = checksum.hexdigest()
    return written


def _archive(handle, export: dict) -> dict:
    data = db.org_export_data(export["org_id"], export["owner_id"])
    deadline = export["created_at"] + db.ORG_EXPORT_TIMEOUT
    manifest: dict[str, str] = {}
    written = 0
    with ZipFile(handle, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        def add(path: str, value: bytes):
            nonlocal written
            if len(value) + written > db.ORG_EXPORT_CAP_BYTES:
                raise ValueError("The export exceeded its size limit.")
            written = _add(archive, path, io.BytesIO(value), deadline, manifest, written)

        add("README.txt", (
            f'Citely organization export\nOrganization: {export["org_name"]}\n'
            f'Members: {len(data["members"])}\n\n'
            "documents.json maps file IDs to names. Originals, chat, notes, highlights and members are included when available.\n"
        ).encode())
        add("members.csv", _csv(data["members"], ("name", "email", "role", "joined_at")))
        add("documents.json", _json([{"id": doc["id"], "name": doc["filename"]} for doc in data["documents"]]))
        add("highlights.json", _json(data["highlights"]))
        add("highlights.csv", _csv([{**h, **h["selection"]} for h in data["highlights"]],
                                   ("document_id", "author_name", "page_number", "quote", "created_at")))
        for doc in data["documents"]:
            doc_id = str(UUID(doc["id"]))
            chat = sorted((row for row in data["chat"] if row["document_id"] == doc_id), key=lambda row: row["seq"])
            notes = sorted((row for row in data["notes"] if row["document_id"] == doc_id), key=lambda row: (row["id"], row["revision"]))
            add(f"chat/{doc_id}.json", _json(chat))
            add(f"chat/{doc_id}.txt", "\n\n".join(f'{row["author_name"] or "Member"}: {row["body"]}' for row in chat).encode())
            add(f"notes/{doc_id}.json", _json(notes))
            if doc["original_path"]:
                directory = document_index_dir(export["org_id"], doc_id).resolve()
                path = Path(doc["original_path"]).resolve()
                if path.parent != directory or not path.name.startswith("original."):
                    raise ValueError("Original file path does not match the exported document.")
                with path.open("rb") as original:
                    written = _add(archive, f"files/{doc_id}/{path.name}", original, deadline, manifest, written)
        add("manifest.json", _json(manifest))
    handle.flush()
    size = handle.seek(0, io.SEEK_END)
    if size > db.ORG_EXPORT_CAP_BYTES or time.time() >= deadline:
        raise ValueError("The export exceeded its size or time limit.")
    handle.seek(0)
    digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"size_bytes": size, "sha256": digest}


def build(export: dict) -> None:
    temporary = export_path(export["id"], ".part")
    final = export_path(export["id"])
    handle = None

    def prepare():
        nonlocal handle
        temporary.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle = temporary.open("x+b")

    try:
        if not db.org_export_move(export, jobs.RUNNING, install=prepare):
            return
        with handle:
            result = _archive(handle, export)
        if not db.org_export_move(export, jobs.SUCCEEDED, result=result, install=lambda: os.replace(temporary, final)):
            return
    except Exception:
        log.warning("org_export_build_failed", export_id=export["id"])
        db.org_export_move(export, jobs.FAILED, error="The organization export could not be completed.")
        return
    finally:
        if handle is not None:
            handle.close()
            temporary.unlink(missing_ok=True)
    owner = db.get_user_by_id(export["owner_id"])
    if owner:
        url = os.getenv("APP_PUBLIC_URL", "").rstrip("/") + f'/studio.html?export={export["id"]}'
        try:
            email.send_message(owner["email"], "Your Citely export is ready", f"Open Your exports to sign in and download it.\n\n{url}",
                               kind="org_export_ready", wait=False, background=True)
        except Exception:
            log.warning("org_export_notice_failed", export_id=export["id"])


def _remove(export_id: str) -> None:
    export_path(export_id, ".part").unlink(missing_ok=True)
    export_path(export_id).unlink(missing_ok=True)


def cancel_for_account(user_id: str) -> None:
    for export_id in db.org_exports_cancel(user_id):
        _remove(export_id)


def maintain() -> None:
    queued, remove_ids = db.org_exports_due()
    for export_id in remove_ids:
        _remove(export_id)
    for export in queued:
        build(export)
