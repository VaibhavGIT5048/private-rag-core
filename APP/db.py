"""The metadata store, on PostgreSQL (the only database): users, linked auth identities, sign-in codes,
documents, chat history and the rest. DATABASE_URL must be set; without it nothing starts.

The SQL below is written in the dialect APP/pg.py translates on the way in (`?` placeholders and the like).
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import math
import os
import random
import re
import threading
import time
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, NamedTuple

from APP import pg, rls

import psycopg

from APP.pg import Row

IntegrityError = psycopg.IntegrityError

# Tests only (CITELY_PG_SCHEMA_PER_DB_PATH): each test patches this to its own path, and that path picks its own
# PostgreSQL schema, so the suite runs isolated on one server. Nothing is ever written to this path.
DB_PATH = Path("data/rag.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    email_verified INTEGER NOT NULL DEFAULT 0,
    password_hash TEXT,
    created_at TEXT NOT NULL,
    privacy_policy_version TEXT,
    privacy_policy_accepted_at TEXT
);

CREATE TABLE IF NOT EXISTS auth_identities (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    provider TEXT NOT NULL,
    provider_user_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (provider, provider_user_id)
);

CREATE TABLE IF NOT EXISTS otp_codes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    code_hash TEXT NOT NULL,
    purpose TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    token_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT
);

-- Epic 03 (docs/EPIC3-3.1-DESIGN.md). A personal workspace has the user's own id (no membership row: the user is its owner);
-- team and org workspaces have their own ids and membership rows. Both tables are readable by their own user and written
-- only in service mode (APP/rls.py), by the named functions in this module.
CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('personal', 'team', 'org')),
    name TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK (state IN ('provisioning', 'active', 'suspended', 'closed')),
    created_by TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memberships (
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'content_manager', 'member')),
    state TEXT NOT NULL CHECK (state IN ('invited', 'active', 'removed')),
    invited_at TEXT,
    joined_at TEXT,
    removed_at TEXT,
    PRIMARY KEY (workspace_id, user_id)
);

-- Plans and entitlements (docs/EPIC3-3.2-DESIGN.md, section 3.2): what a workspace is allowed. Not a state machine: each table
-- holds the CURRENT row, changed by exactly one function (assign_plan, set_override, clear_override in this module) in the same
-- transaction as its activity event (plan.changed, entitlement.override_set, entitlement.override_cleared), so the history is
-- the event log. Class GATED in APP/rls.py: no request reads or writes them, the server does, in service mode. Nothing enforces
-- the values yet. A workspace's plan is a row created with the workspace (trigger citely_default_plan, see _PLAN_TRIGGER).
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    visible BOOLEAN NOT NULL DEFAULT true
);

-- scope_kind 'plan': a plan's value for a key (scope_id is a plans id); 'workspace': that workspace's override (scope_id is a
-- workspaces id, deleted with the account; no foreign key because the column holds either kind of id). The key and value are
-- checked by APP/accounts/entitlements.py before any write: the registry of keys is code, so it can grow without a migration.
CREATE TABLE IF NOT EXISTS entitlements (
    scope_kind TEXT NOT NULL CHECK (scope_kind IN ('plan', 'workspace')),
    scope_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    reason TEXT NOT NULL,
    set_by TEXT NOT NULL,
    set_at TEXT NOT NULL,
    PRIMARY KEY (scope_kind, scope_id, key)
);

-- ON DELETE CASCADE: the previous image deletes workspaces (account deletion, the startup clean-up of unverified users) and
-- knows nothing of this table; a row here must never make that fail.
CREATE TABLE IF NOT EXISTS workspace_plans (
    workspace_id TEXT PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
    plan_id TEXT NOT NULL REFERENCES plans(id),
    changed_at TEXT NOT NULL,
    changed_by TEXT NOT NULL
);

-- What a unit of each paid action costs, as data. Empty until the credit rules need it.
CREATE TABLE IF NOT EXISTS model_rates (
    model TEXT NOT NULL,
    basis TEXT NOT NULL CHECK (basis IN ('per_1k_input_tokens', 'per_1k_output_tokens', 'per_page', 'per_call')),
    units INTEGER NOT NULL CHECK (units >= 0),
    micro_usd INTEGER NOT NULL CHECK (micro_usd >= 0),
    active_from TEXT NOT NULL,
    PRIMARY KEY (model, basis, active_from)
);

-- One row per reservation of a paid call (docs/EPIC3-3.2-PLAN.md section 4; the state table is above the ledger functions in this
-- module). state moves only through _ledger_move. Class GATED in APP/rls.py: no request reads or writes it, the server does, in
-- service mode, through the ledger_* functions. user_id and workspace_id carry no foreign key on purpose: deleting an account
-- sets user_id to NULL and the spend row stays. An adjustment (adjust_reason set) is written directly as settled, and may be
-- negative (a refund). A reserved row always has an expiry, so it always has an exit.
CREATE TABLE IF NOT EXISTS ledger_entries (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    user_id TEXT,
    feature TEXT NOT NULL CHECK (feature IN ('question', 'rewrite', 'repair', 'embedding', 'upload', 'ocr', 'ocr_image', 'categorize',
                                              'diagram', 'system', 'adjustment')),
    model TEXT,
    state TEXT NOT NULL CHECK (state IN ('reserved', 'settled', 'released')),
    request_id TEXT NOT NULL,
    call_seq INTEGER NOT NULL DEFAULT 0 CHECK (call_seq >= 0),
    reserved_units INTEGER NOT NULL DEFAULT 0,
    reserved_credits INTEGER NOT NULL DEFAULT 0,
    charged_units INTEGER NOT NULL DEFAULT 0,
    charged_credits INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_micro_usd INTEGER NOT NULL DEFAULT 0,
    measured BOOLEAN NOT NULL DEFAULT false,
    paid_started_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    release_reason TEXT,
    adjust_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    settled_at TIMESTAMPTZ,
    UNIQUE (workspace_id, request_id, call_seq),
    CHECK (charged_units <= reserved_units AND charged_credits <= reserved_credits),
    CHECK (state <> 'reserved' OR expires_at IS NOT NULL),
    CHECK ((adjust_reason IS NULL AND reserved_units >= 0 AND reserved_credits >= 0 AND charged_units >= 0 AND charged_credits >= 0)
           OR (adjust_reason <> '' AND state = 'settled' AND charged_units = reserved_units AND charged_credits = reserved_credits))
);
CREATE INDEX IF NOT EXISTS idx_ledger_workspace_created ON ledger_entries(workspace_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ledger_reserved_expiry ON ledger_entries(expires_at) WHERE state = 'reserved';

-- The admin email about one Plus-form submission (docs: the state design in db.py, "feedback notices"). One row per (user,
-- submission), made in the same transaction as the saved feedback. state moves only through claim_feedback_notice and
-- finish_feedback_notice. Class GATED in APP/rls.py: no request reads or writes it, the server does, in service mode. No foreign
-- key on purpose: account deletion removes the rows by user_id (delete_user_rows). It holds no feedback text.
CREATE TABLE IF NOT EXISTS feedback_notices (
    user_id TEXT NOT NULL,
    submission_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'claimed', 'sent', 'failed', 'skipped')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    claimed_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (user_id, submission_id)
);
CREATE INDEX IF NOT EXISTS idx_feedback_notices_user_day ON feedback_notices(user_id, updated_at);

-- Platform safety, story 3.3 (state design: docs/STATE-REGISTER-3.3.md; the moves are in this module under "platform safety").
-- All four are class GATED in APP/rls.py: no request reads or writes them, the server does, in service mode, through the named
-- functions below. platform_budget has exactly one row, 'site': the decision (state, the window it was decided for, since when, why);
-- the numbers it compares stay in ledger_entries. platform_switches has a row WHILE a switch is on (the row is the state, no second
-- flag); a user switch carries no foreign key, delete_user_rows removes it. key_rotations holds the date the owner says a provider
-- key was last rotated (never a key). alert_marks is the claim of one alert email per (kind, bucket).
CREATE TABLE IF NOT EXISTS platform_budget (
    id TEXT PRIMARY KEY CHECK (id = 'site'),
    state TEXT NOT NULL CHECK (state IN ('open', 'warning', 'paused_free')),
    budget_window TEXT NOT NULL DEFAULT '',
    state_since TIMESTAMPTZ,
    reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS platform_switches (
    scope_kind TEXT NOT NULL CHECK (scope_kind IN ('all_free', 'plan', 'feature', 'user')),
    scope_id TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL CHECK (char_length(reason) BETWEEN 3 AND 300),
    changed_by TEXT NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (scope_kind, scope_id),
    CHECK ((scope_kind = 'all_free') = (scope_id = ''))
);
CREATE TABLE IF NOT EXISTS key_rotations (
    name TEXT PRIMARY KEY,
    rotated_on DATE NOT NULL,
    noted_by TEXT NOT NULL,
    noted_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_marks (
    kind TEXT NOT NULL,
    bucket TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (kind, bucket)
);

-- Who opened which organization file and when (Story A): the owner's "last viewed". One row per (document, person), moved forward by
-- record_document_view; gated like the other platform tables: members are never sent each other's view times.
CREATE TABLE IF NOT EXISTS document_views (
    workspace_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    viewed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (document_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_document_views_workspace ON document_views (workspace_id);

-- Organization invitations (Story A): for ONE verified email, no token. The person finds it under their own invitations and accepts
-- it by id. Gated (class GATED in APP/rls.py): only the named service-mode functions in db.py read or write it.
CREATE TABLE IF NOT EXISTS org_invitations (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    email TEXT NOT NULL,
    email_canonical TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('editor', 'reader')),
    state TEXT NOT NULL CHECK (state IN ('issued', 'accepted', 'expired', 'revoked')),
    invited_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    decided_at TIMESTAMPTZ,
    decided_by TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_org_invitations_live ON org_invitations (workspace_id, email_canonical) WHERE state = 'issued';
CREATE INDEX IF NOT EXISTS idx_org_invitations_email ON org_invitations (email_canonical) WHERE state = 'issued';

-- Today's Cloudflare embedding tokens, one row per UTC day, read and written by APP/providers/embedding.py. It used to be a row
-- of usage_daily, which the admin "reset today" deleted: a reset must never clear a spend guard for a free allowance. A global
-- counter with no person in it, like usage_daily, so it has no row-level policy (the server's own guard is the cap check).
CREATE TABLE IF NOT EXISTS embedding_budget_daily (
    day TEXT PRIMARY KEY,
    used INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0)
);

-- Every request the permission service refused (APP/accounts/authz.py): who, what kind of thing, which action, why. Never the
-- resource's id or any document text. Append-only; written on its own connection; deleted after DENIALS_KEEP_DAYS.
CREATE TABLE IF NOT EXISTS denials (
    id TEXT PRIMARY KEY,
    at TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_denials_actor_at ON denials(actor_id, at);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id),
    filename TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    pages INTEGER,
    chunks INTEGER,
    indexed_chunks INTEGER
);

-- Summaries already written, so asking again is instant. The key covers the
-- owner, the documents and their current index, the question and the prompt
-- version, so a re-uploaded file or a changed prompt never gets an old answer.
CREATE TABLE IF NOT EXISTS answer_cache (
    cache_key TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    document_ids TEXT NOT NULL,
    answer TEXT NOT NULL,
    sources_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_answer_cache_owner ON answer_cache(owner_id);

CREATE TABLE IF NOT EXISTS chat_turns (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    owner_id TEXT NOT NULL REFERENCES users(id),
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    sources_json TEXT,
    created_at TEXT NOT NULL,
    conversation_id TEXT,        -- NULL: saved before conversations were named (then found by its document)
    client_question_id TEXT
);

-- Saved evidence: a kept citation or a hand-made highlight. Both are the same
-- shape because they anchor the same way — a quote plus its character range in
-- the page's extracted text — and the reader treats them identically.
-- `extraction_version` records which extraction the offsets were measured
-- against, so a reprocessed document can relocate them by quote instead of
-- silently highlighting the wrong text.
CREATE TABLE IF NOT EXISTS annotations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id),
    workspace_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(id),
    kind TEXT NOT NULL,
    citation_id TEXT,
    page_number INTEGER NOT NULL,
    quote TEXT NOT NULL,
    page_char_start INTEGER,
    page_char_end INTEGER,
    bounding_boxes TEXT,
    note TEXT,
    extraction_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- One note per conversation, stored as an append-only revision history rather
-- than a single overwritable value, so a second writer cannot silently discard
-- someone else's edit and an earlier version can be restored.
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id),
    workspace_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    current_revision INTEGER NOT NULL DEFAULT 0,
    updated_by TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (owner_id, conversation_id)
);

CREATE TABLE IF NOT EXISTS note_revisions (
    id TEXT PRIMARY KEY,
    note_id TEXT NOT NULL REFERENCES notes(id),
    revision INTEGER NOT NULL,
    content TEXT NOT NULL,
    created_by TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (note_id, revision)
);

-- Owner-scoped workspace state, addressed by an opaque key the client chooses
-- ('catalog', 'chat:<space>:<desk>', 'annotation:<doc>'). `revision` gives the
-- optimistic-concurrency contract the workspace UI is built against: a write
-- carrying a stale revision is rejected rather than silently clobbering a
-- newer one saved from another tab or device.
CREATE TABLE IF NOT EXISTS user_state (
    owner_id TEXT NOT NULL REFERENCES users(id),
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, key)
);

CREATE INDEX IF NOT EXISTS idx_auth_identities_user ON auth_identities(user_id);
CREATE INDEX IF NOT EXISTS idx_documents_owner ON documents(owner_id);
CREATE INDEX IF NOT EXISTS idx_chat_turns_document ON chat_turns(document_id, owner_id);
CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_user ON password_reset_tokens(user_id);
CREATE INDEX IF NOT EXISTS idx_annotations_conversation ON annotations(owner_id, conversation_id);
CREATE INDEX IF NOT EXISTS idx_annotations_document ON annotations(document_id);
CREATE INDEX IF NOT EXISTS idx_note_revisions_note ON note_revisions(note_id, revision);

-- Bytes of original files each owner has stored (committed) or is in the
-- middle of storing (reserved). Reservations are taken before any byte is
-- written, under BEGIN IMMEDIATE, so concurrent uploads cannot overshoot a cap.
CREATE TABLE IF NOT EXISTS storage_ledger (
    owner_id TEXT PRIMARY KEY,
    committed INTEGER NOT NULL DEFAULT 0,
    reserved INTEGER NOT NULL DEFAULT 0
);

-- Upload jobs (APP/ops/jobs.py): the status is the whole state machine, moved only by compare-and-set there.
-- created_at/updated_at are epoch seconds. One live job per (owner, client key): a retried request finds it.
CREATE TABLE IF NOT EXISTS ingest_jobs (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    client_key TEXT,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    result TEXT,
    error TEXT,
    usage_day TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ingest_jobs_live_key ON ingest_jobs(owner_id, client_key)
    WHERE client_key IS NOT NULL AND status <> 'failed';
CREATE INDEX IF NOT EXISTS idx_ingest_jobs_status ON ingest_jobs(status, updated_at);

-- One row per question the browser named (client_question_id): asked while it is being answered, then
-- answered with the response kept, so a retry gets it back instead of a second answer and charge.
CREATE TABLE IF NOT EXISTS question_requests (
    owner_id TEXT NOT NULL,
    client_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,              -- what was asked (documents and question): the id names this question only
    state TEXT NOT NULL CHECK (state IN ('asked', 'answered')),
    response TEXT,
    updated_at REAL NOT NULL,
    PRIMARY KEY (owner_id, client_key)
);

CREATE TABLE IF NOT EXISTS storage_reservations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

-- People the admin approved from an access-request email. Keyed by the
-- canonical address (see APP/access_control.canonical_email), so an approval
-- covers that inbox however its address is spelled.
CREATE TABLE IF NOT EXISTS access_approvals (
    email_canonical TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    approved_at TEXT NOT NULL
);

-- Usage counted against the demo limits: per account in total, and across
-- everyone per day. Taken under BEGIN IMMEDIATE before any cost is incurred,
-- and given back if the work then fails.
CREATE TABLE IF NOT EXISTS usage_totals (
    owner_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (owner_id, kind)
);

CREATE TABLE IF NOT EXISTS usage_daily (
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, kind)
);

-- Per account per day, for when the account limit resets daily (set in the
-- admin console). usage_totals keeps counting every use either way.
CREATE TABLE IF NOT EXISTS usage_account_daily (
    owner_id TEXT NOT NULL,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    refunded INTEGER NOT NULL DEFAULT 0,   -- uses given back that day (refund_usage), capped
    PRIMARY KEY (owner_id, day, kind)
);

-- Settings changed from the admin console (e.g. the usage limits), as JSON.
-- Environment variables are the defaults until a setting is saved here.
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- A sign-up waiting for its email code. No account exists until the code is
-- entered; a row older than its expiry is discarded and never becomes one.
-- A link emailed to an inbox to finish a sign-up (choose a password). Only the SHA-256 hash of its random token is
-- stored, bound to its purpose and inbox. issued -> used (once, atomically) or expired (by time); a new request
-- never cancels an earlier link, finishing one ends the others for that inbox. It signs nobody in.
CREATE TABLE IF NOT EXISTS email_links (
    id TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('signup')),
    email_canonical TEXT NOT NULL,
    email TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_email_links_inbox ON email_links(email_canonical, purpose) WHERE used_at IS NULL;

-- What happened, for the admin console: sign-ups, sign-ins, uploads,
-- questions, sessions, admin actions, server starts. Never an IP address,
-- a document name, a question or an answer; only the country the visitor's
-- address maps to and the timezone their browser reports.
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    type TEXT NOT NULL,
    user_id TEXT,
    email TEXT,
    country TEXT,
    timezone TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_at ON events(at);
CREATE INDEX IF NOT EXISTS idx_events_type_at ON events(type, at);
CREATE INDEX IF NOT EXISTS idx_events_user_at ON events(user_id, at);

-- Demo access requests, kept as well as emailed, so the admin console can
-- list and approve them.
CREATE TABLE IF NOT EXISTS demo_requests (
    id TEXT PRIMARY KEY,
    at TEXT NOT NULL,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    email_canonical TEXT NOT NULL,
    phone TEXT,
    comment TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_demo_requests_email ON demo_requests(email_canonical);

-- API traffic per day, grouped by area. Counted in memory and added here
-- about once a minute, so requests never wait on this write.
CREATE TABLE IF NOT EXISTS api_requests_daily (
    day TEXT NOT NULL,
    bucket TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, bucket)
);

-- Browsers an account chose to trust for 30 days: signing in from one skips
-- the emailed sign-in code. Only a hash of the browser's token is kept.
CREATE TABLE IF NOT EXISTS trusted_browsers (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    token_hash TEXT NOT NULL UNIQUE,
    label TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_trusted_browsers_user ON trusted_browsers(user_id);

-- Individual sessions explicitly signed out before their JWT expires. The
-- raw bearer credential is never stored; only its SHA-256 digest is kept.
CREATE TABLE IF NOT EXISTS revoked_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    expires_at TEXT NOT NULL,
    revoked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revoked_sessions_user ON revoked_sessions(user_id);

-- Sample documents the admin offers in Upload ("Use a sample").
CREATE TABLE IF NOT EXISTS sample_documents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    path TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return str(uuid.uuid4())


def _database_url() -> str:
    """The PostgreSQL address. There is no other database: without it nothing can start."""
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not set: Citely runs on PostgreSQL only (see .env.example).")
    return url


# Who the database work in this thread or request is for (PostgreSQL row-level security, APP/rls.py).
# The login binds the tenant; background code that serves one user uses as_tenant, and admin pages and
# workers that serve everyone use as_service. With neither, PostgreSQL shows no tenant rows at all.
_tenant: contextvars.ContextVar = contextvars.ContextVar("citely_tenant", default="")
# CITELY_PG_SERVICE_BY_DEFAULT is for the test suite only: its set-up and test bodies act as the system, while
# every request is strict (the login below switches the flag off). A deploy test fails if it is ever set there.
_service: contextvars.ContextVar = contextvars.ContextVar("citely_service", default=os.getenv("CITELY_PG_SERVICE_BY_DEFAULT") == "1")


_user: contextvars.ContextVar = contextvars.ContextVar("citely_user", default="")


def bind_tenant(owner_id: str) -> None:
    """For the rest of this request: the verified user's own (personal) workspace, and nothing else, is visible."""
    bind_workspace(owner_id, owner_id)


def bind_workspace(user_id: str, tenant_id: str) -> None:
    """For the rest of this request: the rows of workspace `tenant_id` that user `user_id` may see. The caller has already
    checked that the user is the workspace's personal owner or an active member (APP/accounts/authz.py)."""
    _user.set(user_id)
    _tenant.set(tenant_id)
    _service.set(False)


def _ws(owner_id: str) -> str:
    """The workspace a query acts in: the one this request is bound to, else (a worker, a script, the previous image) the
    user's own. A function that is handed a user id is therefore about that user's workspace unless a workspace is bound."""
    return _tenant.get() or owner_id


def bind_service() -> None:
    """For the rest of this request: an admin page, which reads every tenant. It acts on the ids it is given, so it belongs to
    no workspace of its own: the workspace the sign-in bound (the admin's personal one) is cleared, otherwise every function
    handed another user's id would look in the admin's workspace instead and find nothing."""
    _service.set(True)
    _tenant.set(None)
    _user.set(None)


@contextmanager
def as_tenant(tenant_id: str, user_id: str):
    """One workspace's rows as one user, whatever the surrounding code was allowed to see. BOTH are required: a job that names a
    workspace and forgets who acts in it must fail, not run as that workspace's owner. (The personal case is `as_personal`.)"""
    tenant, user, service = _tenant.set(tenant_id), _user.set(user_id), _service.set(False)
    try:
        yield
    finally:
        _service.reset(service)
        _user.reset(user)
        _tenant.reset(tenant)


def as_personal(user_id: str):
    """A person's own personal workspace, acting as themselves (a personal workspace has the person's id)."""
    return as_tenant(user_id, user_id)


@contextmanager
def as_service():
    token = _service.set(True)
    try:
        yield
    finally:
        _service.reset(token)


_pools: dict = {}
_pools_lock = threading.Lock()


def _pool(url: str):
    """One pool of open connections per URL: opening a TLS connection per query would cost every request."""
    with _pools_lock:
        if url not in _pools:
            from psycopg_pool import ConnectionPool
            _pools[url] = ConnectionPool(url, min_size=1, max_size=int(os.getenv("DATABASE_POOL_SIZE", "10")),
                                         kwargs={"row_factory": pg._row_factory}, check=ConnectionPool.check_connection, open=True)
        return _pools[url]


@contextmanager
def _pg_connection(lock: bool = False, owner: bool = False):
    with _pool(_database_url()).connection() as raw:
        conn = pg.Conn(raw)
        with _pg_transaction(conn, lock, owner):
            yield conn


@contextmanager
def _pg_transaction(conn, lock: bool, owner: bool = False):
    try:
        if os.getenv("CITELY_PG_SCHEMA_PER_DB_PATH"):
            # Tests only: each test's own DB_PATH gets its own schema, so the suite runs unchanged on one server.
            schema = "t_" + hashlib.sha1(str(DB_PATH).encode()).hexdigest()[:16]
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            conn.execute(f"SET search_path TO {schema}")
        conn.execute("SELECT set_config('app.tenant_id', ?, true), set_config('app.user_id', ?, true), set_config('app.service', ?, true)",
                     (_tenant.get(), _user.get(), "on" if _service.get() else "off"))
        role = os.getenv("CITELY_PG_SET_ROLE")
        if role and not owner:
            # Tests only: the suite connects as a superuser, so it takes the API's limited role per transaction.
            conn.execute(f"SET LOCAL ROLE {role}")
        if lock:
            conn.execute("SELECT pg_advisory_xact_lock(1)")   # one writer at a time: a check and its write are serialised
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


@contextmanager
def _connect(owner: bool = False) -> Iterator[pg.Conn]:
    """`owner`: the table owner (migrations and RLS setup), which the tests would otherwise restrict."""
    with _pg_connection(owner=owner) as conn:
        yield conn


# Columns added after the table already existed in deployed databases —
# CREATE TABLE IF NOT EXISTS above never retrofits an existing table, so each
# one needs its own ALTER TABLE here. Failing with "duplicate column" is the
# expected outcome once a database has already picked a migration up.
_MIGRATIONS = (
    "ALTER TABLE workspaces ADD COLUMN state_changed_at TIMESTAMPTZ",       # when an organization last moved: the purge waits an hour after closing
    "ALTER TABLE documents ADD COLUMN uploader_label TEXT",                  # 'Former member' once the uploader's account is deleted (the row then belongs to the owner)
    # The pair a composite foreign key can point at (see _PG_CONSTRAINTS).
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_id_owner ON documents(id, owner_id)",
    "ALTER TABLE users ADD COLUMN display_name TEXT",                        # the one copy of a person's name (docs/EPIC3-ORG-STORY-A-DESIGN.md, section 12)
    "ALTER TABLE users ADD COLUMN privacy_policy_version TEXT",
    "ALTER TABLE users ADD COLUMN privacy_policy_accepted_at TEXT",
    "ALTER TABLE usage_account_daily ADD COLUMN refunded INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE chat_turns ADD COLUMN conversation_id TEXT",
    "ALTER TABLE chat_turns ADD COLUMN client_question_id TEXT",
    "CREATE INDEX IF NOT EXISTS idx_chat_turns_conversation ON chat_turns(owner_id, conversation_id, created_at)",
    # Bumped on every password reset and "sign out everywhere"; embedded in
    # session tokens as the `tv` claim so get_current_user can reject tokens
    # issued before it. A token without `tv` is refused (APP/auth/service.py).
    "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0",
    # The highest revision this owner has ever deleted (a note or a workspace key). A re-created one starts above it,
    # so a revision number is never reused and a stale tab can never match a new row by accident.
    "ALTER TABLE users ADD COLUMN revision_floor INTEGER NOT NULL DEFAULT 0",
    # Hash of the private token a demo requester is handed, so they can ask later
    # whether their request was approved without an account. Only the hash is kept.
    "ALTER TABLE demo_requests ADD COLUMN check_token_hash TEXT",
    # Lifecycle of a document row. Every pre-existing row was fully indexed, so
    # the default marks them ready. New ingests move ingesting -> ready, and a
    # failed ingest removes its row entirely rather than leaving an orphan.
    "ALTER TABLE documents ADD COLUMN status TEXT NOT NULL DEFAULT 'ready'",
    # The retained original upload, if any. NULL for every document ingested
    # before originals were kept — those keep the extracted-text view.
    "ALTER TABLE documents ADD COLUMN original_path TEXT",
    "ALTER TABLE documents ADD COLUMN original_bytes INTEGER",
    "ALTER TABLE documents ADD COLUMN original_sha256 TEXT",
    # extraction_version of the original as stored. Equal to the document's
    # pages.json version means existing offsets and annotations still describe
    # this exact file; different means it was attached on explicit confirmation
    # and old anchors must never be remapped onto it.
    "ALTER TABLE documents ADD COLUMN original_extraction_version TEXT",
    # JSON anchor of a highlight made in a format-native viewer (spreadsheet
    # cells). NULL for every existing annotation, which keeps page offsets.
    "ALTER TABLE annotations ADD COLUMN anchor TEXT",
    # The inbox an address delivers to (Gmail dots and "+tag" removed), so one
    # mailbox cannot hold several accounts. Filled in for existing rows below.
    "ALTER TABLE users ADD COLUMN email_canonical TEXT",
    "CREATE INDEX IF NOT EXISTS idx_users_email_canonical ON users(email_canonical)",
    # Account lifecycle. Every account that existed before review was added
    # had been approved to sign up, so the default keeps them all approved.
    "ALTER TABLE users ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'",
    "ALTER TABLE users ADD COLUMN status_reason TEXT",
    "ALTER TABLE users ADD COLUMN status_changed_at TEXT",
    # The last moment the account was working in the workspace (presence
    # signals only, see APP/accounts/presence.py).
    "ALTER TABLE users ADD COLUMN last_seen_at TEXT",
    # Wrong guesses at a code (sign-in codes allow five).
    "ALTER TABLE otp_codes ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0",
    # Wrong sign-in codes per account, and until when its codes are locked
    # (APP/main.py login_code). A correct password does not clear these.
    # The sign-in locks live in the shared store (APP/ops/throttle.py, APP/main.py); these columns never held one.
    "ALTER TABLE users DROP COLUMN failed_login_attempts",
    "ALTER TABLE users DROP COLUMN locked_until",
    "ALTER TABLE users DROP COLUMN failed_code_attempts",
    "ALTER TABLE users DROP COLUMN code_locked_until",
    # Sign-ups are finished by an emailed link now (email_links). Held sign-ups of the code flow carried a password
    # chosen before the inbox was proven: none is carried forward; those people ask for a link.
    "DROP TABLE IF EXISTS pending_signups",
    # The automatic category tag (APP/categorize). categorized_at is set once a
    # document has been tagged, or found impossible to tag; NULL means it is
    # still to do, which is how existing documents get tagged once. The state is category_state (todo, tagged,
    # uncategorized, failed), moved only by claim_category_attempt, record_category_result and requeue_categorization;
    # categorized_at is only the time it was tagged.
    "ALTER TABLE documents ADD COLUMN category TEXT",
    "ALTER TABLE documents ADD COLUMN subcategory TEXT",
    "ALTER TABLE documents ADD COLUMN category_label TEXT",
    "ALTER TABLE documents ADD COLUMN category_confidence REAL",
    "ALTER TABLE documents ADD COLUMN category_source TEXT",
    "ALTER TABLE documents ADD COLUMN categorized_at TEXT",
    "ALTER TABLE documents ADD COLUMN category_state TEXT NOT NULL DEFAULT 'todo'"
    " CHECK (category_state IN ('todo', 'tagged', 'uncategorized', 'failed'))",
    "ALTER TABLE documents ADD COLUMN category_attempts INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE documents ADD COLUMN category_retry_at TEXT",
    # When the admin was told about a demo request (the send was accepted). A repeat of a pending request from an
    # inbox whose earlier one told the admin does not tell them again; one whose notice failed does.
    "ALTER TABLE demo_requests ADD COLUMN notified_at TEXT",
    "UPDATE documents SET category_state = 'tagged' WHERE categorized_at IS NOT NULL AND category_state = 'todo'",
)


# The workspace that owns a row (Epic 03). owner_id keeps meaning "the user who created it" and keeps its foreign key; tenant_id
# is the workspace. Added in four repeatable steps: the column, then its default (so a writer that omits it, such as the
# previous image during a deploy or after a rollback, still gets the tenant the login bound), then a fill from owner_id for
# rows that exist (a personal workspace's id is its user's id), then NOT NULL.
TENANT_TABLES = ("documents", "answer_cache", "chat_turns", "annotations", "notes", "user_state", "storage_ledger",
                 "storage_reservations", "evidence_files", "extraction_cache", "extraction_charges", "ingest_jobs",
                 "question_requests")
# Where an upload is to land in the folder catalog, kept on the job so a reload cannot lose it (docs/EPIC3-3.1-DESIGN.md, section 16).
_UPLOAD_DESTINATION = ("ALTER TABLE ingest_jobs ADD COLUMN space_id TEXT", "ALTER TABLE ingest_jobs ADD COLUMN folder_id TEXT",
                       # The storage reservation the upload holds, so every exit of the job can give it back (T3.2.6).
                       "ALTER TABLE ingest_jobs ADD COLUMN reservation_id TEXT",
                       # The collections the upload joins, a JSON list: the document is added to them in the step that makes it ready (2026-12-11).
                       "ALTER TABLE ingest_jobs ADD COLUMN collection_ids TEXT")
_TENANT_MIGRATIONS = tuple(
    statement
    for table in TENANT_TABLES
    for statement in (
        f"ALTER TABLE {table} ADD COLUMN tenant_id TEXT",
        f"ALTER TABLE {table} ALTER COLUMN tenant_id SET DEFAULT current_setting('app.tenant_id', true)",
        f"UPDATE {table} SET tenant_id = owner_id WHERE tenant_id IS NULL",
        f"ALTER TABLE {table} ALTER COLUMN tenant_id SET NOT NULL",
    )
)
# The keys the design needs once a workspace has two members, added NEXT to the old ones (expand). Code moves onto them in
# later steps; the old keys are dropped in a later release, after the rollback window.
_TENANT_KEYS = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_id_tenant ON documents(id, tenant_id)",
    "CREATE INDEX IF NOT EXISTS idx_chat_turns_tenant_conversation ON chat_turns(tenant_id, owner_id, conversation_id, created_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_notes_tenant_owner_conversation ON notes(tenant_id, owner_id, conversation_id)",
    "CREATE INDEX IF NOT EXISTS idx_annotations_tenant_conversation ON annotations(tenant_id, owner_id, conversation_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_user_state_tenant_owner_key ON user_state(tenant_id, owner_id, key)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_question_requests_tenant_key ON question_requests(tenant_id, owner_id, client_key)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_ingest_jobs_tenant_live_key ON ingest_jobs(tenant_id, owner_id, client_key) "
    "WHERE client_key IS NOT NULL AND status <> 'failed'",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_extraction_cache_tenant_key ON extraction_cache(tenant_id, cache_key)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_storage_ledger_tenant ON storage_ledger(tenant_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_answer_cache_tenant_owner_key ON answer_cache(tenant_id, owner_id, cache_key)",
)
# A row inserted with no tenant, none given and none bound (the service ingesting for a user, a background job, an admin
# script), belongs to its creator's personal workspace: the creator's id. The column default covers a bound tenant, this covers
# the rest, so an empty tenant_id can never exist and lock out the row's own owner. A tenant that is given or bound is kept.
_TENANT_TRIGGERS = (
    # The workspace a query acts in: the one the request is bound to, else the row's own user. The SQL twin of db._ws().
    """CREATE OR REPLACE FUNCTION citely_ws(owner text) RETURNS text AS $$
       SELECT COALESCE(NULLIF(current_setting('app.tenant_id', true), ''), owner) $$ LANGUAGE sql STABLE""",
    """CREATE OR REPLACE FUNCTION citely_fill_tenant() RETURNS trigger AS $$
       BEGIN
         IF NEW.tenant_id IS NULL OR NEW.tenant_id = '' THEN NEW.tenant_id := NEW.owner_id; END IF;
         RETURN NEW;
       END $$ LANGUAGE plpgsql""",
) + tuple(
    statement
    for table in TENANT_TABLES
    for statement in (f"DROP TRIGGER IF EXISTS tenant_fill ON {table}",
                      f"CREATE TRIGGER tenant_fill BEFORE INSERT ON {table} FOR EACH ROW EXECUTE FUNCTION citely_fill_tenant()")
)
# Every workspace has a plan row from the moment it exists, whatever path created it (a person's sign-up, a team or organization
# later, the previous image): the row is written by the same statement's transaction. It is the Free plan; assign_plan changes it.
_PLAN_TRIGGER = (
    """CREATE OR REPLACE FUNCTION citely_default_plan() RETURNS trigger AS $$
       BEGIN
         INSERT INTO workspace_plans (workspace_id, plan_id, changed_at, changed_by)
         VALUES (NEW.id, 'free', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'), 'system:created')
         ON CONFLICT (workspace_id) DO NOTHING;
         RETURN NEW;
       END $$ LANGUAGE plpgsql""",
    "DROP TRIGGER IF EXISTS default_plan ON workspaces",
    "CREATE TRIGGER default_plan AFTER INSERT ON workspaces FOR EACH ROW EXECUTE FUNCTION citely_default_plan()",
)
# The tokens Cloudflare billed to embed a document's chunks (T3.2.6b1): its page-equivalents are ceil(tokens / 1000). NULL for a
# document embedded before this, or by a provider that reports none: it counts by its pages.
_EMBEDDED_TOKENS = ("ALTER TABLE documents ADD COLUMN embedded_tokens INTEGER",)
# The documents a question names, so questions_per_document can count them (T3.2.5). Empty for every other entry and for entries the
# previous image writes (it omits the column).
_LEDGER_DOCUMENTS = ("ALTER TABLE ledger_entries ADD COLUMN document_ids TEXT[] NOT NULL DEFAULT '{}'",)
_LEDGER_POOL = ("ALTER TABLE ledger_entries ADD COLUMN pool_amount INTEGER",)
_MIGRATIONS = _MIGRATIONS + _LEDGER_DOCUMENTS + _LEDGER_POOL + _TENANT_MIGRATIONS + _TENANT_KEYS + _TENANT_TRIGGERS + _UPLOAD_DESTINATION + _PLAN_TRIGGER + _EMBEDDED_TOKENS
_MIGRATIONS += (
    "ALTER TABLE workspaces ADD COLUMN org_icon TEXT NOT NULL DEFAULT ''",            # the owner's choice of icon, as JSON; '' is the default icon
    "ALTER TABLE workspaces ADD COLUMN org_last_activity_at DOUBLE PRECISION NOT NULL DEFAULT EXTRACT(EPOCH FROM CURRENT_TIMESTAMP)",
    """CREATE TABLE IF NOT EXISTS org_warning_outbox (
           org_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
           cycle DOUBLE PRECISION NOT NULL,
           attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
           next_at DOUBLE PRECISION NOT NULL,
           accepted_at DOUBLE PRECISION,
           failed_at DOUBLE PRECISION,
           PRIMARY KEY (org_id, cycle)
       )""",
    """CREATE TABLE IF NOT EXISTS org_exports (
           id TEXT PRIMARY KEY,
           org_id TEXT NOT NULL,
           owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
           org_name TEXT NOT NULL,
           client_id TEXT NOT NULL,
           status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
           result TEXT,
           error TEXT,
           created_at DOUBLE PRECISION NOT NULL,
           updated_at DOUBLE PRECISION NOT NULL,
           UNIQUE (org_id, owner_id, client_id)
       )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS org_exports_one_active ON org_exports (org_id) WHERE status IN ('queued', 'running')""",
    """CREATE INDEX IF NOT EXISTS org_exports_owner_idx ON org_exports (owner_id, created_at DESC)""",
    """CREATE INDEX IF NOT EXISTS org_exports_org_idx ON org_exports (org_id, created_at DESC)""",
    """CREATE TABLE IF NOT EXISTS org_note_revisions (
           id TEXT NOT NULL,
           tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
           document_id TEXT NOT NULL,
           author_id TEXT REFERENCES users(id) ON DELETE SET NULL,
           revision INTEGER NOT NULL CHECK (revision > 0),
           content TEXT NOT NULL CHECK (char_length(content) <= 20000),
           updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
           PRIMARY KEY (id, revision),
           UNIQUE (tenant_id, document_id, author_id, revision),
           FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) ON DELETE CASCADE
       )""",
    """CREATE INDEX IF NOT EXISTS org_note_revisions_doc_idx ON org_note_revisions (tenant_id, document_id, id, revision DESC)""",
    """CREATE TABLE IF NOT EXISTS org_highlights (
           id TEXT PRIMARY KEY,
           tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
           document_id TEXT NOT NULL,
           author_id TEXT REFERENCES users(id) ON DELETE SET NULL,
           client_id TEXT NOT NULL,
           selection JSONB NOT NULL,
           created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
           UNIQUE (tenant_id, document_id, author_id, client_id),
           FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) ON DELETE CASCADE
       )""",
    """CREATE INDEX IF NOT EXISTS org_highlights_doc_idx ON org_highlights (tenant_id, document_id)""",
    """CREATE TABLE IF NOT EXISTS org_messages (
           id TEXT PRIMARY KEY,
           tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
           document_id TEXT NOT NULL,
           seq BIGINT NOT NULL CHECK (seq > 0),
           author_id TEXT REFERENCES users(id) ON DELETE SET NULL,
           client_message_id TEXT,
           body TEXT NOT NULL CHECK (char_length(body) BETWEEN 1 AND CASE WHEN reply_to IS NULL THEN 4000 ELSE 262144 END),
           reply_to TEXT,
           sources JSONB NOT NULL DEFAULT '[]',
           cache_key TEXT,
           cache_hit BOOLEAN NOT NULL DEFAULT false,
           error_code TEXT,
           updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
           created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
           UNIQUE (tenant_id, document_id, seq),
           UNIQUE (id, tenant_id, document_id),
           UNIQUE (tenant_id, document_id, reply_to),
           FOREIGN KEY (reply_to, tenant_id, document_id) REFERENCES org_messages (id, tenant_id, document_id) ON DELETE CASCADE,
           UNIQUE (tenant_id, document_id, author_id, client_message_id),
           FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) ON DELETE CASCADE
       )""",
    # A reply quotes one earlier message of the same document's chat (2026-12-10). The previous image never writes the column.
    "ALTER TABLE org_messages ADD COLUMN quotes_message_id TEXT",
    """CREATE INDEX IF NOT EXISTS org_messages_cache_idx ON org_messages
       (tenant_id, document_id, cache_key, updated_at DESC) WHERE cache_key IS NOT NULL AND NOT cache_hit""",
    # Epic 04 T4.1.6.10: how a saved answer was made, so the page can say so and offer the other way. '' for older turns.
    "ALTER TABLE chat_turns ADD COLUMN strategy TEXT NOT NULL DEFAULT ''",
    # #71 (owner decision 3, 2026-12-01): the 24-hour Team quick note is dropped and its saved data deleted (back up first).
    "DROP TABLE IF EXISTS org_quick_note_reactions",
    "DROP TABLE IF EXISTS org_quick_notes",
    # #72: reactions on chat messages (the quick-note emoji set moved here). No state column: a row exists or it does not.
    """CREATE TABLE IF NOT EXISTS org_message_reactions (
           message_id TEXT NOT NULL,
           tenant_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
           document_id TEXT NOT NULL,
           user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
           emoji TEXT NOT NULL CHECK (emoji IN ('thumbs_up', 'heart', 'party', 'joy', 'fire', 'clap')),
           created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
           PRIMARY KEY (message_id, user_id, emoji),
           FOREIGN KEY (message_id, tenant_id, document_id) REFERENCES org_messages (id, tenant_id, document_id) ON DELETE CASCADE
       )""",
)



