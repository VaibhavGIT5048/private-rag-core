from __future__ import annotations

import asyncio
import hashlib
import functools
import json
import math
import hashlib
import os
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncIterator
import uuid
from uuid import uuid4

import openai
import structlog
import uvicorn
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile, WebSocket
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded


from APP.accounts import access_control as ac
from APP.analysis import pipeline as analysis_pipeline
from APP.rag import outline
from APP.analysis import router as analysis_router
from APP.accounts import account_access as access
from APP import auth, db
from APP.ops import activity, alerts, cancel, jobs, metrics, request_guard, throttle
from APP.security import environment as environment_guard
from APP.parsers import ooxml_guard
from APP.accounts import email_policy, presence, usage
from APP.ops.health import DependencyMonitor
from APP import catalog_api, org_live, orgs_api
from APP.accounts import allowance, authz, entitlements
from APP.ai import azure_cost, credits, embedding_meter, gateway, meter
from APP.accounts.authz import authorized
from APP.accounts.demo_access import DemoRequest, deliver_demo_request, notify_admin_of_pending_account, notify_upgrade_feedback
from APP.rag import answer_cache, originals
from APP.rag.evidence import LIMITED_CONTEXT, UNVERIFIED_ANSWER
import shutil
import tempfile
from APP.auth import email as otp_email
from APP.auth import email_templates
from APP.rag.service import RAGService
from APP.rag.evidence import codepoint_offset
from APP.rag.vector_store import warm_reranker
from APP.providers.embedding import EmbeddingCapacityError
from APP.auth import get_current_user
from APP.auth.service import PRIVACY_POLICY_VERSION, refuse_suspended
from APP import admin as admin_api
from APP.ops.jobs import job_store
from APP.ops.warmup import Warmup
from APP.schemas import (
    CONVERSATION_ID_PATTERN,
    AuthTokenResponse,
    CancelRequest,
    ChatTurnSummary,
    DeleteDocumentResponse,
    DocumentSummary,
    GoogleOAuthCallbackRequest,
    HealthStatus,
    UpgradeFeedbackRequest,
    PresenceSignal,
    LoginCodeRequest,
    LoginCodeResendRequest,
    IngestJobStatus,
    LoginRequest,
    OAuthCallbackRequest,
    PrivacyPolicyAcceptanceRequest,
    PrivacyPolicyAcceptanceResponse,
    QueryRequest,
    QueryResponse,
    RequestPasswordResetRequest,
    ResetPasswordRequest,
    EmailLinkRequest,
    SignupCompleteRequest,
    SignupCompleteResponse,
    SignupRequest,
    StateRecord,
    StateWriteRequest,
    StateWriteResult,
    DocumentPage,
    Annotation,
    AnnotationCreate,
    AnnotationUpdate,
    Note,
    NoteRevisionSummary,
    NoteSaveRequest,
)

# A single workspace record (the catalog, or one conversation) is small JSON.
# The cap stops a runaway client from writing megabytes into a metadata row.
MAX_STATE_BYTES = 2_000_000
MAX_STATE_KEY_LENGTH = 200


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

_SESSION_START_RULE = "1 per 30 minutes"
# Answers that mean a limit or a cap did its job: counted by route so a spike shows up (413 too large, 423 locked, 429 limited).
_REFUSED_STATUSES = frozenset({413, 423, 429})

# Resend cooldowns. Counted in the shared limits store (APP/ops/throttle.py),
# so they hold across restarts, deploys and API processes, and keyed on the
# inbox (canonical address), so a "+tag" or a Gmail dot is the same inbox.
OTP_RESEND_COOLDOWN_SECONDS = 60
RESET_RESEND_COOLDOWN_SECONDS = 60
_CODE_COOLDOWN = f"1 per {OTP_RESEND_COOLDOWN_SECONDS} seconds"
_RESET_COOLDOWN = f"1 per {RESET_RESEND_COOLDOWN_SECONDS} seconds"
# Email links (APP/db.py email_links): how many may be waiting per inbox and purpose is db.MAX_LIVE_LINKS; a wrong or
# expired link counts against nothing (no address is ever locked by someone else's guesses).
# Wrong sign-in codes an account may make before its codes lock, and for how long.
CODE_LOCK_THRESHOLD = 10
CODE_LOCK_MINUTES = 30
CODE_LOCKED_DETAIL = "Too many wrong codes. Try again in 30 minutes."
# Kept in the shared store as a moving window: each guess is counted before it is checked (so guesses arriving
# together can't exceed it), a correct code clears it, and old mistakes age out on their own.
CODE_FAILURE_RULE = f"{CODE_LOCK_THRESHOLD} per {CODE_LOCK_MINUTES} minutes"
# Guesses at a sign-up code, and requests for a new one, per visitor.
OTP_RATE_LIMIT = os.getenv("OTP_RATE_LIMIT", "10/minute;30/hour")
# Wrong passwords per address (whether or not it has an account, so the lock
# itself never says which addresses do) before sign-in pauses.
LOGIN_FAILURE_RULE = "5 per 15 minutes"
LOGIN_LOCKED_DETAIL = "Too many failed attempts. Try again in a few minutes."
# The "your account uses Google or GitHub" notice, per address.
OAUTH_NOTICE_RULE = "1 per day"


@functools.lru_cache(maxsize=1)
def _stand_in_password_hash() -> str:
    """A hash of a random password, made once: login checks against it when
    the address has no password, so that path costs the same bcrypt work."""
    return auth.hash_password(secrets.token_urlsafe(32))


def _claim_signup_code(email_address: str) -> bool:
    """Claims the right to email a sign-up code to this inbox now; False if
    one went out within the cooldown. Claimed atomically before sending, so
    presses arriving together cannot each send a code."""
    return throttle.take(_CODE_COOLDOWN, "signup-code", throttle.private(ac.canonical_email(email_address)))


def _release_signup_code(email_address: str) -> None:
    """Nothing went out after all: the next press may try again."""
    throttle.give_back(_CODE_COOLDOWN, "signup-code", throttle.private(ac.canonical_email(email_address)))

# Each is one allowance shared by its two routes (an upload and a sample, an
# answer and a streamed answer), so switching route never doubles it.
INGEST_RATE_LIMIT = os.getenv("INGEST_RATE_LIMIT", "10/hour")
QUERY_RATE_LIMIT = os.getenv("QUERY_RATE_LIMIT", "60/hour")
EVIDENCE_RATE_LIMIT = os.getenv("EVIDENCE_RATE_LIMIT", "20/hour")        # reading pictures is paid work
# Every caller's allowance across all routes (APP/ops/request_guard.py), far
# above what the app itself sends: presence every 3 minutes, the shell every
# minute, the admin console every 30 seconds.
DEFAULT_RATE_LIMIT = os.getenv("DEFAULT_RATE_LIMIT", "300/minute;5000/hour")
# Changing the folder catalog (and the person's own settings), and importing a whole bundle: tighter than the default, per person.
CATALOG_WRITE_RATE_LIMIT = os.getenv("CATALOG_WRITE_RATE_LIMIT", "60/minute;600/hour")
CATALOG_IMPORT_RATE_LIMIT = os.getenv("CATALOG_IMPORT_RATE_LIMIT", "10/minute;60/hour")
LOGIN_RATE_LIMIT = os.getenv("LOGIN_RATE_LIMIT", "10/minute")
PASSWORD_RESET_RATE_LIMIT = os.getenv("PASSWORD_RESET_RATE_LIMIT", "5/minute;20/hour")
# New accounts per visitor address per day. Generous enough for a shared
# network (an event's Wi-Fi), tight enough to stop mass sign-ups.
SIGNUP_RATE_LIMIT = os.getenv("SIGNUP_RATE_LIMIT", "20/day")

# The API docs (/docs, /redoc, /openapi.json) list every route, so they are off unless a
# developer asks for them on their own machine (ENABLE_API_DOCS=true). No deployed
# environment sets it (tests/test_browser_surface_config.py).
DEFAULT_CORS_ORIGINS = "http://localhost:3000"

# Starlette's UploadFile spools to disk past its threshold, so a huge upload
# doesn't blow up memory — but it still costs disk, network and embedding
# time. This is the same bound both /ingest routes read from raw_bytes.
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))

# How every upload is cut into passages. The server's choice, never the
# caller's: each passage is one paid embedding.
INGEST_CHUNK_SIZE = 1000
INGEST_CHUNK_OVERLAP = 150
INGEST_QUALITY_THRESHOLD = 4.0

# Request body caps (APP/ops/request_guard.py), enforced before anything is
# parsed. Room is left for the JSON or multipart wrapping around each limit.
_UPLOAD_PATHS = frozenset({"/ingest/async", "/admin/samples"})
_DEFAULT_BODY_BYTES = 1024 * 1024
_ENVELOPE_BYTES = 64 * 1024


def request_guard_caps(method: str, path: str) -> int:
    if path in _UPLOAD_PATHS:
        return MAX_UPLOAD_BYTES + 1024 * 1024
    if path.startswith("/state/"):
        return MAX_STATE_BYTES + _ENVELOPE_BYTES
    if path.startswith("/conversations/") and path.endswith("/notes"):
        return NoteSaveRequest.model_fields["content"].metadata[0].max_length * 4 + _ENVELOPE_BYTES   # 4 bytes per character at most
    return _DEFAULT_BODY_BYTES


def _signed_in(scope) -> bool:
    """A valid session token, checked before an upload is read. Only the
    signature and expiry: the route still does the full check."""
    token = auth.session_token(Request(scope))
    if token is None:
        return False
    try:
        auth.decode_access_token(token)
    except Exception:
        return False
    return True


def question_fingerprint(payload: QueryRequest) -> str:
    """What a question asks (its documents, in any order, and its text), so a question id names one question only."""
    docs = sorted({payload.document_id, *payload.document_ids})
    asked = [payload.document_id, docs, payload.question, payload.top_k]
    if payload.mode != "auto":                     # another way of answering is another question; "auto" keeps older fingerprints
        asked.append(payload.mode)
    return hashlib.sha256(json.dumps(asked).encode()).hexdigest()


def _checked_upload_size(file: UploadFile) -> None:
    """Rejects an oversized upload using the size the server already knows,
    before reading it into memory. The upload itself is spooled to disk."""
    size = file.size
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)}MB upload limit",
        )