# Constraints added to tables that already exist. Idempotent. NOT VALID: rows saved before this are not re-checked, every new
# or changed row is.
_PG_CONSTRAINTS = (
    # A chat turn belongs to the workspace of its document, so a turn can never be saved against a document of another
    # workspace. (It used to say "the same owner", which a teammate asking about the team's document is not.) The old
    # constraint goes in the same step: the previous image still gets this check, because its tenant is its owner.
    """DO $$ BEGIN
         IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chat_turns_document_tenant_fk'
                        AND conrelid = 'chat_turns'::regclass) THEN
           ALTER TABLE chat_turns ADD CONSTRAINT chat_turns_document_tenant_fk
             FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) NOT VALID;
         END IF;
       END $$""",
    "ALTER TABLE chat_turns DROP CONSTRAINT IF EXISTS chat_turns_document_owner_fk",
    # A quoted message is one of the same document's chat in the same workspace; when it is deleted the reply stays and only
    # its quote goes (ON DELETE SET NULL of that one column: the tenant and document of the reply are never cleared).
    """DO $$ BEGIN
         IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'org_messages_quote_fk' AND conrelid = 'org_messages'::regclass) THEN
           ALTER TABLE org_messages ADD CONSTRAINT org_messages_quote_fk FOREIGN KEY (quotes_message_id, tenant_id, document_id)
             REFERENCES org_messages (id, tenant_id, document_id) ON DELETE SET NULL (quotes_message_id);
         END IF;
       END $$""",
    # The same key name (a space id such as `org`) exists in every workspace a person belongs to. The previous image only
    # ever inserts here with a plain INSERT, so dropping the old key cannot break it: uniqueness now comes from
    # idx_user_state_tenant_owner_key (tenant, owner, key).
    "ALTER TABLE user_state DROP CONSTRAINT IF EXISTS user_state_pkey",
    # A document's owner_id is its creator, a plain "created by" with no foreign key (as for the catalog tables): removing a person
    # must not remove or block what a team keeps (T3.2.6). The previous image only inserts and reads it, so this cannot break it.
    "ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_owner_id_fkey",
    # Upload OCR gets its own ledger feature, 'ocr' (T3.2.5): the check of an existing table is widened once (a superset: the previous
    # image never writes 'ocr', so it keeps working). A table made by this version already has it, and nothing is done.
    """DO $$ BEGIN
         IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ledger_entries_feature_check'
                        AND conrelid = 'ledger_entries'::regclass AND pg_get_constraintdef(oid) LIKE '%''ocr''%') THEN
           ALTER TABLE ledger_entries DROP CONSTRAINT IF EXISTS ledger_entries_feature_check;
           ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_feature_check CHECK (feature IN ('question', 'rewrite', 'repair',
             'embedding', 'upload', 'ocr', 'ocr_image', 'categorize', 'diagram', 'system', 'adjustment'));
         END IF;
       END $$""",
    "CREATE INDEX IF NOT EXISTS idx_ledger_pool ON ledger_entries (feature, created_at) WHERE pool_amount IS NOT NULL",
    "ALTER TABLE ledger_entries ADD COLUMN azure_feature TEXT",
    "CREATE INDEX IF NOT EXISTS idx_ledger_azure ON ledger_entries (created_at) WHERE azure_feature IS NOT NULL",
)


def init_db() -> None:
    with _connect(owner=True) as conn:
        conn.executescript(SCHEMA)
        from APP.extraction.store import SCHEMA as EVIDENCE_SCHEMA
        conn.executescript(EVIDENCE_SCHEMA)
        for migration in _MIGRATIONS:
            conn.execute(migration)      # repeatable: APP/pg.py turns ADD COLUMN into ADD COLUMN IF NOT EXISTS
        for statement in _PG_CONSTRAINTS:
            conn.execute(statement)
        from APP.accounts import catalog_store
        conn.executescript(catalog_store.SCHEMA)       # after the migrations: it references documents (id, tenant_id), which they add
        for statement in (*catalog_store._DROP_CREATOR_KEYS, *catalog_store._MACHINE_COLUMNS):
            conn.execute(statement)
        rls.apply(conn)
        _seed_plans(conn)
        conn.execute("INSERT INTO platform_budget (id, state) VALUES ('site', 'open') ON CONFLICT (id) DO NOTHING")     # the one budget row
        _seed_pilot_limits(conn)      # before any workspace is inserted below: the plan trigger needs 'free' to exist
        from APP.accounts.access_control import canonical_email
        for row in conn.execute("SELECT id, email FROM users WHERE email_canonical IS NULL").fetchall():
            conn.execute("UPDATE users SET email_canonical = ? WHERE id = ?", (canonical_email(row["email"]), row["id"]))
        # An address that never entered its code never had an account in any
        # useful sense (it could not sign in), and no longer may hold a row.
        _delete_unverified_users(conn)
        # Users that predate workspaces get their personal one. Idempotent, and access never depends on it (derived).
        conn.execute("INSERT INTO workspaces (id, kind, name, state, created_by, created_at) "
                     "SELECT id, 'personal', 'Personal', 'active', id, ? FROM users ON CONFLICT (id) DO NOTHING", (_now(),))
        _backfill_workspace_plans(conn)
        _sync_admin_plans(conn)
        _backfill_ledger(conn)
        _require_one_account_per_inbox(conn)
        conn.execute("DELETE FROM email_links WHERE expires_at < ?", (_now(),))
        conn.execute("DELETE FROM denials WHERE at < ?", ((datetime.now(timezone.utc) - timedelta(days=DENIALS_KEEP_DAYS)).isoformat(),))


def _seed_plans(conn) -> None:
    """The plans and their values (APP/accounts/entitlements.py PLANS), written once: a row that exists is never overwritten, so an
    admin's later edit survives every restart."""
    from APP.accounts import entitlements
    for plan_id, name, sort_order, visible, values in entitlements.PLANS:
        conn.execute("INSERT INTO plans (id, name, sort_order, visible) VALUES (?, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
                     (plan_id, name, sort_order, visible))
        for key, value in values.items():
            conn.execute("INSERT INTO entitlements (scope_kind, scope_id, key, value, reason, set_by, set_at) "
                         "VALUES ('plan', ?, ?, ?, 'seed', 'system:seed', ?) ON CONFLICT DO NOTHING", (plan_id, key, json.dumps(value), _now()))


def _seed_pilot_limits(conn) -> None:
    """Free's and Organization's question limits as PLANS says (owner, 2026-12-01: 4,000 per five hours, 10,000 a week, on every
    environment; the Azure pilot no longer has its own). Only a value the system itself set is moved: an admin's edit stays."""
    from APP.accounts import entitlements

    plans = {plan_id: values for plan_id, _, _, _, values in entitlements.PLANS}
    for plan_id in FREE_TIER_PLANS:
        for key in ("credits_per_day", "credits_per_week"):
            value = json.dumps(plans[plan_id][key])
            conn.execute("UPDATE entitlements SET value = ?, set_by = 'system:seed', set_at = ? "
                         "WHERE scope_kind = 'plan' AND scope_id = ? AND key = ? "
                         "AND set_by IN ('system:seed', 'system:azure-pilot') AND value <> ?",
                         (value, _now(), plan_id, key, value))


def _backfill_workspace_plans(conn) -> None:
    """Every workspace that has no plan row gets Free. Idempotent; a row that exists is never touched."""
    conn.execute("INSERT INTO workspace_plans (workspace_id, plan_id, changed_at, changed_by) "
                 "SELECT id, 'free', ?, 'system:backfill' FROM workspaces ON CONFLICT (workspace_id) DO NOTHING", (_now(),))


def _sync_admin_plans(conn) -> None:
    """Admins' workspaces are on the hidden Internal plan. Idempotent, and only a plan the system itself assigned is moved: a plan a
    person chose with assign_plan is never taken back by a restart. Each move is recorded like any plan change."""
    from APP.accounts.access_control import admin_emails
    emails = sorted(admin_emails())
    if not emails:
        return
    for row in conn.execute("SELECT w.workspace_id, w.plan_id FROM workspace_plans w JOIN users u ON u.id = w.workspace_id "
                            "WHERE u.email_canonical = ANY(?) AND w.plan_id <> 'internal' AND w.changed_by LIKE 'system:%'", (emails,)).fetchall():
        moved = conn.execute("UPDATE workspace_plans SET plan_id = 'internal', changed_at = ?, changed_by = 'system:admin-sync' "
                             "WHERE workspace_id = ? AND plan_id = ?", (_now(), row["workspace_id"], row["plan_id"])).rowcount
        if moved:
            _record_event_in(conn, "plan.changed", user_id=row["workspace_id"], detail={
                "workspace_id": row["workspace_id"], "from": row["plan_id"], "to": "internal", "by": "system:admin-sync", "reason": "admin account"})


# --------------------------------------------------------------------------- #
# Users / auth identities
# --------------------------------------------------------------------------- #

def get_user_by_email(email: str) -> Row | None:
    with _connect() as conn:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def get_user_by_id(user_id: str) -> Row | None:
    with _connect() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_identity(provider: str, provider_user_id: str) -> Row | None:
    with _connect() as conn:
        return conn.execute(
            """
            SELECT users.* FROM users
            JOIN auth_identities ON auth_identities.user_id = users.id
            WHERE auth_identities.provider = ? AND auth_identities.provider_user_id = ?
            """,
            (provider, provider_user_id),
        ).fetchone()


def _service_in(conn) -> None:
    """Turns service mode on for the REST OF THIS TRANSACTION. Only the functions named in
    tests/test_workspaces_schema.py (ServiceModeIsEnteredOnlyWhereAllowed) call it: workspaces and memberships are written
    only in service mode, so a request can never enrol itself (APP/rls.py). The setting is transaction-local and set by
    server code only, never from a request's input."""
    conn.execute("SELECT set_config('app.service', 'on', true)")


DENIALS_PER_ACTOR_MINUTE = 30       # a guessing flood fills the log no faster than this per person
DENIALS_KEEP_DAYS = 90
_RESOURCE_TABLES = {"document": "documents", "annotation": "annotations", "job": "ingest_jobs"}


def resource_tenant(kind: str, resource_id: str) -> str | None:
    """The workspace that owns this document, annotation or job, or None. A named service-mode lookup: the rows of other
    workspaces are hidden from a request by design, and the permission service has to ask whose a guessed id is. It returns
    the workspace id and nothing else, and the caller only ever learns allowed or not found."""
    table = _RESOURCE_TABLES.get(kind)
    if table is None:
        return None
    with as_service(), _connect() as conn:
        row = conn.execute(f"SELECT tenant_id FROM {table} WHERE id = ?", (resource_id,)).fetchone()
    return row["tenant_id"] if row else None


def membership_info(user_id: str, tenant_id: str) -> tuple[str, str, str] | None:
    """(role, workspace state, workspace kind) of this user in this workspace, or None if they are not an active member. A personal
    workspace (its id is the user's id) is owned by that user without any membership row."""
    with as_service(), _connect() as conn:
        workspace = conn.execute("SELECT state, kind FROM workspaces WHERE id = ?", (tenant_id,)).fetchone()
        if tenant_id == user_id:
            return ("owner", workspace["state"] if workspace else "active", "personal")
        if workspace is None:
            return None
        member = conn.execute("SELECT role, state FROM memberships WHERE workspace_id = ? AND user_id = ?", (tenant_id, user_id)).fetchone()
        if member is None or member["state"] != "active":
            return None
        return (member["role"], workspace["state"], workspace["kind"])


def membership_of(user_id: str, tenant_id: str) -> tuple[str, str] | None:
    """(role, workspace state) of this user in this workspace, or None if they are not an active member."""
    info = membership_info(user_id, tenant_id)
    return None if info is None else info[:2]


def resource_uploader(kind: str, resource_id: str) -> str | None:
    """Who uploaded this document (documents.owner_id), or None. Service mode, for the permission check's "only your own files"."""
    if kind != "document":
        return None
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT owner_id FROM documents WHERE id = ?", (resource_id,)).fetchone()
    return row["owner_id"] if row else None


# ---- organizations (Story A: docs/EPIC3-ORG-STORY-A-DESIGN.md) ---------------------------------------------------------------
# org      owner   workspaces.state (kind 'org'); one function moves it: transition_org, a guarded UPDATE, with its event
#          states  active, suspended (the platform owner), closed; the end is the purge deleting the row (a later step)
# member   owner   the memberships row; moved only by membership_join / leave / remove / set_role, each under the person's lock
#          then the organization's row lock, so two people racing for the last place, or one person joining two organizations,
#          have one winner. The seat count is derived (org_seats), never stored.
# a person creates one organization and joins one (the owner of one may be a member of another)
FREE_TIER_PLANS = ("free", "organization")      # what 'all free usage' and the budget pause cover (APP/ai/switches.py, APP/ai/gateway.py)
ORG_USER_LOCK_NS = 0x4F52               # the per-person lock of create and join. ORDER: this one, then the organization's row
ORG_NAME_MAX = 40
ORG_ROLES = {"editor": "content_manager", "reader": "member"}      # the labels people see, and the roles the permission table has
ORG_TRANSITIONS = {"suspend": (("active",), "suspended"), "resume": (("suspended",), "active"), "close": (("active", "suspended"), "closed")}


class OrgError(Exception):
    """A refused organization move. `code` is stable (the routes map it to a status and a message); nothing was changed."""
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _org_name(name) -> str:
    if not isinstance(name, str):
        raise OrgError("name_invalid", "Give the organization a name.")
    name = name.strip()
    if not 1 <= len(name) <= ORG_NAME_MAX or any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in name):
        raise OrgError("name_invalid", f"The name must be 1 to {ORG_NAME_MAX} characters of plain text.")
    return name


PERSON_NAME_MAX = 60
_NAME_LOOKS_LIKE = re.compile(r"[<>@]|https?:|www\.", re.IGNORECASE)


def _mixes_scripts(word: str) -> bool:
    """A word that mixes Latin with Cyrillic or Greek letters ("Сitely" with a Cyrillic С): the classic lookalike."""
    scripts = set()
    for c in word:
        if c.isalpha():
            scripts.add(unicodedata.name(c, "").split(" ", 1)[0])
    return "LATIN" in scripts and bool(scripts & {"CYRILLIC", "GREEK"})


def clean_person_name(name) -> str | None:
    """A person's display name, or None for "no name". Untrusted text that Story B will put in a prompt and show beside other people,
    so it is plain text only: at most PERSON_NAME_MAX characters, no control, format (zero-width, bidi, joiners) or line characters, no
    address or link look-alike (an email or URL in a name could pass for someone else), and never the product's own name."""
    if name is None:
        return None
    if not isinstance(name, str):
        raise OrgError("name_invalid", "The name must be text.")
    name = name.strip()
    if not name:
        return None
    if (len(name) > PERSON_NAME_MAX or any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in name)
            or _NAME_LOOKS_LIKE.search(name) or "citely" in name.casefold() or any(_mixes_scripts(w) for w in name.split())):
        raise OrgError("name_invalid", f"The name must be up to {PERSON_NAME_MAX} characters of plain text, without links, addresses or the word Citely.")
    return name


def set_display_name(user_id: str, name) -> str | None:
    """The person's own edit: the only write of `users.display_name` besides the first-sign-in seed. An empty name clears it."""
    clean = clean_person_name(name)
    with _connect() as conn:
        _service_in(conn)
        conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (clean, user_id))
    return clean


def _seed_display_name(conn, user_id: str, name) -> None:
    """The sign-in provider's name, only while the person has none. A name the person set is never overwritten, and a provider name
    that fails the rules is not stored (it is not an error: the provider's text is simply not usable)."""
    try:
        clean = clean_person_name(name)
    except OrgError:
        return
    if clean:
        conn.execute("UPDATE users SET display_name = ? WHERE id = ? AND display_name IS NULL", (clean, user_id))


def _org_user_lock(conn, user_id: str) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (ORG_USER_LOCK_NS, user_id))


def _org_row(conn, org_id: str, *, lock: bool = False):
    """The organization's workspace row (kind 'org' only, never a personal workspace), or OrgError('not_found')."""
    row = conn.execute("SELECT id, name, state, created_by, org_last_activity_at, org_icon FROM workspaces WHERE id = ? AND kind = 'org'" + (" FOR UPDATE" if lock else ""),
                       (org_id,)).fetchone()
    if row is None:
        raise OrgError("not_found")
    return row


def _org_open(row) -> None:
    if row["state"] == "closed":
        raise OrgError("closed", "This organization was deleted.")
    if row["state"] != "active":
        raise OrgError("unavailable", "This organization is not available right now.")


def create_org(user_id: str, name) -> str:
    """A new active organization with its owner. The person must be approved and own no other organization that is not closed."""
    name = _org_name(name)
    with _connect() as conn:
        _service_in(conn)
        _org_user_lock(conn, user_id)
        user = conn.execute("SELECT status FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None or user["status"] != "approved":
            raise OrgError("not_approved", "Creating an organization needs an approved account.")
        if conn.execute("SELECT 1 FROM workspaces WHERE kind = 'org' AND created_by = ? AND state <> 'closed'", (user_id,)).fetchone():
            raise OrgError("already_owner", "You already own an organization.")
        org_id, now = _new_id(), _now()
        conn.execute("INSERT INTO workspaces (id, kind, name, state, created_by, created_at, state_changed_at) VALUES (?, 'org', ?, 'active', ?, ?, ?)",
                     (org_id, name, user_id, now, datetime.now(timezone.utc)))      # the default_plan trigger gives it Free in this transaction; replaced just below
        conn.execute("UPDATE workspace_plans SET plan_id = 'organization', changed_at = ?, changed_by = ? WHERE workspace_id = ?",
                     (now, user_id, org_id))
        conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state, invited_at, joined_at) VALUES (?, ?, 'owner', 'active', ?, ?)",
                     (org_id, user_id, now, now))
        _record_event_in(conn, "org.created", user_id=user_id, detail={"org": org_id, "name": name})
    return org_id


def rename_org(org_id: str, name, *, actor: str) -> bool:
    name = _org_name(name)
    with _connect() as conn:
        _service_in(conn)
        row = _org_row(conn, org_id, lock=True)
        _org_open(row)
        if row["name"] == name:
            return False
        conn.execute("UPDATE workspaces SET name = ? WHERE id = ?", (name, org_id))
        _record_event_in(conn, "org.renamed", user_id=actor, detail={"org": org_id, "from": row["name"], "to": name})
    return True


def transition_org(org_id: str, action: str, *, actor: str, reason: str | None = None, if_due_at: float | None = None) -> bool:
    """The ONE move of an organization's state. True when this call moved it; False when it was no longer in a state the action
    starts from (nothing written). OrgError for an action that does not exist or a workspace that is not an organization."""
    if action not in ORG_TRANSITIONS:
        raise OrgError("bad_action")
    starts, to = ORG_TRANSITIONS[action]
    with _connect() as conn:
        _service_in(conn)
        row = _org_row(conn, org_id, lock=True)
        if if_due_at is not None:
            if action != "close" or row["state"] != "active" or not _org_expiry_due_in(conn, org_id, if_due_at):
                return False
        moment = datetime.now(timezone.utc) if if_due_at is None else datetime.fromtimestamp(if_due_at, timezone.utc)
        marks = ", ".join("?" for _ in starts)
        moved = conn.execute(f"UPDATE workspaces SET state = ?, state_changed_at = ? WHERE id = ? AND kind = 'org' AND state IN ({marks})",
                             (to, moment, org_id, *starts)).rowcount == 1
        if moved and action == "resume":
            _stamp_org_activity_in(conn, org_id, moment.timestamp(), force=True)
        if moved:
            if action == "close":          # nobody can accept an invitation to an organization that was deleted
                conn.execute("UPDATE org_invitations SET state = 'revoked', decided_at = ?, decided_by = ? WHERE workspace_id = ? AND state = 'issued'",
                             (datetime.now(timezone.utc), actor, org_id))
            _record_event_in(conn, f"org.{action}", user_id=actor, detail={"org": org_id, "to": to, **({"reason": reason} if reason else {})})
    return moved


def org_seats(org_id: str) -> dict:
    """{"members": active memberships (the owner included), "invitations": live invitations, "used", "limit"}: derived every time."""
    from APP.accounts import entitlements
    with _connect() as conn:
        _service_in(conn)
        _org_row(conn, org_id)
        members = conn.execute("SELECT COUNT(*) FROM memberships WHERE workspace_id = ? AND state = 'active'", (org_id,)).fetchone()[0]
        invitations = _live_invitations(conn, org_id)
    return {"members": members, "invitations": invitations, "used": members + invitations, "limit": entitlements.effective(org_id)["members"]}


def membership_join(org_id: str, user_id: str, role, *, actor: str) -> None:
    """Adds a person (or brings back a removed one): the seat is checked under the organization's row lock, and a person is in at most
    one organization they did not create."""
    from APP.accounts import entitlements
    dbrole = ORG_ROLES.get(role) if isinstance(role, str) else None
    if dbrole is None:
        raise OrgError("bad_role", "The role must be editor or read-only.")
    limit = entitlements.effective(org_id)["members"]
    with _connect() as conn:
        _service_in(conn)
        _org_user_lock(conn, user_id)
        row = _org_row(conn, org_id, lock=True)
        _org_open(row)
        mine = conn.execute("SELECT state FROM memberships WHERE workspace_id = ? AND user_id = ?", (org_id, user_id)).fetchone()
        if row["created_by"] == user_id or (mine is not None and mine["state"] == "active"):
            raise OrgError("already_member", "That person is already in this organization.")
        if conn.execute("SELECT 1 FROM memberships m JOIN workspaces w ON w.id = m.workspace_id WHERE m.user_id = ? AND m.state = 'active' "
                        "AND m.role <> 'owner' AND w.kind = 'org' AND w.state <> 'closed'", (user_id,)).fetchone():
            raise OrgError("already_member", "That person is already in an organization. They can be in one at a time.")
        used = conn.execute("SELECT COUNT(*) FROM memberships WHERE workspace_id = ? AND state = 'active'", (org_id,)).fetchone()[0]
        if used + _live_invitations(conn, org_id) >= limit:          # a live invitation holds its place
            raise OrgError("org_full", "This organization has all its places in use.")
        now = _now()
        conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state, invited_at, joined_at) VALUES (?, ?, ?, 'active', ?, ?) "
                     "ON CONFLICT (workspace_id, user_id) DO UPDATE SET role = EXCLUDED.role, state = 'active', joined_at = EXCLUDED.joined_at, removed_at = NULL",
                     (org_id, user_id, dbrole, now, now))
        _record_event_in(conn, "org.member_joined", user_id=actor, detail={"org": org_id, "user": user_id, "role": role})


# invitation  owner   org_invitations (one row per invitation); states issued, accepted, expired, revoked
#             moves   issue_invitation, accept_invitation, decline_invitation / revoke_invitation, resend_invitation (refreshes the expiry);
#                     expiry is decided by time wherever a row is read, and made a stored move when someone touches it
#             guard   every move is UPDATE ... WHERE state = 'issued'; accept also needs the signed-in account's VERIFIED canonical
#                     email to equal the invited one, and takes the person's lock first (one organization at a time)
#             effects accept: membership + invitation + (pending account -> member_only) in one transaction
#             seats   members + live invitations (issued and not past expires_at), derived; a place held by an invitation cannot be taken
ORG_UNLOCKS_PER_INVITER = 5          # new, unapproved accounts one approved person can bring in through invitations
INVITATION_DAYS = 7
INVITATION_RESENDS_PER_HOUR = 3
_EMAIL_SHAPE = re.compile(r"^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,63}$")


def _live_invitations(conn, org_id: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM org_invitations WHERE workspace_id = ? AND state = 'issued' AND expires_at > ?",
                        (org_id, datetime.now(timezone.utc))).fetchone()[0]


def issue_invitation(org_id: str, email, role, *, actor: str) -> dict:
    """An invitation for one email address, holding a place for INVITATION_DAYS days. The actor must be an approved account (the
    owner); the person is not asked for anything and nothing is sent here (the route sends the email)."""
    from APP.accounts import entitlements
    from APP.accounts.access_control import canonical_email, normalize_email
    if not isinstance(email, str) or len(email) > 254 or any(ord(c) < 33 for c in email.strip()) or not _EMAIL_SHAPE.match(email.strip()):
        raise OrgError("email_invalid", "Enter a valid email address.")
    if role not in ORG_ROLES:
        raise OrgError("bad_role", "The role must be editor or read-only.")
    email = normalize_email(email.strip())
    inbox = canonical_email(email)
    limit = entitlements.effective(org_id)["members"]
    with _connect() as conn:
        _service_in(conn)
        row = _org_row(conn, org_id, lock=True)
        _org_open(row)
        actor_row = conn.execute("SELECT status FROM users WHERE id = ?", (actor,)).fetchone()
        if actor_row is None or actor_row["status"] != "approved":
            raise OrgError("not_approved", "Inviting people needs an approved account.")
        now = datetime.now(timezone.utc)
        conn.execute("UPDATE org_invitations SET state = 'expired', decided_at = ? WHERE workspace_id = ? AND state = 'issued' AND expires_at <= ?",
                     (now, org_id, now))                                             # a lapsed one no longer holds the address or a place
        if conn.execute("SELECT 1 FROM memberships m JOIN users u ON u.id = m.user_id WHERE m.workspace_id = ? AND m.state = 'active' "
                        "AND u.email_canonical = ?", (org_id, inbox)).fetchone():
            raise OrgError("already_member", "That person is already in this organization.")
        if conn.execute("SELECT 1 FROM org_invitations WHERE workspace_id = ? AND email_canonical = ? AND state = 'issued'", (org_id, inbox)).fetchone():
            raise OrgError("already_invited", "That address already has an invitation.")
        members = conn.execute("SELECT COUNT(*) FROM memberships WHERE workspace_id = ? AND state = 'active'", (org_id,)).fetchone()[0]
        if members + _live_invitations(conn, org_id) >= limit:
            raise OrgError("org_full", "This organization has all its places in use.")
        # The same bound the accept enforces, told now instead of after the person has signed up: an address with no approved or
        # member_only account would be another unlock.
        if conn.execute("SELECT COUNT(*) FROM events WHERE type = 'account.member_only' AND json_extract(detail, '$.unlocked_by') = ?",
                        (actor,)).fetchone()[0] >= ORG_UNLOCKS_PER_INVITER and conn.execute(
                            "SELECT 1 FROM users WHERE email_canonical = ? AND status IN ('approved', 'member_only')", (inbox,)).fetchone() is None:
            raise OrgError("unlock_limit", "You have reached the limit of new accounts you can bring in. Citely must approve them first.")
        # Revoking and inviting again counts like resending: one address gets at most 1 + INVITATION_RESENDS_PER_HOUR mails an hour.
        recent = conn.execute("SELECT COUNT(*) FROM events WHERE type = 'org.invitation_sent' AND at >= ? AND json_extract(detail, '$.org') = ? "
                              "AND json_extract(detail, '$.to') = ?", ((now - timedelta(hours=1)).isoformat(), org_id, inbox)).fetchone()[0]
        if recent >= 1 + INVITATION_RESENDS_PER_HOUR:
            raise OrgError("too_many", "That address was invited too often. Try again later.")
        invitation_id, expires = _new_id(), now + timedelta(days=INVITATION_DAYS)
        conn.execute("INSERT INTO org_invitations (id, workspace_id, email, email_canonical, role, state, invited_by, created_at, expires_at) "
                     "VALUES (?, ?, ?, ?, ?, 'issued', ?, ?, ?)", (invitation_id, org_id, email, inbox, role, actor, now, expires))
        _record_event_in(conn, "org.invitation_sent", user_id=actor, detail={"org": org_id, "invitation": invitation_id, "role": role, "to": inbox})
    return {"id": invitation_id, "org_id": org_id, "email": email, "role": role, "expires_at": expires}


def accept_invitation(user_id: str, invitation_id: str) -> str:
    """The signed-in person accepts the invitation made out to their verified email. Returns the organization's id. One transaction:
    the membership, the invitation and (for a pending account) the move to member_only. OrgError: not_found, wrong_email,
    email_unverified, used, revoked, expired, not_allowed, closed, unavailable, already_member."""
    outcome = None
    with _connect() as conn:
        _service_in(conn)
        _org_user_lock(conn, user_id)
        # The lock order is the person, then the organization's row, then the invitation's row (close takes the organization first),
        # so accepting and closing at once cannot deadlock: read the invitation to learn its organization, lock, then lock and re-read.
        first = conn.execute("SELECT workspace_id FROM org_invitations WHERE id = ?", (invitation_id,)).fetchone() if isinstance(invitation_id, str) else None
        if first is not None:
            conn.execute("SELECT 1 FROM workspaces WHERE id = ? FOR UPDATE", (first["workspace_id"],))
        inv = conn.execute("SELECT * FROM org_invitations WHERE id = ? FOR UPDATE", (invitation_id,)).fetchone() if first is not None else None
        user = conn.execute("SELECT id, email_verified, email_canonical, status FROM users WHERE id = ?", (user_id,)).fetchone()
        if inv is None or user is None:
            raise OrgError("not_found")
        if inv["email_canonical"] != user["email_canonical"]:
            raise OrgError("wrong_email", "This invitation is for another address.")      # checked first: a stranger learns nothing else
        if not user["email_verified"]:
            raise OrgError("email_unverified", "Verify your email address first.")
        if inv["state"] in ("accepted", "revoked", "expired"):
            raise OrgError({"accepted": "used"}.get(inv["state"], inv["state"]), "This invitation can no longer be used.")
        if inv["expires_at"] <= datetime.now(timezone.utc):
            conn.execute("UPDATE org_invitations SET state = 'expired', decided_at = ? WHERE id = ? AND state = 'issued'", (datetime.now(timezone.utc), invitation_id))
            outcome = OrgError("expired", "This invitation has expired.")
        elif user["status"] not in ("pending", "approved", "member_only"):
            raise OrgError("not_allowed", "This account cannot join an organization.")
        else:
            row = _org_row(conn, inv["workspace_id"], lock=True)
            _org_open(row)
            if row["created_by"] == user_id or conn.execute(
                    "SELECT 1 FROM memberships m JOIN workspaces w ON w.id = m.workspace_id WHERE m.user_id = ? AND m.state = 'active' "
                    "AND m.role <> 'owner' AND w.kind = 'org' AND w.state <> 'closed'", (user_id,)).fetchone():
                raise OrgError("already_member", "You are already in an organization. You can be in one at a time.")
            if user["status"] == "pending":
                # An approved person can unlock only a few unapproved accounts, ever (counted per inviter, not per organization, so
                # deleting and re-creating the organization does not reset it).
                conn.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (ORG_USER_LOCK_NS, "unlock:" + inv["invited_by"]))
                if conn.execute("SELECT COUNT(*) FROM events WHERE type = 'account.member_only' AND json_extract(detail, '$.unlocked_by') = ?",
                                (inv["invited_by"],)).fetchone()[0] >= ORG_UNLOCKS_PER_INVITER:
                    raise OrgError("unlock_limit", "This organization's owner has reached the limit of new accounts they can bring in. Citely must approve this account first.")
                _transition_account_in(conn, user_id, "accept_invitation", actor={"id": user_id, "email": None},
                                       detail={"org": inv["workspace_id"], "unlocked_by": inv["invited_by"]})
            now = _now()
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state, invited_at, joined_at) VALUES (?, ?, ?, 'active', ?, ?) "
                         "ON CONFLICT (workspace_id, user_id) DO UPDATE SET role = EXCLUDED.role, state = 'active', joined_at = EXCLUDED.joined_at, removed_at = NULL",
                         (inv["workspace_id"], user_id, ORG_ROLES[inv["role"]], now, now))
            conn.execute("UPDATE org_invitations SET state = 'accepted', decided_at = ?, decided_by = ? WHERE id = ?", (datetime.now(timezone.utc), user_id, invitation_id))
            _record_event_in(conn, "org.invitation_accepted", user_id=user_id, detail={"org": inv["workspace_id"], "invitation": invitation_id, "role": inv["role"]})
            outcome = inv["workspace_id"]
    if isinstance(outcome, OrgError):
        raise outcome                       # raised after the commit, so the stored move to 'expired' is kept
    return outcome


def revoke_invitation(org_id: str, invitation_id: str, *, actor: str) -> bool:
    with _connect() as conn:
        _service_in(conn)
        moved = conn.execute("UPDATE org_invitations SET state = 'revoked', decided_at = ?, decided_by = ? WHERE id = ? AND workspace_id = ? AND state = 'issued'",
                             (datetime.now(timezone.utc), actor, invitation_id, org_id)).rowcount == 1
        if moved:
            _record_event_in(conn, "org.invitation_revoked", user_id=actor, detail={"org": org_id, "invitation": invitation_id})
    return moved


def decline_invitation(user_id: str, invitation_id: str) -> bool:
    """The invited person says no. Only the person it was made out to; True when it moved."""
    with _connect() as conn:
        _service_in(conn)
        moved = conn.execute("UPDATE org_invitations SET state = 'revoked', decided_at = ?, decided_by = ? WHERE id = ? AND state = 'issued' "
                             "AND EXISTS (SELECT 1 FROM users u WHERE u.id = ? AND u.email_verified = 1 AND u.email_canonical = org_invitations.email_canonical)",
                             (datetime.now(timezone.utc), user_id, invitation_id, user_id)).rowcount == 1
        if moved:
            _record_event_in(conn, "org.invitation_declined", user_id=user_id, detail={"invitation": invitation_id})
    return moved


def resend_invitation(org_id: str, invitation_id: str, *, actor: str) -> bool:
    """Refreshes a live invitation's expiry (the route sends the email again). At most INVITATION_RESENDS_PER_HOUR an hour per
    organization. False when it is no longer issued."""
    with _connect() as conn:
        _service_in(conn)
        _org_row(conn, org_id, lock=True)
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        sent = conn.execute("SELECT COUNT(*) FROM events WHERE type = 'org.invitation_resent' AND at >= ? AND json_extract(detail, '$.org') = ?",
                            (since, org_id)).fetchone()[0]
        if sent >= INVITATION_RESENDS_PER_HOUR:
            raise OrgError("too_many", "Invitations were sent again too often. Try again later.")
        now = datetime.now(timezone.utc)
        moved = conn.execute("UPDATE org_invitations SET expires_at = ? WHERE id = ? AND workspace_id = ? AND state = 'issued' AND expires_at > ?",
                             (now + timedelta(days=INVITATION_DAYS), invitation_id, org_id, now)).rowcount == 1
        if moved:
            _record_event_in(conn, "org.invitation_resent", user_id=actor, detail={"org": org_id, "invitation": invitation_id})
    return moved


def org_invitations(org_id: str) -> list[dict]:
    """The live invitations of an organization (the owner's list)."""
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute("SELECT id, email, role, created_at, expires_at FROM org_invitations WHERE workspace_id = ? AND state = 'issued' "
                            "AND expires_at > ? ORDER BY created_at", (org_id, datetime.now(timezone.utc))).fetchall()
    return [dict(r) for r in rows]


def my_invitations(user_id: str) -> list[dict]:
    """The live invitations made out to this person's verified email: what the organization is called, who invited them, the role,
    the expiry. Nothing else about the organization."""
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute(
            "SELECT i.id, w.name AS org_name, w.org_icon, u.email AS invited_by, u.display_name AS invited_by_name, i.role, i.expires_at FROM org_invitations i "
            "JOIN workspaces w ON w.id = i.workspace_id AND w.state = 'active' JOIN users me ON me.id = ? "
            "LEFT JOIN users u ON u.id = i.invited_by "
            "WHERE i.email_canonical = me.email_canonical AND me.email_verified = 1 AND i.state = 'issued' AND i.expires_at > ? "
            "ORDER BY i.created_at", (user_id, datetime.now(timezone.utc))).fetchall()
    return [{**{k: v for k, v in dict(r).items() if k != "org_icon"}, "icon": _icon_of(r["org_icon"])} for r in rows]


def record_document_view(document_id: str, user_id: str) -> None:
    """The person opened this file: only for an organization's file and a member of that organization, and a burst writes once (the
    row moves forward at most once a minute)."""
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        _service_in(conn)
        scope = conn.execute(
            "SELECT d.tenant_id FROM documents d JOIN workspaces w ON w.id = d.tenant_id AND w.kind = 'org' AND w.state = 'active' "
            "JOIN memberships m ON m.workspace_id = w.id AND m.user_id = ? AND m.state = 'active' "
            "WHERE d.id = ? AND d.status = 'ready' FOR UPDATE OF w",
            (user_id, document_id),
        ).fetchone()
        if scope is None:
            return
        _stamp_org_activity_in(conn, scope["tenant_id"], now.timestamp())
        conn.execute("INSERT INTO document_views (workspace_id, document_id, user_id, viewed_at) "
                     "SELECT d.tenant_id, d.id, ?, ? FROM documents d JOIN workspaces w ON w.id = d.tenant_id AND w.kind = 'org' "
                     "JOIN memberships m ON m.workspace_id = d.tenant_id AND m.user_id = ? AND m.state = 'active' WHERE d.id = ? "
                     "ON CONFLICT (document_id, user_id) DO UPDATE SET viewed_at = EXCLUDED.viewed_at "
                     "WHERE document_views.viewed_at < EXCLUDED.viewed_at - interval '60 seconds'", (user_id, now, user_id, document_id))


def org_library(org_id: str, *, with_activity: bool = False) -> list[dict]:
    """The files of an organization's library, newest first, each with who uploaded it ({"id", "email", "name", "former", "avatar"}; a deleted
    uploader is {"id": None, "email": None, "former": True}). With `with_activity` (the owner's view only) also when it was last
    opened and by whom. The caller has already been authorized for this workspace."""
    with _connect() as conn:
        _service_in(conn)
        _org_row(conn, org_id)
        rows = conn.execute(
            "SELECT d.id, d.filename, d.ingested_at, d.pages, d.owner_id, d.uploader_label, u.email AS uploader_email, u.display_name AS uploader_name, "
            "up.value AS uploader_profile, "
            "lv.viewed_at AS last_viewed_at, lu.email AS last_viewer, lu.display_name AS last_viewer_name FROM documents d LEFT JOIN users u ON u.id = d.owner_id "
            "LEFT JOIN person_profile up ON up.owner_id = d.owner_id "
            "LEFT JOIN LATERAL (SELECT v.user_id, v.viewed_at FROM document_views v WHERE v.document_id = d.id ORDER BY v.viewed_at DESC LIMIT 1) lv ON true "
            "LEFT JOIN users lu ON lu.id = lv.user_id WHERE d.tenant_id = ? AND d.status = 'ready' ORDER BY d.ingested_at DESC", (org_id,)).fetchall()
    out = []
    for r in rows:
        former = r["uploader_label"] is not None
        item = {"id": r["id"], "filename": r["filename"], "ingested_at": r["ingested_at"], "pages": r["pages"],
                "uploaded_by": {"id": None, "email": None, "name": None, "former": True, "avatar": None} if former else
                {"id": r["owner_id"], "email": r["uploader_email"], "name": r["uploader_name"], "former": False, "avatar": _profile_avatar(r["uploader_profile"])}}
        if with_activity:
            item.update(last_viewed_at=r["last_viewed_at"], last_viewer=r["last_viewer"], last_viewer_name=r["last_viewer_name"])
        out.append(item)
    return out


def org_uploads_in_progress(org_id: str) -> list[dict]:
    """The organization's uploads still being read (queued or running, and not past the stale limit), oldest first, each with
    who started it, so every member sees a file another member is adding before it is ready. Upload jobs are private to their
    uploader under row-level security (APP/rls.py); this named read is the one exception, in service mode, and it returns only
    these fields of live jobs of this organization: never the result, the error, the retry key or anything of another workspace.
    The caller has already been authorized for this workspace (list_documents)."""
    from APP.ops.jobs import JOB_STALE_SECONDS          # the same limit after which a job is failed when it is next read
    with _connect() as conn:
        _service_in(conn)
        _org_row(conn, org_id)
        rows = conn.execute(
            "SELECT j.id, j.filename, j.status, j.created_at, j.owner_id, u.email AS uploader_email, u.display_name AS uploader_name, p.value AS uploader_profile "
            "FROM ingest_jobs j LEFT JOIN users u ON u.id = j.owner_id LEFT JOIN person_profile p ON p.owner_id = j.owner_id WHERE j.tenant_id = ? AND j.status IN ('queued', 'running') "
            "AND j.updated_at >= ? ORDER BY j.created_at, j.id", (org_id, time.time() - JOB_STALE_SECONDS)).fetchall()
    return [{"id": r["id"], "filename": r["filename"], "status": r["status"],
             "started_at": datetime.fromtimestamp(r["created_at"], timezone.utc).isoformat(),
             "uploaded_by": {"id": r["owner_id"], "email": r["uploader_email"], "name": r["uploader_name"],
                             "avatar": _profile_avatar(r["uploader_profile"])}} for r in rows]


ORG_PURGE_AFTER_MINUTES = 60
ORG_PURGE_LOCK_NS = 0x4F53
_ORG_TENANT_TABLES = ("org_message_reactions", "org_note_revisions", "org_highlights", "org_messages", "annotations", "chat_turns", "answer_cache", "notes", "user_state", "storage_reservations", "storage_ledger",
                      "evidence_files", "extraction_cache", "extraction_charges", "ingest_jobs", "question_requests")


def orgs_due_for_purge(limit: int = 3) -> list[str]:
    """Closed organizations whose hour has passed, oldest first. Found by age, never by a sweep of "everything closed" at startup."""
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute("SELECT id FROM workspaces WHERE kind = 'org' AND state = 'closed' AND state_changed_at < ? ORDER BY state_changed_at LIMIT ?",
                            (datetime.now(timezone.utc) - timedelta(minutes=ORG_PURGE_AFTER_MINUTES), limit)).fetchall()
    return [r["id"] for r in rows]


def purge_org(org_id: str, remove_document) -> bool:
    """Removes a closed organization and everything in it, keeping the spend history (ledger rows have no foreign key). First
    `remove_document(document_id)` for each file (the caller's idempotent removal of its vectors and files, outside this database;
    if it raises nothing has been deleted and the job runs again), then every row of the organization in ONE transaction under an
    advisory lock, so two purges do the work once. True when this call purged it; False when it was already gone or another purge
    is running. OrgError("not_closed") for an organization that is still open."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT state FROM workspaces WHERE id = ? AND kind = 'org'", (org_id,)).fetchone()
        if row is None:
            return False
        if row["state"] != "closed":
            raise OrgError("not_closed", "Only a deleted organization is purged.")
        if conn.execute("SELECT 1 FROM org_exports WHERE org_id = ? AND status IN ('queued', 'running') AND created_at > ?",
                        (org_id, time.time() - ORG_EXPORT_TIMEOUT)).fetchone():
            return False
        doc_ids = [r["id"] for r in conn.execute("SELECT id FROM documents WHERE tenant_id = ?", (org_id,)).fetchall()]
    for doc_id in doc_ids:
        remove_document(doc_id)
    with _connect() as conn:
        _service_in(conn)
        # Lock order, as everywhere: the organization's row first (accept_invitation and close take it first too), so the purge
        # cannot deadlock with them; then the once-only lock.
        row = conn.execute("SELECT state FROM workspaces WHERE id = ? AND kind = 'org' FOR UPDATE", (org_id,)).fetchone()
        if row is None or row["state"] != "closed":
            return False
        if not conn.execute("SELECT pg_try_advisory_xact_lock(?, hashtext(?))", (ORG_PURGE_LOCK_NS, org_id)).fetchone()[0]:
            return False
        conn.execute("DELETE FROM note_revisions WHERE note_id IN (SELECT id FROM notes WHERE tenant_id = ?)", (org_id,))
        for table in _PERSONAL_CATALOG_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (org_id,))
        for table in _ORG_TENANT_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (org_id,))
        conn.execute("DELETE FROM document_views WHERE workspace_id = ?", (org_id,))
        conn.execute("DELETE FROM documents WHERE tenant_id = ?", (org_id,))
        conn.execute("DELETE FROM org_invitations WHERE workspace_id = ?", (org_id,))
        conn.execute("DELETE FROM memberships WHERE workspace_id = ?", (org_id,))
        _delete_plan_rows(conn, org_id)
        conn.execute("DELETE FROM workspaces WHERE id = ?", (org_id,))
        _record_event_in(conn, "org.purged", detail={"org": org_id, "documents": len(doc_ids)})
    return True


def purge_owned_orgs(user_id: str, remove_document, *, actor: str, before_purge=None) -> int:
    """Before an account that owns an organization is deleted: closes each one it owns (if still open) and purges it at once,
    ignoring the hour. Returns how many were purged."""
    with _connect() as conn:
        _service_in(conn)
        owned = [r["id"] for r in conn.execute("SELECT id FROM workspaces WHERE kind = 'org' AND created_by = ?", (user_id,)).fetchall()]
    for org_id in owned:
        transition_org(org_id, "close", actor=actor, reason="the owner's account is being deleted")
    if before_purge is not None:
        before_purge(user_id)
    return sum(bool(purge_org(org_id, remove_document)) for org_id in owned)


ORG_QUIET_SECONDS = 72 * 3600
ORG_WARNING_SECONDS = 24 * 3600
ORG_ACTIVITY_MIN_INTERVAL = 300
ORG_WARNING_DELAYS = (300, 1800, 4800, 14400, 300)


def _stamp_org_activity_in(conn, org_id: str, now: float, *, force: bool = False) -> None:
    conn.execute(
        "UPDATE workspaces w SET org_last_activity_at = GREATEST(w.org_last_activity_at, ?) "
        "WHERE w.id = ? AND w.kind = 'org' AND w.state = 'active' AND (? OR w.org_last_activity_at <= ? "
        "OR EXISTS (SELECT 1 FROM org_warning_outbox q WHERE q.org_id = w.id AND q.cycle = w.org_last_activity_at))",
        (now, org_id, force, now - ORG_ACTIVITY_MIN_INTERVAL),
    )


def org_touch_upload(org_id: str, actor: str) -> None:
    with _connect() as conn:
        _service_in(conn)
        if conn.execute(
            "SELECT 1 FROM workspaces w JOIN memberships m ON m.workspace_id = w.id AND m.user_id = ? AND m.state = 'active' "
            "WHERE w.id = ? AND w.kind = 'org' AND w.state = 'active' FOR UPDATE OF w",
            (actor, org_id),
        ).fetchone():
            _stamp_org_activity_in(conn, org_id, time.time())


def org_keep(org_id: str, actor: str) -> None:
    with _connect() as conn:
        _service_in(conn)
        org = _org_row(conn, org_id, lock=True)
        if org["state"] != "active" or org["created_by"] != actor:
            raise OrgError("not_found", "Not found")
        _stamp_org_activity_in(conn, org_id, time.time(), force=True)
        _record_event_in(conn, "org.kept", user_id=actor, detail={"org": org_id})


def _org_warning_in(conn, org_id: str):
    return conn.execute(
        "SELECT o.* FROM workspaces w JOIN org_warning_outbox o ON o.org_id = w.id AND o.cycle = w.org_last_activity_at "
        "WHERE w.id = ? AND w.kind = 'org' AND w.state = 'active'",
        (org_id,),
    ).fetchone()


def _org_expiry_due_in(conn, org_id: str, now: float) -> bool:
    warning = _org_warning_in(conn, org_id)
    if not warning or warning["accepted_at"] is None or warning["accepted_at"] + ORG_WARNING_SECONDS > now:
        return False
    return not conn.execute(
        "SELECT 1 FROM org_exports WHERE org_id = ? AND status IN ('queued', 'running') AND created_at > ?",
        (org_id, now - ORG_EXPORT_TIMEOUT),
    ).fetchone()


def org_expire_if_due(org_id: str, now: float) -> bool:
    return transition_org(org_id, "close", actor="system", reason="inactivity", if_due_at=now)


def org_inactivity_notice(org_id: str, now: float) -> dict | None:
    """What the interface shows: present only after the provider confirmed the warning for the current cycle and before its deadline.
    Member activity or the owner's Keep starts a new cycle, so the notice then disappears by itself (nothing is stored for it)."""
    with _connect() as conn:
        _service_in(conn)
        warning = _org_warning_in(conn, org_id)
    if not warning or warning["accepted_at"] is None:
        return None
    deadline = warning["accepted_at"] + ORG_WARNING_SECONDS
    return {"deadline": deadline} if now < deadline else None