def _hash_check_token(token: str) -> str:
    """The stored form of a demo request's private status token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _rate_limit_key(request: Request) -> str:
    """Keys rate limits by the authenticated user, not IP — login is
    mandatory, so every request that reaches these routes has one. Decodes
    the JWT directly rather than depending on get_current_user's Depends
    result, since slowapi's limit check isn't guaranteed to run after
    FastAPI's own dependency resolution. Falls back to IP only for the
    (already-401-bound) case of a missing/invalid token.
    """
    token = auth.session_token(request)
    if token is not None:
        try:
            return auth.decode_access_token(token)["sub"]
        except Exception:
            pass
    # The visitor's address as uvicorn resolved it behind Caddy (see
    # ac.client_ip). Hashed: the limits store never holds an IP address.
    return "ip:" + throttle.private(ac.client_ip(request))


# Counted in the same shared store as the cooldowns (APP/ops/throttle.py). A
# moving window: a burst straddling a window boundary cannot get double.
limiter = Limiter(key_func=_rate_limit_key, storage_uri=throttle.STORAGE_URI, strategy="moving-window")


structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(20),
    cache_logger_on_first_use=True,
)
logger = structlog.get_logger("rag_api")

# Serialises the check-and-set in /warmup so concurrent callers can't each
# start their own model load.
_warmup_lock = threading.Lock()

# At most this many documents are parsed and embedded at once. Each ingest is
# CPU- and memory-heavy (local parsing, embedding batches) and the replica has
# 2 vCPUs, so an unbounded burst of uploads slowed every other request.
INGEST_CONCURRENCY = max(1, int(os.getenv("INGEST_CONCURRENCY", "2")))
_ingest_pool = ThreadPoolExecutor(max_workers=INGEST_CONCURRENCY, thread_name_prefix="ingest")


def _init_database() -> None:
    """The API builds its own tables unless the deploy does (PostgreSQL: pg_setup, as the table owner, because the
    API's database role may not change the schema)."""
    if not os.getenv("DATABASE_SCHEMA_MANAGED"):
        db.init_db()


_SPOOL_PREFIXES = ("citely-upload-", "citely-sample-")
_LEFTOVER_AFTER_SECONDS = 3600


def _recover_interrupted_uploads(service) -> None:
    """Uploads the previous process left half done can never finish (their worker is gone): the documents are removed
    with their vectors, files and storage reservation, the jobs failed and the uploads given back (APP/ops/jobs.py)."""
    started = activity.STARTED_AT.timestamp()
    with db.as_service():
        documents = db.interrupted_ingests(started)
        for row in documents:
            service._discard_failed_ingest(row["id"], row["tenant_id"], row["reservation_id"])        # a workspace id: files are filed by workspace
        failed = jobs.recover_interrupted(started)
    if documents or failed:
        logger.warning("interrupted_uploads_recovered", documents=len(documents), jobs=failed)


def sweep_leftover_uploads(folder: str | None = None) -> int:
    """Removes upload and sample spools left by a process that stopped mid-job.
    Only ones older than an hour: a job still running elsewhere keeps its file."""
    folder = folder or tempfile.gettempdir()
    cutoff = time.time() - _LEFTOVER_AFTER_SECONDS
    removed = 0
    for entry in os.scandir(folder):
        if entry.name.startswith(_SPOOL_PREFIXES) and entry.is_file(follow_symlinks=False):
            try:
                if entry.stat(follow_symlinks=False).st_mtime < cutoff:
                    os.unlink(entry.path)
                    removed += 1
            except FileNotFoundError:
                pass
    return removed


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    environment_guard.check()      # before anything else: the wrong environment, or a missing secret, stops the start
    _init_database()
    leftovers = sweep_leftover_uploads()
    if leftovers:
        logger.warning("leftover_uploads_removed", count=leftovers)
    service = RAGService()
    app.state.rag_service = service
    _recover_interrupted_uploads(service)
    from APP.extraction.worker import Worker, enabled
    app.state.evidence_worker = Worker(service) if enabled() else None
    if app.state.evidence_worker:
        app.state.evidence_worker.start()
    app.state.collection_exists = service.collection_exists()
    if app.state.collection_exists:
        # The search filters need their payload indexes before the first
        # question, including indexes added by this release.
        from APP.rag.vector_store import ensure_payload_indexes

        async def _ensure_indexes() -> None:
            try:
                await asyncio.to_thread(ensure_payload_indexes, service.qdrant, service.settings.qdrant_collection)
            except Exception:  # noqa: BLE001 — never block or fail startup over it; searches recover on their own
                logger.exception("payload_indexes_not_ensured")
        # In the background: it must not add to the cold start.
        app.state.ensure_indexes_task = asyncio.create_task(_ensure_indexes())
    # Dependency probes run on their own thread from the start, so the first
    # /ready after a cold start reflects a real check rather than a guess.
    app.state.dependency_monitor = DependencyMonitor(service.settings.chat_health_ttl)
    app.state.dependency_monitor.start(lambda: app.state.rag_service)
    logger.info(
        "startup_complete",
        collection_name=service.settings.qdrant_collection,
        collection_exists=app.state.collection_exists,
    )
    from APP.accounts import orgs as org_jobs
    org_jobs.REMOVER = service.purge_document_artifacts          # the purge of deleted organizations removes files and vectors through it
    activity.requests_counter.start(on_tick=alerts.tick)       # the once-a-minute budget and alert evaluation (APP/ops/alerts.py)
    # Tags documents uploaded before automatic tagging, once, in the background.
    from APP.categorize import backlog as categorize_backlog
    app.state.categorize_backlog = categorize_backlog.start(service)
    activity.record("server.start", detail={
        "startup_ms": round((datetime.now(timezone.utc) - activity.STARTED_AT).total_seconds() * 1000),
        "revision": os.getenv("CONTAINER_APP_REVISION"), "commit": os.getenv("DEPLOYED_COMMIT"),
    })
    try:
        yield
    finally:
        if app.state.evidence_worker:
            app.state.evidence_worker.stop()
        app.state.dependency_monitor.stop()
        if app.state.categorize_backlog:
            app.state.categorize_backlog.stop()
        activity.requests_counter.stop()
        otp_email.drain(timeout=10)                  # queued sign-up codes and reset links go out first
        logger.info("shutdown_complete")


# ---- the question meter (Epic 03, story 3.2, T3.2.4; contract in docs/EPIC3-3.2-API.md) ----
# How long a question's reservation lives: as long as its claim stays fresh (APP/db.py QUESTION_STALE_SECONDS), fixed when the app starts.
QUESTION_RESERVATION_SECONDS = db.QUESTION_STALE_SECONDS
_REFUSAL_STATUS = {"in_progress": 409, "workspace_suspended": 403, "workspace_closed": 403,
                   "storage": 413, "max_upload_mb": 413, "max_pages_per_document": 413}


def _wait_words(left: timedelta) -> str:
    """"in 2 h 14 min": the exact wait, minutes rounded up so it is never shorter than the real one."""
    minutes = max(1, math.ceil(left.total_seconds() / 60))
    days, rest = divmod(minutes, 24 * 60)
    parts = [f"{days} day{'s' if days != 1 else ''}"] if days else []
    parts += [f"{rest // 60} h"] if rest // 60 else []
    parts += [f"{rest % 60} min"] if rest % 60 else []
    return "in " + " ".join(parts)


def _refusal_parts(refused: "gateway.Refused", workspace_id: str, now: datetime | None = None) -> tuple[int, dict, dict]:
    """The status, body and headers of a refusal, the same on every route: 429 for an allowance or rate limit, 413 for storage
    and size, 409 for a request another attempt is answering, 403 for a suspended or closed workspace."""
    now = now or datetime.now(timezone.utc)
    windows = allowance.windows(now)
    wait = max(0, int(refused.retry_after_seconds or 0))
    if refused.resets_at is not None:                   # the ledger said when the limit that refused frees up
        resets = refused.resets_at
    elif refused.key in ("credits_per_day", "uploads_per_day", "questions_per_document", "azure_daily_budget"):
        resets = windows["day_reset"]
    elif wait:
        resets = now + timedelta(seconds=wait)
    else:
        resets = None                                   # nothing resets: delete something, wait for the other attempt, or upgrade
    # No clock time in the words: the server cannot know the reader's time zone. The app shows resets_at in the reader's own time.
    local = _wait_words(resets - now) if resets else None
    detail = {
        allowance.FIVE_HOUR_CREDIT_LIMIT: f"You've reached your 5-hour question limit. It resets {local}." if local else "",
        "credits_per_day": f"You've reached today's question limit. It resets {local}." if local else "",
        "credits_per_week": f"You've reached this week's question limit. It resets {local}." if local else "",
        "questions_per_hour": f"You've asked {refused.limit} questions per hour, the most your plan allows. Try again in {max(1, -(-wait // 60))} min.",
        "questions_per_document": f"You've asked {refused.limit} questions about this document today, the most your plan allows. "
                                  f"It resets {local}." if local else "",
        "concurrent": "Another question is still being answered. Wait a moment, then ask again.",
        "in_progress": "This question is still being answered. Wait a moment, then try again.",
        "workspace_suspended": "This workspace is suspended, so it cannot ask or upload right now.",
        "workspace_closed": "This workspace is closed.",
        "storage": f"This file would take you over your {refused.limit // (1024 * 1024)} MB storage. Remove a document or ask your workspace owner.",
        "documents": f"You have {refused.used} documents. Delete one to add another, or see Plus (coming soon).",
        "pages_held": f"This file would take you over your {refused.limit} pages. Delete a document to add another, or see Plus (coming soon).",
        "uploads_per_day": f"You've reached today's upload limit. It resets {local}." if local else "",
        "max_upload_mb": f"Files can be up to {refused.limit} MB on your plan. This one is bigger.",
        "max_pages_per_document": f"Documents can have up to {refused.limit} pages on your plan. This one has {refused.used}.",
    }.get(refused.key) or "This limit is reached for now. Try again later."
    if refused.key in azure_cost.BUDGET_KEYS:
        detail = str(refused)
    if refused.public_detail:
        detail = refused.public_detail
    if local and (refused.public_detail or refused.key in azure_cost.BUDGET_KEYS):
        detail += f" It resets {local}."                # their words name no time: the exact wait is added here
    body = {"detail": detail, "limit_key": refused.key, "retry_after_seconds": wait,
            "resets_at": resets.strftime("%Y-%m-%dT%H:%M:%SZ") if resets else None, "plan": db.workspace_plan_id(workspace_id) or "free"}
    headers = {"X-Citely-Limit": refused.key, **({"Retry-After": str(wait)} if wait else {})}
    return _REFUSAL_STATUS.get(refused.key, 429), body, headers


def _open_question(workspace_id: str, user_id: str, request_key: str, document_ids: tuple, site_limited: bool, whole_run: int | None = None):
    """Reserves a question in the gateway (up to the ceiling, shrinking to any positive balance). Returns the
    entered context manager and its call; raises gateway.Refused before anything is reserved. A retry of the same request
    after a failure is its own attempt (the next call_seq): the question claim lets only one attempt run at a time."""
    attempt = db.ledger_attempts(workspace_id, request_key)
    ctx = gateway.Context(workspace_id, user_id, request_key, attempt, document_ids=tuple(sorted(document_ids)))
    # A whole-document calculation reserves its own estimate and may not shrink: a run that cannot be paid for does not start.
    manager = gateway.call(ctx, "question", points=whole_run or credits.CEILING,
                           min_points=whole_run or 1, ttl_seconds=QUESTION_RESERVATION_SECONDS, site_limited=site_limited)
    return manager, manager.__enter__()


def whole_run_points(service, actor: str, document_ids: list[str], question: str, mode: str, workspace: str,
                     limited: bool, own_key: bool = False) -> int | None:
    """The points a whole-document calculation reserves, or None for any other question. `question` is the question as routed
    (a follow-up carries the calculation it follows); a second question in the same message adds one ordinary answer. Over the page or file limit, or bigger than the plan's whole allowance (it could never start, so no
    reset time would help), it is refused here with an HTTPException (413), before anything is reserved or read by a model. The
    person's own key pays for the run, so only the page and size limits apply. Personal chat and an organization's shared chat
    both size a run here; `workspace` is the one whose plan pays."""
    if analysis_router.strategy(question, mode) != "whole_document":
        return None
    try:
        docs = service.analysis_docs(actor, document_ids)
        points = analysis_pipeline.estimate(docs, question)
    except analysis_pipeline.TooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Not found") from exc
    points += credits.CEILING if analysis_router.split_for_calculation(question)[1] else 0
    if not own_key:
        refuse_a_run_bigger_than_the_plan(docs, question, points, workspace, limited)
    return points


def refuse_a_run_bigger_than_the_plan(docs, question: str, points: int, workspace: str, limited: bool) -> None:
    values = entitlements.effective(workspace)
    caps = [(values[allowance.SHORT_CREDIT_PLAN_KEY], "your whole 5-hour question allowance"),
            (values["credits_per_week"], "your whole weekly question allowance")]
    if limited:
        caps.append((allowance.pool_limits("question")[1], "your whole daily share of the live demo's questions"))
    cap, what = min(caps)
    if points <= cap:
        return
    extra = points - analysis_pipeline.estimate(docs, question)              # another question asked with it
    fit = len(analysis_pipeline._scope(docs, question)[0]) * cap // points
    while fit >= 1 and analysis_pipeline.estimate(docs, f"pages 1 to {fit}") + extra > cap:
        fit -= 1
    hint = (f"Ask about fewer pages, for example “pages 1 to {fit}”." if fit >= 1 else
            "Even one page is more than that. Ask about one record instead.")
    raise HTTPException(status_code=413, detail=f"This calculation needs more than {what}, so it cannot run on your plan. {hint}")


def _end_upload(manager, error: BaseException | None) -> None:
    """Closes an upload's ledger entry: settled when the job finished (or failed after paid work started), released when it
    failed before any paid work (the gateway decides from `error`)."""
    if manager is not None:
        manager.__exit__(*((type(error), error, error.__traceback__) if error else (None, None, None)))


def _workspace_upload_gate(workspace_id: str, spool_path: str, filename: str, values: dict):
    """The workspace's limits on one upload, from its entitlements : file size and
    pages of the file first, then what the workspace already holds. Raises gateway.Refused naming the limit. Returns `admit(conn)`,
    which re-checks what is held inside the transaction that creates the job, under the workspace's lock, so two uploads arriving
    together cannot both take the last place."""
    size = os.path.getsize(spool_path)
    if size > values["max_upload_mb"] * 1024 * 1024:
        raise gateway.Refused("max_upload_mb", "file too big", used=size, limit=values["max_upload_mb"])
    with open(spool_path, "rb") as fh:
        raw = fh.read()
    try:
        ooxml_guard.preflight(raw, filename)              # page_count opens the archive, so it is checked first
    except ooxml_guard.UnsafeDocument as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    pages = usage.page_count(raw, filename)               # None when the format does not say: that check passes
    if pages is not None and pages > values["max_pages_per_document"]:
        raise gateway.Refused("max_pages_per_document", "too many pages", used=pages, limit=values["max_pages_per_document"])

    def room(held: dict) -> None:
        if held["documents"] >= values["uploads"]:
            raise gateway.Refused("documents", "documents held", used=held["documents"], limit=values["uploads"])
        if held["pages"] + (pages or 0) > values["pages_held"]:
            raise gateway.Refused("pages_held", "pages held", used=held["pages"], limit=values["pages_held"])

    room(db.workspace_holdings(workspace_id))             # the early answer, before anything is reserved

    def admit(conn) -> None:
        db.lock_workspace_holdings(conn, workspace_id)
        room(db.workspace_holdings(workspace_id))
    return admit


def _record_question(call: "gateway.Call", used: "meter.Meter") -> None:
    """What the question really used: tokens over every call (repair included, so the ledger shows the real cost); points over the
    answer and rewrite calls only; nothing for the user's own key or when no answer or rewrite call happened (a cache hit)."""
    everything = used.totals(meter.PURPOSES)
    charged = used.totals(("answer", "rewrite"))
    asked = any(r.purpose in ("answer", "rewrite") for r in used.records)
    run = getattr(used, "whole_run", None)
    price = (lambda i, o: min(credits.analysis_points(i, o), run)) if run else credits.question_points
    points = 0 if used.byo or not asked else price(charged.prompt_tokens, charged.completion_tokens)
    call.settle(input_tokens=everything.prompt_tokens, output_tokens=everything.completion_tokens, charged_points=points,
                measured=everything.measured)


def _embedding_gate(workspace_id: str, user_id: str | None, request_id: str, then=None):
    """The `on_start` of an embedding watch: runs before every embedding request goes out, so a kill switch or the budget pause stops
    the next paid call even inside a running upload (gateway.before_paid raises Refused), then `then()` (the upload's paid mark)."""
    def gate() -> None:
        gateway.before_paid(gateway.Context(workspace_id, user_id, request_id), "embedding")
        if then is not None:
            then()
    return gate


def _record_question_embedding(call: "gateway.Call", embedded: "embedding_meter.Meter") -> None:
    """What the question's own embedding really billed: one 0-point `embedding` line under the question's request id, beside the
    question's single reservation (it takes the next free sequence number, so a retry never collides). Nothing is recorded when the
    answer came without embedding. A failure here is logged and never raised: it is a measurement, the answer is already made, and
    the question's own entry is untouched."""
    if not embedded.calls:
        return
    entry = call.entry
    try:
        seq = db.ledger_attempts(entry["workspace_id"], entry["request_id"])
        with gateway.call(gateway.Context(entry["workspace_id"], entry["user_id"], entry["request_id"], seq), "embedding", units=0,
                          points=0, record_only=True) as line:
            line.settle(input_tokens=embedded.billed, charged_points=0, measured=embedded.measured)
    except Exception:  # noqa: BLE001 — see above
        logger.exception("question_embedding_not_recorded", request_id=entry["request_id"])


# Seconds of silence on a streamed answer before a ping line is written (the proxy cuts a silent connection at about 100).
HEARTBEAT_S = 15


def _answer_metered(manager, call, answer, *args, byo: bool = False, repeat=None, whole_run: int | None = None):
    """Runs the answer with a usage meter, inside the question's reservation, and closes the reservation on every path."""
    used = meter.start()
    used.byo = byo
    used.whole_run = whole_run
    try:
        usage.track(on_paid=call.paid)
        with azure_cost.scope(call.entry['workspace_id'], call.entry['user_id'], 'question'), embedding_meter.watch(on_start=_embedding_gate(call.entry['workspace_id'], call.entry['user_id'], call.entry['request_id'])) as embedded:       # the question's own embedding reports here, on this thread
            try:
                response = answer(*args)
            except BaseException as exc:
                if isinstance(exc, gateway.Refused) and exc.key in azure_cost.BUDGET_KEYS:
                    totals = used.totals(meter.PURPOSES)
                    call.settle(input_tokens=totals.prompt_tokens, output_tokens=totals.completion_tokens,
                                charged_points=0, measured=totals.measured)
                elif used.records or used.byo:
                    _record_question(call, used)
                raise
            else:
                _record_question(call, used)
            finally:
                _record_question_embedding(call, embedded)
    except BaseException as exc:
        manager.__exit__(type(exc), exc, exc.__traceback__)
        raise
    manager.__exit__(None, None, None)
    if repeat is not None:
        repeat.save(response)
    return response


def get_service(request: Request) -> RAGService:
    service = getattr(request.app.state, "rag_service", None)
    if service is None:
        service = RAGService()
        request.app.state.rag_service = service
        request.app.state.collection_exists = service.collection_exists()
    return service

def create_app() -> FastAPI:
    api_docs = os.getenv("ENABLE_API_DOCS", "").strip().lower() in ("1", "true", "yes")
    app = FastAPI(
        title="Local RAG API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if api_docs else None,
        redoc_url="/redoc" if api_docs else None,
        openapi_url="/openapi.json" if api_docs else None,
    )

    allowed_origins = [
        origin.strip()
        for origin in os.getenv("CORS_ALLOWED_ORIGINS", DEFAULT_CORS_ORIGINS).split(",")
        if origin.strip()
    ]

    @app.websocket("/ws/orgs")
    async def organization_live(socket: WebSocket):
        await org_live.socket_session(socket, allowed_origins)

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # Registered before the logging middleware below, so they run inside it: every
    # refusal is still logged and counted, and CORS (added last) still wraps it.
    app.add_middleware(request_guard.BodyLimit, caps=request_guard_caps,
                       needs_caller=lambda path: path in _UPLOAD_PATHS, caller_ok=_signed_in)
    # Outside BodyLimit: a cookie-authenticated change from a foreign origin is refused before any body is read.
    app.add_middleware(request_guard.CookieCsrf, origins=lambda: allowed_origins,
                       by_cookie=lambda scope: auth.bearer_token(Request(scope).headers) is None
                       and any(name in Request(scope).cookies for name in (auth.SESSION_COOKIE, auth.ADMIN_SESSION_COOKIE)))
    app.add_middleware(request_guard.DefaultLimit, rule=lambda: DEFAULT_RATE_LIMIT,
                       key=lambda scope: _rate_limit_key(Request(scope)))
    _changes = ("POST", "PUT", "PATCH", "DELETE")
    app.add_middleware(request_guard.DefaultLimit, rule=lambda: CATALOG_WRITE_RATE_LIMIT, name="catalog-write",
                       key=lambda scope: _rate_limit_key(Request(scope)),
                       applies=lambda scope: scope["method"] in _changes and (
                           scope["path"].startswith("/catalog") or scope["path"] == "/me/profile"
                           or (scope["path"].startswith("/documents/") and scope["path"].endswith("/category"))))
    app.add_middleware(request_guard.DefaultLimit, rule=lambda: CATALOG_IMPORT_RATE_LIMIT, name="catalog-import",
                       key=lambda scope: _rate_limit_key(Request(scope)),
                       applies=lambda scope: scope["method"] == "POST" and scope["path"] == "/catalog/import")
    app.add_middleware(request_guard.DevKeyGate, key=lambda: os.getenv("DEV_API_KEY", ""))

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid4()))
        start = time.perf_counter()
        request.state.request_id = request_id
        # Who is asking, as a keyed hash (never the address): gateway.call counts the paid-call attempts of one address (the address alert).
        alerts.CLIENT.set(throttle.private(ac.client_ip(request)))
        response = None
        try:
            response = await call_next(request)
            return response
        except Exception:
            # Handled here rather than left to Starlette's ServerErrorMiddleware.
            # That one sits outside every user middleware, including CORS, so the
            # 500 it produces carries no Access-Control-Allow-Origin — the browser
            # then blocks the response and the caller sees a generic network
            # failure instead of the actual error. Returning it from inside means
            # CORS still wraps it and the real detail reaches the client.
            logger.exception("unhandled_exception", request_id=request_id)
            response = JSONResponse(
                status_code=500,
                content={"detail": "Internal server error", "request_id": request_id},
            )
            return response
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            status_code = getattr(response, "status_code", 500)
            activity.requests_counter.add(request.url.path, status_code)
            # By route template ("/documents/{document_id}"), never the real path, which holds ids.
            route = getattr(request.scope.get("route"), "path", None) or "unmatched"
            metrics.incr("api.requests", route=route, status_class=f"{status_code // 100}xx")
            metrics.timing("api.request_ms", duration_ms, route=route)
            if status_code in _REFUSED_STATUSES:
                metrics.incr("api.refused", route=route, status=status_code)
            # Set by a sign-in (the token), "" by a sign-out (clear); see _token_response, logout and sign_out_everywhere.
            session = getattr(request.state, "session_cookie", None)
            if response is not None and session is not None:
                (auth.set_session_cookie(response, request, session) if session
                 else auth.clear_session_cookie(response, request))
            trusted_browser = getattr(request.state, "trusted_browser_cookie", None)
            if response is not None and trusted_browser is not None:
                (auth.set_trusted_browser_cookie(response, request, trusted_browser, access.trusted_browser_days())
                 if trusted_browser else auth.clear_trusted_browser_cookie(response, request))
            if response is not None:
                response.headers["X-Request-ID"] = request_id
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.headers["X-Frame-Options"] = "DENY"
                response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
            logger.info(
                "request_complete",
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                status_code=status_code,
                duration_ms=duration_ms,
            )

    # Added last on purpose: add_middleware prepends, so the last one registered
    # ends up outermost and therefore wraps the error handling above.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,   # the session cookie; only ever with the explicit origin list above, never "*"
        # PUT is what the workspace state store writes with; without it the
        # browser's preflight fails before the request is ever sent.
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization", "X-Request-ID", "X-OpenAI-Api-Key", "X-Check-Token", "X-Dev-Key", "X-Session-Transport",
                       "X-Citely-Client",     # the admin console's sign-ins get the console's own cookie (auth.ADMIN_SESSION_COOKIE)
                       "X-Citely-Workspace",    # which workspace the request acts in (APP/accounts/authz.py)
                       "X-Citely-Client"],      # the new frontend names itself; only it may start a catalog move (APP/catalog_api.py)
        # Lets the workspace tell a demo limit apart from a rate limit (both 429).
        expose_headers=["X-Citely-Limit", "X-Citely-Account", "X-Citely-Lock", "X-Request-ID"],
        # Every authenticated call needs a preflight, cached per address; the
        # default 10 minutes meant one extra round trip per view after a short
        # break. Two hours is the most Chrome keeps one.
        max_age=7200,
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        request_id = getattr(request.state, "request_id", str(uuid4()))
        logger.warning(
            "http_exception",
            request_id=request_id,
            status_code=exc.status_code,
            detail=str(exc.detail),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "request_id": request_id},
            headers=getattr(exc, "headers", None),   # e.g. Retry-After, X-Citely-Limit
        )

    def _printable(value):
        """The same data with any lone surrogate (what a malformed JSON string can decode to) replaced, so it can be written as UTF-8."""
        if isinstance(value, str):
            return value.encode("utf-8", "replace").decode("utf-8")
        if isinstance(value, list):
            return [_printable(item) for item in value]
        if isinstance(value, dict):
            return {key: _printable(item) for key, item in value.items()}
        return value

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        # FastAPI's own answer (422 with the list of errors, each echoing its input), except that input holding a lone surrogate
        # (malformed JSON text) is made printable: the default handler failed to encode it and the caller got a 500.
        return JSONResponse(status_code=422, content={"detail": _printable(jsonable_encoder(exc.errors()))})

    @app.exception_handler(EmbeddingCapacityError)
    async def embedding_capacity_handler(request: Request, exc: EmbeddingCapacityError):
        # The free embedding allowance for today is used up; nothing failed
        # that a retry tomorrow won't fix.
        request_id = getattr(request.state, "request_id", str(uuid4()))
        logger.warning("embedding_capacity_reached", request_id=request_id)
        return JSONResponse(status_code=503, content={"detail": str(exc), "request_id": request_id})

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        request_id = getattr(request.state, "request_id", str(uuid4()))
        logger.exception("unhandled_exception", request_id=request_id)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": request_id},
        )

    def _health_snapshot(request: Request) -> HealthStatus:
        # Reads cached probe results only — never calls a dependency, so this
        # answers instantly even while Qdrant or the chat model is slow.
        monitor = getattr(request.app.state, "dependency_monitor", None)
        if monitor is None:
            # No lifespan (e.g. a bare TestClient): nothing has been probed.
            monitor = DependencyMonitor(60)
        snap = monitor.snapshot()
        deps = snap["dependencies"]
        service = getattr(request.app.state, "rag_service", None)
        settings = getattr(service, "settings", None)
        return HealthStatus(
            status="ok",
            service="rag-api",
            qdrant=deps.get("qdrant", {}).get("state", "unknown"),
            openai=deps.get("openai", {}).get("state", "unknown"),
            collection_name=getattr(settings, "qdrant_collection", None),
            ready=snap["readiness"] == "ready",
            readiness=snap["readiness"],
            dependencies=deps,
            version=os.getenv("IMAGE_VERSION") or os.getenv("GIT_SHA", "unknown"),
            commit=os.getenv("DEPLOYED_COMMIT", "unknown"),
        )

    @app.get("/health", response_model=HealthStatus)
    async def health(request: Request) -> HealthStatus:
        """Liveness: 200 whenever the process can answer. Dependency state is
        included for display, but never checked here."""
        return _health_snapshot(request)

    @app.post("/warmup", status_code=202)
    async def warmup(request: Request) -> dict:
        """Pulls the embedding model and reranker into memory ahead of the first
        question.

        The app runs at minReplicas=0, so an idle period drops the replica and
        the next visitor pays a cold start. /health says nothing about that — it
        touches no model — so before this endpoint existed the entire model-load
        cost landed on whoever asked the first question. Called when the UI
        mounts, it spends that time while the page is being read instead.

        Returns immediately rather than blocking: the caller only needs the work
        started, and a request held open for a model load is exactly the kind of
        thing the ingress times out.
        """
        service = get_service(request)
        state = request.app.state

        # Unauthenticated by design — it has to be callable before sign-in, and
        # on the sign-in page is exactly when starting the wake is most useful.
        # That makes the guard necessary rather than tidy: without it every
        # request would spawn a thread, and a page refreshed a few times would
        # have several model loads racing each other. The Warmup machine
        # (APP/ops/warmup.py) lets exactly one caller begin.
        with _warmup_lock:
            warmup = getattr(state, "warmup", None)
            if warmup is None:
                warmup = state.warmup = Warmup()
        if not warmup.begin():
            return {"status": "warm" if warmup.state == "warm" else "warming"}

        def _warm() -> None:
            ok = False
            metrics.incr("ai.unbilled_call", purpose="warmup")       # billed to no workspace and never refused: counted here instead of the ledger
            try:
                service.embedding_provider.embed_query("warmup")
                warm_reranker()
                ok = True
                logger.info("warmup_complete")
            except Exception:
                # Best-effort: a failed warmup must not affect real requests,
                # which load the same models lazily anyway.
                logger.exception("warmup_failed")
            finally:
                # A failure goes back to cold, so it can be retried rather than
                # latching the app into "warming" forever.
                warmup.finish(ok)

        threading.Thread(target=_warm, name="warmup", daemon=True).start()
        return {"status": "warming"}

    @app.get("/ready", response_model=HealthStatus)
    async def ready(request: Request):
        """Readiness: 200 only when every dependency's latest probe is "up" and
        fresh. 503 while starting, degraded, or stale, with the same body so the
        caller can show why."""
        status = _health_snapshot(request)
        if not status.ready:
            return JSONResponse(status_code=503, content=status.model_dump())
        return status

    @app.get("/workspace/allowance", dependencies=[Depends(authorized('list_documents'))])
    def workspace_allowance(current_user=Depends(get_current_user)) -> dict:
        """The allowance of the workspace this request acts in (docs/EPIC3-3.2-API.md): percentages and held counts, never points."""
        return allowance.snapshot(db._ws(current_user["id"]), user_id=current_user["id"])

    @app.post("/workspace/upgrade-feedback", dependencies=[Depends(authorized("list_documents"))])
    @limiter.limit("8/hour")
    def upgrade_feedback(request: Request, payload: UpgradeFeedbackRequest, current_user=Depends(get_current_user)) -> dict:
        user_id, workspace = current_user["id"], db._ws(current_user["id"])
        feedback = payload.feedback.strip()
        saved = db.save_upgrade_feedback(user_id, workspace, str(payload.submission_id), feedback, payload.pay, payload.notify)
        if saved == "conflict":
            raise HTTPException(status_code=409, detail="This submission has already been saved.")
        # The claim says whether this call may mail: not while another attempt holds it, not once it was sent, and not past the
        # person's daily mail cap. A retry after a crash or a failed mail claims it again (db "feedback notices").
        if db.claim_feedback_notice(user_id, str(payload.submission_id), day_start=allowance.windows()["day_start"]):
            notify_upgrade_feedback(user_id, current_user["email"], workspace, str(payload.submission_id), feedback, payload.pay, payload.notify)
        return {"saved": True}

    @app.get("/me/usage")
    def my_usage(current_user=Depends(get_current_user)) -> dict:
        return usage.snapshot(current_user)

    @app.get("/me")
    def me(current_user=Depends(get_current_user)) -> dict:
        """Who this session is, as the server knows it now: the frontend's only source for identity, status and
        whether the current privacy policy is accepted."""
        return {"id": current_user["id"], "email": current_user["email"], "name": current_user["display_name"], "status": current_user["status"],
                "is_admin": ac.is_admin_email(current_user["email"]),
                "privacy_policy_accepted": db.has_accepted_privacy_policy(current_user, PRIVACY_POLICY_VERSION),
                "privacy_policy_version": PRIVACY_POLICY_VERSION,
                "accepted_privacy_policy_version": current_user["privacy_policy_version"]}

    @app.get("/me/trusted-browsers")
    def my_trusted_browsers(current_user=Depends(get_current_user)) -> dict:
        return {"items": [dict(r) for r in db.list_trusted_browsers(current_user["id"])]}

    @app.delete("/me/trusted-browsers/{browser_id}")
    def remove_my_trusted_browser(browser_id: str, current_user=Depends(get_current_user)) -> dict:
        if not db.remove_trusted_browser(current_user["id"], browser_id):
            raise HTTPException(status_code=404, detail="Not found.")
        return {"removed": True}

    @app.post("/me/sign-out-everywhere")
    def sign_out_everywhere(request: Request, current_user=Depends(get_current_user)) -> dict:
        db.end_all_sessions(current_user["id"])
        presence.end(current_user["id"])
        activity.record("auth.signed_out_everywhere", request=request, user=current_user)
        request.state.session_cookie = ""
        request.state.trusted_browser_cookie = ""
        return {"signed_out": True}

    # The workspace signs out with /auth/logout, the admin console with /admin/session/logout: each ends only its
    # own session (the console's cookie is only sent to /admin/*, see auth.ADMIN_SESSION_COOKIE).
    @app.post("/admin/session/logout")
    @app.post("/auth/logout")
    def logout(request: Request, current_user=Depends(get_current_user)) -> dict:
        token = auth.session_token(request)
        if token is None:  # kept explicit even though the dependency already rejects it
            raise HTTPException(status_code=401, detail="Missing or malformed Authorization header")
        auth.revoke_session(token, current_user["id"])
        activity.record("auth.logout", request=request, user=current_user)
        request.state.session_cookie = ""
        return {"signed_out": True}

    @app.post("/auth/session")
    def session_from_token(request: Request, current_user=Depends(get_current_user)) -> dict:
        """One-time move of a browser that still holds a stored token: the Bearer token is traded for the cookie."""
        if auth.bearer_token(request.headers) is None:
            raise HTTPException(status_code=401, detail="Missing or malformed Authorization header")
        # Preserve the original expiry. This endpoint migrates storage, it
        # does not silently renew a seven-day session.
        request.state.session_cookie = auth.bearer_token(request.headers)
        return {"signed_in": True}

    @app.post("/me/presence", status_code=204)
    def presence_signal(request: Request, payload: PresenceSignal, current_user=Depends(get_current_user)) -> Response:
        """Where one workspace tab stands: active (about once a minute while
        it is visible and in use), idle, hidden, closed, or signed out in
        this browser. The only source of "online" in the admin console."""
        if payload.state == "signed_out":
            presence.sign_out(current_user["id"], payload.browser, payload.tab)
            return Response(status_code=204)
        if payload.tab is None:
            raise HTTPException(status_code=422, detail="A tab id is required.")
        accepted = presence.signal(current_user["id"], payload.tab, payload.browser, payload.seq, payload.state)
        # A page can claim a first visit as often as it likes: one start per account per half hour.
        if accepted and payload.first and payload.state == "active" and \
                throttle.take(_SESSION_START_RULE, "session-start", throttle.private(current_user["id"])):
            activity.record("session.start", request=request, user=current_user, timezone_name=payload.timezone,
                            detail={"path": payload.path} if payload.path else None)
        return Response(status_code=204)

    @app.post("/ingest/async", response_model=IngestJobStatus, status_code=202, dependencies=[Depends(authorized('upload'))])
    @limiter.shared_limit(lambda: INGEST_RATE_LIMIT, scope="ingest")
    def ingest_async(
        request: Request,
        file: UploadFile = File(...),
        client_upload_id: str | None = Form(None, max_length=100),
        space_id: str | None = Form(None, pattern=r"^[A-Za-z0-9_.:-]{1,64}$"),
        folder_id: str | None = Form(None, pattern=r"^[A-Za-z0-9_.:-]{1,64}$"),
        collection_id: list[str] = Form(default_factory=list),
        current_user=Depends(get_current_user),
    ) -> IngestJobStatus:
        """Non-blocking ingest: returns a job id immediately, poll
        /ingest/jobs/{id} for the outcome.

        POST /ingest stays synchronous and is still fine for ordinary
        documents (a 44-page PDF is ~93s). This exists because ingest time
        scales with document size while Azure Container Apps' ingress cuts
        requests at ~240s, and Phase 3's parser router adds per-file OCR calls
        on top — so large documents need a path that isn't bounded by an HTTP
        timeout at all.
        """
        get_service(request)          # refuse before spooling the upload when the service is not ready
        collections = _upload_collections(collection_id)
        _checked_upload_size(file)
        # A queued job waits for a worker as a temp file on the container's own
        # disk (not the SMB share), so a burst of uploads doesn't hold every
        # payload in memory at once. It is read only when the job starts.
        spool = tempfile.NamedTemporaryFile(prefix="citely-upload-", delete=False)
        try:
            with spool:
                shutil.copyfileobj(file.file, spool, length=1024 * 1024)
            size = os.path.getsize(spool.name)
            if size == 0:
                raise HTTPException(status_code=400, detail="Uploaded file is empty")
            if size > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)}MB upload limit",
                )
        except BaseException:
            os.unlink(spool.name)
            raise

        return _queue_ingest(request, current_user, spool.name, file.filename or "upload",
                             client_upload_id=client_upload_id, source="upload", destination=(space_id, folder_id), collections=collections)

    _COLLECTION_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
    MAX_UPLOAD_COLLECTIONS = 20

    def _upload_collections(ids: list[str]) -> tuple[str, ...]:
        """The collections an upload names, checked like every other id on the route; kept in order, without repeats."""
        if len(ids) > MAX_UPLOAD_COLLECTIONS or not all(_COLLECTION_ID.fullmatch(i) for i in ids):
            raise HTTPException(status_code=422, detail="Collections are named by up to 20 short ids.")
        return tuple(dict.fromkeys(ids))

    def _queue_ingest(request: Request, current_user, spool_path: str, filename: str, *, client_upload_id: str | None = None,
                      source: str = "upload", destination: tuple[str | None, str | None] = (None, None),
                      collections: tuple[str, ...] = ()) -> IngestJobStatus | JSONResponse:
        """Checks limits, counts the upload, reserves its storage and queues the ingest of a file
        already spooled to local disk. Takes ownership of spool_path. The person who uploads (`owner_id`) and the workspace that
        owns the document (`workspace`, the one authorized() bound for this request) are kept apart."""
        service = get_service(request)
        owner_id = current_user["id"]
        workspace = db._ws(owner_id)
        country = activity.country_of(ac.client_ip(request))
        reservation_id = upload_manager = None
        job_id = str(uuid4())                       # keys the upload's ledger entry and its embedding lines
        try:
            earlier = job_store.live_with_key(owner_id, client_upload_id) if client_upload_id else None
            if earlier is not None:
                os.unlink(spool_path)
                return IngestJobStatus(**earlier.to_dict())
            values = entitlements.effective(workspace)
            admit = _workspace_upload_gate(workspace, spool_path, filename, values)
            if originals.ORIGINALS_ENABLED:
                # Before the 202, so a full storage is a real 413 and not a job that fails later.
                cap = values["storage_mb"] * 1024 * 1024
                try:
                    reservation_id = db.reserve_storage(workspace, "", os.path.getsize(spool_path), cap)
                except db.StorageQuotaExceeded as exc:
                    raise gateway.Refused("storage", str(exc), limit=cap) from exc
            manager = gateway.call(gateway.Context(workspace, owner_id, job_id), "upload", units=1, points=0,
                                   ttl_seconds=jobs.JOB_STALE_SECONDS, site_limited=usage.is_limited(current_user))
            upload_call = manager.__enter__()
            upload_manager = manager
            job, created = job_store.create_once(owner_id, filename, client_upload_id, destination=destination, collection_ids=collections,
                                                 reservation_id=reservation_id, job_id=job_id, admit=admit)
            if not created:
                # A retry of an upload that already arrived: report that job, ingest nothing, and don't count it twice.
                if reservation_id:
                    db.release_reservation(reservation_id)
                    reservation_id = None
                _end_upload(upload_manager, RuntimeError("the upload already has a job"))
                os.unlink(spool_path)
                return IngestJobStatus(**job.to_dict())
        except BaseException as exc:
            try:
                if reservation_id:
                    db.release_reservation(reservation_id)
            finally:
                try:
                    _end_upload(upload_manager, exc)
                finally:
                    os.unlink(spool_path)
            if isinstance(exc, gateway.Refused):
                status, body, headers = _refusal_parts(exc, workspace)
                return JSONResponse(status_code=status, content=body, headers=headers)
            raise

        def _run() -> None:
            # A pool thread starts with no tenant: this job is for one workspace, run as the person who uploaded.
            with db.as_tenant(workspace, owner_id):
                _ingest(job)

        def _close_upload(error: BaseException | None) -> None:
            """Settles or releases the upload's ledger entry. A failure to do so is logged, never raised: the entry's own expiry
            (db.ledger_expire) settles it if paid work started and releases it otherwise."""
            try:
                _end_upload(upload_manager, error)
            except Exception:  # noqa: BLE001 — see above
                logger.exception("upload_ledger_entry_not_closed", job_id=job.id)

        seq = [0]                                    # the embedding lines of this job: call_seq 1, 2, ... (0 is the upload entry's)

        def _record_embedding(tokens: int, measured: bool) -> None:
            """One embedding call's real billed tokens, in the ledger under this job, charged nothing."""
            seq[0] += 1
            with gateway.call(gateway.Context(workspace, owner_id, job.id, seq[0]), "embedding", units=0, points=0, record_only=True) as line:
                line.settle(input_tokens=tokens, charged_points=0, measured=measured)

        def _record_ocr(pages: int, micro_usd: int) -> None:
            """One paid OCR read's real pages and estimated cost, in the ledger under this job, charged nothing. The upload entry
            already covers the paid mark; this line is the cost's own record."""
            seq[0] += 1
            with gateway.call(gateway.Context(workspace, owner_id, job.id, seq[0]), "ocr", units=pages, points=0, record_only=True) as line:
                line.settle(charged_points=0, micro_usd=micro_usd, measured=True)

        def _ocr_gate() -> str | None:
            """None, or the pause message, when a kill switch or the budget pause refuses paid OCR for this upload (asked before a
            parse child starts and carried into it: APP/ops/paid.py)."""
            try:
                gateway.before_paid(gateway.Context(workspace, owner_id, job.id), "ocr")
            except gateway.Refused as refused:
                return refused.public_detail or str(refused)
            return None

        def _ingest(job) -> None:
            if not job_store.mark(job.id, jobs.RUNNING):
                # Already failed before a worker got to it (and its upload and storage given back): nothing to do.
                os.unlink(spool_path)
                _close_upload(RuntimeError("the job failed before it started"))
                return
            # The upload's ledger entry is marked paid just before the first paid call: the parse that reaches paid OCR, or the
            # first embedding request. Failing before that releases it.
            mark_paid = upload_call.paid
            usage.track(on_paid=mark_paid, on_ocr=_record_ocr, before_ocr=_ocr_gate)
            try:
                with open(spool_path, "rb") as fh:
                    payload = fh.read()
                with embedding_meter.watch(on_start=_embedding_gate(workspace, owner_id, job.id, then=mark_paid), on_call=_record_embedding):
                    result = service.ingest(
                        owner_id=owner_id,
                        workspace_id=workspace,
                        reservation_id=reservation_id,
                        filename=filename,
                        raw_bytes=payload,
                        chunk_size=INGEST_CHUNK_SIZE,
                        chunk_overlap=INGEST_CHUNK_OVERLAP,
                        quality_threshold=INGEST_QUALITY_THRESHOLD,
                        max_pages=values["max_pages_per_document"],
                        max_pages_held=values["pages_held"],
                        destination=(job.space_id, job.folder_id, job.collection_ids),        # from the job, so a retried upload keeps its first destination
                    )
                _close_upload(None)
                if not job_store.mark(job.id, jobs.SUCCEEDED, result=result.model_dump()):
                    logger.warning("ingest_finished_after_its_job_failed", job_id=job.id)
            except Exception as exc:  # noqa: BLE001 — surfaced via job.error
                logger.exception("ingest_job_failed", job_id=job.id)
                if reservation_id:
                    db.release_reservation(reservation_id)             # a no-op when ingest already gave it back
                _close_upload(exc)
                job_store.mark(job.id, jobs.FAILED, error=exc.public_detail if isinstance(exc, gateway.Refused) and exc.public_detail else str(exc))
            else:
                # Recorded after the job is marked done, and never able to fail it.
                activity.record("upload", user=current_user, country=country,
                                detail={"kind": getattr(result, "file_type", None), "pages": getattr(result, "pages", None),
                                        "bytes": len(payload), "source": source})
            finally:
                try:
                    os.unlink(spool_path)
                except FileNotFoundError:
                    pass

        # Queued on a bounded pool: the response returns immediately, but at most
        # INGEST_CONCURRENCY documents are parsed/embedded at once, so a burst of
        # uploads can't starve request handling on this small single replica.
        # Jobs waiting for a worker stay "queued" until _run marks them running.
        _ingest_pool.submit(_run)
        return IngestJobStatus(**job.to_dict())

    # ----------------------------------------------------------------- #
    # Sample documents: chosen in Upload, ingested like any upload (and
    # counted against the same limits). The admin manages the library.
    # ----------------------------------------------------------------- #

    @app.get("/samples")
    def list_samples(current_user=Depends(get_current_user)) -> dict:
        groups: dict[str, list] = {}
        for row in db.list_samples():
            groups.setdefault(row["kind"], []).append({"id": row["id"], "name": row["name"], "filename": row["filename"],
                                                       "kind": row["kind"], "bytes": row["bytes"]})
        return {"groups": [{"kind": k, "items": v} for k, v in sorted(groups.items())]}

    @app.post("/samples/{sample_id}/use", response_model=IngestJobStatus, status_code=202, dependencies=[Depends(authorized('upload'))])
    @limiter.shared_limit(lambda: INGEST_RATE_LIMIT, scope="ingest")
    def use_sample(request: Request, sample_id: str, client_upload_id: str | None = None,
                   collection_id: list[str] = Query(default_factory=list), current_user=Depends(get_current_user)) -> IngestJobStatus:
        collections = _upload_collections(collection_id)
        spool_path, filename = admin_api.spool_sample(sample_id)
        return _queue_ingest(request, current_user, spool_path, filename, client_upload_id=client_upload_id, source="sample", collections=collections)

    @app.get("/ingest/jobs/{job_id}", response_model=IngestJobStatus, dependencies=[Depends(authorized('upload', 'job', 'job_id'))])
    def ingest_job_status(job_id: str, current_user=Depends(get_current_user)) -> IngestJobStatus:
        job = job_store.get(job_id, current_user["id"])
        if job is None:
            # Same 404 whether the job never existed or belongs to someone
            # else, so a job id can't be probed to discover other users' work.
            raise HTTPException(status_code=404, detail="Job not found")
        return IngestJobStatus(**job.to_dict())

    async def _finish_answer(request: Request, payload: QueryRequest, current_user, response: QueryResponse,
                             workspace: str, request_key: str, opened_at: datetime) -> QueryResponse:
        """What happens after every answer, streamed or not: an answer the
        system couldn't give is not counted (up to a daily cap), and each
        question is recorded for the admin console."""
        documents = len({payload.document_id, *payload.document_ids})
        if response.answer in (UNVERIFIED_ANSWER, LIMITED_CONTEXT):
            # The system couldn't produce an answer (the check failed, or the
            # passages didn't hold one): not something the person used up, so
            # the question is given back and the attempt recorded for the
            # admin console. Capped per account per day, so asking things the
            # document can't answer is not a way to ask without limit.
            kind = "question.unverified" if response.answer == UNVERIFIED_ANSWER else "question.unanswered"
            refunded = await asyncio.to_thread(db.ledger_refund, workspace, request_key, reason=kind.split(".", 1)[1],
                                               day_start=allowance.windows(opened_at)["day_start"], cap=allowance.MAX_UNANSWERED_REFUNDS)
            await asyncio.to_thread(activity.record, kind, request=request, user=current_user,
                                    detail={"documents": documents, "refunded": refunded})
        else:
            await asyncio.to_thread(activity.record, "question", request=request, user=current_user, detail={"documents": documents})
        return response.model_copy(update={"request_id": getattr(request.state, "request_id", response.request_id)})

    def _answer_error(exc: BaseException) -> HTTPException | None:
        if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
            # Not 401: the app reads that as "your session ended" and signs the person out.
            return HTTPException(status_code=422, detail="The AI provider rejected the API key. Check it and try again.")
        if isinstance(exc, FileNotFoundError):
            return HTTPException(status_code=404, detail=str(exc))
        if isinstance(exc, analysis_pipeline.Cancelled):
            return HTTPException(status_code=409, detail="The calculation was stopped.")
        if isinstance(exc, RuntimeError):
            return HTTPException(status_code=422, detail=str(exc))
        return None

    def _require_owned_documents(payload: QueryRequest, current_user) -> None:
        """Every document a question names is one of the caller's, checked before anything is
        reserved or run. The same 404 for a stranger's, an unknown and a malformed id, so ids
        cannot be probed."""
        for document_id in {payload.document_id, *payload.document_ids}:
            try:
                uuid.UUID(document_id)
            except ValueError:
                raise HTTPException(status_code=404, detail="Document not found") from None
            if db.get_document(document_id, current_user["id"]) is None:
                db.record_denial(current_user["id"], "document", "ask", "unknown_document")    # a guess at an id counts toward the burst alert
                raise HTTPException(status_code=404, detail="Document not found")

    def _claim_question(payload: QueryRequest, current_user) -> QueryResponse | None:
        """The answer kept for a question this browser already asked (a retry), or None when this request
        answers it. A question still being answered by another request is refused, never answered twice."""
        if payload.client_question_id is None:
            return None
        state, stored = db.claim_question(current_user["id"], payload.client_question_id, question_fingerprint(payload))
        if state == "answered":
            return QueryResponse.model_validate_json(stored)
        if state == "other":
            raise HTTPException(status_code=409, detail="This question id was already used for a different question. Ask again.")
        if state == "busy":
            raise HTTPException(status_code=409, detail="This question is still being answered. Wait a moment, then try again.")
        return None

    def _forget_question(payload: QueryRequest, current_user) -> None:
        if payload.client_question_id is not None:
            db.drop_question(current_user["id"], payload.client_question_id)

    def _remember_answer(payload: QueryRequest, current_user, response: QueryResponse) -> None:
        if payload.client_question_id is not None:
            db.finish_question(current_user["id"], payload.client_question_id, response.model_dump_json())

    def _repeat_answer(payload: QueryRequest, current_user, provider_key: str | None):
        user_id = current_user["id"]
        try:
            # A whole-document calculation is never answered from (or kept in) the repeat cache: it is sized and priced as a run.
            repeat = answer_cache.Repeat(user_id, payload, enabled=not provider_key and analysis_router.strategy(_routed(payload, user_id), payload.mode) != "whole_document",
                                         timeout=QUESTION_RESERVATION_SECONDS)
            if repeat.busy:
                raise HTTPException(status_code=409, detail="This question is still being answered. Try again shortly.")
            if repeat.answer is not None:
                if not authz.authorize(user_id, "ask", tenant_id=db._ws(user_id)).allowed:
                    raise HTTPException(status_code=404, detail="Not found")
                _require_owned_documents(payload, current_user)
                # A duplicate is its own turn. A retry returns the turn that already exists.
                answer = repeat.answer
                sources = json.dumps([source.model_dump() for source in answer.sources])
                turn = db.create_chat_turn(payload.document_id, user_id, payload.question, answer.answer, sources,
                                           conversation_id=payload.conversation_id, client_question_id=payload.client_question_id)
                repeat.answer = answer.model_copy(update={"turn_id": turn})
                _remember_answer(payload, current_user, repeat.answer)
        except BaseException:
            _forget_question(payload, current_user)
            raise
        return repeat

    async def _refusal_response(refused: gateway.Refused, workspace: str) -> JSONResponse:
        status, body, headers = await asyncio.to_thread(_refusal_parts, refused, workspace)
        return JSONResponse(status_code=status, content=body, headers=headers)

    def _routed(payload: QueryRequest, user_id: str) -> str:
        """The question as the service routes it: a follow-up to this person's own last calculation carries that calculation."""
        return analysis_router.routed(payload.question, lambda: db.context_turns(payload.document_id, user_id, payload.conversation_id))

    def _whole_run_estimate(service, payload: QueryRequest, current_user, own_key: bool = False) -> int | None:
        user_id = current_user["id"]
        return whole_run_points(service, user_id, [payload.document_id, *payload.document_ids], _routed(payload, user_id), payload.mode,
                                db._ws(user_id), usage.is_limited(current_user), own_key)

    def _question_key(user_id: str, payload: QueryRequest) -> str:
        """One actor's billing identity for a named question. Unnamed questions each get their own server key."""
        if payload.client_question_id is None:
            return f"question:{uuid4().hex}"
        actor_and_question = f"{user_id}:{payload.client_question_id}".encode()
        return "question:" + hashlib.sha256(actor_and_question).hexdigest()

    @app.post("/query", response_model=QueryResponse, dependencies=[Depends(authorized('ask'))])
    @limiter.shared_limit(lambda: QUERY_RATE_LIMIT, scope="query")
    async def query(
        request: Request,
        payload: QueryRequest,
        current_user=Depends(get_current_user),
        x_openai_api_key: str | None = Header(default=None, alias="X-OpenAI-Api-Key"),
    ) -> QueryResponse:
        service = get_service(request)
        await asyncio.to_thread(_require_owned_documents, payload, current_user)
        replay = await asyncio.to_thread(_claim_question, payload, current_user)
        repeat = None
        if replay is None:
            repeat = await asyncio.to_thread(_repeat_answer, payload, current_user, x_openai_api_key)
            replay = repeat.answer
        if replay is not None:
            return replay.model_copy(update={"request_id": getattr(request.state, "request_id", replay.request_id)})
        workspace, request_key = db._ws(current_user["id"]), _question_key(current_user["id"], payload)   # the workspace authorized('ask') bound
        try:
            whole_run = await asyncio.to_thread(_whole_run_estimate, service, payload, current_user, bool(x_openai_api_key))
            # The person's own key pays for the run, so its points are not reserved; the page and size limits above still apply.
            manager, call = await asyncio.to_thread(_open_question, workspace, current_user["id"], request_key,
                                                   {payload.document_id, *payload.document_ids}, usage.is_limited(current_user),
                                                   None if x_openai_api_key else whole_run)
        except BaseException as exc:
            await asyncio.to_thread(repeat.close)
            await asyncio.to_thread(_forget_question, payload, current_user)
            if isinstance(exc, gateway.Refused):
                return await _refusal_response(exc, workspace)
            raise
        try:
            response = await asyncio.to_thread(_answer_metered, manager, call, service.answer, current_user["id"], payload,
                                               x_openai_api_key, byo=bool(x_openai_api_key), repeat=repeat, whole_run=whole_run)
        except BaseException as exc:
            await asyncio.to_thread(_forget_question, payload, current_user)
            if isinstance(exc, gateway.Refused):
                return await _refusal_response(exc, workspace)
            mapped = _answer_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        finally:
            await asyncio.to_thread(repeat.close)
        final = await _finish_answer(request, payload, current_user, response, workspace, request_key, call.entry["created_at"])
        await asyncio.to_thread(_remember_answer, payload, current_user, final)
        return final

    @app.post("/query/stream", dependencies=[Depends(authorized('ask'))])
    @limiter.shared_limit(lambda: QUERY_RATE_LIMIT, scope="query")
    async def query_stream(
        request: Request,
        payload: QueryRequest,
        current_user=Depends(get_current_user),
        x_openai_api_key: str | None = Header(default=None, alias="X-OpenAI-Api-Key"),
    ) -> StreamingResponse:
        """The same answer as /query, shown while it is written: one JSON
        object per line. {"type": "delta", "text"} is the checked answer so
        far (replace, don't append); {"type": "reset"} sets it aside while
        the answer is written again; then exactly one {"type": "done",
        "response"} with the final, checked answer, or {"type": "error",
        "status", "detail"}. Limits are checked before the stream starts, so
        "limit reached" is still an ordinary 429."""
        service = get_service(request)
        await asyncio.to_thread(_require_owned_documents, payload, current_user)
        replay = await asyncio.to_thread(_claim_question, payload, current_user)
        repeat = None
        if replay is None:
            repeat = await asyncio.to_thread(_repeat_answer, payload, current_user, x_openai_api_key)
            replay = repeat.answer
        if replay is not None:
            kept = replay.model_copy(update={"request_id": getattr(request.state, "request_id", replay.request_id)})
            line = json.dumps({"type": "done", "response": kept.model_dump(mode="json")}, ensure_ascii=False) + "\n"
            return StreamingResponse(iter([line]), media_type="application/x-ndjson",
                                     headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
        workspace, request_key = db._ws(current_user["id"]), _question_key(current_user["id"], payload)   # the workspace authorized('ask') bound
        try:
            whole_run = await asyncio.to_thread(_whole_run_estimate, service, payload, current_user, bool(x_openai_api_key))
            # The person's own key pays for the run, so its points are not reserved; the page and size limits above still apply.
            manager, call = await asyncio.to_thread(_open_question, workspace, current_user["id"], request_key,
                                                   {payload.document_id, *payload.document_ids}, usage.is_limited(current_user),
                                                   None if x_openai_api_key else whole_run)
        except BaseException as exc:
            await asyncio.to_thread(repeat.close)
            await asyncio.to_thread(_forget_question, payload, current_user)
            if isinstance(exc, gateway.Refused):  # before the stream starts
                return await _refusal_response(exc, workspace)
            raise
        loop = asyncio.get_running_loop()
        events: asyncio.Queue = asyncio.Queue()

        def on_event(kind: str, text: str | None) -> None:
            loop.call_soon_threadsafe(events.put_nowait, {"type": kind, **({"text": text} if text is not None else {})})

        async def run() -> None:
            try:
                response = await asyncio.to_thread(_answer_metered, manager, call, service.answer, current_user["id"], payload,
                                                   x_openai_api_key, on_event, byo=bool(x_openai_api_key), repeat=repeat, whole_run=whole_run)
            except BaseException as exc:  # noqa: BLE001 — reported in the stream, never swallowed
                await asyncio.to_thread(_forget_question, payload, current_user)
                if isinstance(exc, analysis_pipeline.Cancelled):    # the person's Stop: the work done is charged, the question can be asked again
                    if payload.client_question_id:
                        await asyncio.to_thread(cancel.clear, current_user["id"], payload.client_question_id)
                    await events.put({"type": "cancelled"})
                    return
                if isinstance(exc, gateway.Refused):    # after the stream started: one error line in the contract's shape
                    status, body, _ = await asyncio.to_thread(_refusal_parts, exc, workspace)
                    await events.put({"type": "error", "status": status,
                                      **{k: body[k] for k in ("detail", "limit_key", "retry_after_seconds", "resets_at")}})
                    return
                mapped = _answer_error(exc)
                if mapped is None:
                    logger.exception("query_stream_failed")
                await events.put({"type": "error", "status": mapped.status_code if mapped else 500,
                                  "detail": mapped.detail if mapped else "Internal server error"})
                return
            finally:
                await asyncio.to_thread(repeat.close)
            final = await _finish_answer(request, payload, current_user, response, workspace, request_key, call.entry["created_at"])
            await asyncio.to_thread(_remember_answer, payload, current_user, final)
            await events.put({"type": "done", "response": final.model_dump(mode="json")})

        async def lines():
            task = asyncio.create_task(run())
            try:
                # A first line at once, then a ping whenever nothing else was written for HEARTBEAT_S: the proxy in front
                # cuts a connection that is silent for about 100 seconds, and a calculation can be silent for longer.
                yield json.dumps({"type": "started", "stoppable": whole_run is not None}) + "\n"
                while True:
                    try:
                        event = await asyncio.wait_for(events.get(), HEARTBEAT_S)
                    except asyncio.TimeoutError:
                        yield json.dumps({"type": "ping"}) + "\n"
                        continue
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    if event["type"] in ("done", "error", "cancelled"):
                        break
            finally:
                # The reader left early: the answer still finishes (and is
                # saved to the conversation), it just isn't sent.
                if not task.done():
                    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)

        return StreamingResponse(lines(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})

    @app.post("/query/cancel", status_code=202, dependencies=[Depends(authorized('ask'))])
    @limiter.limit("120/hour")
    async def query_cancel(request: Request, payload: CancelRequest, current_user=Depends(get_current_user)) -> dict:
        """Asks a running whole-document calculation to stop before its next model call (the one after it is not started). The
        run ends with a `cancelled` line and is charged for the work done. 202: the stop is asked for, not yet carried out; a
        run that is already finished is not changed. Only the caller's own run can be stopped (the signal is scoped to the account)."""
        try:
            await asyncio.to_thread(cancel.request, current_user["id"], payload.client_question_id)
        except Exception:
            logger.exception("run_cancel_failed")
            raise HTTPException(status_code=503, detail="Stopping did not go through. Try again.") from None
        return {"requested": True}

    # ----------------------------------------------------------------- #
    # Auth — GitHub/Google OAuth, email+password+OTP. None of these
    # depend on get_current_user; they're what issues the JWT in the
    # first place.
    # ----------------------------------------------------------------- #

    @app.post("/demo-requests", status_code=202)
    @limiter.limit("3/hour")
    def demo_request(request: Request, payload: DemoRequest) -> dict:
        try:
            ac.check_signup_email(payload.email)
        except ac.EmailRejected as exc:
            activity.record("demo.request_refused", request=request, email=ac.normalize_email(payload.email),
                            detail={"reason": exc.reason})
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # A private token lets the requester ask later whether it was approved, without
        # an account. Only its hash is stored; the token is shown to them once, here.
        check_token = secrets.token_urlsafe(24)
        # The answer is the same whatever came before (nothing tells a stranger whether an address asked or was
        # declined). A repeat of a pending request still gets its own ticket but does not tell the admin again.
        repeat = db.admin_told_of_pending_demo_request(payload.email)
        request_id = db.create_demo_request(payload.name, payload.email, payload.phone, payload.comment,
                                            check_token_hash=_hash_check_token(check_token))
        activity.record("demo.request", request=request, email=ac.normalize_email(payload.email))
        if not repeat:
            deliver_demo_request(payload)           # raises when the notice cannot be sent: then the next try tells them
            db.mark_demo_request_notified(request_id)
        return {"detail": "Demo request sent for review", "request_id": request_id, "check_token": check_token}

    @app.get("/demo-requests/{request_id}/status")
    @limiter.limit("120/hour")
    def demo_request_status(request: Request, request_id: str, x_check_token: str | None = Header(default=None)) -> dict:
        # Same 404 for an unknown request, a wrong token and a missing token: nothing here
        # tells a stranger whether a request, or an email, exists.
        found = db.demo_request_status(request_id, _hash_check_token(x_check_token or "")) if x_check_token else None
        if found is None:
            raise HTTPException(status_code=404, detail="Not found")
        return {"status": found[0], "decided_at": found[1]}

    @app.post("/auth/github/callback", response_model=AuthTokenResponse)
    def github_callback(request: Request, payload: OAuthCallbackRequest) -> AuthTokenResponse:
        try:
            result = auth.exchange_github_code(payload.code)
        except auth.OAuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"GitHub sign-in failed: {exc}") from exc

        existed = (db.get_user_by_identity("github", result["provider_user_id"]) is not None
                   or _find_user(result["email"]) is not None)
        if not existed and email_policy.is_temporary(result["email"]):
            activity.record("auth.signup_refused", request=request, email=result["email"], detail={"method": "github", "reason": "disposable"})
            raise HTTPException(status_code=400, detail=email_policy.DISPOSABLE_MESSAGE)
        user_id = db.get_or_create_user_for_oauth(result["email"], "github", result["provider_user_id"], status="approved",
                                                  name=result.get("name"))
        user = _approve_social_sign_in(user_id, "github")
        if not existed:
            _account_created(request, user, "GitHub")
        return _sign_in(request, user, "github", payload.trusted_browsers)

    @app.post("/auth/google/callback", response_model=AuthTokenResponse)
    def google_callback(request: Request, payload: GoogleOAuthCallbackRequest) -> AuthTokenResponse:
        try:
            result = auth.exchange_google_code(payload.code, payload.redirect_uri)
        except auth.OAuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Google sign-in failed: {exc}") from exc

        existed = (db.get_user_by_identity("google", result["provider_user_id"]) is not None
                   or _find_user(result["email"]) is not None)
        if not existed and email_policy.is_temporary(result["email"]):
            activity.record("auth.signup_refused", request=request, email=result["email"], detail={"method": "google", "reason": "disposable"})
            raise HTTPException(status_code=400, detail=email_policy.DISPOSABLE_MESSAGE)
        user_id = db.get_or_create_user_for_oauth(result["email"], "google", result["provider_user_id"], status="approved",
                                                  name=result.get("name"))
        user = _approve_social_sign_in(user_id, "google")
        if not existed:
            _account_created(request, user, "Google")
        return _sign_in(request, user, "google", payload.trusted_browsers)

    def _approve_social_sign_in(user_id: str, method: str):
        """Google and GitHub accounts need no review: a new one is created approved, and a pending one (for example an
        email sign-up for the same inbox) is approved by this sign-in. Returns the account as it is now. Losing the move
        to another one (the admin declined it a moment earlier) is not an error: the status that won decides the sign-in."""
        user = db.get_user_by_id(user_id)
        if user["status"] == "pending":
            try:
                db.transition_account(user_id, "approve_by_social_sign_in", actor=user, detail={"method": method})
            except db.TransitionRefused:
                pass
            user = db.get_user_by_id(user_id)
        return user

    def _refuse_if_suspended(request: Request, user, method: str) -> None:
        """A suspended account gets no token, and the attempt is recorded so
        the admin console shows it."""
        if user["status"] == "suspended":
            activity.record("auth.login_blocked", request=request, user=user, detail={"method": method, "reason": "suspended"})
        refuse_suspended(user)

    def _issue_signup_link(email_address: str) -> bool:
        """Issues a sign-up link for this inbox and emails it. False when none went out because the inbox already has
        its live links (the earlier ones stay usable). If the email is not accepted the link is withdrawn (none exists
        that never went out) and the error is raised."""
        token = auth.generate_reset_token()                      # 32 random bytes
        token_hash = auth.hash_reset_token(token)
        if not db.issue_email_link("signup", email_address, token_hash):
            return False
        try:
            otp_email.send_signup_link_email(email_address, email_templates.build_signup_link_url(token))
        except Exception:
            db.withdraw_email_link(token_hash)
            raise
        return True

    def _find_user(email_address: str):
        """The account for an address however it is spelled: exactly, in
        lower case, or by the inbox it reaches (Gmail dots, "+tag")."""
        return (db.get_user_by_email(email_address)
                or db.get_user_by_email(ac.normalize_email(email_address))
                or db.get_user_by_canonical_email(ac.canonical_email(email_address)))

    def _signup_work(request: Request, email_address: str) -> None:
        """Everything in a sign-up that depends on whether the address has an account. Runs after the response is
        sent, so every sign-up takes the same time and answers the same words."""
        existing = _find_user(email_address)
        if existing is not None and existing["email_verified"]:
            return                                  # nothing is sent for an account that exists
        if existing is not None:
            # A row left from before sign-ups were held: it never became an account.
            db.delete_unverified_user(existing["id"])
        if not _claim_signup_code(email_address):
            return                                  # one link a minute per inbox; earlier links stay valid
        try:
            if not _issue_signup_link(email_address):
                _release_signup_code(email_address)
        except Exception as exc:
            _release_signup_code(email_address)
            if not isinstance(exc, otp_email.EmailCapped):
                raise
            return
        activity.record("auth.signup_started", request=request, email=email_address)

    @app.post("/auth/signup", status_code=201)
    @limiter.limit(SIGNUP_RATE_LIMIT)
    def signup(request: Request, payload: SignupRequest, background_tasks: BackgroundTasks) -> dict:
        if not ac.turnstile_passed(payload.turnstile_token, ac.client_ip(request)):
            raise HTTPException(status_code=400, detail="Please complete the human check and try again.")
        try:
            email_address = ac.check_signup_email(payload.email)
        except ac.EmailRejected as exc:
            activity.record("auth.signup_refused", request=request, email=ac.normalize_email(payload.email),
                            detail={"method": "email", "reason": exc.reason})
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if email_policy.is_personal(email_address):
            # Personal mailboxes sign up with Google or GitHub; passwords are for work addresses.
            raise HTTPException(status_code=400, detail=email_policy.PERSONAL_PASSWORD_MESSAGE)
        background_tasks.add_task(_signup_work, request, email_address)
        return {"detail": "If this address can sign up, a link to finish was sent"}

    LINK_INVALID = "This link is invalid or has expired. Ask for a new one."

    @app.post("/auth/email-link/inspect")
    @limiter.limit(OTP_RATE_LIMIT)
    def inspect_email_link(request: Request, payload: EmailLinkRequest) -> dict:
        """What a link is for and the address it was sent to, so its page can say so. Changes nothing and signs
        nobody in: opening a link, by a person or a mail scanner, never uses it."""
        row = db.read_email_link(auth.hash_reset_token(payload.token))
        if row is None:
            raise HTTPException(status_code=400, detail=LINK_INVALID)
        return {"purpose": row["purpose"], "email": row["email"]}

    @app.post("/auth/signup/complete", response_model=SignupCompleteResponse)
    @limiter.limit(OTP_RATE_LIMIT)
    def complete_signup(request: Request, payload: SignupCompleteRequest) -> SignupCompleteResponse:
        """Choosing a password: uses the link and creates the ordinary account in one step. Nobody is signed in by
        it, on any device: the person returns to the normal sign-in (password, then the emailed code)."""
        token_hash = auth.hash_reset_token(payload.token)
        row = db.read_email_link(token_hash, "signup")
        if row is None:
            raise HTTPException(status_code=400, detail=LINK_INVALID)
        problem = ac.password_problem(payload.password, row["email"])
        if problem:
            raise HTTPException(status_code=400, detail=problem)         # the link is not used by a refused password
        try:
            user_id = db.complete_signup_link(token_hash, auth.hash_password(payload.password), access.initial_status(row["email"]))
        except db.AccountExists:
            raise HTTPException(status_code=409, detail="An account already exists for this address. Sign in instead.")
        if user_id is None:
            raise HTTPException(status_code=400, detail=LINK_INVALID)     # used or expired between the look and the use
        _account_created(request, db.get_user_by_id(user_id), "email")
        return SignupCompleteResponse(detail="Account created. Sign in with your email and password.", email=row["email"])

    @app.post("/auth/login", response_model=AuthTokenResponse)
    @limiter.limit(LOGIN_RATE_LIMIT)
    def login(request: Request, payload: LoginRequest) -> AuthTokenResponse:
        # Counted per address in the shared store, whether or not it has an
        # account: so the lock never says which addresses do.
        failures = ("login-fail", throttle.private(ac.canonical_email(payload.email)))
        # The attempt is counted before the password is checked (one atomic step in the store), so a burst of
        # requests arriving together gets no more guesses than the rule allows. A correct password gives it back.
        if not throttle.take(LOGIN_FAILURE_RULE, *failures):
            raise HTTPException(status_code=423, detail=LOGIN_LOCKED_DETAIL)
        user = _find_user(payload.email)
        # A real check against a stand-in hash when there is no password to
        # check, so the time taken never says whether the account exists.
        stored = user["password_hash"] if user is not None and user["password_hash"] else _stand_in_password_hash()
        password_ok = auth.verify_password(payload.password, stored)
        if user is None or not user["password_hash"] or not password_ok:
            if user is not None:
                activity.record("auth.login_failed", request=request, user=user, detail={"method": "password"})
            raise HTTPException(status_code=401, detail="Incorrect email or password")
        if not user["email_verified"]:
            raise HTTPException(status_code=403, detail="Email not verified")
        throttle.give_back(LOGIN_FAILURE_RULE, *failures)
        return _sign_in(request, user, "password", [payload.trusted_browser] if payload.trusted_browser else [])

    def _bearer_login_requested(request: Request) -> bool:
        enabled = os.getenv("ALLOW_BEARER_LOGIN", "").strip().lower() in ("1", "true", "yes", "on")
        return enabled and request.headers.get("X-Session-Transport", "").strip().lower() == "bearer"

    def _token_response(request: Request, user) -> AuthTokenResponse:
        token = auth.create_access_token(user["id"], user["token_version"])
        request.state.session_cookie = token        # the response carries it as the HttpOnly cookie
        return AuthTokenResponse(
            access_token=token if _bearer_login_requested(request) else None,
            user_id=user["id"], email=user["email"], status=user["status"],
            privacy_policy_accepted=db.has_accepted_privacy_policy(user, PRIVACY_POLICY_VERSION),
            accepted_privacy_policy_version=user["privacy_policy_version"],
        )

    def _sign_in(request: Request, user, method: str, trusted: list[str]) -> AuthTokenResponse:
        """The last step of every sign-in. A suspended account gets nothing.
        An approved one confirms with an emailed code (when LOGIN_EMAIL_CODE
        is on) unless this browser is trusted. Pending and declined accounts
        are signed in to see their status, without a code."""
        _refuse_if_suspended(request, user, method)
        cookie_token = request.cookies.get(auth.TRUSTED_BROWSER_COOKIE)
        body_credentials = trusted if access.legacy_trust_open() else []   # after the sunset only the cookie counts
        candidates = ([cookie_token] if cookie_token else []) + body_credentials
        matched_trust = access.trusted_browser_token(user["id"], candidates)
        if matched_trust and matched_trust != cookie_token:
            # Counted with no account or address, so the owner can see before the sunset whether anyone still relies on it.
            activity.record("auth.legacy_trust_used", detail={"method": method})
        if matched_trust:
            request.state.trusted_browser_cookie = matched_trust
        if user["status"] in ("approved", "member_only") and access.login_code_required() and not matched_trust:
            if not throttle.allowed(CODE_FAILURE_RULE, "code-fail", user["id"]):
                raise HTTPException(status_code=423, detail=CODE_LOCKED_DETAIL)
            # Starts the resend cooldown. Signing in again always sends a fresh code.
            throttle.take(_CODE_COOLDOWN, "login-code", user["id"])
            try:
                ticket = _send_login_code(user)
            except Exception:
                throttle.give_back(_CODE_COOLDOWN, "login-code", user["id"])
                raise
            activity.record("auth.login_code_sent", request=request, user=user, detail={"method": method})
            return AuthTokenResponse(user_id=user["id"], email=user["email"], status=user["status"], code_required=True,
                                     ticket=ticket, sent_to=access.mask_email(user["email"]))
        activity.record("auth.login", request=request, user=user, detail={"method": method})
        return _token_response(request, user)

    def _send_login_code(user) -> str:
        """Sends a new sign-in code and returns its ticket. The email goes
        first: storing the code replaces the account's earlier ones, so a send
        that is refused (or capped) leaves the code already in the inbox valid."""
        code = auth.generate_otp_code()
        try:
            otp_email.send_login_code_email(user["email"], code)
        except otp_email.EmailCapped:
            raise HTTPException(status_code=429, detail="Too many sign-in codes were sent to this address. Try again in an hour.")
        code_id = db.create_login_code(user["id"], auth.hash_otp_code(code), ttl_minutes=access.LOGIN_CODE_MINUTES)
        return access.make_ticket(user["id"], code_id)

    def _account_created(request: Request, user, method: str) -> None:
        activity.record("auth.signup", request=request, user=user, detail={"method": method.lower(), "status": user["status"]})
        alerts.after_signup()
        if user["status"] == "pending":
            notify_admin_of_pending_account(user["email"], method)

    def _ticket_user(ticket: str):
        found = access.read_ticket(ticket)
        user = db.get_user_by_id(found[0]) if found else None
        if user is None:
            raise HTTPException(status_code=400, detail="This sign-in has expired. Please sign in again.")
        return user, found[1]

    @app.post("/auth/login-code", response_model=AuthTokenResponse)
    @limiter.limit(LOGIN_RATE_LIMIT)
    def login_code(request: Request, payload: LoginCodeRequest) -> AuthTokenResponse:
        user, code_id = _ticket_user(payload.ticket)
        code = db.get_live_login_code(code_id, user["id"])
        if code is None:
            raise HTTPException(status_code=400, detail="This code has expired or was replaced. Send a new one.")
        # The guess is counted before the code is checked, so parallel guesses cannot exceed the cap.
        if not db.claim_code_attempt(code_id, user["id"], max_attempts=access.MAX_LOGIN_CODE_ATTEMPTS):
            raise HTTPException(status_code=400, detail="Too many wrong codes. Please sign in again.")
        # The account's budget, counted before the code is checked (see CODE_FAILURE_RULE).
        if not throttle.take(CODE_FAILURE_RULE, "code-fail", user["id"]):
            db.consume_otp(code_id)
            activity.record("auth.login_failed", request=request, user=user, detail={"method": "code", "reason": "codes locked"})
            raise HTTPException(status_code=423, detail=CODE_LOCKED_DETAIL)
        if not auth.verify_otp_code(payload.code, code["code_hash"]):
            if db.code_attempts(code_id) >= access.MAX_LOGIN_CODE_ATTEMPTS:
                db.consume_otp(code_id)
                activity.record("auth.login_failed", request=request, user=user, detail={"method": "code", "reason": "too many codes"})
                raise HTTPException(status_code=400, detail="Too many wrong codes. Please sign in again.")
            raise HTTPException(status_code=400, detail="That code isn't right. Check the email and try again.")
        db.consume_otp(code_id)
        throttle.give_back(CODE_FAILURE_RULE, "code-fail", user["id"])
        user = db.get_user_by_id(user["id"])
        _refuse_if_suspended(request, user, "code")
        trusted = access.trust_browser(user["id"], payload.browser_label) if payload.trust_browser else None
        if trusted:
            request.state.trusted_browser_cookie = trusted
        activity.record("auth.login", request=request, user=user, detail={"method": "code", "trusted_browser": bool(trusted)})
        return _token_response(request, user)

    @app.post("/auth/login-code/resend")
    @limiter.limit(OTP_RATE_LIMIT)
    def login_code_resend(request: Request, payload: LoginCodeResendRequest) -> dict:
        user, _code_id = _ticket_user(payload.ticket)
        _refuse_if_suspended(request, user, "code")
        if not throttle.allowed(CODE_FAILURE_RULE, "code-fail", user["id"]):
            raise HTTPException(status_code=423, detail=CODE_LOCKED_DETAIL)
        # Claimed atomically before sending, so presses arriving together send one code.
        if not throttle.take(_CODE_COOLDOWN, "login-code", user["id"]):
            raise HTTPException(status_code=429, detail="Please wait a minute before asking for another code.")
        try:
            ticket = _send_login_code(user)
        except Exception:
            throttle.give_back(_CODE_COOLDOWN, "login-code", user["id"])
            raise
        return {"ticket": ticket, "sent_to": access.mask_email(user["email"])}

    def _issue_and_send_reset(user_id: str, email_address: str) -> None:
        token = auth.generate_reset_token()
        db.create_password_reset_token(user_id, auth.hash_reset_token(token))
        otp_email.send_password_reset_email(email_address, token)

    def _reset_work(email_address: str) -> None:
        """Runs after the response, so what happens (a reset link, the
        "use your provider" notice, or nothing) never shows in the answer or
        in how long it took. The notice goes at most once a day per address,
        so asking cannot be used to fill someone's inbox."""
        # Found the same way the reset finds it, and written to the address on
        # the account: any spelling of the inbox reaches the same place.
        user = _find_user(email_address)
        if user is not None and user["password_hash"]:
            _issue_and_send_reset(user["id"], user["email"])
            activity.record("auth.password_reset_requested", user=user)
        elif user is not None and throttle.take(OAUTH_NOTICE_RULE, "oauth-notice", throttle.private(ac.canonical_email(email_address))):
            otp_email.send_oauth_only_reset_notice(user["email"])

    @app.post("/auth/request-password-reset", status_code=202)
    @limiter.limit(PASSWORD_RESET_RATE_LIMIT)
    def request_password_reset(request: Request, payload: RequestPasswordResetRequest, background_tasks: BackgroundTasks) -> dict:
        if not throttle.take(_RESET_COOLDOWN, "reset", throttle.private(ac.canonical_email(payload.email))):
            raise HTTPException(status_code=429, detail="Please wait before requesting another reset email")

        if email_policy.is_work(payload.email):
            # Work accounts are reset by the admin (a link sent from the admin
            # console). Decided by the address alone, so this says nothing
            # about whether an account exists.
            return {"detail": email_policy.WORK_RESET_MESSAGE, "admin_reset": True}

        # Every branch below returns the exact same response. What actually
        # happens server-side (a real reset link, an "use your provider"
        # notice, or nothing at all) must never be observable from the API
        # response itself — only from whichever inbox the requester actually
        # controls, which an attacker submitting someone else's email does not.
        # An OAuth-only account never gets a token, but its owner is told why no
        # link arrives (at most once a day).
        background_tasks.add_task(_reset_work, payload.email)
        return {"detail": "If that account exists, a password reset email has been sent"}

    @app.post("/auth/reset-password")
    @limiter.limit(PASSWORD_RESET_RATE_LIMIT)
    def reset_password(request: Request, payload: ResetPasswordRequest) -> dict:
        # The link is checked before anything else, and every failure until it
        # is valid gets the same answer: so this neither says whether an address
        # has an account nor costs a password hash for a made-up link.
        user = _find_user(payload.email)
        token_hash = auth.hash_reset_token(payload.token)
        if user is None or not db.reset_token_is_live(user["id"], token_hash):
            raise HTTPException(status_code=400, detail="Invalid or expired reset link")
        problem = ac.password_problem(payload.new_password, user["email"])
        if problem:
            raise HTTPException(status_code=400, detail=problem)

        # Consumes the token atomically: a second request racing this one fails here.
        ok = db.reset_password_with_token(user["id"], token_hash, auth.hash_password(payload.new_password),
                                          email=user["email"], country=activity.country_of(ac.client_ip(request)))
        if not ok:
            raise HTTPException(status_code=400, detail="Invalid or expired reset link")
        presence.end(user["id"])                  # every session just ended
        request.state.trusted_browser_cookie = ""

        # No auto-sign-in (OWASP guidance): the frontend sends the user to a
        # normal /signin with their new password, rather than this response
        # handing out a token directly.
        return {"detail": "Password reset. Please sign in with your new password."}

    @app.post("/auth/accept-privacy-policy", response_model=PrivacyPolicyAcceptanceResponse)
    def accept_privacy_policy(payload: PrivacyPolicyAcceptanceRequest | None = None,
                              current_user=Depends(get_current_user)) -> PrivacyPolicyAcceptanceResponse:
        # The version the person read. A browser showing another version's text, or one too old to say which
        # (a page from before this check), is refused and asked to reload: never recorded as agreeing to this one.
        if payload is None or payload.version != PRIVACY_POLICY_VERSION:
            raise HTTPException(status_code=409, detail="The privacy policy has changed. Reload the page to read the current version.")
        db.record_privacy_policy_acceptance(current_user["id"], PRIVACY_POLICY_VERSION)
        return PrivacyPolicyAcceptanceResponse(
            detail="Privacy policy acceptance recorded", privacy_policy_version=PRIVACY_POLICY_VERSION
        )

    # ----------------------------------------------------------------- #
    # Documents — list/resume/delete, all scoped to the authenticated user.
    # ----------------------------------------------------------------- #

    @app.get("/documents", response_model=list[DocumentSummary], dependencies=[Depends(authorized('list_documents'))])
    def list_documents(request: Request, current_user=Depends(get_current_user)) -> list[DocumentSummary]:
        service = get_service(request)
        return service.list_documents(current_user["id"])

    @app.get("/documents/{document_id}/history", response_model=list[ChatTurnSummary], dependencies=[Depends(authorized('use_private_chat'))])
    def document_history(request: Request, document_id: str, limit: int = Query(1000, ge=1, le=1000), offset: int = Query(0, ge=0),
                         current_user=Depends(get_current_user)) -> list[ChatTurnSummary]:
        service = get_service(request)
        return service.get_chat_history(document_id, current_user["id"], limit, offset)

    @app.delete("/documents/{document_id}", response_model=DeleteDocumentResponse, dependencies=[Depends(authorized('delete_document', 'document', 'document_id'))])
    def delete_document(request: Request, document_id: str, current_user=Depends(get_current_user)) -> DeleteDocumentResponse:
        service = get_service(request)
        deleted = service.remove_document(document_id, current_user["id"])
        if not deleted:
            raise HTTPException(status_code=404, detail="Document not found")
        activity.record("document.deleted", request=request, user=current_user)
        return DeleteDocumentResponse(document_id=document_id, deleted=True)

    @app.get("/conversations/{conversation_id}/turns", response_model=list[ChatTurnSummary], dependencies=[Depends(authorized('use_private_chat'))])
    def conversation_turns(conversation_id: str = PathParam(pattern=CONVERSATION_ID_PATTERN),
                           current_user=Depends(get_current_user)) -> list[ChatTurnSummary]:
        """A conversation's messages, as the server saved them: the workspace's only source for them."""
        from APP.rag.service import RAGService
        return [RAGService.turn_summary(t) for t in db.list_conversation_turns(current_user["id"], conversation_id)]

    @app.delete("/conversations/{conversation_id}/turns", dependencies=[Depends(authorized('use_private_chat'))])
    def delete_conversation_turns(conversation_id: str = PathParam(pattern=CONVERSATION_ID_PATTERN),
                                  current_user=Depends(get_current_user)) -> dict[str, int]:
        return {"deleted": db.delete_conversation_turns(current_user["id"], conversation_id)}

    @app.delete("/documents/{document_id}/history", dependencies=[Depends(authorized('use_private_chat'))])
    def delete_document_history(document_id: str, current_user=Depends(get_current_user)) -> dict[str, int]:
        # Clears this document's Q&A log without touching the document, its
        # index, or its files. Used when a single-document conversation is
        # deleted: without this, reopening it would reseed the just-deleted
        # messages from here, since that's exactly what first-open does for a
        # desk with no saved /state conversation yet.
        if db.get_document(document_id, current_user["id"]) is None:
            raise HTTPException(status_code=404, detail="Document not found")
        return {"deleted": db.delete_chat_turns_for_document(document_id, current_user["id"])}

    # ----------------------------------------------------------------- #
    # Workspace state — organizations, workspaces, folders, conversations,
    # notes and annotations. One owner-scoped key/value row per key, with the
    # revision check the workspace UI is built against.
    # ----------------------------------------------------------------- #

    @app.get("/state/{key:path}", response_model=StateRecord, dependencies=[Depends(authorized('use_private_chat'))])
    def read_state(key: str, current_user=Depends(get_current_user)) -> StateRecord:
        raw, revision = db.read_state(current_user["id"], key)
        return StateRecord(value=json.loads(raw) if raw is not None else None, revision=revision)

    # The browser-written `catalog` record is read-only once a person's folders moved to the server (or are moving), and a team has none.
    # The check is made INSIDE the save's own transaction (db._guard_legacy_catalog), so a move starting between a check and a write
    # cannot lose the write. An old tab is told to reload; nothing it saves can overwrite the server catalog.
    LOCKED_CATALOG = "Your folders moved to the new version of Citely. Reload this page."

    @app.put("/state/{key:path}", response_model=StateWriteResult, dependencies=[Depends(authorized('use_private_chat'))])
    def write_state(
        key: str, payload: StateWriteRequest, current_user=Depends(get_current_user)
    ) -> StateWriteResult:
        if len(key) > MAX_STATE_KEY_LENGTH:
            raise HTTPException(status_code=422, detail="That workspace key is too long.")
        serialized = json.dumps(payload.value, separators=(",", ":"))
        if len(serialized) > MAX_STATE_BYTES:
            raise HTTPException(status_code=413, detail="This workspace record is too large to save.")
        try:
            revision = db.write_state(current_user["id"], key, serialized, payload.revision)
        except db.LegacyCatalogLocked:
            raise HTTPException(status_code=423, detail=LOCKED_CATALOG) from None
        except db.WorkspaceQuotaExceeded as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        if revision is None:
            _, current = db.read_state(current_user["id"], key)
            raise HTTPException(
                status_code=409,
                detail=f"A newer version was saved elsewhere (revision {current}). Reload to continue.",
            )
        return StateWriteResult(revision=revision, updated=_utc_now_iso())

    @app.delete("/state/{key:path}", dependencies=[Depends(authorized('use_private_chat'))])
    def delete_state(key: str, current_user=Depends(get_current_user)) -> dict[str, bool]:
        try:
            return {"deleted": db.delete_state(current_user["id"], key)}
        except db.LegacyCatalogLocked:
            raise HTTPException(status_code=423, detail=LOCKED_CATALOG) from None

    # ----------------------------------------------------------------- #
    # Annotations — kept citations and manual highlights
    # ----------------------------------------------------------------- #

    def _annotation_from_row(row) -> Annotation:
        return Annotation(
            id=row["id"],
            workspace_id=row["workspace_id"],
            conversation_id=row["conversation_id"],
            document_id=row["document_id"],
            kind=row["kind"],
            citation_id=row["citation_id"],
            page_number=row["page_number"],
            quote=row["quote"],
            page_char_start=row["page_char_start"],
            page_char_end=row["page_char_end"],
            bounding_boxes=json.loads(row["bounding_boxes"]) if row["bounding_boxes"] else None,
            note=row["note"],
            extraction_version=row["extraction_version"],
            anchor=json.loads(row["anchor"]) if row["anchor"] else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _citation_issued_to(user_id: str, conversation_id: str, payload: AnnotationCreate) -> dict | None:
        """The source the server saved in one of THIS user's turns for this document, when it is the citation the payload names and
        the payload's quote is that source's own quote; otherwise None."""
        if payload.kind != "citation" or not payload.citation_id:
            return None
        for turn in db.context_turns(payload.document_id, user_id, conversation_id):
            for source in json.loads(turn["sources_json"] or "[]"):
                if (source.get("citation_id") == payload.citation_id and (source.get("document_id") or turn["document_id"]) == payload.document_id
                        and source.get("quote") == payload.quote):
                    return source
        return None

    @app.get("/conversations/{conversation_id}/annotations", response_model=list[Annotation], dependencies=[Depends(authorized('use_private_chat'))])
    def list_annotations(conversation_id: str, limit: int = Query(1000, ge=1, le=1000), offset: int = Query(0, ge=0),
                         current_user=Depends(get_current_user)) -> list[Annotation]:
        return [_annotation_from_row(r) for r in db.list_annotations(current_user["id"], conversation_id, limit, offset)]

    @app.post("/conversations/{conversation_id}/annotations", response_model=Annotation, status_code=201, dependencies=[Depends(authorized('use_private_chat'))])
    def create_annotation(
        conversation_id: str, payload: AnnotationCreate, request: Request, current_user=Depends(get_current_user)
    ) -> Annotation:
        # The document must be this user's, or one account could anchor
        # annotations into another's document.
        if db.get_document(payload.document_id, current_user["id"]) is None:
            raise HTTPException(status_code=404, detail="Document not found")
        if not authz.authorize(current_user["id"], "read_document", resource=authz.Resource("document", payload.document_id), record=False).allowed:
            # A member who may not read the pages must not learn them through this route (it answers 201 or 422 by comparing
            # the caller's quote with the page text). They may keep only a citation the server issued to them, exactly as
            # issued; every refusal is the same 404, and the page text is never read for them.
            issued = _citation_issued_to(current_user["id"], conversation_id, payload)
            if issued is None:
                raise HTTPException(status_code=404, detail="Document not found")
            try:
                row = db.create_annotation(
                    current_user["id"], workspace_id=payload.workspace_id, conversation_id=conversation_id, document_id=payload.document_id,
                    kind="citation", citation_id=payload.citation_id, quote=issued["quote"],
                    page_number=int(issued.get("page") or payload.page_number), page_char_start=issued.get("page_char_start"),
                    page_char_end=issued.get("page_char_end"), extraction_version=issued.get("extraction_version") or "",
                    anchor=json.dumps(issued["anchor"]) if issued.get("anchor") else None,
                    bounding_boxes=json.dumps([b.model_dump() for b in payload.bounding_boxes]) if payload.bounding_boxes else None,
                    note=payload.note,
                )
            except db.WorkspaceQuotaExceeded as exc:
                raise HTTPException(status_code=413, detail=str(exc)) from exc
            return _annotation_from_row(row)
        if (
            payload.page_char_start is not None
            and payload.page_char_end is not None
            and payload.page_char_end <= payload.page_char_start
        ):
            raise HTTPException(status_code=422, detail="page_char_end must be greater than page_char_start")

        if (payload.page_char_start is None) != (payload.page_char_end is None):
            raise HTTPException(status_code=422, detail="Both range offsets are required")
        if payload.page_char_start is not None:
            pages = get_service(request).get_document_pages(payload.document_id, current_user['id']) or []
            page = next((p for p in pages if p['page'] == payload.page_number), None)
            if not page or not payload.extraction_version or payload.extraction_version != page['extraction_version']:
                raise HTTPException(status_code=409, detail="The document extraction changed. Reload its page before saving the highlight.")
            start = codepoint_offset(page['text'], payload.page_char_start)
            end = codepoint_offset(page['text'], payload.page_char_end)
            if start is None or end is None or page['text'][start:end] != payload.quote:
                raise HTTPException(status_code=422, detail="Highlight range and quote must match the exact page text (UTF-16 offsets)")

        if payload.anchor is not None:
            # A cell or slide highlight is only meaningful against the extraction
            # it was made on, and its sheet or slide is the page the text keeps.
            position = payload.anchor.sheet_index if payload.anchor.format == "xlsx" else payload.anchor.slide_index
            if payload.page_number != position + 1:
                raise HTTPException(status_code=422, detail="page_number must be the anchor's sheet or slide position + 1")
            if payload.anchor.format == "pptx" and (payload.anchor.row is None) != (payload.anchor.col is None):
                raise HTTPException(status_code=422, detail="A table cell needs both row and col")
            pages = get_service(request).get_document_pages(payload.document_id, current_user['id']) or []
            page = next((p for p in pages if p['page'] == payload.page_number), None)
            if not page or not payload.extraction_version or payload.extraction_version != page['extraction_version']:
                raise HTTPException(status_code=409, detail="The document extraction changed. Reload it before saving the highlight.")

        try:
            row = db.create_annotation(
                current_user["id"],
                workspace_id=payload.workspace_id,
                conversation_id=conversation_id,
                document_id=payload.document_id,
                kind=payload.kind,
                page_number=payload.page_number,
                quote=payload.quote,
                citation_id=payload.citation_id,
                page_char_start=payload.page_char_start,
                page_char_end=payload.page_char_end,
                bounding_boxes=json.dumps([b.model_dump() for b in payload.bounding_boxes])
                if payload.bounding_boxes else None,
                note=payload.note,
                extraction_version=payload.extraction_version,
                anchor=payload.anchor.model_dump_json(exclude_none=True) if payload.anchor else None,
            )
        except db.WorkspaceQuotaExceeded as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        return _annotation_from_row(row)

    @app.patch("/annotations/{annotation_id}", response_model=Annotation, dependencies=[Depends(authorized('use_private_chat', 'annotation', 'annotation_id'))])
    def update_annotation(
        annotation_id: str, payload: AnnotationUpdate, current_user=Depends(get_current_user)
    ) -> Annotation:
        row = db.update_annotation(
            annotation_id, current_user["id"], note=payload.note, quote=payload.quote
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Annotation not found")
        return _annotation_from_row(row)

    @app.delete("/annotations/{annotation_id}", dependencies=[Depends(authorized('use_private_chat', 'annotation', 'annotation_id'))])
    def delete_annotation(annotation_id: str, current_user=Depends(get_current_user)) -> dict[str, bool]:
        if not db.delete_annotation(annotation_id, current_user["id"]):
            raise HTTPException(status_code=404, detail="Annotation not found")
        return {"deleted": True}

    @app.delete("/conversations/{conversation_id}/annotations", dependencies=[Depends(authorized('use_private_chat'))])
    def delete_conversation_annotations(
        conversation_id: str, current_user=Depends(get_current_user)
    ) -> dict[str, int]:
        # Scoped to this conversation only — a document referenced by other
        # conversations keeps the annotations those made against it.
        return {"deleted": db.delete_annotations_for_conversation(conversation_id, current_user["id"])}

    # ----------------------------------------------------------------- #
    # Notes — revision-tracked per conversation
    # ----------------------------------------------------------------- #

    @app.get("/conversations/{conversation_id}/notes", response_model=Note, dependencies=[Depends(authorized('use_private_chat'))])
    def read_note(conversation_id: str, current_user=Depends(get_current_user)) -> Note:
        note = db.get_note(current_user["id"], conversation_id)
        # Revision 0 with empty content is the honest representation of a note
        # that has never been written — not an error.
        return Note(**note) if note else Note(conversation_id=conversation_id, revision=0, content="")

    @app.put("/conversations/{conversation_id}/notes", response_model=Note, dependencies=[Depends(authorized('use_private_chat'))])
    def save_note(
        conversation_id: str, payload: NoteSaveRequest, current_user=Depends(get_current_user)
    ) -> Note:
        try:
            saved = db.save_note(
                current_user["id"], conversation_id, payload.workspace_id,
                payload.content, payload.expected_revision,
            )
        except db.WorkspaceQuotaExceeded as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        if saved is None:
            current = db.get_note(current_user["id"], conversation_id)
            raise HTTPException(
                status_code=409,
                detail=(
                    "These notes were changed elsewhere "
                    f"(revision {current['revision'] if current else 0}). "
                    "Reload to see the current version before saving."
                ),
            )
        return Note(**saved)

    @app.delete("/conversations/{conversation_id}/notes", dependencies=[Depends(authorized('use_private_chat'))])
    def delete_note(conversation_id: str, current_user=Depends(get_current_user)) -> dict[str, bool]:
        # Notes are one-per-conversation (unique on owner_id+conversation_id),
        # so deleting them is unambiguous and never touches another
        # conversation's notes, even one against the same document.
        return {"deleted": db.delete_note(current_user["id"], conversation_id)}

    @app.get("/conversations/{conversation_id}/notes/versions", response_model=list[NoteRevisionSummary], dependencies=[Depends(authorized('use_private_chat'))])
    def list_note_versions(conversation_id: str, limit: int = Query(1000, ge=1, le=1000), offset: int = Query(0, ge=0),
                           current_user=Depends(get_current_user)) -> list[NoteRevisionSummary]:
        return [
            NoteRevisionSummary(
                revision=r["revision"], content=r["content"],
                created_by=r["created_by"], created_at=r["created_at"],
            )
            for r in db.list_note_revisions(current_user["id"], conversation_id, limit, offset)
        ]

    @app.post("/conversations/{conversation_id}/notes/versions/{revision}/restore", response_model=Note, dependencies=[Depends(authorized('use_private_chat'))])
    def restore_note_version(
        conversation_id: str, revision: int, current_user=Depends(get_current_user)
    ) -> Note:
        target = db.get_note_revision(current_user["id"], conversation_id, revision)
        if target is None:
            raise HTTPException(status_code=404, detail="That version does not exist")
        current = db.get_note(current_user["id"], conversation_id)
        # Restoring appends a new revision rather than rewinding the history,
        # so nothing that was written is ever lost.
        saved = db.save_note(
            current_user["id"], conversation_id,
            current["workspace_id"] if current else "",
            target["content"], current["revision"] if current else 0,
        )
        if saved is None:
            raise HTTPException(status_code=409, detail="These notes changed while restoring. Try again.")
        return Note(**saved)

    @app.get("/documents/{document_id}/file", dependencies=[Depends(authorized('download_original', 'document', 'document_id'))])
    def document_file(request: Request, document_id: str, current_user=Depends(get_current_user)):
        """The retained original, for its owner only. 404 alike for a missing
        document, someone else's, one still processing, or one ingested before
        originals were kept — never revealing which."""
        found = get_service(request).get_original(document_id, current_user["id"])
        if found is None:
            raise HTTPException(status_code=404, detail="Original file not available")
        path, filename = found
        return FileResponse(
            path,
            media_type=originals.content_type_for(str(path)),
            filename=filename,
            content_disposition_type="attachment",
            headers={"Cache-Control": "private, no-store"},
        )

    @app.get("/documents/{document_id}/evidence", dependencies=[Depends(authorized('read_document', 'document', 'document_id'))])    # the OCR text is the document's content
    def evidence_status(document_id: str, current_user=Depends(get_current_user)):
        from APP.extraction import store
        from APP.extraction.worker import enabled, paid_enabled
        row = db.get_document(document_id, current_user['id'])
        if row is None:
            raise HTTPException(status_code=404, detail="Document not found")
        result = store.status(row['tenant_id'], document_id)         # filed under the workspace, whoever in it asks
        result.update(enabled=enabled(), paid_enabled=paid_enabled())
        result['records'] = [{k: r[k] for k in ('id','region_id','provenance','content_type','text','extractor')}
                             for r in store.records(row['tenant_id'], document_id) if r['provenance'] != 'native']
        return result

    @app.get("/documents/{document_id}/evidence/{record_id}/asset", dependencies=[Depends(authorized('read_document', 'document', 'document_id'))])    # the picture file is the document's content
    def evidence_asset(document_id: str, record_id: str, current_user=Depends(get_current_user)):
        from APP.extraction import store
        from fastapi.responses import FileResponse
        record = next((r for r in store.records(db.storage_key(document_id, current_user['id']), document_id) if r['id'] == record_id), None)
        if not record or not record['asset_path'] or not Path(record['asset_path']).is_file():
            raise HTTPException(status_code=404, detail="Evidence asset not found")
        return FileResponse(record['asset_path'], media_type='application/pdf' if record['asset_path'].endswith('.pdf') else 'image/png',
                            headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

    @app.post("/documents/{document_id}/evidence", dependencies=[Depends(authorized('upload', 'document', 'document_id'))])
    @limiter.limit(lambda: EVIDENCE_RATE_LIMIT)
    def queue_evidence(request: Request, document_id: str, mode: str = 'read', region_id: str | None = None,
                       current_user=Depends(get_current_user)):
        from APP.extraction import store
        from APP.extraction.inventory import inspect, persist
        from APP.extraction.worker import enabled
        if not enabled():
            raise HTTPException(status_code=409, detail="Image enrichment is disabled on this server")
        if mode not in ('read','layout','formulas','vision'):
            raise HTTPException(status_code=422, detail="Unknown extraction mode")
        row=db.get_document(document_id,current_user['id'])
        if row is None: raise HTTPException(status_code=404, detail="Document not found")
        service=get_service(request)
        workspace=row['tenant_id']          # evidence and files are filed under the workspace, whoever in it asks; the asker is only the creator of a new record
        service.backfill_evidence(workspace,document_id,creator=current_user['id'])
        if not store.has_inventory(workspace,document_id):
            if not row['original_path']:
                raise HTTPException(status_code=409, detail="Re-upload this file to process images; its original was not retained")
            raw=Path(row['original_path']).read_bytes()
            inventory=inspect(raw,row['filename'])
            _,_,chunks=service._load_document_artifacts(document_id,workspace)
            persist(workspace,document_id,raw,row['filename'],inventory,chunks,creator=current_user['id'])
        store.requeue(document_id, mode, region_id)
        return store.status(workspace,document_id)

    @app.get("/documents/{document_id}/outline", dependencies=[Depends(authorized('read_document', 'document', 'document_id'))])
    def document_outline(request: Request, document_id: str, current_user=Depends(get_current_user)) -> dict:
        """Epic 04 T4.1.6.1: the document's sections, tables and attached files in page order, worked out from its stored page
        text (APP/rag/outline.py), and the attached files that were read or not. The same access as its pages."""
        service = get_service(request)
        pages = service.get_document_pages(document_id, current_user["id"])
        if pages is None:
            raise HTTPException(status_code=404, detail="Document not found")
        return {"sections": outline.outline(pages), "attachments": service.document_attachments(document_id, current_user["id"]) or []}

    @app.get("/documents/{document_id}/pages", response_model=list[DocumentPage], response_model_exclude_none=True, dependencies=[Depends(authorized('read_document', 'document', 'document_id'))])
    def document_pages(request: Request, document_id: str, preview: bool = False,
                       current_user=Depends(get_current_user)) -> list[DocumentPage]:
        """Real extracted text, grouped by page, for the workspace preview.

        Reconstructed from the chunks already stored for retrieval, so it needs
        no new storage and always matches what answers are actually grounded in.
        """
        service = get_service(request)
        pages = service.get_document_pages(document_id, current_user["id"])
        if pages is None:
            raise HTTPException(status_code=404, detail="Document not found")
        if preview:
            return [DocumentPage(**page) for page in pages[:1]]
        try:
            db.record_document_view(document_id, current_user["id"])       # an organization file: the owner's "last viewed"
        except Exception:  # noqa: BLE001 — reading never fails because a view could not be recorded; logged and counted
            logger.exception("document_view_not_recorded", document_id=document_id)
            metrics.incr("safety.evaluate_failed", where="document_view")
        return [DocumentPage(**p) for p in pages]

    app.include_router(admin_api.router)
    app.include_router(catalog_api.router)
    app.include_router(orgs_api.router)
    return app


app = create_app()


if __name__ == "__main__":
    uvicorn.run("APP.main:app", host="0.0.0.0", port=8000, reload=False)