def org_warning_candidates(now: float, limit: int = 16) -> list[dict]:
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute(
            "SELECT w.id, o.accepted_at FROM workspaces w LEFT JOIN org_warning_outbox o "
            "ON o.org_id = w.id AND o.cycle = w.org_last_activity_at "
            "WHERE w.kind = 'org' AND w.state = 'active' AND ((o.accepted_at <= ?) OR "
            "(w.org_last_activity_at <= ? AND (o.org_id IS NULL OR "
            "(o.accepted_at IS NULL AND o.failed_at IS NULL AND o.next_at <= ?) OR o.failed_at <= ?))) "
            "ORDER BY COALESCE(o.next_at, w.org_last_activity_at) LIMIT ?",
            (now - ORG_WARNING_SECONDS, now - ORG_QUIET_SECONDS, now, now - ORG_QUIET_SECONDS, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def org_claim_warning(org_id: str, now: float) -> dict | None:
    with _connect() as conn:
        _service_in(conn)
        org = _org_row(conn, org_id, lock=True)
        if org["state"] != "active" or org["org_last_activity_at"] > now - ORG_QUIET_SECONDS:
            return None
        warning = _org_warning_in(conn, org_id)
        if warning and warning["failed_at"] is not None:
            if warning["failed_at"] > now - ORG_QUIET_SECONDS:
                return None
            # The failure is a quiet-period boundary, not member activity. Re-key the next warning to it.
            _stamp_org_activity_in(conn, org_id, warning["failed_at"], force=True)
            warning = None
            org = _org_row(conn, org_id)
        cycle = org["org_last_activity_at"]
        if warning is None:
            conn.execute("INSERT INTO org_warning_outbox (org_id, cycle, next_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                         (org_id, cycle, now))
            warning = _org_warning_in(conn, org_id)
        if warning["accepted_at"] is not None or warning["next_at"] > now:
            return None
        if warning["attempts"] == len(ORG_WARNING_DELAYS):
            conn.execute("UPDATE org_warning_outbox SET failed_at = ? WHERE org_id = ? AND cycle = ?", (now, org_id, cycle))
            return {"org_id": org_id, "failed": True}
        delay = ORG_WARNING_DELAYS[warning["attempts"]]
        attempt = warning["attempts"] + 1
        conn.execute("UPDATE org_warning_outbox SET attempts = ?, next_at = ? WHERE org_id = ? AND cycle = ?",
                     (attempt, now + delay + random.uniform(0, min(60, delay / 5)), org_id, cycle))
        owner = conn.execute("SELECT email FROM users WHERE id = ? AND email_verified = 1", (org["created_by"],)).fetchone()
        return {"org_id": org_id, "org_name": org["name"], "cycle": cycle, "attempt": attempt,
                "recipient": owner["email"] if owner else None}


def org_record_warning(org_id: str, cycle: float, attempt: int, outcome: str, now: float) -> bool:
    with _connect() as conn:
        _service_in(conn)
        try:
            _org_row(conn, org_id, lock=True)
        except OrgError:
            return False
        warning = _org_warning_in(conn, org_id)
        if not warning or warning["cycle"] != cycle or not 0 < attempt <= warning["attempts"] or warning["failed_at"] is not None:
            return False
        if outcome == "accepted":
            conn.execute("UPDATE org_warning_outbox SET accepted_at = GREATEST(accepted_at, ?) WHERE org_id = ? AND cycle = ?",
                         (now, org_id, cycle))
        elif warning["accepted_at"] is None and attempt == warning["attempts"]:
            if outcome == "capped":
                conn.execute("UPDATE org_warning_outbox SET attempts = attempts - 1, next_at = ? WHERE org_id = ? AND cycle = ?",
                             (now + 300, org_id, cycle))
            elif outcome == "definitive":
                conn.execute("UPDATE org_warning_outbox SET failed_at = ? WHERE org_id = ? AND cycle = ?", (now, org_id, cycle))
                return True
    return False


ORG_EXPORT_TIMEOUT = 300
ORG_EXPORT_RETENTION = 7 * 86400
ORG_EXPORT_CAP_BYTES = 300 * 1024 * 1024


def org_create_export(org_id: str, actor: str, client_id: str) -> tuple[dict, bool]:
    from APP.ops import jobs

    now = time.time()
    with _connect() as conn:
        _service_in(conn)
        org = _org_row(conn, org_id, lock=True)
        if org["state"] != "active" or org["created_by"] != actor or not conn.execute(
            "SELECT 1 FROM memberships WHERE workspace_id = ? AND user_id = ? AND role = 'owner' AND state = 'active' FOR KEY SHARE",
            (org_id, actor),
        ).fetchone():
            raise OrgError("not_found", "Not found")
        existing = conn.execute("SELECT * FROM org_exports WHERE org_id = ? AND owner_id = ? AND client_id = ?",
                                (org_id, actor, client_id)).fetchone()
        if existing:
            return dict(existing), False
        active = conn.execute("SELECT id, created_at FROM org_exports WHERE org_id = ? AND status IN ('queued', 'running')",
                              (org_id,)).fetchone()
        if active and active["created_at"] > now - ORG_EXPORT_TIMEOUT:
            raise OrgError("export_active", "An export is already being prepared.")
        if active:
            jobs.move_in(conn, "org_exports", active["id"], jobs.FAILED, error="The export timed out.")
        if conn.execute("SELECT COUNT(*) FROM org_exports WHERE org_id = ? AND created_at > ?", (org_id, now - 86400)).fetchone()[0] >= 3:
            raise OrgError("too_many", "You can request up to three organization exports per day.")
        warning = _org_warning_in(conn, org_id)
        if warning and warning["accepted_at"] is not None and warning["accepted_at"] + ORG_WARNING_SECONDS <= now:
            raise OrgError("export_active", "The inactivity deadline has passed for this organization.")
        row = conn.execute(
            "INSERT INTO org_exports (id, org_id, owner_id, org_name, client_id, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'queued', ?, ?) RETURNING *",
            (_new_id(), org_id, actor, org["name"], client_id, now, now),
        ).fetchone()
    return dict(row), True


def org_export_rows(actor: str, export_id: str | None = None) -> list[dict]:
    with as_personal(actor), _connect() as conn:
        if export_id is None:
            rows = conn.execute("SELECT * FROM org_exports WHERE owner_id = ? ORDER BY created_at DESC LIMIT 100", (actor,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM org_exports WHERE owner_id = ? AND id = ?", (actor, export_id)).fetchall()
    return [dict(row) for row in rows]


def org_export_move(export: dict, status: str, *, result=None, error=None, install=None) -> bool:
    from APP.ops import jobs

    with _connect() as conn:
        _service_in(conn)
        try:
            _org_row(conn, export["org_id"], lock=True)
        except OrgError:
            return False
        if time.time() >= export["created_at"] + ORG_EXPORT_TIMEOUT and status != jobs.FAILED:
            jobs.move_in(conn, "org_exports", export["id"], jobs.FAILED, error="The export timed out.")
            return False
        moved = jobs.move_in(conn, "org_exports", export["id"], status, result=result, error=error)
        if moved and install is not None:
            install()
        return moved


def org_exports_cancel(user_id: str) -> list[str]:
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute("DELETE FROM org_exports WHERE owner_id = ? RETURNING id", (user_id,)).fetchall()
    return [r["id"] for r in rows]


def org_exports_due(limit: int = 16) -> tuple[list[dict], list[str]]:
    from APP.ops import jobs

    now = time.time()
    with _connect() as conn:
        _service_in(conn)
        stale = conn.execute(
            "SELECT id FROM org_exports WHERE status = 'running' AND created_at <= ? LIMIT ?",
            (now - ORG_EXPORT_TIMEOUT, limit),
        ).fetchall()
        for row in stale:
            jobs.move_in(conn, "org_exports", row["id"], jobs.FAILED, error="The export timed out.")
        rows = conn.execute("SELECT * FROM org_exports WHERE status = 'queued' ORDER BY created_at LIMIT ?", (limit,)).fetchall()
        expired = conn.execute(
            "DELETE FROM org_exports WHERE id IN (SELECT id FROM org_exports WHERE status IN ('succeeded', 'failed') "
            "AND updated_at < ? ORDER BY updated_at LIMIT ?) RETURNING id",
            (now - ORG_EXPORT_RETENTION, limit),
        ).fetchall()
    return [dict(row) for row in rows], [r["id"] for r in stale + expired]


def org_export_data(org_id: str, actor: str) -> dict:
    with _connect() as conn:
        _service_in(conn)
        org = _org_row(conn, org_id, lock=True)
        if org["created_by"] != actor:
            raise OrgError("not_found", "Not found")
        docs = conn.execute(
            "SELECT id, filename, original_path, original_bytes FROM documents WHERE tenant_id = ? AND status = 'ready' ORDER BY id",
            (org_id,),
        ).fetchall()
        members = conn.execute(
            "SELECT u.display_name AS name, u.email, m.role, m.joined_at FROM memberships m JOIN users u ON u.id = m.user_id "
            "WHERE m.workspace_id = ? AND m.state = 'active' ORDER BY m.joined_at", (org_id,),
        ).fetchall()
        content = {}
        for table, key in (("org_messages", "chat"), ("org_note_revisions", "notes"), ("org_highlights", "highlights")):
            size = conn.execute(f"SELECT COALESCE(SUM(pg_column_size(t)), 0) FROM {table} t WHERE tenant_id = ?", (org_id,)).fetchone()[0]
            if size > ORG_EXPORT_CAP_BYTES // 2:
                raise OrgError("export_size", "The organization export exceeds its size allowance.")
            projection = {"org_messages": f"{_ORG_MESSAGES}, m.document_id", "org_note_revisions": _ORG_NOTE_VIEW.replace("n.", "m."),
                          "org_highlights": _HIGHLIGHT_VIEW.replace("h.", "m.")}[table]
            rows = conn.execute(f"SELECT {projection} FROM {table} m LEFT JOIN users u ON u.id = m.author_id WHERE m.tenant_id = ?",
                                (org_id,)).fetchall()
            content[key] = [dict(row) for row in rows]
    return {"documents": [dict(row) for row in docs], "members": [dict(row) for row in members], **content}


def org_name(org_id: str) -> str | None:
    """An organization's name, or None. Used for the invitation email."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT name FROM workspaces WHERE id = ? AND kind = 'org'", (org_id,)).fetchone()
    return row["name"] if row else None


DEFAULT_ORG_ICON = {"kind": "mono", "color": 0}


def _icon_of(text) -> dict:
    return json.loads(text) if text else dict(DEFAULT_ORG_ICON)


def org_logo_versions() -> dict[str, str]:
    """Which logo file each organization points to now (the sweep keeps these and removes older strays)."""
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute("SELECT id, org_icon FROM workspaces WHERE kind = 'org' AND org_icon <> ''").fetchall()
    return {row["id"]: icon["v"] for row in rows if (icon := _icon_of(row["org_icon"])).get("kind") == "photo"}


def org_icon(org_id: str) -> dict:
    with _connect() as conn:
        _service_in(conn)
        return _icon_of(_org_row(conn, org_id)["org_icon"])


def org_set_icon(org_id: str, actor: str, icon: dict) -> dict:
    """The ONE write of an organization's icon. Owner only, while the organization is open. Returns the icon it replaced, so the caller
    can delete a logo file that is no longer pointed to."""
    with _connect() as conn:
        _service_in(conn)
        row = _org_row(conn, org_id, lock=True)
        _org_open(row)
        if row["created_by"] != actor:
            raise OrgError("not_found", "Not found")
        previous = _icon_of(conn.execute("SELECT org_icon FROM workspaces WHERE id = ?", (org_id,)).fetchone()["org_icon"])
        conn.execute("UPDATE workspaces SET org_icon = ? WHERE id = ?", (json.dumps(icon, separators=(",", ":")), org_id))
        _record_event_in(conn, "org.icon_changed", user_id=actor, detail={"org": org_id, "kind": icon["kind"]})
    return previous


def invitation_logo_org(user_id: str, invitation_id: str) -> tuple[str, str] | None:
    """(organization, logo version) for a live invitation made out to this person, when its organization has a logo; else None."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute(
            "SELECT w.id, w.org_icon FROM org_invitations i JOIN workspaces w ON w.id = i.workspace_id AND w.state = 'active' "
            "JOIN users me ON me.id = ? WHERE i.id = ? AND i.email_canonical = me.email_canonical AND me.email_verified = 1 "
            "AND i.state = 'issued' AND i.expires_at > ?", (user_id, invitation_id, datetime.now(timezone.utc))).fetchone()
    icon = _icon_of(row["org_icon"]) if row else None
    return (row["id"], icon["v"]) if icon and icon.get("kind") == "photo" else None


def my_workspaces(user_id: str) -> list[dict]:
    """The organizations this person is an active member of (not closed), owner first: id, name, state, role. Their personal
    workspace is not a row, so it is not listed here."""
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute("SELECT w.id, w.name, w.state, w.org_icon, m.role FROM memberships m JOIN workspaces w ON w.id = m.workspace_id AND w.kind = 'org' "
                            "WHERE m.user_id = ? AND m.state = 'active' AND w.state <> 'closed' ORDER BY (m.role = 'owner') DESC, w.created_at",
                            (user_id,)).fetchall()
    return [{**{k: v for k, v in dict(r).items() if k != "org_icon"}, "icon": _icon_of(r["org_icon"])} for r in rows]


def org_members(org_id: str) -> list[dict]:
    """Everyone active in the organization: id, email, role and when they joined (the owner first). Members see each other by email."""
    with _connect() as conn:
        _service_in(conn)
        _org_row(conn, org_id)
        rows = conn.execute("SELECT u.id, u.email, u.display_name AS name, m.role, m.joined_at, p.value AS profile FROM memberships m JOIN users u ON u.id = m.user_id "
                            "LEFT JOIN person_profile p ON p.owner_id = u.id "
                            "WHERE m.workspace_id = ? AND m.state = 'active' ORDER BY (m.role = 'owner') DESC, m.joined_at", (org_id,)).fetchall()
    return [{**{k: r[k] for k in ("id", "email", "name", "role", "joined_at")}, "avatar": _profile_avatar(r["profile"])} for r in rows]


def _profile_avatar(profile: str | None) -> dict | None:
    """The avatar settings a person saved (#67, #78), checked again on the way out: anything the picker could not make is None (initials)."""
    from APP.accounts import avatars
    try:
        return avatars.clean_avatar(json.loads(profile).get("avatar")) if profile else None
    except (ValueError, AttributeError, avatars.AvatarError):
        return None


def _lock_org_document(conn, org_id: str, doc_id: str, actor: str) -> str:
    org = _org_row(conn, org_id, lock=True)
    member = conn.execute(
        "SELECT role FROM memberships WHERE workspace_id = ? AND user_id = ? AND state = 'active' FOR KEY SHARE",
        (org_id, actor),
    ).fetchone()
    if org["state"] != "active" or member is None or not conn.execute(
        "SELECT 1 FROM documents WHERE tenant_id = ? AND id = ? AND status = 'ready' FOR KEY SHARE", (org_id, doc_id)
    ).fetchone():
        raise OrgError("not_found", "Not found")
    return member["role"]


_ORG_NOTE_VIEW = (
    "n.id, n.document_id, n.author_id, n.revision, n.content, n.updated_at, "
    "CASE WHEN n.author_id IS NULL THEN 'Former member' ELSE u.display_name END AS author_name"
)
_ORG_NOTE_DOCUMENT = (
    "FROM documents d JOIN workspaces w ON w.id = d.tenant_id AND w.kind = 'org' AND w.state = 'active' "
    "JOIN memberships a ON a.workspace_id = w.id AND a.user_id = ? AND a.state = 'active' "
    "AND a.role IN ('owner', 'content_manager') "
)


def org_notes(org_id: str, doc_id: str, actor: str, note_id: str | None = None) -> list[dict]:
    if note_id is None:
        query = (
            f"SELECT DISTINCT ON (n.id) {_ORG_NOTE_VIEW} {_ORG_NOTE_DOCUMENT} "
            "LEFT JOIN org_note_revisions n ON n.document_id = d.id AND n.tenant_id = d.tenant_id "
            "LEFT JOIN users u ON u.id = n.author_id "
            "WHERE d.tenant_id = ? AND d.id = ? AND d.status = 'ready' ORDER BY n.id, n.revision DESC"
        )
        values = (actor, org_id, doc_id)
    else:
        query = (
            f"SELECT {_ORG_NOTE_VIEW} {_ORG_NOTE_DOCUMENT} "
            "JOIN org_note_revisions n ON n.document_id = d.id AND n.tenant_id = d.tenant_id "
            "LEFT JOIN users u ON u.id = n.author_id "
            "WHERE d.tenant_id = ? AND d.id = ? AND d.status = 'ready' AND n.id = ? ORDER BY n.revision"
        )
        values = (actor, org_id, doc_id, note_id)
    with as_tenant(org_id, actor), _connect() as conn:
        rows = conn.execute(query, values).fetchall()
    if not rows:
        raise OrgError("not_found", "Not found")
    return [dict(row) for row in rows if row["id"] is not None]


def org_save_note(org_id: str, doc_id: str, actor: str, content: str, expected: int) -> tuple[dict | None, str]:
    with _connect() as conn:
        _service_in(conn)
        if _lock_org_document(conn, org_id, doc_id, actor) not in {"owner", "content_manager"}:
            raise OrgError("not_found", "Not found")
        query = (f"SELECT {_ORG_NOTE_VIEW} FROM org_note_revisions n LEFT JOIN users u ON u.id = n.author_id "
                 "WHERE n.tenant_id = ? AND n.document_id = ? AND n.author_id = ? ORDER BY n.revision DESC LIMIT 1")
        values = (org_id, doc_id, actor)
        current = conn.execute(query, values).fetchone()
        revision = current["revision"] if current else 0
        if revision != expected:
            if current and revision == expected + 1 and current["content"] == content:
                return dict(current), "replayed"
            return dict(current) if current else None, "conflict"
        conn.execute("INSERT INTO org_note_revisions (id, tenant_id, document_id, author_id, revision, content) VALUES (?, ?, ?, ?, ?, ?)",
                     (current["id"] if current else _new_id(), *values, revision + 1, content))
        _stamp_org_activity_in(conn, org_id, time.time())
        return dict(conn.execute(query, values).fetchone()), "saved"


def org_delete_note(org_id: str, doc_id: str, note_id: str, actor: str) -> None:
    with _connect() as conn:
        _service_in(conn)
        if _lock_org_document(conn, org_id, doc_id, actor) != "owner":
            raise OrgError("not_found", "Not found")
        if not conn.execute("DELETE FROM org_note_revisions WHERE tenant_id = ? AND document_id = ? AND id = ?",
                            (org_id, doc_id, note_id)).rowcount:
            raise OrgError("not_found", "Not found")
        _record_event_in(conn, "org.note_deleted", user_id=actor, detail={"org": org_id, "note": note_id})


_HIGHLIGHT_VIEW = (
    "h.id, h.document_id, h.selection, h.author_id, h.created_at, "
    "CASE WHEN h.author_id IS NULL THEN 'Former member' ELSE u.display_name END AS author_name"
)


def _highlight(row) -> dict:
    data = dict(row)
    selection = data.pop("selection")
    return {**selection, **data}


def org_highlights(org_id: str, doc_id: str, actor: str) -> list[dict]:
    with as_tenant(org_id, actor), _connect() as conn:
        rows = conn.execute(
            f"SELECT {_HIGHLIGHT_VIEW} FROM documents d "
            "JOIN workspaces w ON w.id = d.tenant_id AND w.kind = 'org' AND w.state = 'active' "
            "JOIN memberships a ON a.workspace_id = w.id AND a.user_id = ? AND a.state = 'active' "
            "LEFT JOIN org_highlights h ON h.document_id = d.id AND h.tenant_id = d.tenant_id "
            "LEFT JOIN users u ON u.id = h.author_id "
            "WHERE d.tenant_id = ? AND d.id = ? AND d.status = 'ready' ORDER BY h.created_at, h.id",
            (actor, org_id, doc_id),
        ).fetchall()
    if not rows:
        raise OrgError("not_found", "Not found")
    return [_highlight(row) for row in rows if row["id"] is not None]


def org_add_highlight(org_id: str, doc_id: str, actor: str, client_id: str, selection: dict) -> tuple[dict, bool]:
    with _connect() as conn:
        _service_in(conn)
        _lock_org_document(conn, org_id, doc_id, actor)
        args = (org_id, doc_id, actor, client_id)
        query = (f"SELECT {_HIGHLIGHT_VIEW} FROM org_highlights h LEFT JOIN users u ON u.id = h.author_id "
                 "WHERE h.tenant_id = ? AND h.document_id = ? AND h.author_id = ? AND h.client_id = ?")
        original = conn.execute(query, args).fetchone()
        if original:
            if original["selection"] != selection:
                raise OrgError("id_reused", "This highlight ID was already used for a different selection.")
            return _highlight(original), False
        held = conn.execute(
            "SELECT COUNT(*) AS n FROM org_highlights WHERE tenant_id = ? AND document_id = ? AND author_id = ?",
            args[:3],
        ).fetchone()["n"]
        if held >= 200:
            raise OrgError("too_many", "Remove one of your existing highlights before adding another.")
        conn.execute(
            "INSERT INTO org_highlights (id, tenant_id, document_id, author_id, client_id, selection) "
            "VALUES (?, ?, ?, ?, ?, ?::jsonb)",
            (_new_id(), *args, json.dumps(selection)),
        )
        _stamp_org_activity_in(conn, org_id, time.time())
        return _highlight(conn.execute(query, args).fetchone()), True


def org_delete_highlight(org_id: str, highlight_id: str, actor: str) -> str:
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT document_id FROM org_highlights WHERE tenant_id = ? AND id = ?",
                           (org_id, highlight_id)).fetchone()
        if row is None:
            raise OrgError("not_found", "Not found")
        role = _lock_org_document(conn, org_id, row["document_id"], actor)
        removed = conn.execute(
            "DELETE FROM org_highlights WHERE tenant_id = ? AND id = ? AND (author_id = ? OR ? = 'owner') RETURNING document_id",
            (org_id, highlight_id, actor, role),
        ).fetchone()
        if removed is None:
            raise OrgError("not_found", "Not found")
        return removed["document_id"]


_ORG_MESSAGES = (
    "m.id, m.seq, m.body, m.author_id, m.client_message_id, m.created_at, m.reply_to, m.sources, m.cache_hit, m.error_code, "
    "CASE WHEN m.reply_to IS NULL THEN 'user' ELSE 'citely' END AS kind, "
    "CASE WHEN m.reply_to IS NOT NULL THEN 'Citely' WHEN m.author_id IS NULL THEN 'Former member' ELSE u.display_name END AS author_name, "
    "(SELECT asker.display_name FROM org_messages q JOIN users asker ON asker.id = q.author_id "
    "WHERE q.id = m.reply_to AND q.tenant_id = m.tenant_id AND q.document_id = m.document_id) AS greeting, "
    "(SELECT COALESCE(json_agg(json_build_object('emoji', r.emoji, 'user_id', r.user_id) ORDER BY r.created_at, r.user_id, r.emoji), '[]'::json) "
    "FROM org_message_reactions r WHERE r.message_id = m.id AND r.tenant_id = m.tenant_id) AS reactions, "
    # The message this one replies to, as it reads now: who wrote it and its first 160 characters (never an email address).
    "(SELECT json_build_object('id', q.id, 'kind', CASE WHEN q.reply_to IS NULL THEN 'user' ELSE 'citely' END, "
    "'author_name', CASE WHEN q.reply_to IS NOT NULL THEN 'Citely' WHEN q.author_id IS NULL THEN 'Former member' ELSE qa.display_name END, "
    "'excerpt', left(q.body, 160)) FROM org_messages q LEFT JOIN users qa ON qa.id = q.author_id "
    "WHERE q.id = m.quotes_message_id AND q.tenant_id = m.tenant_id AND q.document_id = m.document_id) AS quoted"
)


def org_chat_history(org_id: str, doc_id: str, actor: str, after: int | None, limit: int) -> dict:
    # A single snapshot gives both the page and its head. The latest page is read in reverse for an indexed scan.
    order = "DESC" if after is None else "ASC"
    with as_tenant(org_id, actor), _connect() as conn:
        rows = conn.execute(
            f"SELECT page.*, COALESCE(head.seq, 0) AS head FROM documents d "
            "JOIN workspaces w ON w.id = d.tenant_id AND w.kind = 'org' AND w.state = 'active' "
            "JOIN memberships a ON a.workspace_id = w.id AND a.user_id = ? AND a.state = 'active' "
            "AND a.role IN ('owner', 'content_manager') "
            "LEFT JOIN LATERAL (SELECT seq FROM org_messages WHERE tenant_id = d.tenant_id "
            "AND document_id = d.id ORDER BY seq DESC LIMIT 1) head ON true "
            f"LEFT JOIN LATERAL (SELECT {_ORG_MESSAGES} FROM org_messages m "
            "LEFT JOIN users u ON u.id = m.author_id WHERE m.tenant_id = d.tenant_id AND m.document_id = d.id "
            f"AND m.seq > ? ORDER BY m.seq {order} LIMIT ?) page ON true "
            f"WHERE d.tenant_id = ? AND d.id = ? AND d.status = 'ready' ORDER BY page.seq {order}",
            (actor, after or 0, limit + 1, org_id, doc_id),
        ).fetchall()
    if not rows:
        raise OrgError("not_found", "Not found")
    messages = [{k: v for k, v in dict(r).items() if k != "head"} for r in rows[:limit] if r["id"] is not None]
    if after is None:
        messages.reverse()
    return {"messages": messages, "head": rows[0]["head"], "has_more": after is not None and len(rows) > limit}


def org_post_message(org_id: str, doc_id: str, actor: str, client_id: str, body: str, quoted: str | None = None) -> tuple[dict, bool]:
    """Posts a message, once per client id. `quoted` makes it a reply to that earlier message of the same document's chat; an
    answer from Citely that failed cannot be quoted (it is rewritten when it is tried again). A retry must repeat the same text
    and the same quote."""
    with _connect() as conn:
        _service_in(conn)
        # The organization lock also serializes sequence allocation through commit.
        if _lock_org_document(conn, org_id, doc_id, actor) not in {"owner", "content_manager"}:
            raise OrgError("not_found", "Not found")
        select = (
            f"SELECT {_ORG_MESSAGES} FROM org_messages m LEFT JOIN users u ON u.id = m.author_id "
            "WHERE m.tenant_id = ? AND m.document_id = ? AND m.author_id = ? AND m.client_message_id = ?"
        )
        args = (org_id, doc_id, actor, client_id)
        original = conn.execute(select, args).fetchone()
        if original:
            stored = conn.execute("SELECT quotes_message_id FROM org_messages WHERE id = ?", (original["id"],)).fetchone()[0]
            if original["body"] != body or stored != quoted:
                raise OrgError("id_reused", "This message ID was already used for different text.")
            return dict(original), False
        if quoted is not None and not conn.execute(
                "SELECT 1 FROM org_messages WHERE tenant_id = ? AND document_id = ? AND id = ? AND error_code IS NULL",
                (org_id, doc_id, quoted)).fetchone():
            raise OrgError("not_found", "That message is no longer in this chat.")
        conn.execute(
            "INSERT INTO org_messages (id, tenant_id, document_id, author_id, client_message_id, body, quotes_message_id, seq) "
            "SELECT ?, ?, ?, ?, ?, ?, ?, COALESCE(MAX(seq), 0) + 1 FROM org_messages "
            "WHERE tenant_id = ? AND document_id = ?",
            (_new_id(), *args, body, quoted, org_id, doc_id),
        )
        _stamp_org_activity_in(conn, org_id, time.time())
        return dict(conn.execute(select, args).fetchone()), True


def org_question(org_id: str, doc_id: str, actor: str, message_id: str) -> dict:
    with as_tenant(org_id, actor), _connect() as conn:
        row = conn.execute(
            "SELECT q.body, r.id AS answer_id, r.error_code FROM org_messages q "
            "JOIN workspaces w ON w.id = q.tenant_id AND w.kind = 'org' AND w.state = 'active' "
            "LEFT JOIN org_messages r ON r.reply_to = q.id AND r.tenant_id = q.tenant_id AND r.document_id = q.document_id "
            "WHERE q.tenant_id = ? AND q.document_id = ? AND q.author_id = ? AND q.id = ? AND q.reply_to IS NULL",
            (org_id, doc_id, actor, message_id),
        ).fetchone()
    if row is None:
        raise OrgError("not_found", "Not found")
    return dict(row)


def org_earlier_questions(org_id: str, doc_id: str, actor: str, message_id: str, limit: int = 10) -> list[str]:
    """What this person wrote to Citely earlier in this file's chat and was answered (not a failed answer), oldest first: the
    questions a follow-up ("and the average for those?") may carry. Only their own messages, never another member's."""
    with as_tenant(org_id, actor), _connect() as conn:
        rows = conn.execute(
            "SELECT q.body FROM org_messages q WHERE q.tenant_id = ? AND q.document_id = ? AND q.author_id = ? AND q.reply_to IS NULL "
            "AND q.seq < (SELECT seq FROM org_messages WHERE tenant_id = ? AND document_id = ? AND id = ?) "
            "AND EXISTS (SELECT 1 FROM org_messages a WHERE a.reply_to = q.id AND a.tenant_id = q.tenant_id AND a.document_id = q.document_id "
            "AND a.error_code IS NULL) ORDER BY q.seq DESC LIMIT ?", (org_id, doc_id, actor, org_id, doc_id, message_id, limit)).fetchall()
    return [r["body"] for r in reversed(rows)]


def org_cached_reply(org_id: str, doc_id: str, actor: str, key: str) -> dict | None:
    with as_tenant(org_id, actor), _connect() as conn:
        row = conn.execute(
            "SELECT body, sources FROM org_messages WHERE tenant_id = ? AND document_id = ? AND cache_key = ? "
            "AND NOT cache_hit AND updated_at > CURRENT_TIMESTAMP - INTERVAL '24 hours' ORDER BY updated_at DESC LIMIT 1",
            (org_id, doc_id, key),
        ).fetchone()
    return dict(row) if row else None


def org_save_reply(org_id: str, doc_id: str, actor: str, question_id: str, body: str, sources: list,
                   cache_key: str | None, cache_hit: bool, error_code: str | None) -> dict:
    with _connect() as conn:
        _service_in(conn)
        if _lock_org_document(conn, org_id, doc_id, actor) not in {"owner", "content_manager"}:
            raise OrgError("not_found", "Not found")
        args = (org_id, doc_id, question_id)
        if not conn.execute("SELECT 1 FROM org_messages WHERE tenant_id = ? AND document_id = ? AND id = ? AND author_id = ? "
                            "AND reply_to IS NULL", (*args, actor)).fetchone():
            raise OrgError("not_found", "Not found")
        conn.execute(
            "INSERT INTO org_messages (id, tenant_id, document_id, reply_to, seq, body, sources, cache_key, cache_hit, error_code) "
            "SELECT ?, ?, ?, ?, COALESCE(MAX(seq), 0) + 1, ?, ?::jsonb, ?, ?, ? FROM org_messages "
            "WHERE tenant_id = ? AND document_id = ? "
            "ON CONFLICT (tenant_id, document_id, reply_to) DO UPDATE SET body = EXCLUDED.body, sources = EXCLUDED.sources, "
            "cache_key = EXCLUDED.cache_key, cache_hit = EXCLUDED.cache_hit, error_code = EXCLUDED.error_code, "
            "updated_at = CURRENT_TIMESTAMP WHERE org_messages.error_code IS NOT NULL",
            (_new_id(), *args, body, json.dumps(sources), cache_key, cache_hit, error_code, org_id, doc_id),
        )
        query = (f"SELECT {_ORG_MESSAGES} FROM org_messages m LEFT JOIN users u ON u.id = m.author_id "
                 "WHERE m.tenant_id = ? AND m.document_id = ? AND m.reply_to = ?")
        return dict(conn.execute(query, args).fetchone())


def _membership_end(org_id: str, user_id: str, event: str, actor: str) -> bool:
    with _connect() as conn:
        _service_in(conn)
        _org_row(conn, org_id, lock=True)
        mine = conn.execute("SELECT role, state FROM memberships WHERE workspace_id = ? AND user_id = ?", (org_id, user_id)).fetchone()
        if mine is None or mine["state"] != "active":
            return False
        if mine["role"] == "owner":
            raise OrgError("last_owner", "The owner cannot leave or be removed. Delete the organization instead.")
        conn.execute("UPDATE memberships SET state = 'removed', removed_at = ? WHERE workspace_id = ? AND user_id = ?", (_now(), org_id, user_id))
        conn.execute("DELETE FROM org_message_reactions WHERE tenant_id = ? AND user_id = ?", (org_id, user_id))   # #72: their reactions go with them
        for table in ("annotations", "user_state"):                      # #66: their kept citations and reference details
            conn.execute(f"DELETE FROM {table} WHERE tenant_id = ? AND owner_id = ?", (org_id, user_id))
        _record_event_in(conn, event, user_id=actor, detail={"org": org_id, "user": user_id})
    return True


def membership_leave(org_id: str, user_id: str) -> bool:
    return _membership_end(org_id, user_id, "org.member_left", user_id)


def membership_remove(org_id: str, user_id: str, *, actor: str) -> bool:
    return _membership_end(org_id, user_id, "org.member_removed", actor)


def membership_set_role(org_id: str, user_id: str, role, *, actor: str) -> bool:
    dbrole = ORG_ROLES.get(role) if isinstance(role, str) else None
    if dbrole is None:
        raise OrgError("bad_role", "The role must be editor or read-only.")
    with _connect() as conn:
        _service_in(conn)
        _org_row(conn, org_id, lock=True)
        mine = conn.execute("SELECT role, state FROM memberships WHERE workspace_id = ? AND user_id = ?", (org_id, user_id)).fetchone()
        if mine is None or mine["state"] != "active":
            raise OrgError("not_found")
        if mine["role"] == "owner":
            raise OrgError("last_owner", "The owner's role cannot be changed.")
        if mine["role"] == dbrole:
            return False
        conn.execute("UPDATE memberships SET role = ? WHERE workspace_id = ? AND user_id = ?", (dbrole, org_id, user_id))
        _record_event_in(conn, "org.member_role", user_id=actor, detail={"org": org_id, "user": user_id, "role": role})
    return True


# ---- reactions on chat messages (#72) ----
REACTIONS = ("thumbs_up", "heart", "party", "joy", "fire", "clap")


def org_message_react(org_id: str, doc_id: str, actor: str, message_id: str, emoji: str, on: bool) -> list[dict]:
    """Adds or removes one reaction; both are idempotent (the primary key). The organization lock and the role check are the
    ones a post uses. Returns the message's reactions, oldest first; not_found for a message that is not in this file."""
    with _connect() as conn:
        _service_in(conn)
        if _lock_org_document(conn, org_id, doc_id, actor) not in {"owner", "content_manager"}:
            raise OrgError("not_found", "Not found")
        if not conn.execute("SELECT 1 FROM org_messages WHERE id = ? AND tenant_id = ? AND document_id = ?", (message_id, org_id, doc_id)).fetchone():
            raise OrgError("not_found", "Not found")
        if on:
            conn.execute("INSERT INTO org_message_reactions (message_id, tenant_id, document_id, user_id, emoji) VALUES (?, ?, ?, ?, ?) "
                         "ON CONFLICT DO NOTHING", (message_id, org_id, doc_id, actor, emoji))
        else:
            conn.execute("DELETE FROM org_message_reactions WHERE message_id = ? AND tenant_id = ? AND document_id = ? AND user_id = ? AND emoji = ?",
                         (message_id, org_id, doc_id, actor, emoji))
        return [dict(r) for r in conn.execute("SELECT emoji, user_id FROM org_message_reactions WHERE message_id = ? AND tenant_id = ? "
                                              "ORDER BY created_at, user_id, emoji", (message_id, org_id)).fetchall()]


# ---- kept citations on the organization desk (#66): each member's own annotation rows, bound to the organization ----
ORG_KEPT = "org-kept"                      # their conversation_id: one list per member per organization


def org_keep_citations(org_id: str, doc_id: str, actor: str, message_id: str, numbers: list[int]) -> tuple[int, int]:
    """Keeps the numbered sources (1-based) of one of Citely's answers on this file, copied from the stored answer. Returns
    (added, already kept). not_found for anything that is not such an answer; bad_source for a number it does not have."""
    with _immediate() as conn:                         # one locked transaction: two clicks cannot keep the same passage twice
        _service_in(conn)
        if _lock_org_document(conn, org_id, doc_id, actor) not in {"owner", "content_manager"}:
            raise OrgError("not_found", "Not found")
        row = conn.execute("SELECT sources FROM org_messages WHERE id = ? AND tenant_id = ? AND document_id = ? AND reply_to IS NOT NULL",
                           (message_id, org_id, doc_id)).fetchone()
        if row is None:
            raise OrgError("not_found", "Not found")
        sources = row["sources"] if isinstance(row["sources"], list) else json.loads(row["sources"] or "[]")
        if any(n > len(sources) for n in numbers):
            raise OrgError("bad_source", "That answer has no such source.")
        held = {r["citation_id"] for r in conn.execute(
            "SELECT citation_id FROM annotations WHERE tenant_id = ? AND owner_id = ? AND conversation_id = ? AND document_id = ?",
            (org_id, actor, ORG_KEPT, doc_id)).fetchall()}
        total = conn.execute("SELECT COUNT(*) AS n FROM annotations WHERE tenant_id = ? AND owner_id = ?", (org_id, actor)).fetchone()["n"]
        added = already = 0
        for number in sorted(set(numbers)):
            source = sources[number - 1]
            citation = source.get("citation_id") or f"{message_id}:{number}"
            if citation in held:
                already += 1
                continue
            if total + added >= MAX_ANNOTATIONS_PER_CONVERSATION:
                raise OrgError("too_many_kept", "You have reached the limit of kept citations here. Delete some first.")
            start, end = source.get("page_char_start"), source.get("page_char_end")
            now = _now()
            conn.execute(
                "INSERT INTO annotations (id, owner_id, tenant_id, workspace_id, conversation_id, document_id, kind, citation_id, page_number,"
                " quote, page_char_start, page_char_end, extraction_version, anchor, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'citation', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_new_id(), actor, org_id, org_id, ORG_KEPT, doc_id, citation, int(source.get("page") or 1),
                 str(source.get("quote") or source.get("content") or "")[:20000],
                 start if isinstance(start, int) and isinstance(end, int) else None, end if isinstance(start, int) and isinstance(end, int) else None,
                 source.get("extraction_version") or "", json.dumps(source["anchor"]) if source.get("anchor") else None, now, now))
            held.add(citation)
            added += 1
    return added, already


def org_kept_citations(org_id: str, actor: str) -> list[Row]:
    with as_tenant(org_id, actor), _connect() as conn:
        return conn.execute(
            "SELECT a.* FROM annotations a JOIN documents d ON d.id = a.document_id AND d.tenant_id = a.tenant_id AND d.status = 'ready' "
            "WHERE a.tenant_id = ? AND a.owner_id = ? AND a.conversation_id = ? ORDER BY a.document_id, a.page_number, a.page_char_start, a.id LIMIT 1000",
            (org_id, actor, ORG_KEPT)).fetchall()


def org_drop_kept_citation(org_id: str, actor: str, annotation_id: str) -> bool:
    with as_tenant(org_id, actor), _connect() as conn:
        return conn.execute("DELETE FROM annotations WHERE id = ? AND tenant_id = ? AND owner_id = ? AND conversation_id = ?",
                            (annotation_id, org_id, actor, ORG_KEPT)).rowcount > 0


def record_denial(actor_id: str, resource_type: str, action: str, reason: str) -> bool:
    """Appends one refusal, on its own connection (so a rolled-back request cannot undo it), unless this actor already has
    DENIALS_PER_ACTOR_MINUTE in the last minute. True if written."""
    since = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with as_service(), _connect() as conn:
        written = conn.execute(
            "INSERT INTO denials (id, at, actor_id, resource_type, action, reason) "
            "SELECT ?, ?, ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM denials WHERE actor_id = ? AND at > ?) < ?",
            (_new_id(), _now(), actor_id, resource_type, action, reason, actor_id, since, DENIALS_PER_ACTOR_MINUTE),
        ).rowcount == 1
        alert = _alert_on_denial_burst(conn, actor_id) if written else None
    if alert:
        import structlog
        structlog.get_logger("security").warning("denial_burst", actor_id=actor_id, **alert)    # no workspace, resource or content
    return written


DENIAL_BURST_REFUSALS = 20            # this many refusals of one person ...
DENIAL_BURST_MINUTES = 5              # ... within this many minutes is a burst (someone guessing ids)
DENIAL_ALERT_QUIET_MINUTES = 60       # and one person is alerted at most this often


def _alert_on_denial_burst(conn, actor_id: str) -> dict | None:
    """Raises the alert if this person's refusals make a burst and they have not been alerted lately; returns what it recorded.
    The alert is an `events` row (the admin console's activity feed), and that row is its own state: one from the last quiet
    period means "already alerted", so there is no flag to drift. The lock makes two refusals of one person that arrive together
    take turns, so the second sees the first's alert."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("denial-burst:" + actor_id,))
    now = datetime.now(timezone.utc)
    refusals = conn.execute("SELECT COUNT(*) FROM denials WHERE actor_id = ? AND at > ?",
                            (actor_id, (now - timedelta(minutes=DENIAL_BURST_MINUTES)).isoformat())).fetchone()[0]
    if refusals < DENIAL_BURST_REFUSALS:
        return None
    if conn.execute("SELECT 1 FROM events WHERE type = 'security.denial_burst' AND user_id = ? AND at > ?",
                    (actor_id, (now - timedelta(minutes=DENIAL_ALERT_QUIET_MINUTES)).isoformat())).fetchone():
        return None
    user = conn.execute("SELECT email FROM users WHERE id = ?", (actor_id,)).fetchone()
    detail = {"refusals": refusals, "minutes": DENIAL_BURST_MINUTES}
    _record_event_in(conn, "security.denial_burst", user_id=actor_id, email=user["email"] if user else None, detail=detail)
    return detail


def _insert_user(conn, email: str, *, password_hash: str | None, email_verified: bool, status: str) -> str:
    """The ONE place a user row is inserted, with its personal workspace, in the caller's transaction (sign-up, sign-up link,
    Google, GitHub: all come here). Personal membership is derived (the workspace id is the user's id), so no membership row."""
    from APP.accounts.access_control import canonical_email, is_admin_email
    user_id = _new_id()
    conn.execute(
        "INSERT INTO users (id, email, email_verified, password_hash, created_at, email_canonical, status, status_changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, email, int(email_verified), password_hash, _now(), canonical_email(email), status, _now()),
    )
    _service_in(conn)
    conn.execute("INSERT INTO workspaces (id, kind, name, state, created_by, created_at) VALUES (?, 'personal', 'Personal', 'active', ?, ?)",
                 (user_id, user_id, _now()))          # its plan row (Free) is written by the workspaces trigger, in this transaction
    if is_admin_email(email):
        conn.execute("UPDATE workspace_plans SET plan_id = 'internal' WHERE workspace_id = ?", (user_id,))
    return user_id


def create_user(email: str, *, password_hash: str | None = None, email_verified: bool = False, status: str = "approved") -> str:
    with _connect() as conn:
        return _insert_user(conn, email, password_hash=password_hash, email_verified=email_verified, status=status)


def get_user_by_canonical_email(canonical: str) -> Row | None:
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE email_canonical = ? ORDER BY email_verified DESC, created_at LIMIT 1", (canonical,)
        ).fetchone()


# --------------------------------------------------------------------------- #
# Access approvals
# --------------------------------------------------------------------------- #

def approve_access(email: str, audit: dict | None = None) -> bool:
    """Records an approval; False if that inbox was already approved. With `audit` (an admin's approval) the event is written in the
    same transaction, when the approval or a pending request changed."""
    from APP.accounts.access_control import canonical_email, normalize_email
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO access_approvals (email_canonical, email, approved_at) VALUES (?, ?, ?)",
            (canonical_email(email), normalize_email(email), _now()),
        )
        requests = conn.execute("UPDATE demo_requests SET status = 'approved', decided_at = ? WHERE email_canonical = ? AND status = 'pending'",
                                (_now(), canonical_email(email))).rowcount
        if cursor.rowcount == 1 or requests:
            _audit_in(conn, audit)
        return cursor.rowcount == 1


def is_access_approved(email: str) -> bool:
    from APP.accounts.access_control import canonical_email
    with _connect() as conn:
        return conn.execute(
            "SELECT 1 FROM access_approvals WHERE email_canonical = ?", (canonical_email(email),)
        ).fetchone() is not None


# --------------------------------------------------------------------------- #
# Usage limits
# --------------------------------------------------------------------------- #

def embedding_budget_used(day: str) -> int:
    """Cloudflare embedding tokens counted for this UTC day."""
    with _connect() as conn:
        row = conn.execute("SELECT used FROM embedding_budget_daily WHERE day = ?", (day,)).fetchone()
    return row["used"] if row else 0


def embedding_budget_add(day: str, amount: int, *, cap: int) -> bool:
    """Adds amount to the day's embedding tokens, unless that would go over cap; returns whether it was added. A negative amount
    (a correction) is always applied, never below zero. One write transaction, so simultaneous callers can't overshoot together.
    The admin "reset today" does not touch this table (reset_daily_usage)."""
    with _immediate() as conn:
        row = conn.execute("SELECT used FROM embedding_budget_daily WHERE day = ?", (day,)).fetchone()
        if amount > 0 and (row["used"] if row else 0) + amount > cap:
            return False
        conn.execute("INSERT INTO embedding_budget_daily (day, used) VALUES (?, MAX(?, 0)) "
                     "ON CONFLICT(day) DO UPDATE SET used = MAX(embedding_budget_daily.used + ?, 0)", (day, amount, amount))
        return True


# A claim older than this is a request that died (crash, restart) and may be taken over; well past the
# longest answer. Answered rows are kept a day, long enough for any retry.
QUESTION_STALE_SECONDS = 600
QUESTION_RETENTION_SECONDS = 86400


def claim_question(owner_id: str, client_key: str, fingerprint: str) -> tuple[str, str | None]:
    """The one move into `asked`. Returns ("new", None) when this request owns the
    question now (no row, or a stale abandoned claim taken over), ("answered",
    response_json) when it was answered before, or ("busy", None) while another
    request is answering it, or ("other", None) when the id was used for a different question.
    One statement decides, so two requests can never both get "new"."""
    now = time.time()
    with _connect() as conn:
        conn.execute("DELETE FROM question_requests WHERE owner_id = ? AND updated_at < ?",
                     (owner_id, now - QUESTION_RETENTION_SECONDS))
        won = conn.execute(
            "INSERT INTO question_requests (owner_id, client_key, fingerprint, state, updated_at) VALUES (?, ?, ?, 'asked', ?) "
            "ON CONFLICT (owner_id, client_key) DO UPDATE SET updated_at = excluded.updated_at "
            "WHERE question_requests.state = 'asked' AND question_requests.updated_at < ? "
            "AND question_requests.fingerprint = excluded.fingerprint RETURNING state",
            (owner_id, client_key, fingerprint, now, now - QUESTION_STALE_SECONDS)).fetchone()
        if won is not None:
            return "new", None
        row = conn.execute("SELECT state, response, fingerprint FROM question_requests WHERE owner_id = ? AND client_key = ?",
                           (owner_id, client_key)).fetchone()
    if row is not None and row["fingerprint"] != fingerprint:
        return "other", None
    return ("answered", row["response"]) if row is not None and row["state"] == "answered" else ("busy", None)


def finish_question(owner_id: str, client_key: str, response_json: str) -> bool:
    """asked -> answered, keeping the response for retries."""
    with _connect() as conn:
        cur = conn.execute("UPDATE question_requests SET state = 'answered', response = ?, updated_at = ? "
                           "WHERE owner_id = ? AND client_key = ? AND state = 'asked'",
                           (response_json, time.time(), owner_id, client_key))
    return cur.rowcount == 1


def drop_question(owner_id: str, client_key: str) -> None:
    """Make a failed claim immediately retryable while keeping the question's fingerprint."""
    retryable_at = time.time() - QUESTION_STALE_SECONDS - 1
    with _connect() as conn:
        conn.execute("UPDATE question_requests SET updated_at = ? WHERE owner_id = ? AND client_key = ? AND state = 'asked'",
                     (retryable_at, owner_id, client_key))


def usage_counts(owner_id: str, day: str) -> dict:
    with _connect() as conn:
        mine = {r["kind"]: r["used"] for r in conn.execute("SELECT kind, used FROM usage_totals WHERE owner_id = ?", (owner_id,))}
        today = {r["kind"]: r["used"] for r in conn.execute("SELECT kind, used FROM usage_daily WHERE day = ?", (day,))}
        mine_today = {r["kind"]: r["used"] for r in conn.execute(
            "SELECT kind, used FROM usage_account_daily WHERE owner_id = ? AND day = ?", (owner_id, day))}
    return {"account": mine, "account_today": mine_today, "daily": today}


def get_setting(key: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def set_setting(key: str, value: dict, audit: dict | None = None) -> None:
    with _connect() as conn:
        conn.execute("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                     (key, json.dumps(value), _now()))
        _audit_in(conn, audit)


# --------------------------------------------------------------------------- #
# Privacy policy consent
# --------------------------------------------------------------------------- #

def has_accepted_privacy_policy(user: Row, current_version: str) -> bool:
    """Versioned, not a one-time flag: bumping `current_version` re-prompts
    everyone who agreed to an older version rather than grandfathering them in.
    """
    return user["privacy_policy_version"] == current_version


def record_privacy_policy_acceptance(user_id: str, version: str) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET privacy_policy_version = ?, privacy_policy_accepted_at = ? WHERE id = ?",
            (version, _now(), user_id),
        )
        _record_event_in(conn, "account.privacy_accepted", user_id=user_id, detail={"version": version})


def link_identity(user_id: str, provider: str, provider_user_id: str) -> None:
    """Idempotent: re-linking the same (provider, provider_user_id) is a no-op."""
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO auth_identities (id, user_id, provider, provider_user_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (provider, provider_user_id) DO NOTHING
            """,
            (_new_id(), user_id, provider, provider_user_id, _now()),
        )


def get_or_create_user_for_oauth(email: str, provider: str, provider_user_id: str, *, status: str = "approved", name=None) -> str:
    """Verified-email linking policy: an OAuth login whose verified email
    reaches the same inbox as an existing account ("+tag", Gmail dots, case)
    links to that account, with its status, instead of creating a second one.
    """
    from APP.accounts.access_control import canonical_email
    existing_by_identity = get_user_by_identity(provider, provider_user_id)
    if existing_by_identity is not None:
        with _connect() as conn:
            _seed_display_name(conn, existing_by_identity["id"], name)
        return existing_by_identity["id"]

    existing = get_user_by_canonical_email(canonical_email(email))
    if existing is None:
        try:
            existing = get_user_by_id(create_user(email, email_verified=True, status=status))
        except IntegrityError:      # another sign-in for this inbox created it first
            existing = get_user_by_canonical_email(canonical_email(email))
    link_identity(existing["id"], provider, provider_user_id)
    with _connect() as conn:
        _seed_display_name(conn, existing["id"], name)
    return existing["id"]


# --------------------------------------------------------------------------- #
# OTP codes
# --------------------------------------------------------------------------- #


def consume_otp(otp_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE otp_codes SET consumed_at = ? WHERE id = ?", (_now(), otp_id))


# --------------------------------------------------------------------------- #
# Password reset tokens
# --------------------------------------------------------------------------- #

def create_password_reset_token(user_id: str, token_hash: str, *, ttl_minutes: int = 10, audit: dict | None = None) -> None:
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)).isoformat()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO password_reset_tokens (id, user_id, token_hash, expires_at, consumed_at) VALUES (?, ?, ?, ?, NULL)",
            (_new_id(), user_id, token_hash, expires_at),
        )
        _audit_in(conn, audit)


def reset_token_is_live(user_id: str, token_hash: str) -> bool:
    """Whether this account has this reset token, unused and unexpired. Only a
    cheap early check: reset_password_with_token still consumes atomically."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM password_reset_tokens WHERE user_id = ? AND token_hash = ? AND consumed_at IS NULL AND expires_at > ?",
            (user_id, token_hash, _now()),
        ).fetchone()
    return row is not None


def reset_password_with_token(user_id: str, token_hash: str, new_password_hash: str, *,
                              email: str | None = None, country: str | None = None) -> bool:
    """Verifies + consumes a password-reset token and updates the account's
    password and token_version, all in one transaction.

    The hash match, single-use check, and expiry check are folded into ONE
    conditional UPDATE rather than a separate SELECT-then-validate step, so
    there is no window between "checked valid" and "consumed" for a second
    concurrent request (with the same or a different token for this account)
    to race through. If that UPDATE affects zero rows, nothing else in this
    function has written anything yet, so returning False here is safe.

    Every statement below runs inside the same `_connect()` block, which
    commits once on normal return and rolls back everything on any exception
    — so a failure partway through (e.g. the final UPDATE raising) leaves the
    token unconsumed and the password unchanged, rather than burning the
    token without completing the reset.
    """
    now = _now()
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE password_reset_tokens SET consumed_at = ?
            WHERE user_id = ? AND token_hash = ? AND consumed_at IS NULL AND expires_at > ?
            """,
            (now, user_id, token_hash, now),
        )
        if cur.rowcount == 0:
            return False

        # Invalidate every other outstanding token for this account — an old,
        # unclicked reset email must not still work after this one already did.
        conn.execute(
            "UPDATE password_reset_tokens SET consumed_at = ? WHERE user_id = ? AND consumed_at IS NULL",
            (now, user_id),
        )
        # A new password ends every session, trusted browser and sign-in code:
        # whoever had the old password may hold any of them.
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_password_hash, user_id))
        _end_sessions_in(conn, user_id)
        _record_event_in(conn, "auth.password_reset", user_id=user_id, email=email, country=country)
    return True


# --------------------------------------------------------------------------- #
# Documents
# --------------------------------------------------------------------------- #

def create_document(owner_id: str, filename: str, *, pages: int | None = None, status: str = "ready",
                    tenant_id: str | None = None) -> str:
    """`owner_id` is the creator; the document belongs to `tenant_id`, else the bound workspace, else the creator's own. Refused
    (OrgError "closed") at the write itself when that workspace is an organization that is not active: an upload that finishes
    after the organization was closed leaves nothing behind."""
    document_id = _new_id()
    tenant = tenant_id or _ws(owner_id)
    with _connect() as conn:
        inserted = conn.execute(
            "INSERT INTO documents (id, owner_id, tenant_id, filename, ingested_at, pages, chunks, indexed_chunks, status) "
            "SELECT ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM workspaces w WHERE w.id = ? AND w.kind = 'org' AND w.state <> 'active')",
            (document_id, owner_id, tenant, filename, _now(), pages, None, None, status, tenant),
        ).rowcount
    if inserted != 1:
        raise OrgError("closed", "This organization was deleted.")
    return document_id


def update_document_counts(document_id: str, *, chunks: int, indexed_chunks: int, embedded_tokens: int | None = None) -> None:
    """`embedded_tokens` (the billed tokens of the document's embeddings) is written only when given: None leaves it as it was."""
    with _connect() as conn:
        conn.execute(
            "UPDATE documents SET chunks = ?, indexed_chunks = ?, embedded_tokens = COALESCE(?, embedded_tokens) WHERE id = ?",
            (chunks, indexed_chunks, embedded_tokens, document_id),
        )


def _ready_document_holdings(conn: pg.Conn, workspace_id: str) -> tuple[int, int]:
    documents, pages = conn.execute(
        "SELECT COUNT(*), CAST(COALESCE(SUM(CASE WHEN embedded_tokens IS NULL THEN COALESCE(pages, 0) "
        "ELSE (CAST(embedded_tokens AS bigint) + 999) / 1000 END), 0) AS bigint) "
        "FROM documents WHERE tenant_id = ? AND status = 'ready'",
        (workspace_id,)).fetchone()
    return int(documents), int(pages)


def workspace_holdings(workspace_id: str) -> dict:
    """What a workspace holds against its limits: {"documents": finished documents plus uploads queued or running, "pages": the
    page-equivalents of its finished documents}. A document's page-equivalents are ceil(embedded_tokens / 1000), or its pages when
    it has no billed tokens (embedded before they were kept). A document still ingesting is not counted: its upload job is.
    A read in service mode, because upload jobs are private to the member who made them and the count must include every
    member's; the workspace is named in every statement and only two numbers come out."""
    with _connect() as conn:
        _service_in(conn)
        documents, pages = _ready_document_holdings(conn, workspace_id)
        live = conn.execute("SELECT COUNT(*) FROM ingest_jobs WHERE tenant_id = ? AND status IN ('queued', 'running')",
                            (workspace_id,)).fetchone()[0]
    return {"documents": documents + int(live), "pages": pages}


def lock_workspace_holdings(conn, workspace_id: str) -> None:
    """Serialises, for this transaction, everyone who adds to the workspace's holdings: the check (workspace_holdings, on its own
    connection, so it sees every committed job) and the insert of the new upload job are one step. The same lock the ledger takes
    for the workspace; this transaction makes no ledger call, so it never waits on itself."""
    _ledger_lock(conn, workspace_id)


def list_documents(owner_id: str, conn=None) -> list[Row]:
    # Only finished documents: a row mid-ingest has no index yet. With `conn`, inside that caller's transaction.
    sql, args = "SELECT * FROM documents WHERE tenant_id = ? AND status = 'ready' ORDER BY ingested_at DESC", (_ws(owner_id),)
    if conn is not None:
        return conn.execute(sql, args).fetchall()
    with _connect() as own:
        return own.execute(sql, args).fetchall()


# A document's category state. A document is todo until it is tagged, or until the classifiers answered but nothing fits
# (uncategorized), or until outages used up the attempts (failed). Only an admin retry (requeue_categorization) or a
# manual category moves a document out of uncategorized and failed; nothing retries them on its own, paid or not.
#
#   claim_category_attempt   todo, due        -> todo, attempt counted, leased (category_retry_at = now + lease)
#   record_category_result   todo             -> tagged | uncategorized | failed (attempts used up) | todo (backing off)
#   defer_category_attempt   todo, claimed    -> todo, the attempt given back, not due until a given time (the gateway refused it)
#   requeue_categorization   failed, uncategorized -> todo, attempts 0   (the admin's authorized retry)
CATEGORY_MAX_ATTEMPTS = 5          # classifier tries that failed for outage reasons before a document is "failed"
CATEGORY_BACKOFF_BASE = 60         # seconds after the first failed attempt; times 4 for each further one ...
CATEGORY_BACKOFF_CAP = 1800        # ... up to half an hour, each with 20 % jitter so documents do not retry in step
CATEGORY_LEASE_SECONDS = 600       # a claimed attempt that never reports back (a crash) is due again after this


def category_backoff_seconds(attempts: int) -> float:
    import random
    base = min(CATEGORY_BACKOFF_CAP, CATEGORY_BACKOFF_BASE * 4 ** max(0, attempts - 1))
    return base * random.uniform(0.8, 1.2)


def _later(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def claim_category_attempt(document_id: str, owner_id: str) -> bool:
    """The right to ask the classifiers about this document now: only for a todo document that is due, and only one
    caller wins. The attempt is counted here, so a worker that dies still used one; its lease ends after
    CATEGORY_LEASE_SECONDS and the document is due again."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE documents SET category_attempts = category_attempts + 1, category_retry_at = ?"
            " WHERE id = ? AND owner_id = ? AND status = 'ready' AND category_state = 'todo'"
            " AND (category_retry_at IS NULL OR category_retry_at <= ?)",
            (_later(CATEGORY_LEASE_SECONDS), document_id, owner_id, _now()),
        ).rowcount == 1


CATEGORY_DEFER_SECONDS = 1800      # how long a refused attempt waits when the refusal names no reset time (a suspended workspace)


def defer_category_attempt(document_id: str, owner_id: str, wait_seconds: float) -> bool:
    """Gives back a claimed attempt that the gateway refused before any classifier was asked: the attempt is not counted (a refusal
    is not an outage, so it never moves the document toward 'failed') and the document is not due again for `wait_seconds`, so the
    backlog does not ask every half minute. Only a todo document with a counted attempt moves; False otherwise."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE documents SET category_attempts = category_attempts - 1, category_retry_at = ?"
            " WHERE id = ? AND owner_id = ? AND category_state = 'todo' AND category_attempts > 0",
            (_later(wait_seconds), document_id, owner_id)).rowcount == 1


def record_category_result(document_id: str, owner_id: str, tag=None, *, unassignable: bool = False) -> bool:
    """Ends a claimed attempt. `tag` stores a category (tagged). Without one, `unassignable` means a
    classifier answered but nothing fits (uncategorized, not retried); otherwise it was an outage (todo again after
    a backoff, and failed once the attempts are used up). Only a todo document takes a result, so a late or repeated one
    changes nothing. True if it moved."""
    with _connect() as conn:
        if tag is not None:
            cur = conn.execute(
                "UPDATE documents SET category = ?, subcategory = ?, category_label = ?, category_confidence = ?,"
                " category_source = ?, categorized_at = ?, category_state = 'tagged', category_retry_at = NULL"
                " WHERE id = ? AND owner_id = ? AND category_state = 'todo'",
                (tag.category, tag.subcategory, tag.label, tag.confidence, tag.source, _now(), document_id, owner_id),
            )
        elif unassignable:
            cur = conn.execute(
                "UPDATE documents SET category_state = 'uncategorized', category_retry_at = NULL"
                " WHERE id = ? AND owner_id = ? AND category_state = 'todo'", (document_id, owner_id))
        else:
            row = conn.execute("SELECT category_attempts FROM documents WHERE id = ? AND owner_id = ? AND category_state = 'todo'",
                               (document_id, owner_id)).fetchone()
            if row is None:
                return False
            attempts = row["category_attempts"]
            if attempts >= CATEGORY_MAX_ATTEMPTS:
                cur = conn.execute("UPDATE documents SET category_state = 'failed', category_retry_at = NULL"
                                   " WHERE id = ? AND owner_id = ? AND category_state = 'todo'", (document_id, owner_id))
            else:
                cur = conn.execute("UPDATE documents SET category_retry_at = ? WHERE id = ? AND owner_id = ? AND category_state = 'todo'",
                                   (_later(category_backoff_seconds(attempts)), document_id, owner_id))
        return cur.rowcount == 1


def requeue_categorization(document_ids: list[str] | None = None, audit: dict | None = None) -> list[Row]:
    """The admin's retry: failed and uncategorized documents (only those named, or all) go back to todo with their
    attempts cleared, in one guarded update, so a second click finds nothing to move. Returns the ones moved. With `audit`, the event
    (with the count) is written in the same transaction when something moved."""
    with _connect() as conn:
        where = "status = 'ready' AND category_state IN ('failed', 'uncategorized')"
        params: list = []
        if document_ids is not None:
            if not document_ids:
                return []
            where += " AND id IN (" + ",".join("?" * len(document_ids)) + ")"
            params = list(document_ids)
        moved = conn.execute(
            "UPDATE documents SET category_state = 'todo', category_attempts = 0, category_retry_at = NULL"
            f" WHERE {where} RETURNING id, owner_id, category_state", params).fetchall()
        if moved:
            _audit_in(conn, audit, documents=len(moved), named=document_ids is not None)
        return moved


def documents_to_categorize(limit: int = 50) -> list[Row]:
    """Finished documents to tag that are due now, oldest first (every owner)."""
    with _connect() as conn:
        return conn.execute(
            "SELECT id, owner_id, filename FROM documents WHERE status = 'ready' AND category_state = 'todo'"
            " AND (category_retry_at IS NULL OR category_retry_at <= ?) ORDER BY ingested_at LIMIT ?", (_now(), limit)
        ).fetchall()


def seconds_until_next_category_attempt() -> float | None:
    """None when no todo document is left; 0 when one is due; else the wait for the earliest."""
    with _connect() as conn:
        row = conn.execute("SELECT MIN(COALESCE(category_retry_at, '')) AS at, COUNT(*) AS n FROM documents"
                           " WHERE status = 'ready' AND category_state = 'todo'").fetchone()
    if not row["n"]:
        return None
    if not row["at"]:
        return 0.0
    return max(0.0, (datetime.fromisoformat(row["at"]) - datetime.now(timezone.utc)).total_seconds())


def category_counts() -> dict[str, int]:
    with _connect() as conn:
        return {r["category_state"]: r["n"] for r in conn.execute(
            "SELECT category_state, COUNT(*) AS n FROM documents WHERE status = 'ready' GROUP BY category_state").fetchall()}


def list_stuck_categorizations(limit: int = 100) -> list[Row]:
    """Failed and uncategorized documents for the admin: no file name, only what is needed to decide a retry."""
    with _connect() as conn:
        return conn.execute(
            "SELECT d.id, d.category_state, d.category_attempts, d.ingested_at, u.email AS owner_email"
            " FROM documents d JOIN users u ON u.id = d.owner_id"
            " WHERE d.status = 'ready' AND d.category_state IN ('failed', 'uncategorized')"
            " ORDER BY d.ingested_at DESC LIMIT ?", (limit,)).fetchall()


def get_document(document_id: str, owner_id: str) -> Row | None:
    """A ready document of the workspace this request acts in (`owner_id` is the asking user). One still ingesting is never served (nor queried, nor deleted by a request):
    it either becomes ready or is removed by its ingest's own cleanup or, after a restart, interrupted_ingests."""
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM documents WHERE id = ? AND tenant_id = ? AND status = 'ready'", (document_id, _ws(owner_id))
        ).fetchone()


# ---- the catalog's move to the server: who may write the old record, and the machine's service-written moves (docs/EPIC3-3.1-DESIGN.md, section 17)
CATALOG_KEY = "catalog"                  # the browser-written record that the server catalog replaces
CATALOG_STALE_MINUTES = 10               # a move older than this that nobody finished is failed by age
CATALOG_LIVE_UPLOAD_SECONDS = 3600       # an upload job untouched for this long is not "live": a stuck job cannot hold a move back for ever
CATALOG_RETRY_MINUTES = 5                # a failed move is retried by a new request after this, or at once if the old record changed
REASON_INTERRUPTED = "The move was interrupted."


class LegacyCatalogLocked(Exception):
    """The browser-written catalog record can no longer be written: this person's folders are on the server (or moving there), or the
    workspace is a team's. The routes answer 423."""


class CatalogRunLost(Exception):
    """A move found it no longer holds its run (it was failed by age and may have been taken over). Its transaction rolls back."""


def _catalog_lock(conn, user_id: str) -> None:
    """One lock per person (not the app-wide write lock) that orders the old record's saves against that person's move."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("catalog:" + user_id,))


def _minutes_ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _guard_legacy_catalog(conn, user_id: str, tenant: str) -> None:
    """Called inside the save's own transaction, so the check and the write cannot be split by a move starting between them."""
    _catalog_lock(conn, user_id)
    if tenant != user_id:
        raise LegacyCatalogLocked()
    row = conn.execute("SELECT state, started_at FROM catalog_migration WHERE owner_id = ?", (user_id,)).fetchone()
    if row and (row["state"] == "verified" or (row["state"] == "migrating" and row["started_at"] >= _minutes_ago(CATALOG_STALE_MINUTES))):
        raise LegacyCatalogLocked()


def _expire_catalog_run(conn, user_id: str) -> bool:
    return conn.execute(
        "UPDATE catalog_migration SET state = 'failed', error = ?, finished_at = ? WHERE owner_id = ? AND state = 'migrating' AND started_at < ?",
        (REASON_INTERRUPTED, _now(), user_id, _minutes_ago(CATALOG_STALE_MINUTES))).rowcount == 1


def catalog_ensure(user_id: str) -> None:
    with _connect() as conn:
        _service_in(conn)
        conn.execute("INSERT INTO catalog_migration (owner_id) VALUES (?) ON CONFLICT (owner_id) DO NOTHING", (user_id,))


def catalog_expire(user_id: str) -> bool:
    """A run that nobody finished (a crash, a restart) becomes `failed` by its age. Checked by requests, never by a startup sweep."""
    with _connect() as conn:
        _catalog_lock(conn, user_id)
        _service_in(conn)
        return _expire_catalog_run(conn, user_id)


def catalog_claim(user_id: str):
    """The one move into `migrating`. Returns ("claimed", old_record_text_or_None, its_revision, run_id) when this request now owns the
    move, or (state,) when it does not: `verified`, `migrating` (someone else is moving), or `failed` (retried only if the old record
    changed or CATALOG_RETRY_MINUTES passed). Reads the old record and flips the state in ONE transaction under the person's lock."""
    with _connect() as conn:
        _catalog_lock(conn, user_id)
        _service_in(conn)
        conn.execute("INSERT INTO catalog_migration (owner_id) VALUES (?) ON CONFLICT (owner_id) DO NOTHING", (user_id,))
        _expire_catalog_run(conn, user_id)
        row = conn.execute("SELECT state, source_revision, finished_at FROM catalog_migration WHERE owner_id = ?", (user_id,)).fetchone()
        legacy = conn.execute("SELECT value, revision FROM user_state WHERE tenant_id = ? AND owner_id = ? AND key = ?",
                              (user_id, user_id, CATALOG_KEY)).fetchone()
        revision = legacy["revision"] if legacy else 0
        state = row["state"]
        if state in ("verified", "migrating"):
            return (state,)
        if state == "failed" and revision == row["source_revision"] and row["finished_at"] and row["finished_at"] > _minutes_ago(CATALOG_RETRY_MINUTES):
            return ("failed",)
        if conn.execute("SELECT 1 FROM ingest_jobs WHERE owner_id = ? AND status IN ('queued', 'running') AND updated_at > ? LIMIT 1",
                        (user_id, time.time() - CATALOG_LIVE_UPLOAD_SECONDS)).fetchone():
            return (state, "waiting")        # an upload is still being made: its place is only in the old record, so the move waits
        run_id = _new_id()
        if conn.execute("UPDATE catalog_migration SET state = 'migrating', run_id = ?, started_at = ?, finished_at = NULL, error = NULL, "
                        "source_revision = ? WHERE owner_id = ? AND state = ?", (run_id, _now(), revision, user_id, state)).rowcount != 1:
            return ("migrating",)
        return ("claimed", legacy["value"] if legacy else None, revision, run_id)


def catalog_finish(conn, user_id: str, run_id: str) -> None:
    """The LAST statement of the move's transaction: `verified`, only for the run that holds `run_id`. Service mode is on for what
    follows in that transaction, so nothing else may come after it."""
    _service_in(conn)
    if conn.execute("UPDATE catalog_migration SET state = 'verified', error = NULL, finished_at = ? "
                    "WHERE owner_id = ? AND state = 'migrating' AND run_id = ?", (_now(), user_id, run_id)).rowcount != 1:
        raise CatalogRunLost()


def catalog_fail(user_id: str, run_id: str, reason: str) -> bool:
    """`failed`, with a FIXED reason (never a stored value or database text), only for the run that holds `run_id`."""
    with _connect() as conn:
        _service_in(conn)
        return conn.execute("UPDATE catalog_migration SET state = 'failed', error = ?, finished_at = ? "
                            "WHERE owner_id = ? AND state = 'migrating' AND run_id = ?", (reason, _now(), user_id, run_id)).rowcount == 1


def catalog_move(user_id: str, expected: str, to: str, *, error: str | None = None) -> bool:
    """A declared move by compare-and-set, for the machine's own tests and tools (the claim and finish above are the live paths)."""
    with _connect() as conn:
        _service_in(conn)
        return conn.execute("UPDATE catalog_migration SET state = ?, error = ?, "
                            "started_at = CASE WHEN ? = 'migrating' THEN ? ELSE started_at END, "
                            "finished_at = CASE WHEN ? IN ('verified', 'failed') THEN ? ELSE NULL END "
                            "WHERE owner_id = ? AND state = ?", (to, error, to, _now(), to, _now(), user_id, expected)).rowcount == 1


def set_user_category_in(conn, document_id: str, tenant_id: str, label: str) -> bool:
    """A person's own category for a document: a further way into `tagged`, from any state, next to the classifier's. The classifier
    never overwrites it (its moves need `todo`) and the admin's retry never reaches it (it moves only failed and uncategorized).
    An empty label is a category a person cleared by hand."""
    return conn.execute(
        "UPDATE documents SET category = ?, subcategory = NULL, category_label = ?, category_confidence = NULL, category_source = 'user', "
        "category_state = 'tagged', categorized_at = ?, category_retry_at = NULL WHERE id = ? AND tenant_id = ?",
        (label, label, _now(), document_id, tenant_id)).rowcount == 1


def set_user_categories_in(conn, tenant_id: str, labels: dict[str, str]) -> None:
    """The same as set_user_category_in for many documents, in ONE statement."""
    if not labels:
        return
    conn.execute(
        "UPDATE documents d SET category = u.label, subcategory = NULL, category_label = u.label, category_confidence = NULL, "
        "category_source = 'user', category_state = 'tagged', categorized_at = ?, category_retry_at = NULL "
        "FROM unnest(?::text[], ?::text[]) AS u(id, label) WHERE d.id = u.id AND d.tenant_id = ?",
        (_now(), list(labels), list(labels.values()), tenant_id))


def set_user_category(document_id: str, owner_id: str, label: str) -> bool:
    with _connect() as conn:
        return set_user_category_in(conn, document_id, _ws(owner_id), label)


def storage_key(document_id: str, owner_id: str) -> str:
    """The name a document's files, index and caches are filed under: its WORKSPACE's id, never the uploader's, so removing
    an uploader can never take a team's files with them. For every document that exists today the workspace is the uploader's
    personal one, so the key is the same string as before and nothing moves. For anything that is not a document of the bound
    workspace this returns the asker, which finds nothing, as before."""
    with _connect() as conn:
        row = conn.execute("SELECT tenant_id FROM documents WHERE id = ? AND tenant_id = ?", (document_id, _ws(owner_id))).fetchone()
    return row["tenant_id"] if row else owner_id


def delete_document(document_id: str, owner_id: str) -> bool:
    """Removes a document of the workspace this request acts in. A workspace-level effect: it takes every member's dependent
    rows with it (their chats, highlights, remembered answers), not only the caller's, and that is the one place a request
    reaches other members' private rows. It does so only after the document is found inside the bound workspace under the
    ordinary rules, and every statement after that is filtered by that workspace and that document."""
    tenant = _ws(owner_id)
    # Children first: both tables carry a foreign key to documents(id) and
    # foreign keys are enforced, so removing the parent while rows still point
    # at it fails the whole transaction.
    with _connect() as conn:
        row = conn.execute(
            "SELECT original_bytes FROM documents WHERE id = ? AND tenant_id = ?", (document_id, tenant)
        ).fetchone()
        if row is None:
            return False
        _service_in(conn)
        # A stored original stops counting against the workspace's storage in the
        # same transaction that removes its row.
        if row["original_bytes"]:
            conn.execute(
                "UPDATE storage_ledger SET committed = MAX(0, committed - ?) WHERE tenant_id = ?",
                (row["original_bytes"], tenant),
            )
        # shortcut: OCR text is cached by image hash, not by document, so all of this workspace's goes;
        # the cost is a paid re-read if the same images are uploaded again.
        conn.execute("DELETE FROM extraction_cache WHERE tenant_id = ?", (tenant,))
        conn.execute("DELETE FROM chat_turns WHERE document_id = ? AND tenant_id = ?", (document_id, tenant))
        conn.execute("DELETE FROM answer_cache WHERE tenant_id = ? AND (',' || document_ids || ',') LIKE ?",
                     (tenant, f"%,{document_id},%"))
        # Highlights anchor into this document's text; keeping them would leave
        # saved evidence pointing at a document that no longer exists.
        conn.execute("DELETE FROM annotations WHERE document_id = ? AND tenant_id = ?", (document_id, tenant))
        conn.execute("DELETE FROM document_views WHERE document_id = ? AND workspace_id = ?", (document_id, tenant))     # no foreign key: removed with its file
        cur = conn.execute("DELETE FROM documents WHERE id = ? AND tenant_id = ?", (document_id, tenant))
        return cur.rowcount > 0


# --------------------------------------------------------------------------- #
# Remembered summaries
# --------------------------------------------------------------------------- #

ANSWER_CACHE_DAYS = 30


def cached_answer(cache_key: str, owner_id: str):
    with _connect() as conn:
        return conn.execute("SELECT answer, sources_json FROM answer_cache WHERE cache_key = ? AND tenant_id = ? AND owner_id = ? AND created_at >= ?",
                            (cache_key, _ws(owner_id), owner_id, (datetime.now(timezone.utc) - timedelta(days=ANSWER_CACHE_DAYS)).isoformat())).fetchone()


def remember_answer(cache_key: str, owner_id: str, document_ids: list[str], answer: str, sources_json: str) -> None:
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        conn.execute("INSERT INTO answer_cache (cache_key, owner_id, tenant_id, document_ids, answer, sources_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                     "ON CONFLICT(cache_key) DO UPDATE SET answer = excluded.answer, sources_json = excluded.sources_json, created_at = excluded.created_at "
                     "WHERE answer_cache.tenant_id = excluded.tenant_id AND answer_cache.owner_id = excluded.owner_id",
                     (cache_key, owner_id, _ws(owner_id), ",".join(document_ids), answer, sources_json, now.isoformat()))
        conn.execute("DELETE FROM answer_cache WHERE created_at < ?", ((now - timedelta(days=ANSWER_CACHE_DAYS)).isoformat(),))


# --------------------------------------------------------------------------- #
# Chat turns
# --------------------------------------------------------------------------- #

def create_chat_turn(document_id: str, owner_id: str, question: str, answer: str, sources_json: str, *,
                     conversation_id: str | None = None, client_question_id: str | None = None, tenant_id: str | None = None,
                     strategy: str = "") -> str:
    """The only writer of chat history: one answered question of one conversation."""
    turn_id = _new_id()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO chat_turns (id, document_id, owner_id, tenant_id, question, answer, sources_json, created_at, conversation_id, "
            "client_question_id, strategy) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (turn_id, document_id, owner_id, tenant_id or _ws(owner_id), question, answer, sources_json, _now(), conversation_id, client_question_id, strategy),
        )
    return turn_id


def get_repeat_chat_turn(turn_id: str, owner_id: str, document_id: str, conversation_id: str | None) -> Row | None:
    """Read a cached turn under the requesting user's workspace binding."""
    with _connect() as conn:
        return conn.execute(
            "SELECT question, answer, sources_json FROM chat_turns WHERE id = ? AND owner_id = ? "
            "AND tenant_id = citely_ws(owner_id) AND document_id = ? AND conversation_id IS NOT DISTINCT FROM ?",
            (turn_id, owner_id, document_id, conversation_id),
        ).fetchone()


def list_conversation_turns(owner_id: str, conversation_id: str) -> list[Row]:
    """A conversation's turns, oldest first."""
    with _connect() as conn:
        return conn.execute("SELECT * FROM chat_turns WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id = ? ORDER BY created_at ASC, id ASC",
                            (owner_id, conversation_id)).fetchall()


def context_turns(document_id: str, owner_id: str, conversation_id: str | None) -> list[Row]:
    """The turns a new question is read with: its conversation's, plus its document's turns from before
    conversations were named. Without a conversation, the document's (as before)."""
    if conversation_id is None:
        return list_chat_turns(document_id, owner_id)
    with _connect() as conn:
        return conn.execute("SELECT * FROM chat_turns WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND (conversation_id = ? OR "
                            "(conversation_id IS NULL AND document_id = ?)) ORDER BY created_at ASC, id ASC",
                            (owner_id, conversation_id, document_id)).fetchall()


def delete_conversation_turns(owner_id: str, conversation_id: str) -> int:
    with _connect() as conn:
        return conn.execute("DELETE FROM chat_turns WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id = ?",
                            (owner_id, conversation_id)).rowcount


def list_chat_turns(document_id: str, owner_id: str, limit: int | None = None, offset: int = 0, *,
                    unnamed_only: bool = False) -> list[Row]:
    """Oldest first. Without a limit, all of them (the answer prompt takes the last few itself).
    unnamed_only: only turns saved before conversations were named (a named one is read by its conversation)."""
    sql = ("SELECT * FROM chat_turns WHERE document_id = ? AND owner_id = ? AND tenant_id = citely_ws(owner_id)"
           + (" AND conversation_id IS NULL" if unnamed_only else "") + " ORDER BY created_at ASC, id ASC")
    args: tuple = (document_id, owner_id)
    if limit is not None:
        sql, args = sql + " LIMIT ? OFFSET ?", (*args, limit, offset)
    with _connect() as conn:
        return conn.execute(sql, args).fetchall()


# --------------------------------------------------------------------------- #
# Annotations — kept citations and manual highlights
# --------------------------------------------------------------------------- #

# What one account may keep. Generous for real use (a workspace record is
# kept small by the UI), small enough that no account can fill the database.
MAX_ANNOTATIONS_PER_CONVERSATION = 2000
# A conversation id is whatever the client sends, so a per-conversation cap alone is a fresh allowance
# per id: these are the ceilings per account.
MAX_ANNOTATIONS_PER_ACCOUNT = 20000
MAX_NOTES_PER_ACCOUNT = 1000
MAX_STATE_KEYS = 2000
MAX_STATE_TOTAL_BYTES = 50 * 1024 * 1024
NOTE_REVISIONS_KEPT = 100


class WorkspaceQuotaExceeded(Exception):
    """Storing this would pass a per-account workspace cap (the route answers 413)."""

def create_annotation(
    owner_id: str,
    *,
    workspace_id: str,
    conversation_id: str,
    document_id: str,
    kind: str,
    page_number: int,
    quote: str,
    citation_id: str | None = None,
    page_char_start: int | None = None,
    page_char_end: int | None = None,
    bounding_boxes: str | None = None,
    note: str | None = None,
    extraction_version: str = "",
    anchor: str | None = None,
) -> Row:
    annotation_id = _new_id()
    now = _now()
    with _immediate() as conn:         # the count and the insert in one locked transaction, so parallel requests cannot overshoot
        held = conn.execute(
            "SELECT COUNT(*) AS n FROM annotations WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id = ?", (owner_id, conversation_id)
        ).fetchone()["n"]
        if held >= MAX_ANNOTATIONS_PER_CONVERSATION:
            raise WorkspaceQuotaExceeded("This conversation has reached its limit of saved highlights.")
        if conn.execute("SELECT COUNT(*) AS n FROM annotations WHERE owner_id = ? AND tenant_id = citely_ws(owner_id)", (owner_id,)).fetchone()["n"] >= MAX_ANNOTATIONS_PER_ACCOUNT:
            raise WorkspaceQuotaExceeded("This account has reached its limit of saved highlights.")
        conn.execute(
            "INSERT INTO annotations (id, owner_id, workspace_id, conversation_id, document_id, kind,"
            " citation_id, page_number, quote, page_char_start, page_char_end, bounding_boxes, note,"
            " extraction_version, anchor, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (annotation_id, owner_id, workspace_id, conversation_id, document_id, kind,
             citation_id, page_number, quote, page_char_start, page_char_end, bounding_boxes,
             note, extraction_version, anchor, now, now),
        )
        return conn.execute("SELECT * FROM annotations WHERE id = ?", (annotation_id,)).fetchone()


def list_annotations(owner_id: str, conversation_id: str, limit: int = 1000, offset: int = 0) -> list[Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM annotations WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id = ?"
            " ORDER BY document_id, page_number, page_char_start, id LIMIT ? OFFSET ?",
            (owner_id, conversation_id, limit, offset),
        ).fetchall()


def update_annotation(annotation_id: str, owner_id: str, *, note: str | None, quote: str | None) -> Row | None:
    with _connect() as conn:
        current = conn.execute(
            "SELECT * FROM annotations WHERE id = ? AND owner_id = ? AND tenant_id = citely_ws(owner_id)", (annotation_id, owner_id)
        ).fetchone()
        if current is None:
            return None
        conn.execute(
            "UPDATE annotations SET note = ?, quote = ?, updated_at = ? WHERE id = ? AND owner_id = ? AND tenant_id = citely_ws(owner_id)",
            (note if note is not None else current["note"],
             quote if quote is not None else current["quote"],
             _now(), annotation_id, owner_id),
        )
        return conn.execute("SELECT * FROM annotations WHERE id = ?", (annotation_id,)).fetchone()


def delete_annotation(annotation_id: str, owner_id: str) -> bool:
    with _connect() as conn:
        return conn.execute(
            "DELETE FROM annotations WHERE id = ? AND owner_id = ? AND tenant_id = citely_ws(owner_id)", (annotation_id, owner_id)
        ).rowcount > 0


# --------------------------------------------------------------------------- #
# Notes — revision-tracked, one per conversation
# --------------------------------------------------------------------------- #

def _revision_floor(conn, owner_id: str) -> int:
    row = conn.execute("SELECT revision_floor FROM users WHERE id = ?", (owner_id,)).fetchone()
    return row["revision_floor"] if row else 0


def _raise_revision_floor(conn, owner_id: str, revision: int) -> None:
    conn.execute("UPDATE users SET revision_floor = MAX(revision_floor, ?) WHERE id = ?", (revision, owner_id))


def get_note(owner_id: str, conversation_id: str) -> dict | None:
    with _connect() as conn:
        note = conn.execute(
            "SELECT * FROM notes WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id = ?",
            (owner_id, conversation_id),
        ).fetchone()
        if note is None:
            return None
        revision = conn.execute(
            "SELECT content, created_at FROM note_revisions WHERE note_id = ? AND revision = ?",
            (note["id"], note["current_revision"]),
        ).fetchone()
    return {
        "conversation_id": conversation_id,
        "workspace_id": note["workspace_id"],
        "revision": note["current_revision"],
        "content": revision["content"] if revision else "",
        "updated_at": note["updated_at"],
        "updated_by": note["updated_by"],
    }


def save_note(
    owner_id: str, conversation_id: str, workspace_id: str, content: str, expected_revision: int
) -> dict | None:
    """Append a new revision, but only if the caller saw the current one.

    Returns None when `expected_revision` is stale — the caller turns that into
    a 409 rather than overwriting an edit it never saw. Creating the note, the
    revision row and the pointer bump are one transaction, so a failure part
    way through cannot leave a note pointing at a revision that doesn't exist.
    """
    now = _now()
    with _immediate() as conn:
        note = conn.execute(
            "SELECT * FROM notes WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id = ?",
            (owner_id, conversation_id),
        ).fetchone()

        if note is None:
            if expected_revision != 0:
                return None
            if conn.execute("SELECT COUNT(*) AS n FROM notes WHERE owner_id = ? AND tenant_id = citely_ws(owner_id)", (owner_id,)).fetchone()["n"] >= MAX_NOTES_PER_ACCOUNT:
                raise WorkspaceQuotaExceeded("This account has reached its limit of notes.")
            note_id = _new_id()
            current_revision = _revision_floor(conn, owner_id)       # 0 for an owner who never deleted one
            conn.execute(
                "INSERT INTO notes (id, owner_id, workspace_id, conversation_id, current_revision,"
                " updated_by, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (note_id, owner_id, workspace_id, conversation_id, current_revision, owner_id, now),
            )
        else:
            note_id = note["id"]
            current_revision = note["current_revision"]
            if current_revision != expected_revision:
                return None

        new_revision = current_revision + 1
        conn.execute(
            "INSERT INTO note_revisions (id, note_id, revision, content, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (_new_id(), note_id, new_revision, content, owner_id, now),
        )
        # The revision check is in the WHERE clause as well, so two concurrent
        # writers that both passed the read above cannot both succeed.
        updated = conn.execute(
            "UPDATE notes SET current_revision = ?, updated_by = ?, updated_at = ?"
            " WHERE id = ? AND current_revision = ?",
            (new_revision, owner_id, now, note_id, current_revision),
        )
        if not updated.rowcount:
            raise RuntimeError("note revision advanced concurrently")   # cannot happen under the write lock; rolls back
        # Only the newest NOTE_REVISIONS_KEPT stay. The oldest go in the same transaction.
        conn.execute("DELETE FROM note_revisions WHERE note_id = ? AND revision <= ?",
                     (note_id, new_revision - NOTE_REVISIONS_KEPT))

    return {
        "conversation_id": conversation_id,
        "workspace_id": workspace_id,
        "revision": new_revision,
        "content": content,
        "updated_at": now,
        "updated_by": owner_id,
    }


def list_note_revisions(owner_id: str, conversation_id: str, limit: int = 1000, offset: int = 0) -> list[Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT r.revision, r.content, r.created_by, r.created_at FROM note_revisions r"
            " JOIN notes n ON n.id = r.note_id"
            " WHERE n.owner_id = ? AND n.tenant_id = citely_ws(n.owner_id) AND n.conversation_id = ? ORDER BY r.revision DESC LIMIT ? OFFSET ?",
            (owner_id, conversation_id, limit, offset),
        ).fetchall()


def get_note_revision(owner_id: str, conversation_id: str, revision: int) -> Row | None:
    with _connect() as conn:
        return conn.execute(
            "SELECT r.revision, r.content FROM note_revisions r JOIN notes n ON n.id = r.note_id"
            " WHERE n.owner_id = ? AND n.tenant_id = citely_ws(n.owner_id) AND n.conversation_id = ? AND r.revision = ?",
            (owner_id, conversation_id, revision),
        ).fetchone()


def delete_annotations_for_conversation(conversation_id: str, owner_id: str) -> int:
    """Removes only this conversation's own annotations. A document referenced
    by several conversations keeps the annotations those other conversations
    made against it — annotations belong to the conversation that created
    them, not to the document as a whole."""
    with _connect() as conn:
        return conn.execute(
            "DELETE FROM annotations WHERE conversation_id = ? AND owner_id = ? AND tenant_id = citely_ws(owner_id)",
            (conversation_id, owner_id),
        ).rowcount


def delete_note(owner_id: str, conversation_id: str) -> bool:
    """Deletes a conversation's note and its full revision history together,
    in one transaction — a note row without its revisions (or vice versa)
    would be a half-deleted state no code path expects to read back."""
    with _immediate() as conn:
        note = conn.execute(
            "SELECT id, current_revision FROM notes WHERE owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id = ?",
            (owner_id, conversation_id),
        ).fetchone()
        if note is None:
            return False
        _raise_revision_floor(conn, owner_id, note["current_revision"])
        conn.execute("DELETE FROM note_revisions WHERE note_id = ?", (note["id"],))
        conn.execute("DELETE FROM notes WHERE id = ?", (note["id"],))
        return True


def delete_chat_turns_for_document(document_id: str, owner_id: str) -> int:
    """Clears a document's Q&A history from before conversations were named, without touching the document,
    its index, or its files — used when a conversation is deleted or cleared, so a single-document desk doesn't
    reseed the just-deleted messages from this table the next time it's opened. Named turns belong to their
    conversation and are deleted with it (delete_conversation_turns), never by another one."""
    with _connect() as conn:
        return conn.execute(
            "DELETE FROM chat_turns WHERE document_id = ? AND owner_id = ? AND tenant_id = citely_ws(owner_id) AND conversation_id IS NULL",
            (document_id, owner_id),
        ).rowcount


# --------------------------------------------------------------------------- #
# Workspace state (organizations, workspaces, folders, chats, annotations)
# --------------------------------------------------------------------------- #

def read_state(owner_id: str, key: str) -> tuple[str | None, int]:
    """Return (value, revision). A key that was never written reads as (None, 0),
    which is what a first-run client expects — absence is not an error."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT value, revision FROM user_state WHERE tenant_id = ? AND owner_id = ? AND key = ?",
            (_ws(owner_id), owner_id, key),
        ).fetchone()
    return (row["value"], row["revision"]) if row else (None, 0)


def write_state(owner_id: str, key: str, value: str, expected_revision: int) -> int | None:
    """Store `value` only if the row is still at `expected_revision`.

    Returns the new revision, or None when the caller's revision is stale — the
    whole point of the contract, so a second tab can't overwrite newer work.
    Insert and update are one transaction, and the UPDATE carries the revision
    check in its own WHERE clause so the check and the write cannot be split.
    """
    now, tenant = _now(), _ws(owner_id)
    with _immediate() as conn:
        if key == CATALOG_KEY:
            _guard_legacy_catalog(conn, owner_id, tenant)
        held = conn.execute("SELECT COUNT(*) AS keys, COALESCE(SUM(LENGTH(value)), 0) AS bytes FROM user_state WHERE tenant_id = ? AND owner_id = ?",
                            (tenant, owner_id)).fetchone()
        previous = conn.execute("SELECT LENGTH(value) AS size FROM user_state WHERE tenant_id = ? AND owner_id = ? AND key = ?",
                                (tenant, owner_id, key)).fetchone()
        growth = len(value) - (previous["size"] if previous else 0)
        if previous is None and held["keys"] >= MAX_STATE_KEYS:
            raise WorkspaceQuotaExceeded("This workspace has reached its limit of saved items.")
        if growth > 0 and held["bytes"] + growth > MAX_STATE_TOTAL_BYTES:
            raise WorkspaceQuotaExceeded("This workspace is out of room for saved data.")
        if expected_revision == 0:
            # A brand new key. INSERT fails if another writer got there first,
            # which is itself the conflict signal — no separate existence check.
            first = _revision_floor(conn, owner_id) + 1
            try:
                conn.execute(
                    "INSERT INTO user_state (owner_id, tenant_id, key, value, revision, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (owner_id, tenant, key, value, first, now),
                )
                return first
            except IntegrityError:
                return None
        cursor = conn.execute(
            "UPDATE user_state SET value = ?, revision = revision + 1, updated_at = ? "
            "WHERE tenant_id = ? AND owner_id = ? AND key = ? AND revision = ?",
            (value, now, tenant, owner_id, key, expected_revision),
        )
        return expected_revision + 1 if cursor.rowcount else None


def delete_state(owner_id: str, key: str) -> bool:
    with _immediate() as conn:
        if key == CATALOG_KEY:
            _guard_legacy_catalog(conn, owner_id, _ws(owner_id))
        gone = conn.execute(
            "DELETE FROM user_state WHERE tenant_id = ? AND owner_id = ? AND key = ? RETURNING revision", (_ws(owner_id), owner_id, key)
        ).fetchone()
        if gone is None:
            return False
        _raise_revision_floor(conn, owner_id, gone["revision"])      # the same transaction as the delete
        return True


# --------------------------------------------------------------------------- #
# Original files — storage ledger and lifecycle
# --------------------------------------------------------------------------- #
#
# STATE DESIGN: a storage reservation (docs/EPIC3-3.2-DESIGN.md, 15.2 items 10 and 14)
#   Owner:   the row in storage_reservations (bytes held for one upload) and the workspace's storage_ledger row, counted per
#            WORKSPACE (tenant_id), never per uploader. A personal workspace's id is its user's id, so owner_id is filled with the
#            workspace id and the previous image still reads the same row by owner_id.
#   States:  reserved -> committed | released. Both end the reservation: its row is deleted in the same transaction that moves
#            its bytes (reserved -> committed, or reserved -> gone); there is no row left to be in a third state.
#   Moves:   reserve   = reserve_storage(): check committed + reserved + n <= cap and add the row, in one transaction under the
#                        write lock (_immediate), so two uploads at once cannot both pass; the request calls it BEFORE the 202.
#            commit    = _commit_reservation(), inside finish_ingest()'s transaction, together with the document turning ready.
#            release   = release_reservation(): the failed ingest, a retried upload that found its job, the failed job.
#   Guard:   the reservation row must exist (a second commit or release finds none and changes nothing); the cap check above.
#   Exit if interrupted: the reservation is owned by its upload job (ingest_jobs.reservation_id). jobs.recover_interrupted and a
#            job unfinished past JOB_STALE_SECONDS release it. One that has no job (the process died between reserving and
#            creating the job) is released BY AGE: reserve_storage() first releases this workspace's reservations older than
#            STORAGE_RESERVATION_TTL_SECONDS (longer than a job may live), through release_reservation().
#   Retry key: the browser's client_upload_id names the job; a retry that finds its job releases the reservation it just took.

class StorageQuotaExceeded(Exception):
    pass


# A job lives at most jobs.JOB_STALE_SECONDS (2 h); a reservation older than this has no live owner.
STORAGE_RESERVATION_TTL_SECONDS = 3 * 3600

# Test seam: called between reading the ledger and writing the reservation,
# so a test can widen that window and prove concurrent callers cannot both
# pass the check. Always None in production.
_reserve_window_hook = None


@contextmanager
def _immediate() -> Iterator[pg.Conn]:
    """A write transaction that takes the database write lock (a transaction-scoped advisory lock) up front, so
    a check and the write it allows are serialised: two requests can never both see room under a cap and both
    reserve."""
    with _pg_connection(lock=True) as conn:
        yield conn


def storage_usage(workspace_id: str) -> tuple[int, int]:
    """(committed, reserved) bytes of one workspace (a person's id names their personal one)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT committed, reserved FROM storage_ledger WHERE tenant_id = ?", (workspace_id,)
        ).fetchone()
    return (row["committed"], row["reserved"]) if row else (0, 0)


def reserve_storage(workspace_id: str, document_id: str, nbytes: int, cap: int) -> str:
    """Reserve `nbytes` of the workspace's storage before writing anything. Raises StorageQuotaExceeded. `document_id` is ''
    when the upload has no document yet (the request reserves before its job exists)."""
    release_stale_reservations(workspace_id)
    reservation_id = _new_id()
    with _immediate() as conn:
        # A team's row is made by no member (its owner_id is the team's id, not the acting user's): service mode, every statement
        # below names the workspace.
        _service_in(conn)
        conn.execute("INSERT OR IGNORE INTO storage_ledger (owner_id, tenant_id) VALUES (?, ?)", (workspace_id, workspace_id))
        row = conn.execute(
            "SELECT committed, reserved FROM storage_ledger WHERE tenant_id = ?", (workspace_id,)
        ).fetchone()
        if _reserve_window_hook is not None:
            _reserve_window_hook()
        if row["committed"] + row["reserved"] + nbytes > cap:
            raise StorageQuotaExceeded(
                f"Storing this file would exceed your {cap // (1024 * 1024)} MB storage limit."
            )
        conn.execute("UPDATE storage_ledger SET reserved = reserved + ? WHERE tenant_id = ?", (nbytes, workspace_id))
        conn.execute(
            "INSERT INTO storage_reservations (id, owner_id, tenant_id, document_id, bytes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (reservation_id, workspace_id, workspace_id, document_id, nbytes, _now()),
        )
    return reservation_id


def release_reservation(reservation_id: str) -> None:
    with _immediate() as conn:
        row = conn.execute(
            "SELECT tenant_id, bytes FROM storage_reservations WHERE id = ?", (reservation_id,)
        ).fetchone()
        if row is None:
            return
        conn.execute(
            "UPDATE storage_ledger SET reserved = MAX(0, reserved - ?) WHERE tenant_id = ?",
            (row["bytes"], row["tenant_id"]),
        )
        conn.execute("DELETE FROM storage_reservations WHERE id = ?", (reservation_id,))


def release_stale_reservations(workspace_id: str) -> None:
    """The age exit: releases this workspace's reservations older than STORAGE_RESERVATION_TTL_SECONDS, each through
    release_reservation (the one release move)."""
    with _connect() as conn:
        stale = conn.execute("SELECT id FROM storage_reservations WHERE tenant_id = ? AND created_at < ?",
                             (workspace_id, _later(-STORAGE_RESERVATION_TTL_SECONDS))).fetchall()
    for row in stale:
        release_reservation(row["id"])


def finish_ingest(
    document_id: str,
    tenant_id: str,
    *,
    reservation_id: str | None,
    original_path: str | None,
    original_bytes: int | None,
    original_sha256: str | None,
    original_extraction_version: str | None,
    destination: tuple | None = None,
    max_pages_held: int | None = None,
) -> bool:
    """Atomically marks an ingesting document ready, records its original and
    turns the reservation into committed usage. An over-limit total of measured
    pages rolls back the transition before storage is committed. Returns False — changing
    nothing — if the row is no longer ingesting (it was deleted meanwhile).
    `destination` (space, folder) places the document in the folder catalog in the same transaction. A destination that does not
    exist (a folder deleted meanwhile) or a workspace with no catalog yet places nothing: the document is at the root of the
    default space, where nothing is lost. A third part of `destination` lists collections the document joins in the same transaction;
    one that no longer exists, or belongs to another workspace, is skipped and never fails the upload."""
    with _immediate() as conn:
        if max_pages_held is not None:
            lock_workspace_holdings(conn, tenant_id)
        cur = conn.execute(
            "UPDATE documents SET status = 'ready', original_path = ?, original_bytes = ?, original_sha256 = ?, "
            "original_extraction_version = ? WHERE id = ? AND tenant_id = ? AND status = 'ingesting'",
            (original_path, original_bytes, original_sha256, original_extraction_version, document_id, tenant_id),
        )
        if cur.rowcount == 0:
            return False
        if max_pages_held is not None:
            _, pages = _ready_document_holdings(conn, tenant_id)
            if pages > max_pages_held:
                raise RuntimeError(f"This file would take you over your {max_pages_held} pages. Delete a document to add another.")
        if reservation_id is not None:
            _commit_reservation(conn, reservation_id)
        if destination and destination[0]:
            space_id, folder_id = destination[:2]
            conn.execute(
                "INSERT INTO catalog_placements (tenant_id, document_id, space_id, folder_id, owner_id) "
                "SELECT d.tenant_id, d.id, ?, "
                "CASE WHEN EXISTS (SELECT 1 FROM catalog_folders WHERE tenant_id = d.tenant_id AND folder_id = ? AND space_id = ?) THEN ?::text ELSE NULL END, "
                "d.owner_id FROM documents d WHERE d.id = ? AND d.tenant_id = ? "
                "AND EXISTS (SELECT 1 FROM catalog_spaces WHERE tenant_id = d.tenant_id AND space_id = ?) "
                "ON CONFLICT (tenant_id, document_id, space_id) DO NOTHING",
                (space_id, folder_id, space_id, folder_id, document_id, tenant_id, space_id))
        for collection_id in (destination[2] if destination and len(destination) > 2 and destination[2] else ()):
            conn.execute(
                "INSERT INTO catalog_collection_documents (tenant_id, collection_id, document_id, owner_id, sort_order) "
                "SELECT d.tenant_id, c.collection_id, d.id, d.owner_id, COALESCE((SELECT MAX(x.sort_order) FROM catalog_collection_documents x "
                "WHERE x.tenant_id = c.tenant_id AND x.collection_id = c.collection_id), -1) + 1 "
                "FROM documents d JOIN catalog_collections c ON c.tenant_id = d.tenant_id AND c.collection_id = ? "
                # FOR KEY SHARE OF c: wait on a collection being deleted and skip it once the delete commits, instead of a foreign-key error
                "WHERE d.id = ? AND d.tenant_id = ? FOR KEY SHARE OF c ON CONFLICT (tenant_id, collection_id, document_id) DO NOTHING",
                (collection_id, document_id, tenant_id))
    return True


def _commit_reservation(conn: pg.Conn, reservation_id: str) -> None:
    row = conn.execute(
        "SELECT tenant_id, bytes FROM storage_reservations WHERE id = ?", (reservation_id,)
    ).fetchone()
    if row is None:
        return
    conn.execute(
        "UPDATE storage_ledger SET reserved = MAX(0, reserved - ?), committed = committed + ? WHERE tenant_id = ?",
        (row["bytes"], row["bytes"], row["tenant_id"]),
    )
    conn.execute("DELETE FROM storage_reservations WHERE id = ?", (reservation_id,))


def interrupted_ingests(started_at: float) -> list[Row]:
    """Documents still ingesting from before this process started (`started_at`, epoch seconds): their ingest can never
    finish, so the caller removes them with their storage reservation. Ingests of this process are left alone."""
    since = datetime.fromtimestamp(started_at, timezone.utc).isoformat()
    with _connect() as conn:
        return conn.execute(
            "SELECT d.id, d.tenant_id, r.id AS reservation_id FROM documents d "
            "LEFT JOIN storage_reservations r ON r.document_id = d.id "
            "WHERE d.status = 'ingesting' AND d.ingested_at < ? ORDER BY d.id", (since,)).fetchall()


def discard_ingesting_document(document_id: str, tenant_id: str) -> None:
    """Removes the row of an ingest that failed before becoming ready. Nothing
    can reference it yet (it was never listed), so no children exist."""
    with _connect() as conn:
        conn.execute(
            "DELETE FROM documents WHERE id = ? AND tenant_id = ? AND status = 'ingesting'",
            (document_id, tenant_id),
        )


# --------------------------------------------------------------------------- #
# Account status, last seen
# --------------------------------------------------------------------------- #

ACCOUNT_STATUSES = ("pending", "approved", "declined", "suspended", "member_only")

# Tables holding one owner's data, child tables before their parents so a
# delete never trips a foreign key.
_OWNER_TABLES = ("annotations", "chat_turns", "answer_cache", "user_state", "usage_totals", "usage_account_daily", "extraction_charges",
                 "storage_reservations", "ingest_jobs", "person_profile", "question_requests",
                 "storage_ledger", "extraction_cache", "documents")
# The catalog rows of a person's OWN workspace, children first. Never the rows they created in a team: those belong to the team.
_PERSONAL_CATALOG_TABLES = ("catalog_collection_documents", "catalog_placements", "catalog_collections", "catalog_folders", "catalog_spaces")
_USER_TABLES = ("otp_codes", "password_reset_tokens", "auth_identities", "trusted_browsers", "revoked_sessions")


def _delete_plan_rows(conn, workspace_id: str) -> None:
    """A workspace's plan row and its overrides, before the workspace itself. (The plan row would also go by cascade; the
    overrides carry no foreign key, so this is what removes them.) Caller is in service mode or is the table owner."""
    conn.execute("DELETE FROM entitlements WHERE scope_kind = 'workspace' AND scope_id = ?", (workspace_id,))
    conn.execute("DELETE FROM workspace_plans WHERE workspace_id = ?", (workspace_id,))


def _delete_unverified_users(conn: pg.Conn) -> int:
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM users WHERE email_verified = 0 AND id NOT IN (SELECT owner_id FROM documents)").fetchall()]
    for user_id in ids:
        for table in _USER_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM memberships WHERE user_id = ?", (user_id,))     # init_db is the table owner: the rules do not apply
        _delete_plan_rows(conn, user_id)
        _detach_ledger(conn, user_id)
        conn.execute("DELETE FROM workspaces WHERE id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return len(ids)


def _require_one_account_per_inbox(conn) -> None:
    """One inbox, one account: enforced by a unique index. A database that
    already holds two accounts for one inbox can't get the index, and this
    version refuses to start on it rather than run without the rule. It names
    a count, never the addresses (startup errors end up in logs)."""
    shared = conn.execute("SELECT COUNT(*) FROM (SELECT email_canonical FROM users WHERE email_canonical IS NOT NULL "
                          "GROUP BY email_canonical HAVING COUNT(*) > 1) shared").fetchone()[0]
    if shared:
        raise RuntimeError(f"{shared} inbox(es) hold more than one account (users.email_canonical). "
                           "Delete the extra accounts with the version still running (the deploy rolls back to it), "
                           "then deploy again.")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_canonical_unique ON users(email_canonical)")


# The account lifecycle: action -> (the statuses it may start from, the status it ends in).
# transition_account is the only code that changes users.status.
ACCOUNT_TRANSITIONS = {
    "approve": (("pending", "declined", "member_only"), "approved"),
    "decline": (("pending", "member_only"), "declined"),         # the block for an invited member (suspend is for approved accounts: unsuspending always approves)
    "suspend": (("approved",), "suspended"),
    "unsuspend": (("suspended",), "approved"),
    # An invited person's account, signed in at that moment: it may use Citely and the one organization, but not create an
    # organization or invite until the platform owner approves it. Neutral: no approval is recorded and no session is ended.
    "accept_invitation": (("pending",), "member_only"),
    # A person signing in with Google or GitHub (a verified inbox) needs no review (owner, 2026-12-12). Only from pending:
    # a declined, suspended or member-only account keeps its status. Sent by the sign-in itself, never by the admin console.
    "approve_by_social_sign_in": (("pending",), "approved"),
}
# The audit event of a move that is not an admin's decision; every other move is recorded as "admin.<action>".
ACCOUNT_EVENTS = {"accept_invitation": "account.member_only", "approve_by_social_sign_in": "account.approved_by_social_sign_in"}


class TransitionRefused(Exception):
    """The account is not in a status this action may start from."""
    def __init__(self, action: str, current: str):
        super().__init__(f"An account that is {current} can't be given '{action}'.")
        self.action, self.current = action, current


def transition_account(user_id: str, action: str, *, actor, reason: str | None = None,
                       country: str | None = None, detail: dict | None = None) -> Row:
    """Moves an account along ACCOUNT_TRANSITIONS, atomically, and returns the
    account as it was before. In the same transaction: a move that takes access
    away ends every session (token version), forgets trusted browsers, retires
    live sign-in codes and withdraws the inbox's approval and pending demo
    requests; a move that grants access records the approval; a neutral move
    (accepting an invitation) does neither. The audit event is part of the
    transaction too, so the record and the change never disagree.
    Raises ValueError (unknown action), LookupError (no account) or
    TransitionRefused (wrong status, including losing a race to another move)."""
    with _connect() as conn:
        return _transition_account_in(conn, user_id, action, actor=actor, reason=reason, country=country, detail=detail)


def _transition_account_in(conn, user_id: str, action: str, *, actor, reason: str | None = None,
                           country: str | None = None, detail: dict | None = None) -> Row:
    """transition_account inside the caller's transaction (accepting an invitation moves the account, the invitation and the
    membership together)."""
    from APP.accounts.access_control import canonical_email, normalize_email
    if action not in ACCOUNT_TRANSITIONS:
        raise ValueError(f"Unknown account action: {action}")
    sources, target = ACCOUNT_TRANSITIONS[action]
    before = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if before is None:
        raise LookupError(user_id)
    grants, neutral = target == "approved", target == "member_only"
    marks = ", ".join("?" for _ in sources)
    moved = conn.execute(
        f"UPDATE users SET status = ?, status_reason = ?, status_changed_at = ? WHERE id = ? AND status IN ({marks})",
        (target, None if grants or neutral else reason, _now(), user_id, *sources)).rowcount
    if moved != 1:
        current = conn.execute("SELECT status FROM users WHERE id = ?", (user_id,)).fetchone()
        raise TransitionRefused(action, current["status"] if current else "gone")
    inbox, now = canonical_email(before["email"]), _now()
    if neutral:
        pass
    elif grants:
        conn.execute("INSERT OR IGNORE INTO access_approvals (email_canonical, email, approved_at) VALUES (?, ?, ?)",
                     (inbox, normalize_email(before["email"]), now))
        conn.execute("UPDATE demo_requests SET status = 'approved', decided_at = ? WHERE email_canonical = ? AND status = 'pending'",
                     (now, inbox))
    else:
        conn.execute("DELETE FROM access_approvals WHERE email_canonical = ?", (inbox,))
        _end_sessions_in(conn, user_id)
        conn.execute("UPDATE demo_requests SET status = 'declined', decided_at = ? WHERE email_canonical = ? AND status = 'pending'",
                     (now, inbox))
    _record_event_in(conn, ACCOUNT_EVENTS.get(action, f"admin.{action}"), user_id=actor["id"] if actor is not None else None,
                     email=actor["email"] if actor is not None else None, country=country,
                     detail={"target": before["email"], **({"reason": reason} if reason and not grants and not neutral else {}), **(detail or {})})
    return before


def touch_last_seen(user_id: str, at: str | None = None) -> None:
    with _connect() as conn:
        conn.execute("UPDATE users SET last_seen_at = ? WHERE id = ?", (at or _now(), user_id))


EMAIL_LINK_MINUTES = {"signup": 30}
MAX_LIVE_LINKS = 5            # per inbox: at the cap nothing more is issued (a usable link is never evicted)


class AccountExists(Exception):
    """A sign-up link was completed for an inbox that has an account by now."""


def issue_email_link(purpose: str, email: str, token_hash: str) -> bool:
    """Issues a link (only the hash of its token is stored). False, changing nothing, when this inbox already has
    MAX_LIVE_LINKS live links of this purpose: the earlier ones stay usable."""
    from APP.accounts.access_control import canonical_email
    key, now = canonical_email(email), datetime.now(timezone.utc)
    with _immediate() as conn:
        live = conn.execute("SELECT COUNT(*) FROM email_links WHERE email_canonical = ? AND purpose = ? AND used_at IS NULL AND expires_at > ?",
                            (key, purpose, now.isoformat())).fetchone()[0]
        if live >= MAX_LIVE_LINKS:
            return False
        conn.execute("INSERT INTO email_links (id, purpose, email_canonical, email, token_hash, created_at, expires_at, used_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                     (_new_id(), purpose, key, email, token_hash, now.isoformat(),
                      (now + timedelta(minutes=EMAIL_LINK_MINUTES[purpose])).isoformat()))
    return True


def withdraw_email_link(token_hash: str) -> None:
    """The email carrying this link was not accepted: the link is gone (never usable, never counted)."""
    with _connect() as conn:
        conn.execute("DELETE FROM email_links WHERE token_hash = ? AND used_at IS NULL", (token_hash,))


def read_email_link(token_hash: str, purpose: str | None = None) -> Row | None:
    """The live link for this token hash, or None. Changes nothing: opening a link is only looking."""
    sql = "SELECT * FROM email_links WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?"
    args: list = [token_hash, _now()]
    if purpose is not None:
        sql += " AND purpose = ?"
        args.append(purpose)
    with _connect() as conn:
        return conn.execute(sql, args).fetchone()


def _use_link(conn, token_hash: str, purpose: str) -> Row | None:
    """The one move out of 'issued': used, if it is still live. Its sibling links (same inbox and purpose) end with
    it, in the same transaction."""
    now = _now()
    row = conn.execute("UPDATE email_links SET used_at = ? WHERE token_hash = ? AND purpose = ? AND used_at IS NULL AND expires_at > ? "
                       "RETURNING email, email_canonical", (now, token_hash, purpose, now)).fetchone()
    if row is None:
        return None
    conn.execute("UPDATE email_links SET used_at = ? WHERE purpose = ? AND email_canonical = ? AND used_at IS NULL",
                 (now, purpose, row["email_canonical"]))
    return row


def complete_signup_link(token_hash: str, password_hash: str, status: str) -> str | None:
    """Uses a sign-up link and creates the account in ONE transaction: the link is used only if the account is
    made. Returns the new user's id; None when the link is not live (wrong, used, expired); raises AccountExists
    (and uses nothing) when the inbox has an account by now."""
    from APP.accounts.access_control import canonical_email
    try:
        with _immediate() as conn:
            row = _use_link(conn, token_hash, "signup")
            if row is None:
                return None
            if conn.execute("SELECT 1 FROM users WHERE email_canonical = ?", (canonical_email(row["email"]),)).fetchone():
                raise AccountExists()
            user_id = _insert_user(conn, row["email"], password_hash=password_hash, email_verified=True, status=status)
    except IntegrityError as exc:
        raise AccountExists() from exc
    return user_id


def delete_unverified_user(user_id: str) -> None:
    """Removes a legacy unverified row (one created before sign-ups were held)."""
    with _connect() as conn:
        row = conn.execute("SELECT email_verified FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None or row["email_verified"]:
            return
        for table in _USER_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        if conn.execute("SELECT 1 FROM documents WHERE owner_id = ?", (user_id,)).fetchone():
            return                                          # it holds a document: it is not a ghost
        _service_in(conn)
        conn.execute("DELETE FROM memberships WHERE user_id = ?", (user_id,))
        _delete_plan_rows(conn, user_id)
        _detach_ledger(conn, user_id)
        conn.execute("DELETE FROM workspaces WHERE id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


# --------------------------------------------------------------------------- #
# Events (activity log)
# --------------------------------------------------------------------------- #

def record_event(type: str, *, user_id: str | None = None, email: str | None = None, country: str | None = None,
                 timezone_name: str | None = None, detail: dict | None = None) -> None:
    with _connect() as conn:
        _record_event_in(conn, type, user_id=user_id, email=email, country=country, timezone_name=timezone_name, detail=detail)


def _record_event_in(conn, type: str, *, user_id: str | None = None, email: str | None = None, country: str | None = None,
                     timezone_name: str | None = None, detail: dict | None = None) -> None:
    """Writes an event inside the caller's transaction."""
    import json
    conn.execute(
        "INSERT INTO events (at, type, user_id, email, country, timezone, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (_now(), type, user_id, email, country, timezone_name, json.dumps(detail) if detail else None))


def _audit_in(conn, audit: dict | None, **detail) -> None:
    """An admin action's event, written in the action's own transaction. `audit` is {"type", "user_id", "email", "country", "detail"}
    (APP/admin.py _audit); None writes nothing (a caller that is not an admin action). `detail` adds what only the change knows."""
    if audit is not None:
        _record_event_in(conn, audit["type"], user_id=audit.get("user_id"), email=audit.get("email"), country=audit.get("country"),
                         detail={**(audit.get("detail") or {}), **detail} or None)


# ---- feedback notices: the admin email about one Plus-form submission --------------------------------------------------------
#   owner   feedback_notices (one row per user + submission), made in the same transaction as the saved feedback event
#   states  pending -> claimed (a lease) -> sent | failed ;  pending -> skipped (the person's daily mail cap)
#   moves   claim_feedback_notice: pending, failed or a claimed row whose lease ran out -> claimed (attempts + 1) while attempts < 3,
#           or -> skipped when the person's mails today reached the cap;  finish_feedback_notice: claimed -> sent | failed
#   guard   both run in one transaction under the same advisory lock as the save, and finish is a guarded UPDATE on state = claimed
#   exit    a crash leaves `claimed`; once the lease ends a retry of the same submission claims it again (at-least-once, at most 3
#           attempts); `failed` is retried the same way; the saved feedback is in the admin console whatever happens to the mail
#   retry   the submission id (the person's browser keeps it until the words change)
FEEDBACK_NOTICE_LEASE_SECONDS = 120      # how long one attempt to mail owns the notice
FEEDBACK_NOTICE_MAX_ATTEMPTS = 3
FEEDBACK_MAILS_PER_DAY = 3               # mails one person can cause a day (the rest are saved and shown in the admin console)


def _feedback_lock(conn, user_id: str, submission_id: str) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (f"upgrade:{user_id}:{submission_id}",))


def save_upgrade_feedback(user_id: str, workspace_id: str, submission_id: str, feedback: str, pay: list[str] | None = None,
                          notify: bool = False) -> str:
    """Serialize retries for one actor and submission and keep the first saved content. Returns "new" when this call saved it,
    "repeat" for a retry with the same content, "conflict" for the same submission id with other content. A new submission also
    gets its notice row (state pending) in the same transaction, so a crash right after the save still leaves a mail to send."""
    with _connect() as conn:
        _service_in(conn)
        _feedback_lock(conn, user_id, submission_id)
        previous = conn.execute(
            "SELECT detail FROM events WHERE type = 'plan.upgrade_feedback' AND user_id = ? "
            "AND json_extract(detail, '$.submission_id') = ?",
            (user_id, submission_id),
        ).fetchone()
        detail = {"workspace_id": workspace_id, "submission_id": submission_id, "feedback": feedback,
                  "pay": list(pay or []), "notify": bool(notify)}
        if previous is not None:
            return "repeat" if json.loads(previous["detail"]) == detail else "conflict"
        _record_event_in(conn, "plan.upgrade_feedback", user_id=user_id, detail=detail)
        now = datetime.now(timezone.utc)
        conn.execute("INSERT INTO feedback_notices (user_id, submission_id, state, created_at, updated_at) VALUES (?, ?, 'pending', ?, ?)",
                     (user_id, submission_id, now, now))
        return "new"


def claim_feedback_notice(user_id: str, submission_id: str, *, day_start) -> bool:
    """True when the caller may now send the admin email for this submission (and owns it for the lease); False when it must not:
    already sent or skipped, another attempt holds the lease, the attempts are used up, or the person has already caused
    FEEDBACK_MAILS_PER_DAY mails since `day_start` (the notice is then marked skipped for good)."""
    with _connect() as conn:
        _service_in(conn)
        _feedback_lock(conn, user_id, submission_id)
        row = conn.execute("SELECT state, attempts, claimed_until FROM feedback_notices WHERE user_id = ? AND submission_id = ?",
                           (user_id, submission_id)).fetchone()
        now = datetime.now(timezone.utc)
        if row is None or row["state"] in ("sent", "skipped") or row["attempts"] >= FEEDBACK_NOTICE_MAX_ATTEMPTS:
            return False
        if row["state"] == "claimed" and row["claimed_until"] > now:
            return False
        if row["attempts"] == 0:
            mailed = conn.execute("SELECT COUNT(*) FROM feedback_notices WHERE user_id = ? AND submission_id <> ? AND attempts > 0 "
                                  "AND updated_at >= ? AND state IN ('claimed', 'sent')", (user_id, submission_id, day_start)).fetchone()[0]
            if mailed >= FEEDBACK_MAILS_PER_DAY:
                conn.execute("UPDATE feedback_notices SET state = 'skipped', updated_at = ? WHERE user_id = ? AND submission_id = ? "
                             "AND state = 'pending'", (now, user_id, submission_id))
                return False
        return conn.execute(
            "UPDATE feedback_notices SET state = 'claimed', attempts = attempts + 1, claimed_until = ?, updated_at = ? "
            "WHERE user_id = ? AND submission_id = ? AND state IN ('pending', 'claimed', 'failed')",
            (now + timedelta(seconds=FEEDBACK_NOTICE_LEASE_SECONDS), now, user_id, submission_id)).rowcount == 1


def finish_feedback_notice(user_id: str, submission_id: str, sent: bool) -> bool:
    """The email service's answer for a claimed notice: sent, or failed (which a retry may try again)."""
    with _connect() as conn:
        _service_in(conn)
        return conn.execute(
            "UPDATE feedback_notices SET state = ?, updated_at = ? WHERE user_id = ? AND submission_id = ? AND state = 'claimed'",
            ("sent" if sent else "failed", datetime.now(timezone.utc), user_id, submission_id)).rowcount == 1


# ---- platform safety (story 3.3): the budget state, the kill switches, the key register, the alert claims ---------------------
# State design: docs/STATE-REGISTER-3.3.md. Every function here runs in service mode; each change and its audit event is ONE transaction.
#
# budget  owner   platform_budget, one row (id 'site'): state, the window it was decided for, since when, why
#         states  open | warning | paused_free
#         moves   any state to any other, only through budget_move (called by APP/ai/budget.py move, which evaluate() uses)
#         guard   UPDATE ... WHERE id = 'site' AND state = <from>: of two evaluators crossing the line, one changes the row
#         effects the budget.moved event and, for a move to warning or paused_free, the alert mark (bucket = the window), same transaction
#         exit    evaluate runs after every Azure settle, on every free call while the state is not open, and on the minute tick
#         retry   the window is the alert mark's bucket, so one crossing sends one email however often it is evaluated
# switch  owner   platform_switches: a row exists while the switch is ON (no row = OFF), key (scope_kind, scope_id)
#         moves   off -> on is INSERT ... ON CONFLICT DO NOTHING, on -> off is DELETE; only through switch_set
#         guard   the primary key: of two admins at once exactly one statement changes a row, the other writes nothing and no event
#         effects the switch.changed event, same transaction
#         exit    nothing in memory: every paid call reads the table (safety_gate), a switch holds across restarts
#         retry   an optional operation id is kept in the event; the same id again changes nothing
# alert   owner   alert_marks (kind, bucket); a mark is never changed, marks older than 7 days are deleted by the next claim
#         moves   absent -> marked, INSERT ... ON CONFLICT DO NOTHING: the caller whose insert lands owns the email
#         exit    a crash between the mark and the mail loses that bucket's email; the next hour has a new bucket and alerts again
BUDGET_STATES = ("open", "warning", "paused_free")
ALERT_MARKS_KEPT_DAYS = 7


def budget_row() -> dict:
    """The one budget row: {"state", "window", "since" (a datetime or None), "reason"}. A missing row reads as open."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT state, budget_window, state_since, reason FROM platform_budget WHERE id = 'site'").fetchone()
    return {"state": "open", "window": "", "since": None, "reason": ""} if row is None else {
        "state": row["state"], "window": row["budget_window"], "since": row["state_since"], "reason": row["reason"]}


def safety_gate(workspace_id: str, user_id: str | None, feature: str) -> dict:
    """What gateway.policy_check needs, in ONE statement per paid call: the workspace's plan, the budget row's state and window, and
    `blocked`, the kind of the switch that is on for this call ('user' first, else all_free, plan or feature), or None. All three are
    primary-key lookups; a workspace with no plan row has plan None (only a user or feature switch can match it)."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute(
            "SELECT wp.plan_id AS plan, b.state AS budget, b.budget_window AS budget_window, "
            "(SELECT s.scope_kind FROM platform_switches s WHERE (s.scope_kind = 'all_free' AND wp.plan_id IN ('free', 'organization')) "
            "OR (s.scope_kind = 'plan' AND s.scope_id = wp.plan_id) OR (s.scope_kind = 'feature' AND s.scope_id = ?) "
            "OR (s.scope_kind = 'user' AND s.scope_id = ?) ORDER BY CASE s.scope_kind WHEN 'user' THEN 0 ELSE 1 END LIMIT 1) AS blocked "
            "FROM (SELECT 1) x LEFT JOIN workspace_plans wp ON wp.workspace_id = ? LEFT JOIN platform_budget b ON b.id = 'site'",
            (feature, user_id or "", workspace_id)).fetchone()
    return {"plan": row["plan"], "budget": row["budget"] or "open", "window": row["budget_window"] or "", "blocked": row["blocked"]}


def azure_spend(day_start: datetime, month_start: datetime) -> tuple[int, int]:
    """Micro-USD of Azure calls held or settled since `day_start` and since `month_start`: what the budget compares with the caps.
    Read-only, no lock (ledger_reserve_azure takes the lock when it reserves)."""
    with _connect() as conn:
        _service_in(conn)
        day, month = conn.execute(
            "SELECT CAST(COALESCE(SUM(estimated_micro_usd) FILTER (WHERE created_at >= ?), 0) AS bigint), "
            "CAST(COALESCE(SUM(estimated_micro_usd), 0) AS bigint) FROM ledger_entries "
            "WHERE azure_feature IS NOT NULL AND state IN ('reserved', 'settled') AND created_at >= ?", (day_start, month_start)).fetchone()
    return int(day), int(month)


def spend_since(start: datetime, end: datetime) -> tuple[int, dict | None]:
    """Micro-USD held or settled in ledger lines created in [start, end), and the one person who spent most in it ({"id", "email",
    "micro_usd"}, or None). Sums only: for the hourly spend alerts. Lines with no person (an account since deleted) are in the total."""
    with _connect() as conn:
        _service_in(conn)
        total = conn.execute("SELECT CAST(COALESCE(SUM(estimated_micro_usd), 0) AS bigint) FROM ledger_entries "
                             "WHERE state IN ('reserved', 'settled') AND created_at >= ? AND created_at < ?", (start, end)).fetchone()[0]
        top = conn.execute("SELECT l.user_id AS id, u.email AS email, CAST(SUM(l.estimated_micro_usd) AS bigint) AS micro_usd "
                           "FROM ledger_entries l JOIN users u ON u.id = l.user_id "
                           "WHERE l.state IN ('reserved', 'settled') AND l.created_at >= ? AND l.created_at < ? "
                           "GROUP BY l.user_id, u.email ORDER BY micro_usd DESC LIMIT 1", (start, end)).fetchone()
    return int(total), None if top is None else dict(top)


def signups_since(start: str) -> int:
    """Accounts created at or after `start` (an ISO time): for the sign-up alert."""
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM users WHERE created_at >= ?", (start,)).fetchone()[0]


def _alert_mark_in(conn, kind: str, bucket: str) -> bool:
    """Claims (kind, bucket) in the caller's transaction: True for the one caller whose insert lands. Also forgets old marks."""
    now = datetime.now(timezone.utc)
    conn.execute("DELETE FROM alert_marks WHERE created_at < ?", (now - timedelta(days=ALERT_MARKS_KEPT_DAYS),))
    return conn.execute("INSERT INTO alert_marks (kind, bucket, created_at) VALUES (?, ?, ?) ON CONFLICT (kind, bucket) DO NOTHING",
                        (kind, bucket, now)).rowcount == 1


def alert_mark(kind: str, bucket: str) -> bool:
    """True when the caller may now send this alert (nobody has claimed (kind, bucket)); False when it was already claimed."""
    with _connect() as conn:
        _service_in(conn)
        return _alert_mark_in(conn, kind, bucket)


def budget_move(frm: str, to: str, window: str, reason: str, *, alert_kind: str | None) -> tuple[bool, bool]:
    """The ONE move of the budget state. Returns (moved, alerted): moved is False (and nothing is written) when the row is no longer
    in `frm`; alerted is True when this call also made the alert mark for `alert_kind` in `window`, so its caller sends the email.
    ValueError for an unknown state or a move to the state it is in."""
    if frm not in BUDGET_STATES or to not in BUDGET_STATES or frm == to:
        raise ValueError(f"not a budget move: {frm!r} -> {to!r}")
    with _connect() as conn:
        _service_in(conn)
        if conn.execute("UPDATE platform_budget SET state = ?, budget_window = ?, state_since = ?, reason = ? WHERE id = 'site' AND state = ?",
                        (to, window, datetime.now(timezone.utc), reason, frm)).rowcount != 1:
            return False, False
        _record_event_in(conn, "budget.moved", detail={"from": frm, "to": to, "window": window, "reason": reason, "by": "system:budget"})
        return True, alert_kind is not None and _alert_mark_in(conn, alert_kind, window)


class OperationReused(Exception):
    """An operation id that was already used for a different change: refused, never taken for a retry."""


def _seen_operation(conn, type: str, operation_id: str | None) -> dict | None:
    """Takes this operation id's lock for the transaction and returns the detail of the event that already carries it (a retry), or
    None when it is new. The caller compares that detail with what it was asked now: the same id for another change is
    OperationReused, never a quiet repeat."""
    if operation_id is None:
        return None
    import json
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("operation:" + operation_id,))
    row = conn.execute("SELECT detail FROM events WHERE type = ? AND json_extract(detail, '$.operation_id') = ? LIMIT 1",
                       (type, operation_id)).fetchone()
    return None if row is None else json.loads(row[0])


def switch_set(kind: str, scope_id: str, on: bool, reason: str, by: str, operation_id: str | None = None) -> bool:
    """The ONE move of a switch: on inserts its row, off deletes it, with the switch.changed event, in one transaction. True when this
    call changed something; False (nothing written, no event) when the switch was already in that state or this operation id was
    already applied. LookupError for an unknown plan or user (the caller has checked kind and feature). A user switch takes a shared
    lock on the user's row, so a deletion that runs now waits for this commit and then removes the switch (delete_user_rows)."""
    with _connect() as conn:
        _service_in(conn)
        earlier = _seen_operation(conn, "switch.changed", operation_id)
        if earlier is not None:
            if (earlier.get("scope_kind"), earlier.get("scope_id"), earlier.get("on")) != (kind, scope_id, on):
                raise OperationReused(operation_id)
            return False
        target = None
        if kind == "plan":
            found = conn.execute("SELECT name FROM plans WHERE id = ?", (scope_id,)).fetchone()
        elif kind == "user":
            found = conn.execute("SELECT email FROM users WHERE id = ? FOR SHARE", (scope_id,)).fetchone()
        else:
            found = (scope_id,)
        if found is None:
            raise LookupError(f"unknown {kind}")
        if kind == "user":
            target = found["email"]
        if on:
            changed = conn.execute("INSERT INTO platform_switches (scope_kind, scope_id, reason, changed_by, changed_at) VALUES (?, ?, ?, ?, ?) "
                                   "ON CONFLICT (scope_kind, scope_id) DO NOTHING", (kind, scope_id, reason, by, datetime.now(timezone.utc))).rowcount == 1
        else:
            changed = conn.execute("DELETE FROM platform_switches WHERE scope_kind = ? AND scope_id = ?", (kind, scope_id)).rowcount == 1
        if changed:
            _record_event_in(conn, "switch.changed", detail={"scope_kind": kind, "scope_id": scope_id, **({"target": target} if target else {}),
                                                             "on": on, "reason": reason, "by": by,
                                                             **({"operation_id": operation_id} if operation_id else {})})
        return changed


def switch_rows() -> list[dict]:
    """Every switch that is on, oldest first, with the name to show for it (a plan's name, a user's email; None for the others)."""
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute(
            "SELECT s.scope_kind, s.scope_id, s.reason, s.changed_by, s.changed_at, "
            "CASE s.scope_kind WHEN 'plan' THEN (SELECT p.name FROM plans p WHERE p.id = s.scope_id) "
            "WHEN 'user' THEN (SELECT u.email FROM users u WHERE u.id = s.scope_id) END AS name "
            "FROM platform_switches s ORDER BY s.changed_at, s.scope_kind, s.scope_id").fetchall()
    return [dict(r) for r in rows]


def key_rotation_rows() -> dict[str, date]:
    """{key name: the date its last rotation was recorded}. Names and dates only: the app never sees a key."""
    with _connect() as conn:
        _service_in(conn)
        return {r["name"]: r["rotated_on"] for r in conn.execute("SELECT name, rotated_on FROM key_rotations").fetchall()}


def key_record(name: str, rotated_on: date, reason: str, by: str, operation_id: str | None = None) -> bool:
    """Records that the key `name` was rotated on `rotated_on`, with the key.rotated event, in one transaction. Two records of one key
    take turns (a per-key lock), so the event's "from" is what the row held. False (nothing written) when the row already holds this
    date or this operation id was already applied."""
    with _connect() as conn:
        _service_in(conn)
        earlier = _seen_operation(conn, "key.rotated", operation_id)
        if earlier is not None:
            if (earlier.get("name"), earlier.get("to")) != (name, rotated_on.isoformat()):
                raise OperationReused(operation_id)
            return False
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("key:" + name,))
        old = conn.execute("SELECT rotated_on FROM key_rotations WHERE name = ?", (name,)).fetchone()
        if old is not None and old["rotated_on"] == rotated_on:
            return False
        conn.execute("INSERT INTO key_rotations (name, rotated_on, noted_by, noted_at) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (name) DO UPDATE SET rotated_on = EXCLUDED.rotated_on, noted_by = EXCLUDED.noted_by, noted_at = EXCLUDED.noted_at",
                     (name, rotated_on, by, datetime.now(timezone.utc)))
        _record_event_in(conn, "key.rotated", detail={"name": name, "from": old["rotated_on"].isoformat() if old else None,
                                                      "to": rotated_on.isoformat(), "reason": reason, "by": by,
                                                      **({"operation_id": operation_id} if operation_id else {})})
        return True


# ---- plans and entitlements (T3.2.1): service-mode functions, the only writers of these tables after the seeds -------------
# Each change and its activity event are ONE transaction, and two changes to one workspace take turns (a per-workspace lock), so
# the "from" in an event is always what the row held when this change ran.

def entitlement_rows(workspace_id: str) -> list[tuple]:
    """(scope_kind, key, value as JSON text) for this workspace: its own overrides and its plan's values, in one statement, so they
    come from one snapshot. Read fresh on every call (APP/accounts/entitlements.py effective)."""
    with _connect() as conn:
        _service_in(conn)
        return [tuple(r) for r in conn.execute(
            "SELECT scope_kind, key, value FROM entitlements WHERE (scope_kind = 'workspace' AND scope_id = ?) "
            "OR (scope_kind = 'plan' AND scope_id = (SELECT plan_id FROM workspace_plans WHERE workspace_id = ?))",
            (workspace_id, workspace_id)).fetchall()]


def _lock_workspace_entitlements(conn, workspace_id: str) -> str | None:
    """Takes this workspace's entitlement lock for the transaction and returns the workspace's kind, or None if it does not exist."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("entitlements:" + workspace_id,))
    row = conn.execute("SELECT kind FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    return row["kind"] if row else None


def _plan_event(conn, type: str, workspace_id: str, kind: str, detail: dict, by: str, reason: str) -> None:
    # A personal workspace's id is its user's id, so the person's own activity feed shows it; a team's has no user.
    _record_event_in(conn, type, user_id=workspace_id if kind == "personal" else None,
                     detail={"workspace_id": workspace_id, **detail, "by": by, "reason": reason})


def assign_plan(workspace_id: str, plan_id: str, by: str, reason: str) -> None:
    """Moves a workspace onto a plan (its one row), with the plan.changed event, in one transaction. An unknown workspace or plan is
    refused (EntitlementError) before anything is written."""
    from APP.accounts import entitlements
    entitlements.check_audit(by, reason)
    with _connect() as conn:
        _service_in(conn)
        kind = _lock_workspace_entitlements(conn, workspace_id)
        if kind is None:
            raise entitlements.NotFound("unknown workspace")
        if conn.execute("SELECT 1 FROM plans WHERE id = ?", (plan_id,)).fetchone() is None:
            raise entitlements.NotFound("unknown plan")
        old = conn.execute("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (workspace_id,)).fetchone()
        conn.execute("INSERT INTO workspace_plans (workspace_id, plan_id, changed_at, changed_by) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT (workspace_id) DO UPDATE SET plan_id = EXCLUDED.plan_id, changed_at = EXCLUDED.changed_at, "
                     "changed_by = EXCLUDED.changed_by", (workspace_id, plan_id, _now(), by))
        _plan_event(conn, "plan.changed", workspace_id, kind, {"from": old["plan_id"] if old else None, "to": plan_id}, by, reason)


def set_override(workspace_id: str, key: str, value, by: str, reason: str) -> None:
    """Sets one workspace's own value for a key (it beats the plan's), with the entitlement.override_set event, in one transaction.
    An unknown key, a value outside the registry's range, or an unknown workspace is refused before anything is written."""
    from APP.accounts import entitlements
    entitlements.check_audit(by, reason)
    value = entitlements.validate(key, value)
    with _connect() as conn:
        _service_in(conn)
        kind = _lock_workspace_entitlements(conn, workspace_id)
        if kind is None:
            raise entitlements.NotFound("unknown workspace")
        old = conn.execute("SELECT value FROM entitlements WHERE scope_kind = 'workspace' AND scope_id = ? AND key = ?", (workspace_id, key)).fetchone()
        conn.execute("INSERT INTO entitlements (scope_kind, scope_id, key, value, reason, set_by, set_at) VALUES ('workspace', ?, ?, ?, ?, ?, ?) "
                     "ON CONFLICT (scope_kind, scope_id, key) DO UPDATE SET value = EXCLUDED.value, reason = EXCLUDED.reason, "
                     "set_by = EXCLUDED.set_by, set_at = EXCLUDED.set_at", (workspace_id, key, json.dumps(value), reason, by, _now()))
        _plan_event(conn, "entitlement.override_set", workspace_id, kind,
                    {"key": key, "from": json.loads(old["value"]) if old else None, "to": value}, by, reason)


def clear_override(workspace_id: str, key: str, by: str, reason: str) -> bool:
    """Removes one workspace's own value for a key, so its plan's applies again, with the entitlement.override_cleared event, in one
    transaction. True if there was an override; False (and no event) if there was none. An unknown key or workspace is refused."""
    from APP.accounts import entitlements
    entitlements.check_audit(by, reason)
    if key not in entitlements.KEYS:
        raise entitlements.EntitlementError(f"unknown entitlement key: {key!r}", key)
    with _connect() as conn:
        _service_in(conn)
        kind = _lock_workspace_entitlements(conn, workspace_id)
        if kind is None:
            raise entitlements.NotFound("unknown workspace")
        old = conn.execute("DELETE FROM entitlements WHERE scope_kind = 'workspace' AND scope_id = ? AND key = ? RETURNING value",
                           (workspace_id, key)).fetchone()
        if old is None:
            return False
        _plan_event(conn, "entitlement.override_cleared", workspace_id, kind, {"key": key, "from": json.loads(old["value"]), "to": None}, by, reason)
        return True


# ---- the admin console's reads and the one plan edit (T3.2.7) ---------------------------------------------------------------
# No new state: a plan's values are current rows in `entitlements` (scope 'plan'), changed ONLY by update_plan below (one writer),
# audited by one plan.changed event written in the same transaction. Two edits of one plan take turns (a per-plan lock), so the
# "from" in an event is what the rows held when that edit ran.

def list_plans() -> list[dict]:
    """Every plan (the hidden Internal one too) with its values, in display order."""
    with _connect() as conn:
        _service_in(conn)
        plans = [dict(r) for r in conn.execute("SELECT id, name, visible, sort_order FROM plans ORDER BY sort_order, id").fetchall()]
        values: dict = {}
        for r in conn.execute("SELECT scope_id, key, value FROM entitlements WHERE scope_kind = 'plan'").fetchall():
            values.setdefault(r["scope_id"], {})[r["key"]] = json.loads(r["value"])
    from APP.accounts import entitlements
    return [{**p, "visible": bool(p["visible"]), "values": {k: v for k, v in values.get(p["id"], {}).items() if k in entitlements.KEYS}} for p in plans]


def update_plan(plan_id: str, values: dict, by: str, reason: str) -> dict:
    """Changes some of a plan's values (the keys not named keep theirs), with ONE plan.changed event listing each [from, to], in one
    transaction. A value equal to what is stored writes nothing, and if none differs there is no event. Every key and value is
    checked first, so one bad value writes none. Unknown plan: NotFound. Returns the plan as list_plans() shows it."""
    from APP.accounts import entitlements
    entitlements.check_audit(by, reason)
    if not isinstance(values, dict) or not values:
        raise entitlements.EntitlementError("at least one value is required", "values")
    values = {key: entitlements.validate(key, value) for key, value in values.items()}
    with _connect() as conn:
        _service_in(conn)
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("plan:" + plan_id,))
        if conn.execute("SELECT 1 FROM plans WHERE id = ?", (plan_id,)).fetchone() is None:
            raise entitlements.NotFound("unknown plan")
        stored = {r["key"]: json.loads(r["value"]) for r in conn.execute(
            "SELECT key, value FROM entitlements WHERE scope_kind = 'plan' AND scope_id = ?", (plan_id,)).fetchall()}
        changed = {key: [stored.get(key), value] for key, value in values.items() if stored.get(key) != value}
        for key, (_, value) in changed.items():
            conn.execute("INSERT INTO entitlements (scope_kind, scope_id, key, value, reason, set_by, set_at) VALUES ('plan', ?, ?, ?, ?, ?, ?) "
                         "ON CONFLICT (scope_kind, scope_id, key) DO UPDATE SET value = EXCLUDED.value, reason = EXCLUDED.reason, "
                         "set_by = EXCLUDED.set_by, set_at = EXCLUDED.set_at", (plan_id, key, json.dumps(value), reason, by, _now()))
        if changed:
            _record_event_in(conn, "plan.changed", detail={"plan_id": plan_id, "changed": changed, "by": by, "reason": reason})
    return next(p for p in list_plans() if p["id"] == plan_id)


def workspace_overrides(workspace_id: str) -> dict:
    """This workspace's own values, {key: {value, reason, set_by, set_at}}, for the admin console. Read-only."""
    with _connect() as conn:
        _service_in(conn)
        rows = conn.execute("SELECT key, value, reason, set_by, set_at FROM entitlements WHERE scope_kind = 'workspace' AND scope_id = ? "
                            "ORDER BY key", (workspace_id,)).fetchall()
    return {r["key"]: {"value": json.loads(r["value"]), "reason": r["reason"], "set_by": r["set_by"], "set_at": r["set_at"]} for r in rows}


def admin_ledger(workspace_id: str | None, feature: str | None, day: str | None, *, zone: str, today: str, month_start: str,
                 limit: int = 1000) -> dict:
    """The admin's ledger viewer: SETTLED entries only (what was spent; reserved and released cost nothing yet or ever), summed per
    local day and feature, newest day first, plus today's and this month's totals for the same workspace and feature (the day filter
    does not narrow the totals). Sums and counts only: no entry id, request id, user, document or text ever leaves here. `zone` is
    the one allowance timezone; `today` and `month_start` are local dates (YYYY-MM-DD) in it."""
    where, args = ["state = 'settled'"], []
    if workspace_id is not None:
        where.append("workspace_id = ?")
        args.append(workspace_id)
    if feature is not None:
        where.append("COALESCE(azure_feature, feature) = ?")
        args.append(feature)
    local_day = "to_char(created_at AT TIME ZONE ?, 'YYYY-MM-DD')"
    sums = ("CAST(COUNT(*) FILTER (WHERE azure_feature IS NULL OR azure_feature = 'system') AS bigint), CAST(COALESCE(SUM(charged_credits), 0) AS bigint), CAST(COALESCE(SUM(input_tokens), 0) AS bigint), "
            "CAST(COALESCE(SUM(output_tokens), 0) AS bigint), CAST(COALESCE(SUM(estimated_micro_usd), 0) AS bigint)")
    with _connect() as conn:
        _service_in(conn)
        day_sql = f" AND {local_day} = ?" if day is not None else ""
        rows = conn.execute(
            f"SELECT {local_day} AS day, COALESCE(azure_feature, feature) AS report_feature, {sums} FROM ledger_entries WHERE {' AND '.join(where)}{day_sql} "
            f"GROUP BY 1, 2 ORDER BY 1 DESC, 2 LIMIT ?",
            (zone, *args, *((zone, day) if day is not None else ()), limit)).fetchall()
        totals = {}
        for name, since in (("today", today), ("month", month_start)):
            row = conn.execute(f"SELECT COALESCE(SUM(charged_credits), 0), COALESCE(SUM(estimated_micro_usd), 0) FROM ledger_entries "
                               f"WHERE {' AND '.join(where)} AND {local_day} >= ?", (*args, zone, since)).fetchone()
            totals[name] = {"credits": int(row[0]), "estimated_micro_usd": int(row[1])}
    return {"rows": [{"day": r[0], "feature": r[1], "entries": int(r[2]), "credits": int(r[3]), "input_tokens": int(r[4]),
                      "output_tokens": int(r[5]), "estimated_micro_usd": int(r[6])} for r in rows], **totals}


# ---- the ledger (T3.2.2) ---------------------------------------------------------------------------------------------------
# STATE DESIGN (the gate; docs/EPIC3-3.2-PLAN.md section 4, written before the code).
#
#   Owner       ledger_entries.state. Moved only by _ledger_move, which only the functions below call.
#   States      reserved (a call may happen) -> settled or released. Both are final.
#   Moves       LEDGER_MOVES: reserved->settled (the call finished: ledger_settle, or ledger_expire on an entry marked paid),
#               reserved->released (the call cost nothing: ledger_release, or ledger_expire on an entry never marked paid; both
#               only when paid_started_at IS NULL: a paid entry is never released, it can only be settled).
#               A settled or released entry never moves again. An adjustment is born settled (ledger_adjust), a row, not a move.
#   Guard       UPDATE ... WHERE id = ? AND state = 'reserved'. Zero rows means somebody else moved it: the caller gets False.
#               The reservation is one transaction under a per-workspace advisory lock, two-argument form
#               (LEDGER_LOCK_NS, hashtext(workspace)), so it cannot collide with lock 1, 'catalog:' or 'denial-burst:'.
#   Paid marker paid_started_at is a fact on a reserved entry, not a state: one guarded write, WHERE state = 'reserved' AND
#               expires_at > now AND paid_started_at IS NULL. Zero rows means the paid call must not go out; only the first marker wins.
#   Effects     Settle writes the charge (clamped to what was reserved), tokens, micro-USD, measured (true only when a provider
#               reported usage) and the time. Release writes release_reason and the time. Each is in the same statement as the move.
#   Exit        Every reserved entry has expires_at. ledger_expire applies the rule by AGE, never "everything at start": paid_started_at
#               set means settle at the reserved amount (a paid call may have happened), not measured; not set means release,
#               reason 'expired'. It is safe to run twice or from two places at once: the guard lets exactly one caller move an entry.
#   Retry key   (workspace_id, request_id, call_seq) is unique. Reserving the same key again returns the existing entry.
#   Tests       tests/test_ledger.py: each move, each refused move, clamp, expire with and without the paid flag, two callers at once,
#               the one-place source check, the lock namespace, a normal request refused by the database.
#   Not yet     Nothing here enforces a limit or reads the old counters (T3.2.3 reserves under limits, T3.2.7 cuts over). ledger_reserve
#               takes the workspace lock now so that T3.2.3 adds its check inside the same transaction.

#   T3.2.3     ledger_reserve(limits=...) checks, INSIDE the same locked transaction, that the new amount fits under every limit given
#               (credit points or units summed over a window, from the ledger); the first limit it does not fit raises
#               LedgerLimitReached and writes nothing. It first expires that workspace's old entries by age, and a replay of an
#               existing key returns the entry without a second check. ledger_refund writes a negative adjustment under the same
#               lock, once per request (key 'refund:<request>') and no more than `cap` a day.

#   T3.2.5     Request caps, derived from the ledger (no state column, no counter): "in flight" is a question entry that is reserved
#               and unexpired, counted per workspace and per user across all workspaces; questions per hour and per document are
#               counts of non-released question entries in a window. All are checked inside ledger_reserve, under the locks. LOCK
#               ORDER, everywhere: the user's lock (LEDGER_USER_LOCK_NS, taken only when a 'concurrent' limit is given), then the
#               workspace's (LEDGER_LOCK_NS), never the other way round and never nested with _immediate(). A refusal raises before
#               the INSERT, so it leaves nothing reserved. The exit of an in-flight question is its entry's: settle, release, or
#               ledger_expire by age.

class LedgerLimit(NamedTuple):
    """One limit a reservation must fit under. `metric` 'credits' or 'units': summed over entries created since `since` (optionally
    of one feature) plus the new amount must not exceed `limit`. With `window_seconds` the window is a rolling one that starts
    AFTER `since` (an entry exactly that old has left it) and a refusal says how long until its oldest entry leaves. With `documents`
    (units only) the count is of non-released entries of the feature that name each document, one question being one. Metric
    'concurrent' (T3.2.5): fewer than `limit` entries of the feature may be reserved and unexpired at `since` (the reserve's own
    time), in this workspace and, across every workspace, for the asking user. A per-member concurrency limit counts only
    the asking user across workspaces. Both checks use existing locks, with the user's lock taken first."""
    key: str
    metric: str
    limit: int
    since: datetime
    feature: str | None = None
    window_seconds: int | None = None
    documents: tuple = ()
    per_member: bool = False       # count only the reserving member's own entries (organizations: every member has their own window)
    block: bool = False            # `since` is the start of the workspace's (member's) running five hours, found inside the lock (_credit_block)
    resets: datetime | None = None  # when this window's use is given back, for the refusal (a block's is found inside the lock)


class LedgerLimitReached(Exception):
    """The reservation does not fit. `key` names the limit (credits_per_day, credits_per_week, uploads_per_day, questions_per_hour,
    questions_per_document, concurrent). `retry_after_seconds` is set for a rolling window (0: the caller knows the wait)."""
    def __init__(self, key: str, used: int, limit: int, retry_after_seconds: int = 0, *, pool_scope: str | None = None,
                 resets_at: datetime | None = None):
        super().__init__(f"{key}: {used} of {limit} used")
        self.key, self.used, self.limit, self.retry_after_seconds = key, used, limit, retry_after_seconds
        self.pool_scope, self.resets_at = pool_scope, resets_at


LEDGER_LOCK_NS = 0x4C45                         # the first argument of the two-argument advisory lock: never 1
LEDGER_USER_LOCK_NS = 0x4C46                    # the per-user lock of the concurrency cap. ORDER everywhere: this one, then the workspace's
LEDGER_FEATURES = ("question", "rewrite", "repair", "embedding", "upload", "ocr", "ocr_image", "categorize", "diagram", "system", "adjustment")
LEDGER_POOL_LOCK_NS = 0x4C47                    # after the person and workspace locks
LEDGER_MOVES = {("reserved", "settled"), ("reserved", "released")}
_LEDGER_COLUMNS = ("id, workspace_id, user_id, feature, model, state, request_id, call_seq, reserved_units, reserved_credits, "
                   "charged_units, charged_credits, input_tokens, output_tokens, estimated_micro_usd, measured, paid_started_at, "
                   "expires_at, release_reason, adjust_reason, created_at, settled_at, pool_amount")


def _ledger_count(name: str, value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a whole number of at least 0")
    return value


def _ledger_lock(conn, workspace_id: str) -> None:
    """The workspace's ledger lock for this transaction, and the check that the workspace exists."""
    conn.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (LEDGER_LOCK_NS, workspace_id))
    if conn.execute("SELECT 1 FROM workspaces WHERE id = ?", (workspace_id,)).fetchone() is None:
        raise ValueError("unknown workspace")


def _ledger_entry(conn, workspace_id: str, request_id: str, call_seq: int) -> dict:
    return dict(conn.execute(f"SELECT {_LEDGER_COLUMNS} FROM ledger_entries WHERE workspace_id = ? AND request_id = ? AND call_seq = ?",
                             (workspace_id, request_id, call_seq)).fetchone())


def _ledger_move(conn, entry_id: str, frm: str, to: str, set_sql: str, params: tuple = (), *, now=None,
                 guard: str = "", guard_params: tuple = ()) -> bool:
    """THE one place an entry's state changes. Refuses a move that is not in LEDGER_MOVES; otherwise one guarded statement,
    true if this call moved it and false if the entry was not in `frm` (or `guard` did not hold). set_sql and guard are written
    by the functions in this module, never from a caller's input."""
    if (frm, to) not in LEDGER_MOVES:
        raise ValueError(f"an entry cannot move from {frm!r} to {to!r}")
    return conn.execute(
        f"UPDATE ledger_entries SET state = ?, settled_at = ?, {set_sql} WHERE id = ? AND state = ? {guard}",
        (to, now or datetime.now(timezone.utc), *params, entry_id, frm, *guard_params)).rowcount == 1


CREDIT_BLOCK = timedelta(hours=5)
_CREDIT_LOOKBACK = timedelta(days=8)
_SPENDS = "state <> 'released' AND (CASE state WHEN 'settled' THEN charged_credits ELSE reserved_credits END) > 0"


def _credit_block(conn, workspace_id: str, user_id: str | None, now: datetime, period: timedelta = CREDIT_BLOCK) -> datetime | None:
    """When the five hours a workspace (in an organization: a member) is in at `now` began, or None when none is running (its next
    question starts one). Owner's rule, 2026-12-01: five hours start at the first entry that spends points and end exactly `period`
    later; the next five hours start at the next such entry. Worked out from the ledger on every call, so the ledger stays the only
    record. An entry with nothing spent in the `period` before it always starts a block, so the walk starts at the latest one."""
    who, args = ("AND user_id = ?", (user_id,)) if user_id else ("", ())

    def times(since: datetime) -> list:
        return [row[0] for row in conn.execute(
            f"SELECT created_at FROM ledger_entries WHERE workspace_id = ? {who} AND {_SPENDS} AND created_at > ? AND created_at <= ? "
            "ORDER BY created_at", (workspace_id, *args, since, now)).fetchall()]
    lookback = now - _CREDIT_LOOKBACK
    found, anchor = times(lookback), None
    for i in range(len(found) - 1, -1, -1):
        if found[i] - period > lookback and (i == 0 or found[i] - found[i - 1] >= period):
            anchor = i
            break
    if anchor is None and found:                        # spending with no five-hour pause in 8 days: walk from the very first entry
        found, anchor = times(datetime(1, 1, 1, tzinfo=timezone.utc)), 0
    if not found:
        return None
    start = found[anchor]
    for at in found[anchor + 1:]:
        if at >= start + period:
            start = at
    return start if start + period > now else None


def ledger_recent_users(workspace_id: str, since: datetime) -> list[str]:
    """Who has ledger entries in a workspace since `since` (members who have left included: what they spent still counts)."""
    with _connect() as conn:
        _service_in(conn)
        return [row[0] for row in conn.execute("SELECT DISTINCT user_id FROM ledger_entries WHERE workspace_id = ? AND created_at > ? "
                                               "AND user_id IS NOT NULL ORDER BY 1", (workspace_id, since)).fetchall()]


def credit_block(workspace_id: str, now: datetime | None = None, *, user_id: str | None = None) -> datetime | None:
    """_credit_block for a reader outside a reservation (the allowance page, a refusal's reset time)."""
    with _connect() as conn:
        _service_in(conn)
        return _credit_block(conn, workspace_id, user_id, now or datetime.now(timezone.utc))


def _pool_lock(conn, since: datetime) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (LEDGER_POOL_LOCK_NS, since.isoformat()))


def _pool_reset_time(conn, since: datetime):
    return conn.execute(
        "SELECT MAX(created_at) FROM ledger_entries WHERE feature = 'adjustment' AND adjust_reason IS NOT NULL "
        "AND LEFT(request_id, 11) = 'site-reset:' AND created_at >= ?", (since,)
    ).fetchone()[0]


def _pool_usage(conn, since: datetime, now: datetime, user_id: str | None = None, scope: str | None = None) -> dict:
    """The allowance day for a person, or the current site accounting window after an audited reset. A person's share has two
    buckets, `scope` "personal" (their own workspace) and "org" (organizations), so the two never use each other's room; the site
    total (no user) counts both."""
    reset_at = _pool_reset_time(conn, since) if user_id is None else None
    who = "AND user_id = ?" if user_id is not None else ""
    if user_id is not None and scope in ("personal", "org"):
        who += f" AND workspace_id {'IN' if scope == 'org' else 'NOT IN'} (SELECT id FROM workspaces WHERE kind = 'org')"
    boundary = ">" if reset_at else ">="
    totals = conn.execute(
        f"SELECT feature, SUM(pool_amount) FROM ledger_entries WHERE created_at {boundary} ? AND pool_amount IS NOT NULL "
        f"AND state <> 'released' AND (state <> 'reserved' OR paid_started_at IS NOT NULL OR expires_at > ?) "
        f"{who} GROUP BY feature", (reset_at or since, now, *((user_id,) if user_id is not None else ()))
    ).fetchall()
    return {**dict.fromkeys(("question", "upload"), 0), **{row[0]: max(0, int(row[1])) for row in totals}}


def ledger_pool_usage(since: datetime, *, user_id: str | None = None, scope: str | None = None) -> dict:
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        _service_in(conn)
        return {"site": _pool_usage(conn, since, now),
                "account": _pool_usage(conn, since, now, user_id, scope) if user_id else {}}


def ledger_reserve(workspace_id: str, user_id: str | None, feature: str, request_id: str, call_seq: int, units: int, credits: int,
                   ttl_seconds: int, *, model: str | None = None, now=None, limits: list | None = None,
                   min_credits: int | None = None, document_ids: tuple = (), pool_limits: tuple[int, int] | None = None) -> dict:
    """Reserves `units` and `credits` for a paid call and returns the entry. Idempotent: the same (workspace, request, call
    sequence) returns the entry that exists, whatever its state, and never a second reservation. With `limits` (LedgerLimit
    items) the new amount must also fit under each of them, summed from the ledger inside the same locked transaction, else
    LedgerLimitReached is raised and nothing is written; the workspace's old entries are expired by age first so a dead
    reservation never holds points. With `min_credits` (a whole number from 0 to `credits`) a request that does not fit under the
    credits limits shrinks to the room that is left (the smallest room across them) as long as that room is at least `min_credits`,
    else LedgerLimitReached names the limit with the least room; units limits are never shrunk. Bad input and an unknown workspace
    raise ValueError before anything is written. The returned dict has reserved_credits as actually reserved, and also "created":
    True when THIS call inserted the row, False when it already existed (exact, from the INSERT). `document_ids` (the documents a
    question names) are stored on a new entry so a per-document limit can count them. A 'concurrent' limit takes the user's lock
    first, then the workspace's (see LedgerLimit)."""
    if feature not in LEDGER_FEATURES or feature == "adjustment":
        raise ValueError(f"unknown feature: {feature!r}")
    units, credits, call_seq = _ledger_count("units", units), _ledger_count("credits", credits), _ledger_count("call_seq", call_seq)
    if min_credits is not None and _ledger_count("min_credits", min_credits) > credits:
        raise ValueError("min_credits cannot be above credits")
    if not isinstance(request_id, str) or not request_id:
        raise ValueError("request_id is required")
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be above 0")
    for item in limits or ():
        if (not isinstance(item, LedgerLimit) or item.metric not in ("credits", "units", "concurrent") or isinstance(item.limit, bool)
                or not isinstance(item.limit, int) or item.limit < 0 or not isinstance(item.since, datetime) or item.since.tzinfo is None):
            raise ValueError(f"not a usable limit: {item!r}")
    now = now or datetime.now(timezone.utc)
    if limits:
        ledger_expire(workspace_id, now=now)                       # its own short transaction; the guard makes it safe to race
    with _connect() as conn:
        _service_in(conn)
        if user_id and any(item.metric == "concurrent" for item in limits or ()):
            conn.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (LEDGER_USER_LOCK_NS, user_id))   # BEFORE the workspace lock
        _ledger_lock(conn, workspace_id)
        kind = conn.execute("SELECT kind FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
        pool_scope = "org" if kind is not None and kind["kind"] == "org" else "personal"
        existing = conn.execute("SELECT 1 FROM ledger_entries WHERE workspace_id = ? AND request_id = ? AND call_seq = ?",
                                (workspace_id, request_id, call_seq)).fetchone()
        pool_amount = pool_warning = None
        if existing is None:
            pool_requested = credits if feature == "question" else units
            tightest = None                                                  # (room, limit item, used): the credits limit with the least room
            blocked = []                                                     # every credits limit (and the shared pool) this request does not fit
            others = []                                                      # any other limit it does not fit: named only if no credits limit is
            for item in limits or ():
                if item.metric == "concurrent":
                    in_flight = "feature = ? AND state = 'reserved' AND expires_at > ?"
                    user_busy = int(conn.execute(f"SELECT COUNT(*) FROM ledger_entries WHERE user_id = ? AND {in_flight}",
                                                 (user_id, item.feature, item.since)).fetchone()[0]) if user_id else 0
                    workspace_busy = 0 if item.per_member else int(conn.execute(
                        f"SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND {in_flight}",
                        (workspace_id, item.feature, item.since),
                    ).fetchone()[0])
                    busy = max(user_busy, workspace_busy)
                    if busy >= item.limit:
                        others.append(LedgerLimitReached(item.key, busy, item.limit))
                    continue
                member_sql, member_args = ("AND user_id = ?", (user_id,)) if item.per_member and user_id else ("", ())
                if item.documents:
                    for document_id in item.documents:
                        asked = int(conn.execute(
                            f"SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND feature = ? AND created_at >= ? "
                            f"AND state <> 'released' AND adjust_reason IS NULL AND ? = ANY(document_ids) {member_sql}",
                            (workspace_id, item.feature, item.since, document_id, *member_args)).fetchone()[0])
                        if asked + 1 > item.limit:
                            others.append(LedgerLimitReached(item.key, asked, item.limit, resets_at=item.resets))
                            break
                    continue
                amount = credits if item.metric == "credits" else units
                since, resets = item.since, item.resets
                if item.block:                                               # inside the lock: two first questions cannot both start it
                    since = _credit_block(conn, workspace_id, user_id if item.per_member else None, now) or now
                    resets = since + CREDIT_BLOCK
                column = "reserved_credits" if item.metric == "credits" else "reserved_units"
                charged = "charged_credits" if item.metric == "credits" else "charged_units"
                scope, args = ("AND feature = ?", (item.feature,)) if item.feature else ("", ())
                actual_usage = "AND adjust_reason IS NULL" if item.window_seconds else ""
                used = int(conn.execute(
                    f"SELECT CAST(COALESCE(SUM(CASE state WHEN 'reserved' THEN {column} WHEN 'settled' THEN {charged} ELSE 0 END), 0) AS bigint) "
                    f"FROM ledger_entries WHERE workspace_id = ? AND created_at {'>' if item.window_seconds else '>='} ? {scope} {actual_usage} {member_sql}",
                    (workspace_id, since, *args, *member_args)).fetchone()[0])
                if item.window_seconds and used + amount > item.limit:
                    oldest = conn.execute(f"SELECT MIN(created_at) FROM ledger_entries WHERE workspace_id = ? AND created_at > ? "
                                          f"AND state <> 'released' AND adjust_reason IS NULL {scope} {member_sql}",
                                          (workspace_id, item.since, *args, *member_args)).fetchone()[0]
                    wait = 1 if oldest is None else max(1, math.ceil((oldest + timedelta(seconds=item.window_seconds) - now).total_seconds()))
                    others.append(LedgerLimitReached(item.key, used, item.limit, wait))
                    continue
                if item.metric == "credits" and min_credits is not None:
                    if tightest is None or item.limit - used < tightest[0]:
                        tightest = (item.limit - used, item, used)
                    if item.limit - used < min_credits:
                        blocked.append(LedgerLimitReached(item.key, used, item.limit, resets_at=resets))
                elif used + amount > item.limit:
                    (blocked if item.metric == "credits" else others).append(LedgerLimitReached(item.key, used, item.limit, resets_at=resets))
            if not blocked and tightest is not None and tightest[0] < credits:
                credits = tightest[0]                                        # shrink to the room that is left
            if pool_limits is not None:
                from APP.accounts import allowance

                since = allowance.windows(now)["day_start"]
                _pool_lock(conn, since)
                site_used = _pool_usage(conn, since, now)[feature]
                actor_used = _pool_usage(conn, since, now, user_id, pool_scope)[feature] if user_id else 0
                site_cap, actor_cap = pool_limits
                site_room, actor_room = site_cap - site_used, actor_cap - actor_used
                room = min(site_room, actor_room)
                minimum = min_credits if feature == "question" and min_credits is not None else pool_requested
                if room < minimum:
                    scope = "daily" if site_room <= actor_room else "share"
                    key = "credits_per_day" if feature == "question" else "uploads_per_day"
                    used, cap = (site_used, site_cap) if scope == "daily" else (actor_used, actor_cap)
                    blocked.append(LedgerLimitReached(key, used, cap, pool_scope=scope, resets_at=allowance.windows(now)["day_reset"]))
                pool_amount = min(pool_requested, room)
                threshold = math.ceil(site_cap * 0.8)
                if site_used < threshold <= site_used + pool_amount:
                    pool_warning = (site_used + pool_amount, site_cap)
                if feature == "question":
                    credits = min(credits, pool_amount)
                reset_at = _pool_reset_time(conn, since)
                if reset_at and now <= reset_at:
                    now = reset_at + timedelta(microseconds=1)
            if blocked:     # it fits only once every one of them has room again: the one that frees up last is the one named
                raise max(blocked, key=lambda full: full.resets_at or datetime.max.replace(tzinfo=timezone.utc))
            if others:      # a short wait (one in flight, the hour's questions) is named only when the points are there
                raise others[0]
        inserted = conn.execute(
            "INSERT INTO ledger_entries (id, workspace_id, user_id, feature, model, state, request_id, call_seq, reserved_units, "
            "reserved_credits, expires_at, created_at, document_ids, pool_amount) VALUES (?, ?, ?, ?, ?, 'reserved', ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (workspace_id, request_id, call_seq) DO NOTHING RETURNING id",
            (_new_id(), workspace_id, user_id, feature, model, request_id, call_seq, units, credits,
             now + timedelta(seconds=ttl_seconds), now, list(document_ids), pool_amount)).fetchone()
        return {**_ledger_entry(conn, workspace_id, request_id, call_seq), "created": inserted is not None, "pool_warning": pool_warning}


def ledger_refund(workspace_id: str, request_id: str, *, reason: str, day_start, cap: int, now=None) -> bool:
    """Gives back what a request was charged (a question that went unanswered or unverified): one negative adjustment keyed
    'refund:<request>', so it happens once, and at most `cap` refunds in the workspace since `day_start`. Under the workspace
    lock, so the count and the write cannot race. False when nothing was charged to this request in this workspace, it was
    already refunded, or the cap is reached."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("a refund needs a reason")
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        raise ValueError("cap must be a whole number of at least 0")
    from APP.accounts import allowance

    now, key = now or datetime.now(timezone.utc), "refund:" + request_id
    day_end = allowance.windows(day_start)["day_reset"]
    with _connect() as conn:
        _service_in(conn)
        _ledger_lock(conn, workspace_id)
        charged = conn.execute(
            "SELECT COUNT(*), CAST(COALESCE(SUM(charged_units), 0) AS bigint), CAST(COALESCE(SUM(charged_credits), 0) AS bigint), MIN(created_at) "
            "FROM ledger_entries WHERE workspace_id = ? AND request_id = ? AND state = 'settled' AND adjust_reason IS NULL "
            "AND feature = 'question' AND created_at >= ? AND created_at < ?",
            (workspace_id, request_id, day_start, day_end)).fetchone()
        if charged[0] == 0 or conn.execute("SELECT 1 FROM ledger_entries WHERE workspace_id = ? AND request_id = ? AND call_seq = 0",
                                           (workspace_id, key)).fetchone() is not None:
            return False
        done = conn.execute("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND request_id LIKE 'refund:%' AND created_at >= ? AND created_at < ?",
                            (workspace_id, day_start, day_end)).fetchone()[0]
        if done >= cap:
            return False
        conn.execute(
            "INSERT INTO ledger_entries (id, workspace_id, user_id, feature, state, request_id, call_seq, reserved_units, reserved_credits, "
            "charged_units, charged_credits, adjust_reason, created_at, settled_at) VALUES (?, ?, NULL, 'question', 'settled', ?, 0, ?, ?, ?, ?, ?, ?, ?)",
            (_new_id(), workspace_id, key, -int(charged[1]), -int(charged[2]), -int(charged[1]), -int(charged[2]), reason, charged[3], now))
        return True


def ledger_mark_paid(entry_id: str, *, now=None) -> bool:
    """The guarded write that says paid work is about to start. True only for the FIRST mark of a reserved entry that has not
    expired. False (zero rows) when the entry is not reserved, has expired, or was already marked: the paid call must not go out
    (a second attempt of the same request must not make it again). The first time stays."""
    now = now or datetime.now(timezone.utc)
    with _connect() as conn:
        _service_in(conn)
        return conn.execute("UPDATE ledger_entries SET paid_started_at = ? "
                            "WHERE id = ? AND state = 'reserved' AND expires_at > ? AND paid_started_at IS NULL",
                            (now, entry_id, now)).rowcount == 1


def ledger_entry(entry_id: str) -> dict | None:
    """One ledger entry as a dict (the columns in _LEDGER_COLUMNS), or None if there is no such entry."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute(f"SELECT {_LEDGER_COLUMNS} FROM ledger_entries WHERE id = ?", (entry_id,)).fetchone()
    return None if row is None else dict(row)


def ledger_settle(entry_id: str, charged_units: int, charged_credits: int, input_tokens: int, output_tokens: int,
                  micro_usd: int, measured: bool, *, measured_pool: bool = True) -> bool:
    """reserved to settled. What is charged against the allowance is clamped to what was reserved; the actual tokens and cost are
    kept beside it. False if the entry was not reserved (already settled or released, or unknown)."""
    figures = [_ledger_count(n, v) for n, v in (("charged_units", charged_units), ("charged_credits", charged_credits),
                                                ("input_tokens", input_tokens), ("output_tokens", output_tokens), ("micro_usd", micro_usd))]
    with _connect() as conn:
        _service_in(conn)
        return _ledger_move(conn, entry_id, "reserved", "settled",
                            "charged_units = LEAST(?, reserved_units), charged_credits = LEAST(?, reserved_credits), "
                            "input_tokens = ?, output_tokens = ?, estimated_micro_usd = ?, measured = ?, "
                            "pool_amount = CASE WHEN pool_amount IS NULL THEN NULL "
                            "WHEN feature = 'question' THEN LEAST(pool_amount, ?) ELSE LEAST(pool_amount, ?) END",
                            (*figures, bool(measured), charged_credits if measured_pool else None, charged_units))


def ledger_reserve_azure(workspace: str, user: str | None, feature: str, model: str, maximum: int, *,
                         now: datetime, day_start: datetime, daily: int, month_start: datetime, monthly: int) -> str:
    """One monetary hold for each dispatch, under the same lock for all workspaces."""
    with _connect() as conn:
        _service_in(conn)
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('citely:azure-pilot-spend'))")
        spent_day, spent_month = conn.execute(
            "SELECT COALESCE(SUM(estimated_micro_usd) FILTER (WHERE created_at >= ?), 0), "
            "COALESCE(SUM(estimated_micro_usd), 0) FROM ledger_entries "
            "WHERE azure_feature IS NOT NULL AND state IN ('reserved', 'settled') AND created_at >= ?",
            (day_start, month_start),
        ).fetchone()
        if spent_month + maximum > monthly:
            raise LedgerLimitReached("azure_monthly_budget", int(spent_month), monthly)
        if spent_day + maximum > daily:
            raise LedgerLimitReached("azure_daily_budget", int(spent_day), daily)
        entry = _new_id()
        # At this boundary the call may be billed. If the process dies, the standard
        # ledger reaper settles the full reserved estimate without returning money.
        conn.execute(
            "INSERT INTO ledger_entries (id, workspace_id, user_id, feature, model, state, request_id, "
            "created_at, expires_at, paid_started_at, estimated_micro_usd, azure_feature) "
            "VALUES (?, ?, ?, 'system', ?, 'reserved', ?, ?, ?, ?, ?, ?)",
            (entry, workspace, user, model, f"azure:{entry}", now, now + timedelta(minutes=10), now, maximum, feature),
        )
        return entry


def ledger_settle_azure(entry: str, cost: int, measured: bool) -> bool:
    with _connect() as conn:
        _service_in(conn)
        return _ledger_move(conn, entry, "reserved", "settled", "estimated_micro_usd = ?, measured = ?",
                            (cost, measured), guard="AND azure_feature IS NOT NULL")


def ledger_release(entry_id: str, reason: str) -> bool:
    """reserved to released: the call cost nothing. False if the entry was not reserved, or if it was marked paid (paid_started_at
    set): a paid entry is never released, it can only be settled (by its attempt, or by ledger_expire)."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("a release needs a reason")
    with _connect() as conn:
        _service_in(conn)
        return _ledger_move(conn, entry_id, "reserved", "released", "release_reason = ?", (reason,), guard="AND paid_started_at IS NULL")


def finish_interrupted_upload(conn, workspace_id: str, job_id: str) -> None:
    """Use the same paid marker as the reaper when the owning job can no longer run."""
    _service_in(conn)
    entry = conn.execute(
        "SELECT id FROM ledger_entries WHERE workspace_id = ? AND request_id = ? AND call_seq = 0 AND feature = 'upload'",
        (workspace_id, job_id),
    ).fetchone()
    if entry is None:
        return
    if not _ledger_move(conn, entry["id"], "reserved", "released", "release_reason = 'job interrupted'",
                        guard="AND paid_started_at IS NULL"):
        _ledger_move(conn, entry["id"], "reserved", "settled",
                     "charged_units = reserved_units, charged_credits = reserved_credits",
                     guard="AND paid_started_at IS NOT NULL")


def ledger_expire(workspace_id: str | None = None, *, now=None) -> dict:
    """Moves every reserved entry whose time is up, by age: marked paid means settled at the reserved amount (not measured), not
    marked means released as 'expired'. One workspace, or all. Returns {"settled": n, "released": n}. A second run, or two at
    once, moves nothing twice: the guard in _ledger_move lets one caller win each entry."""
    now = now or datetime.now(timezone.utc)
    counts = {"settled": 0, "released": 0}
    with _connect() as conn:
        _service_in(conn)
        scope, args = ("AND workspace_id = ?", (workspace_id,)) if workspace_id else ("", ())
        ids = [r[0] for r in conn.execute(f"SELECT id FROM ledger_entries WHERE state = 'reserved' AND expires_at <= ? {scope} ORDER BY id",
                                          (now, *args)).fetchall()]
        for entry_id in ids:
            if _ledger_move(conn, entry_id, "reserved", "released", "release_reason = 'expired'", now=now,
                            guard="AND paid_started_at IS NULL AND expires_at <= ?", guard_params=(now,)):
                counts["released"] += 1
            elif _ledger_move(conn, entry_id, "reserved", "settled",
                              "charged_units = reserved_units, charged_credits = reserved_credits, measured = false", now=now,
                              guard="AND paid_started_at IS NOT NULL AND expires_at <= ?", guard_params=(now,)):
                counts["settled"] += 1
    return counts


def ledger_adjust(workspace_id: str, *, feature: str = "adjustment", units: int, credits: int, reason: str, key: str | None = None,
                  user_id: str | None = None, now=None) -> dict:
    """Writes a correction (a backfill, a refund, an admin reset) directly as settled; units and credits may be negative. A reason
    is required. With a `key` the write is idempotent: the same key in the same workspace returns the first entry and adds nothing."""
    if feature not in LEDGER_FEATURES:
        raise ValueError(f"unknown feature: {feature!r}")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("an adjustment needs a reason")
    if key is not None and (not isinstance(key, str) or not key):
        raise ValueError("key must be a non-empty string")
    for name, value in (("units", units), ("credits", credits)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be a whole number")
    request_id, now = key or "adjust:" + _new_id(), now or datetime.now(timezone.utc)
    with _connect() as conn:
        _service_in(conn)
        _ledger_lock(conn, workspace_id)
        conn.execute(
            "INSERT INTO ledger_entries (id, workspace_id, user_id, feature, state, request_id, call_seq, reserved_units, reserved_credits, "
            "charged_units, charged_credits, adjust_reason, created_at, settled_at) VALUES (?, ?, ?, ?, 'settled', ?, 0, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (workspace_id, request_id, call_seq) DO NOTHING",
            (_new_id(), workspace_id, user_id, feature, request_id, units, credits, units, credits, reason, now, now))
        return _ledger_entry(conn, workspace_id, request_id, 0)


def ledger_balance(workspace_id: str, since, *, until=None, feature: str | None = None, user_id: str | None = None) -> dict:
    """What a workspace has used: the sum, over entries created in [since, until), of the reserved amount of a reserved entry and
    the charge of a settled one (a released entry counts for nothing). Filter by actor when user_id is supplied. Derived on every call."""
    where, args = "workspace_id = ? AND created_at >= ?", [workspace_id, since]
    if until is not None:
        where, args = where + " AND created_at < ?", [*args, until]
    if feature is not None:
        where, args = where + " AND feature = ?", [*args, feature]
    if user_id is not None:
        where, args = where + " AND user_id = ?", [*args, user_id]
    with _connect() as conn:
        _service_in(conn)
        units, credits = conn.execute(
            "SELECT CAST(COALESCE(SUM(CASE state WHEN 'reserved' THEN reserved_units WHEN 'settled' THEN charged_units ELSE 0 END), 0) AS bigint), "
            "CAST(COALESCE(SUM(CASE state WHEN 'reserved' THEN reserved_credits WHEN 'settled' THEN charged_credits ELSE 0 END), 0) AS bigint) "
            f"FROM ledger_entries WHERE {where}", tuple(args)).fetchone()
    return {"units": int(units), "credits": int(credits)}


def workspace_plan_id(workspace_id: str) -> str | None:
    """The plan a workspace is on ('free', 'plus', 'team', 'internal'), or None if it has no plan row."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT plan_id FROM workspace_plans WHERE workspace_id = ?", (workspace_id,)).fetchone()
    return None if row is None else row["plan_id"]


def workspace_summary(workspace_id: str) -> dict | None:
    """{"workspace": {id, name, kind}, "plan": {id, name}} for the allowance page, or None if there is no such workspace (or no plan
    row). Service mode: the caller has already authorized the request in this workspace; only these four fields come out."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT w.id, w.name, w.kind, p.id AS plan_id, p.name AS plan_name FROM workspaces w "
                           "JOIN workspace_plans wp ON wp.workspace_id = w.id JOIN plans p ON p.id = wp.plan_id WHERE w.id = ?",
                           (workspace_id,)).fetchone()
    return None if row is None else {"workspace": {"id": row["id"], "name": row["name"], "kind": row["kind"]},
                                     "plan": {"id": row["plan_id"], "name": row["plan_name"]}}


def ledger_attempts(workspace_id: str, request_id: str) -> int:
    """How many ledger entries (any state, adjustments excluded) a request already has in a workspace: the next attempt's call_seq.
    Safe without a lock for a question, because the question claim lets one attempt of a request run at a time."""
    with _connect() as conn:
        _service_in(conn)
        return int(conn.execute("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND request_id = ? AND adjust_reason IS NULL",
                                (workspace_id, request_id)).fetchone()[0])


def workspace_kind(workspace_id: str) -> str | None:
    """The workspace's kind ('personal', 'team' or 'org'), or None if there is no such workspace."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT kind FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    return None if row is None else row["kind"]


def workspace_state(workspace_id: str) -> str | None:
    """The workspace's state ('provisioning', 'active', 'suspended' or 'closed'), or None if there is no such workspace."""
    with _connect() as conn:
        _service_in(conn)
        row = conn.execute("SELECT state FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    return None if row is None else row["state"]


def _backfill_ledger(conn) -> None:
    """Carry only the current local week's daily counters into the new allowance, idempotently."""
    from APP.accounts import allowance

    now = datetime.now(timezone.utc)
    tz = allowance.zone()
    week = allowance.windows(now)["week_start"].astimezone(tz).date().isoformat()
    today = now.astimezone(tz).date().isoformat()
    conn.execute(
        "INSERT INTO ledger_entries (id, workspace_id, user_id, feature, state, request_id, call_seq, reserved_units, "
        "reserved_credits, charged_units, charged_credits, adjust_reason, created_at, settled_at, pool_amount) "
        "SELECT 'cutover-3.2:' || w.id || ':' || t.kind || ':' || t.day, w.id, w.id, t.kind, 'settled', "
        "'backfill-3.2:' || w.id || ':' || t.kind, EXTRACT(ISODOW FROM CAST(t.day AS date))::integer, "
        "t.used, CASE WHEN t.kind = 'question' THEN t.used * ? ELSE 0 END, "
        "t.used, CASE WHEN t.kind = 'question' THEN t.used * ? ELSE 0 END, 'backfill 3.2 cut-over', "
        "CAST(t.day AS date)::timestamp AT TIME ZONE ?, ?, "
        "CASE WHEN t.day = ? THEN CASE WHEN t.kind = 'question' THEN t.used * ? ELSE t.used END END "
        "FROM usage_account_daily t JOIN workspaces w ON w.id = t.owner_id AND w.kind = 'personal' "
        "WHERE t.kind IN ('upload', 'question') AND t.day >= ? AND t.day <= ? AND t.used > 0 "
        "ON CONFLICT (workspace_id, request_id, call_seq) DO NOTHING",
        (allowance.LEGACY_QUESTION_POINTS, allowance.LEGACY_QUESTION_POINTS, tz.key, now, today,
         allowance.LEGACY_QUESTION_POINTS, week, today),
    )


def _detach_ledger(conn, user_id: str) -> None:
    """Account deletion: the spend rows stay, with no person on them. Caller is in service mode or is the table owner."""
    conn.execute("UPDATE ledger_entries SET user_id = NULL WHERE user_id = ?", (user_id,))


# The Admin "Audit" view (story 3.3, T3.3.4): every event that records an owner's decision or an admin's change. admin.* covers the
# account moves and the admin actions; admin.notified (a mail's delivery record) and plan.upgrade_feedback (a person's words) are not
# decisions, so they are left out.
AUDIT_TYPES = ("switch.", "budget.", "key.", "plan.", "entitlement.", "allowance.", "admin.", "org.", "account.")
AUDIT_LEFT_OUT = ("admin.notified", "plan.upgrade_feedback")


def list_events(*, types: list[str] | None = None, user_id: str | None = None, since: str | None = None,
                before_id: int | None = None, limit: int = 100, audit: bool = False) -> list[Row]:
    where, args = [], []
    if audit:
        where.append("(" + " OR ".join("type LIKE ?" for _ in AUDIT_TYPES) + ") AND type NOT IN (" + ", ".join("?" for _ in AUDIT_LEFT_OUT) + ")")
        args += [t + "%" for t in AUDIT_TYPES] + list(AUDIT_LEFT_OUT)
    if types:
        where.append("(" + " OR ".join("type = ? OR type LIKE ?" for _ in types) + ")")
        for t in types:
            args += [t, t.rstrip(".") + ".%"]
    if user_id:
        where.append("user_id = ?"); args.append(user_id)
    if since:
        where.append("at >= ?"); args.append(since)
    if before_id:
        where.append("id < ?"); args.append(before_id)
    sql = "SELECT * FROM events" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    with _connect() as conn:
        return conn.execute(sql, (*args, max(1, min(limit, 500)))).fetchall()


def admin_notice_summary(since: str) -> tuple[int, Row | None, Row | None]:
    """Admin notifications since `since`: how many failed (all of them, not a
    page), the latest failed one and the latest sent one."""
    outcome = "json_extract(detail, '$.outcome')"
    with _connect() as conn:
        failed = conn.execute(f"SELECT COUNT(*) FROM events WHERE type = 'admin.notified' AND at >= ? AND {outcome} = 'failed'", (since,)).fetchone()[0]
        last = lambda o: conn.execute(f"SELECT * FROM events WHERE type = 'admin.notified' AND at >= ? AND {outcome} = ? ORDER BY id DESC LIMIT 1",
                                      (since, o)).fetchone()
        return failed, last("failed"), last("sent")


def _record_allowance_adjustment(conn, workspace, reason, key, now, *, feature="adjustment", units=0, credits=0,
                                 user_id=None, pool_amount=None, seq=0) -> None:
    conn.execute(
        "INSERT INTO ledger_entries (id, workspace_id, user_id, feature, state, request_id, call_seq, reserved_units, reserved_credits, "
        "charged_units, charged_credits, adjust_reason, created_at, settled_at, pool_amount) "
        "VALUES (?, ?, ?, ?, 'settled', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (_new_id(), workspace, user_id, feature, key, seq, units, credits, units, credits, reason, now, now, pool_amount),
    )


def ledger_reset_allowance(workspace: str, *, actor: str, reason: str, key: str, site: bool = False) -> dict:
    """An audited adjustment, with the same locks as admissions. A site reset leaves plan balances unchanged."""
    from APP.accounts import allowance

    with _connect() as conn:
        _service_in(conn)
        _ledger_lock(conn, workspace)
        now = datetime.now(timezone.utc)
        windows = allowance.windows(now)
        since = windows["day_start"]
        _pool_lock(conn, since)
        key = ("site-reset:" if site else "workspace-reset:") + key
        if conn.execute("SELECT 1 FROM ledger_entries WHERE workspace_id = ? AND request_id = ? AND call_seq = 0",
                        (workspace, key)).fetchone() is not None:
            return {} if site else {"total": {}, "today": {}}
        before = _pool_usage(conn, since, now) if site else None
        _record_allowance_adjustment(conn, workspace, reason, key, datetime.now(timezone.utc))
        _record_event_in(conn, "allowance.adjusted", user_id=actor,
                         detail={"workspace_id": None if site else workspace, "scope": "site" if site else "workspace", "reason": reason})
        if site:
            return before

        week_start, block_start = windows["week_start"], _credit_block(conn, workspace, None, now) or now
        # Reverse credits inside the same allowance windows as the original charges. The running five hours can cross local
        # midnight or a week boundary.
        spent = conn.execute(
            "SELECT feature, created_at >= ?, created_at >= ?, created_at >= ?, "
            "SUM(charged_units), SUM(charged_credits), MAX(created_at) "
            "FROM ledger_entries WHERE workspace_id = ? AND state = 'settled' AND created_at >= ? "
            "AND feature IN ('question', 'upload') GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4",
            (since, week_start, block_start, workspace, min(week_start, block_start)),
        ).fetchall()
        balances = {"total": {}, "today": {}}
        for seq, (feature, today, this_week, _this_block, units, credits, created) in enumerate(spent, 1):
            units, credits = max(0, int(units)), max(0, int(credits))
            if this_week:
                balances["total"][feature] = balances["total"].get(feature, 0) + units
            if today:
                balances["today"][feature] = balances["today"].get(feature, 0) + units
            _record_allowance_adjustment(conn, workspace, reason, key, created,
                                         feature=feature, units=-units, credits=-credits, seq=seq)
        # Return only this person's settled share. The entries before the latest site reset
        # still count against their own share, but reversing them must not change the site total.
        site_reset = _pool_reset_time(conn, since)
        boundary = site_reset or since - timedelta(microseconds=1)
        pool_spent = conn.execute(
            "SELECT feature, created_at > ?, SUM(pool_amount) FROM ledger_entries WHERE workspace_id = ? "
            "AND user_id = ? AND state = 'settled' AND created_at >= ? AND pool_amount IS NOT NULL "
            "GROUP BY 1, 2 ORDER BY 1, 2",
            (boundary, workspace, workspace, since),
        ).fetchall()
        for seq, (feature, after_reset, amount) in enumerate(pool_spent, len(spent) + 1):
            if amount > 0:
                created = datetime.now(timezone.utc) if after_reset else since
                _record_allowance_adjustment(conn, workspace, reason, key, created, feature=feature,
                                             user_id=workspace, pool_amount=-int(amount), seq=seq)
        return balances


# --------------------------------------------------------------------------- #
# Demo requests
# --------------------------------------------------------------------------- #

def create_demo_request(name: str, email: str, phone: str | None, comment: str | None,
                        check_token_hash: str | None = None) -> str:
    from APP.accounts.access_control import canonical_email, normalize_email
    request_id = _new_id()
    approved = is_access_approved(email)
    with _connect() as conn:
        conn.execute(
            "INSERT INTO demo_requests (id, at, name, email, email_canonical, phone, comment, status, decided_at, check_token_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (request_id, _now(), name, normalize_email(email), canonical_email(email), phone, comment,
             "approved" if approved else "pending", _now() if approved else None, check_token_hash))
    return request_id


def demo_request_status(request_id: str, check_token_hash: str) -> tuple[str, str | None] | None:
    """(pending / approved / declined, when it was decided) for a request whose private token matches, else None.
    A wrong token and an unknown request look identical to the caller."""
    import hmac
    row = get_demo_request(request_id)
    if row is None or not row["check_token_hash"] or not hmac.compare_digest(row["check_token_hash"], check_token_hash):
        return None
    status = row["status"]
    # An address approved after the request was filed (by its email) counts as approved at once.
    if status == "pending" and is_access_approved(row["email"]):
        return "approved", None
    return status, row["decided_at"]


def list_demo_requests(status: str | None = None, limit: int = 200) -> list[Row]:
    """Newest first. A repeated pending request from the same inbox shows once (the newest): deciding one decides all."""
    with _connect() as conn:
        if status:
            rows = conn.execute("SELECT * FROM demo_requests WHERE status = ? ORDER BY at DESC LIMIT ?", (status, limit)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM demo_requests ORDER BY at DESC LIMIT ?", (limit,)).fetchall()
    seen: set[str] = set()
    kept = []
    for row in rows:
        if row["status"] == "pending":
            if row["email_canonical"] in seen:
                continue
            seen.add(row["email_canonical"])
        kept.append(row)
    return kept


def admin_told_of_pending_demo_request(email: str) -> bool:
    from APP.accounts.access_control import canonical_email
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM demo_requests WHERE email_canonical = ? AND status = 'pending'"
                            " AND notified_at IS NOT NULL LIMIT 1", (canonical_email(email),)).fetchone() is not None


def mark_demo_request_notified(request_id: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE demo_requests SET notified_at = ? WHERE id = ? AND notified_at IS NULL", (_now(), request_id))


def get_demo_request(request_id: str) -> Row | None:
    with _connect() as conn:
        return conn.execute("SELECT * FROM demo_requests WHERE id = ?", (request_id,)).fetchone()


def mark_demo_requests(email: str, status: str) -> None:
    from APP.accounts.access_control import canonical_email
    with _connect() as conn:
        conn.execute("UPDATE demo_requests SET status = ?, decided_at = ? WHERE email_canonical = ? AND status = 'pending'",
                     (status, _now(), canonical_email(email)))


# --------------------------------------------------------------------------- #
# API request counts
# --------------------------------------------------------------------------- #

def add_api_requests(rows: dict[tuple[str, str], tuple[int, int]]) -> None:
    if not rows:
        return
    with _connect() as conn:
        conn.executemany(
            """INSERT INTO api_requests_daily (day, bucket, requests, errors) VALUES (?, ?, ?, ?)
               ON CONFLICT(day, bucket) DO UPDATE SET requests = api_requests_daily.requests + excluded.requests, errors = api_requests_daily.errors + excluded.errors""",
            [(day, bucket, n, e) for (day, bucket), (n, e) in rows.items()])


def api_requests_since(day: str) -> list[Row]:
    with _connect() as conn:
        return conn.execute("SELECT * FROM api_requests_daily WHERE day >= ? ORDER BY day", (day,)).fetchall()


# --------------------------------------------------------------------------- #
# Admin views
# --------------------------------------------------------------------------- #

def admin_user_list(query: str = "", status: str | None = None, limit: int = 50, offset: int = 0) -> tuple[list[Row], int]:
    where, args = [], []
    if query:
        where.append("u.email LIKE ?"); args.append(f"%{query.strip().lower()}%")
    if status == "members":
        where.append("u.status IN ('approved', 'suspended', 'member_only')")
    elif status == "review":          # Pending review: waiting for approval, including an invited person who may use only the one organization
        where.append("u.status IN ('pending', 'member_only')")
    elif status:
        where.append("u.status = ?"); args.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with _connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM users u{clause}", args).fetchone()[0]
        rows = conn.execute(f"""
            SELECT u.id, u.email, u.status, u.status_reason, u.created_at, u.last_seen_at, u.email_verified,
                   (SELECT COUNT(*) FROM documents d WHERE d.owner_id = u.id) AS documents,
                   (SELECT COUNT(*) FROM chat_turns c WHERE c.owner_id = u.id) AS questions,
                   (SELECT GROUP_CONCAT(provider) FROM auth_identities a WHERE a.user_id = u.id) AS providers,
                   u.password_hash IS NOT NULL AS has_password
            FROM users u{clause}
            ORDER BY COALESCE(u.last_seen_at, u.created_at) DESC
            LIMIT ? OFFSET ?""", (*args, max(1, min(limit, 200)), max(0, offset))).fetchall()
    return rows, total


def admin_user_counts(online_ids: set[str], day_ago: str, week_ago: str) -> dict:
    """`online_ids`: accounts with a workspace tab active right now (from
    APP/accounts/presence.py); only approved ones count."""
    with _connect() as conn:
        one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
        by_status = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) AS n FROM users GROUP BY status")}
        return {
            "total": one("SELECT COUNT(*) FROM users"),
            "by_status": {s: by_status.get(s, 0) for s in ACCOUNT_STATUSES},
            "new_24h": one("SELECT COUNT(*) FROM users WHERE created_at >= ?", day_ago),
            "new_7d": one("SELECT COUNT(*) FROM users WHERE created_at >= ?", week_ago),
            "members": one("SELECT COUNT(*) FROM users WHERE status IN ('approved', 'suspended', 'member_only')"),
            "online_now": (one(f"SELECT COUNT(*) FROM users WHERE status IN ('approved', 'member_only') AND id IN ({','.join('?' * len(online_ids))})", *online_ids)
                           if online_ids else 0),
            "active_24h": one("SELECT COUNT(*) FROM users WHERE last_seen_at >= ?", day_ago),
            "documents": one("SELECT COUNT(*) FROM documents"),
            "questions": one("SELECT COUNT(*) FROM chat_turns"),
            "demo_requests_pending": one("SELECT COUNT(*) FROM demo_requests WHERE status = 'pending'"),
            "demo_requests_total": one("SELECT COUNT(*) FROM demo_requests"),
        }


def per_day_counts(since: str) -> dict[str, dict[str, int]]:
    """Uploads (documents added) and questions (answered turns) per UTC day.
    Both come from the stored rows themselves, so history predates the
    activity log."""
    with _connect() as conn:
        uploads = conn.execute("SELECT substr(ingested_at, 1, 10) AS d, COUNT(*) AS n FROM documents WHERE ingested_at >= ? GROUP BY d", (since,)).fetchall()
        questions = conn.execute("SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS n FROM chat_turns WHERE created_at >= ? GROUP BY d", (since,)).fetchall()
        signups = conn.execute("SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS n FROM users WHERE created_at >= ? GROUP BY d", (since,)).fetchall()
    out: dict[str, dict[str, int]] = {}
    for name, rows in (("uploads", uploads), ("questions", questions), ("signups", signups)):
        for r in rows:
            out.setdefault(r["d"], {"uploads": 0, "questions": 0, "signups": 0})[name] = r["n"]
    return out


def admin_user_detail(user_id: str) -> dict | None:
    with _connect() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            return None
        docs = conn.execute("SELECT id, filename, ingested_at, pages, status, original_bytes FROM documents WHERE owner_id = ? ORDER BY ingested_at DESC", (user_id,)).fetchall()
        one = lambda sql: conn.execute(sql, (user_id,)).fetchone()[0]
        usage_rows = conn.execute("SELECT kind, used FROM usage_totals WHERE owner_id = ?", (user_id,)).fetchall()
        storage = conn.execute("SELECT committed, reserved FROM storage_ledger WHERE owner_id = ?", (user_id,)).fetchone()
        providers = [r["provider"] for r in conn.execute("SELECT provider FROM auth_identities WHERE user_id = ?", (user_id,))]
        return {
            "user": dict(user), "providers": providers, "documents": [dict(d) for d in docs],
            "questions": one("SELECT COUNT(*) FROM chat_turns WHERE owner_id = ?"),
            "highlights": one("SELECT COUNT(*) FROM annotations WHERE owner_id = ?"),
            "notes": one("SELECT COUNT(*) FROM notes WHERE owner_id = ?"),
            "usage": {r["kind"]: r["used"] for r in usage_rows},
            "storage_bytes": storage["committed"] if storage else 0,
        }


def delete_user_rows(user_id: str, audit: dict | None = None) -> None:
    """Every row belonging to an account, then the account. Files and vectors
    are removed by the caller first (they live outside this database). With `audit` (the admin's deletion) the event is written in
    the same transaction."""
    from APP.accounts.access_control import canonical_email
    with _connect() as conn:
        user = conn.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            return
        # First, before anything is deleted: an account that owns an organization is never deleted under it, and what a member made for
        # an organization stays with the organization (documents, and the organization's OCR cache, charges and storage rows are the
        # workspace's, not the person's). The owner holds them now; the uploader is shown as a former member.
        _service_in(conn)
        if conn.execute("SELECT 1 FROM workspaces WHERE kind = 'org' AND created_by = ?", (user_id,)).fetchone():
            raise OrgError("owns_organization", "Delete or purge the organization this account owns first.")      # nothing has been deleted yet
        for table in ("extraction_cache", "extraction_charges", "storage_reservations", "storage_ledger"):
            conn.execute(f"UPDATE {table} SET owner_id = (SELECT w.created_by FROM workspaces w WHERE w.id = {table}.tenant_id) "
                         "WHERE owner_id = ? AND tenant_id IN (SELECT id FROM workspaces WHERE kind = 'org')", (user_id,))
        conn.execute("UPDATE documents SET uploader_label = 'Former member', owner_id = (SELECT w.created_by FROM workspaces w WHERE w.id = documents.tenant_id) "
                     "WHERE owner_id = ? AND tenant_id IN (SELECT id FROM workspaces WHERE kind = 'org')", (user_id,))
        conn.execute("DELETE FROM document_views WHERE user_id = ?", (user_id,))
        conn.execute("UPDATE org_invitations SET state = 'revoked', decided_at = ?, decided_by = ? WHERE state = 'issued' "
                     "AND email_canonical = (SELECT email_canonical FROM users WHERE id = ?)", (datetime.now(timezone.utc), user_id, user_id))
        note_ids = [r["id"] for r in conn.execute("SELECT id FROM notes WHERE owner_id = ?", (user_id,))]
        for note_id in note_ids:
            conn.execute("DELETE FROM note_revisions WHERE note_id = ?", (note_id,))
        conn.execute("DELETE FROM notes WHERE owner_id = ?", (user_id,))
        for table in _PERSONAL_CATALOG_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (user_id,))
        for table in _OWNER_TABLES:
            # Documents are deleted by WORKSPACE: a team's documents the person created stay with the team (a removed member's
            # content stays); only their personal workspace's go.
            conn.execute(f"DELETE FROM {table} WHERE {'tenant_id' if table == 'documents' else 'owner_id'} = ?", (user_id,))
        for table in _USER_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        canonical = canonical_email(user["email"])
        conn.execute("DELETE FROM access_approvals WHERE email_canonical = ?", (canonical,))
        conn.execute("DELETE FROM email_links WHERE email_canonical = ?", (canonical,))
        _service_in(conn)
        conn.execute("DELETE FROM catalog_migration WHERE owner_id = ?", (user_id,))      # a gated table: written in service mode only
        conn.execute("DELETE FROM feedback_notices WHERE user_id = ?", (user_id,))     # a gated table, no feedback text in it
        conn.execute("DELETE FROM memberships WHERE user_id = ?", (user_id,))     # before the user (foreign key)
        _delete_plan_rows(conn, user_id)                                          # its plan row and its overrides
        _detach_ledger(conn, user_id)                                             # the spend rows stay, with no person on them
        conn.execute("DELETE FROM workspaces WHERE id = ?", (user_id,))           # the personal workspace
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        # After the user: a switch being set for this person (switch_set holds a shared lock on the user's row) has committed by now,
        # and this statement sees it, so no switch row outlives the person.
        conn.execute("DELETE FROM platform_switches WHERE scope_kind = 'user' AND scope_id = ?", (user_id,))
        _audit_in(conn, audit)


def database_info() -> dict:
    """Engine, location and size for the admin page. Never the PostgreSQL URL: it holds the password."""
    with _connect() as conn:
        size = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    return {"engine": "PostgreSQL", "path": None, "bytes": size, "modified_at": None}


def table_counts() -> dict[str, int]:
    listing = "SELECT table_name AS name FROM information_schema.tables WHERE table_schema = current_schema() ORDER BY table_name"
    with _connect() as conn:
        names = [r["name"] for r in conn.execute(listing)]
        return {name: conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] for name in names}


# --------------------------------------------------------------------------- #
# Sample documents
# --------------------------------------------------------------------------- #

def create_sample(name: str, filename: str, kind: str, nbytes: int, sha256: str, path: str, sample_id: str | None = None,
                  audit: dict | None = None) -> str:
    sample_id = sample_id or _new_id()
    with _connect() as conn:
        conn.execute("INSERT INTO sample_documents (id, name, filename, kind, bytes, sha256, path, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (sample_id, name, filename, kind, nbytes, sha256, path, _now()))
        _audit_in(conn, audit)
    return sample_id


def list_samples() -> list[Row]:
    with _connect() as conn:
        return conn.execute("SELECT * FROM sample_documents ORDER BY kind, name").fetchall()


def get_sample(sample_id: str) -> Row | None:
    with _connect() as conn:
        return conn.execute("SELECT * FROM sample_documents WHERE id = ?", (sample_id,)).fetchone()


def rename_sample(sample_id: str, name: str, audit: dict | None = None) -> bool:
    with _connect() as conn:
        renamed = conn.execute("UPDATE sample_documents SET name = ? WHERE id = ?", (name, sample_id)).rowcount == 1
        if renamed:
            _audit_in(conn, audit)
        return renamed


def delete_sample(sample_id: str, audit: dict | None = None) -> Row | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM sample_documents WHERE id = ?", (sample_id,)).fetchone()
        if row is not None:
            conn.execute("DELETE FROM sample_documents WHERE id = ?", (sample_id,))
            _audit_in(conn, audit, kind=row["kind"])
        return row


# --------------------------------------------------------------------------- #
# Sign-in codes and trusted browsers
# --------------------------------------------------------------------------- #

def create_login_code(user_id: str, code_hash: str, *, ttl_minutes: int = 10) -> str:
    """A fresh sign-in code; any earlier unused one stops working."""
    otp_id = _new_id()
    with _connect() as conn:
        conn.execute("UPDATE otp_codes SET consumed_at = ? WHERE user_id = ? AND purpose = 'login' AND consumed_at IS NULL",
                     (_now(), user_id))
        conn.execute(
            "INSERT INTO otp_codes (id, user_id, code_hash, purpose, expires_at, consumed_at, attempts) VALUES (?, ?, ?, 'login', ?, NULL, 0)",
            (otp_id, user_id, code_hash, (datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)).isoformat()))
    return otp_id


def get_live_login_code(otp_id: str, user_id: str) -> Row | None:
    with _connect() as conn:
        return conn.execute(
            "SELECT * FROM otp_codes WHERE id = ? AND user_id = ? AND purpose = 'login' AND consumed_at IS NULL AND expires_at > ?",
            (otp_id, user_id, _now())).fetchone()


def claim_code_attempt(otp_id: str, user_id: str, *, max_attempts: int) -> bool:
    """Uses one guess at this live sign-in code, before it is checked, in one
    conditional write: parallel guesses can never exceed max_attempts. False
    when the code is gone, used, expired or out of guesses."""
    with _connect() as conn:
        cursor = conn.execute(
            """UPDATE otp_codes SET attempts = attempts + 1
               WHERE id = ? AND user_id = ? AND purpose = 'login' AND consumed_at IS NULL AND expires_at > ? AND attempts < ?""",
            (otp_id, user_id, _now(), max_attempts))
        return cursor.rowcount == 1


def code_attempts(otp_id: str) -> int:
    with _connect() as conn:
        row = conn.execute("SELECT attempts FROM otp_codes WHERE id = ?", (otp_id,)).fetchone()
        return row["attempts"] if row else 0


def add_trusted_browser(user_id: str, token_hash: str, label: str | None, days: int) -> str:
    browser_id = _new_id()
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        conn.execute("INSERT INTO trusted_browsers (id, user_id, token_hash, label, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (browser_id, user_id, token_hash, label, now.isoformat(), (now + timedelta(days=days)).isoformat()))
    return browser_id


def use_trusted_browser(user_id: str, token_hashes: list[str]) -> bool:
    """True (and marks it used) if one of these tokens is an unexpired trusted
    browser of this account."""
    if not token_hashes:
        return False
    with _connect() as conn:
        conn.execute("DELETE FROM trusted_browsers WHERE expires_at <= ?", (_now(),))
        marks = ",".join("?" * len(token_hashes))
        row = conn.execute(f"SELECT id FROM trusted_browsers WHERE user_id = ? AND token_hash IN ({marks})",
                           (user_id, *token_hashes)).fetchone()
        if row is None:
            return False
        conn.execute("UPDATE trusted_browsers SET last_used_at = ? WHERE id = ?", (_now(), row["id"]))
        return True


def list_trusted_browsers(user_id: str) -> list[Row]:
    with _connect() as conn:
        return conn.execute(
            "SELECT id, label, created_at, expires_at, last_used_at FROM trusted_browsers WHERE user_id = ? AND expires_at > ? ORDER BY created_at DESC",
            (user_id, _now())).fetchall()


def remove_trusted_browser(user_id: str, browser_id: str) -> bool:
    with _connect() as conn:
        return conn.execute("DELETE FROM trusted_browsers WHERE id = ? AND user_id = ?", (browser_id, user_id)).rowcount == 1


def forget_trusted_browsers(user_id: str, audit: dict | None = None) -> int:
    with _connect() as conn:
        removed = conn.execute("DELETE FROM trusted_browsers WHERE user_id = ?", (user_id,)).rowcount
        _audit_in(conn, audit, removed=removed)
        return removed


def revoke_session(user_id: str, token_hash: str, expires_at: str) -> None:
    """Revoke one presented JWT without storing the credential itself."""
    now = _now()
    with _connect() as conn:
        conn.execute("DELETE FROM revoked_sessions WHERE expires_at <= ?", (now,))
        conn.execute(
            "INSERT INTO revoked_sessions (token_hash, user_id, expires_at, revoked_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(token_hash) DO NOTHING",
            (token_hash, user_id, expires_at, now),
        )


def session_is_revoked(token_hash: str) -> bool:
    with _connect() as conn:
        return conn.execute(
            "SELECT 1 FROM revoked_sessions WHERE token_hash = ? AND expires_at > ?",
            (token_hash, _now()),
        ).fetchone() is not None


def _end_sessions_in(conn, user_id: str) -> None:
    """Ends every session of an account, inside the caller's transaction: every
    issued token stops working (token_version), every trusted browser is
    forgotten, and every live sign-in code is retired, so a sign-in
    started before this can never be finished after it. The one way any path does it."""
    conn.execute("UPDATE users SET token_version = token_version + 1 WHERE id = ?", (user_id,))
    conn.execute("DELETE FROM trusted_browsers WHERE user_id = ?", (user_id,))
    conn.execute("UPDATE otp_codes SET consumed_at = ? WHERE user_id = ? AND consumed_at IS NULL", (_now(), user_id))


def end_all_sessions(user_id: str) -> None:
    """Signs the account out everywhere (see _end_sessions_in)."""
    with _connect() as conn:
        _end_sessions_in(conn, user_id)
