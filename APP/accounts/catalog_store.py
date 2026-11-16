"""The catalog on the server: its tables, the per-person migration machine, and the migration itself (Epic 03, T3.1.2,
docs/EPIC3-3.1-DESIGN.md, section 16).

Spaces, folders, collections and where each document sits are workspace-level rows (every member reads them; what a role may
change is `authorize()`'s decision). Moving a person from the browser-written record to these rows is one machine:

    pending -> migrating -> verified | failed;  failed -> migrating (a retry)

`catalog_migration.state` is the only owner of "is this person on the server catalog". Every move goes through `_move`, which
changes the state only from the state it expects. Into `migrating` the old record is read in the same transaction, under the lock
`write_state` takes, so no legacy write can land between the read and the flip. A run nobody finished is moved to `failed` by age."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import structlog

from APP import db
from APP.accounts import catalog

logger = structlog.get_logger("catalog")

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_spaces (
    tenant_id TEXT NOT NULL, space_id TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL, sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, space_id)
);
CREATE TABLE IF NOT EXISTS catalog_folders (
    tenant_id TEXT NOT NULL, folder_id TEXT NOT NULL, space_id TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL, parent_id TEXT, sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, folder_id),
    FOREIGN KEY (tenant_id, space_id) REFERENCES catalog_spaces (tenant_id, space_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS catalog_collections (
    tenant_id TEXT NOT NULL, collection_id TEXT NOT NULL, space_id TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES users(id),
    name TEXT NOT NULL, sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, collection_id),
    FOREIGN KEY (tenant_id, space_id) REFERENCES catalog_spaces (tenant_id, space_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS catalog_collection_documents (
    tenant_id TEXT NOT NULL, collection_id TEXT NOT NULL, document_id TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES users(id),
    sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, collection_id, document_id),
    FOREIGN KEY (tenant_id, collection_id) REFERENCES catalog_collections (tenant_id, collection_id) ON DELETE CASCADE,
    FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) ON DELETE CASCADE
);
-- A document is placed in each space that lists it (a copied workspace lists it in two), in one folder or at that space's root. A
-- document with no row at all sits at the root of the default space.
CREATE TABLE IF NOT EXISTS catalog_placements (
    tenant_id TEXT NOT NULL, document_id TEXT NOT NULL, space_id TEXT NOT NULL, folder_id TEXT, owner_id TEXT NOT NULL REFERENCES users(id),
    PRIMARY KEY (tenant_id, document_id, space_id),
    FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, space_id) REFERENCES catalog_spaces (tenant_id, space_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, folder_id) REFERENCES catalog_folders (tenant_id, folder_id)
);
-- A name is unique inside its space (a workspace's spaces, a space's folders and collections), whatever its case.
CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_spaces_name ON catalog_spaces (tenant_id, lower(name));
CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_folders_name ON catalog_folders (tenant_id, space_id, lower(name));
CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_collections_name ON catalog_collections (tenant_id, space_id, lower(name));
-- One row per person: whether they are on the server catalog. The only owner of that fact.
CREATE TABLE IF NOT EXISTS catalog_migration (
    owner_id TEXT PRIMARY KEY REFERENCES users(id),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'migrating', 'verified', 'failed')),
    source_revision INTEGER, started_at TEXT, finished_at TEXT, error TEXT
);
"""
WORKSPACE_TABLES = ("catalog_spaces", "catalog_folders", "catalog_collections", "catalog_collection_documents", "catalog_placements")
MOVES = {("pending", "migrating"), ("migrating", "verified"), ("migrating", "failed"), ("failed", "migrating")}
STALE_MINUTES = 10
EMPTY = {"orgs": [{"id": catalog.DEFAULT_ORG, "name": "Personal", "spaces": [{"id": "org", "name": "My workspace", "docs": [], "folders": []}]}]}
PROFILE_KEY = "person_profile"          # not "profile": the browser already reads a saved record of that name at start-up


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---- the machine ---------------------------------------------------------------------------------------------------------
def ensure(user_id: str) -> None:
    with db._connect() as conn:
        conn.execute("INSERT INTO catalog_migration (owner_id) VALUES (?) ON CONFLICT (owner_id) DO NOTHING", (user_id,))


def current(user_id: str) -> dict | None:
    with db._connect() as conn:
        row = conn.execute("SELECT * FROM catalog_migration WHERE owner_id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def _move(conn, user_id: str, expected: str, to: str, *, error: str | None = None, source_revision: int | None = None) -> bool:
    """The one place the state changes. True only if the person was in `expected`; a second caller finds it moved and gets False."""
    if (expected, to) not in MOVES:
        raise ValueError(f"catalog migration cannot move from {expected} to {to}")
    return conn.execute(
        "UPDATE catalog_migration SET state = ?, error = ?, source_revision = COALESCE(?, source_revision), "
        "started_at = CASE WHEN ? = 'migrating' THEN ? ELSE started_at END, "
        "finished_at = CASE WHEN ? IN ('verified', 'failed') THEN ? ELSE NULL END "
        "WHERE owner_id = ? AND state = ?",
        (to, error, source_revision, to, _now(), to, _now(), user_id, expected)).rowcount == 1


def move(user_id: str, expected: str, to: str, *, error: str | None = None, source_revision: int | None = None) -> bool:
    with db._connect() as conn:
        return _move(conn, user_id, expected, to, error=error, source_revision=source_revision)


def expire_stale(user_id: str) -> bool:
    """A run that nobody finished (a crash, a restart) is failed by its age, never by sweeping everything at startup."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=STALE_MINUTES)).isoformat()
    with db._connect() as conn:
        return conn.execute("UPDATE catalog_migration SET state = 'failed', error = 'The move was interrupted.', finished_at = ? "
                            "WHERE owner_id = ? AND state = 'migrating' AND started_at < ?", (_now(), user_id, cutoff)).rowcount == 1


# ---- the switch and the lock on the old record ---------------------------------------------------------------------------
SWITCH_KEY = "server_catalog"


def switch_on() -> bool:
    """Whether moves may START. It never changes what a person who has moved sees. Ships off."""
    return bool((db.get_setting(SWITCH_KEY) or {}).get("on"))


def moved_count() -> int:
    with db._connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM catalog_migration WHERE state IN ('verified', 'migrating')").fetchone()[0]


def set_switch(on: bool) -> bool:
    """The one setter. Turning it off is refused, in the same statement, while anyone has moved or is moving: returns False then."""
    with db._connect() as conn:
        guard = "" if on else "WHERE NOT EXISTS (SELECT 1 FROM catalog_migration WHERE state IN ('verified', 'migrating'))"
        return conn.execute(
            f"INSERT INTO app_settings (key, value, updated_at) SELECT ?, ?, ? {guard} "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (SWITCH_KEY, json.dumps({"on": on}), _now())).rowcount == 1


def legacy_locked(user_id: str, tenant_id: str) -> bool:
    """True when the browser-written `catalog` record must not be written any more: the person's move has started or finished, or the
    workspace is a team's (a team has no such record, only the server catalog)."""
    if tenant_id != user_id:
        return True
    row = current(user_id)
    return bool(row) and row["state"] in ("migrating", "verified")


# ---- the rows ------------------------------------------------------------------------------------------------------------
def read_rows(tenant_id: str) -> dict:
    with db._connect() as conn:
        def all_(sql):
            return [tuple(r) for r in conn.execute(sql, (tenant_id,)).fetchall()]
        return {
            "spaces": all_("SELECT space_id, name, sort_order FROM catalog_spaces WHERE tenant_id = ? ORDER BY sort_order"),
            "folders": all_("SELECT space_id, folder_id, name, sort_order FROM catalog_folders WHERE tenant_id = ? ORDER BY sort_order"),
            "collections": all_("SELECT space_id, collection_id, name, sort_order FROM catalog_collections WHERE tenant_id = ? ORDER BY sort_order"),
            "collection_documents": all_("SELECT collection_id, document_id, sort_order FROM catalog_collection_documents "
                                         "WHERE tenant_id = ? ORDER BY collection_id, sort_order"),
            "placements": all_("SELECT document_id, space_id, folder_id FROM catalog_placements WHERE tenant_id = ? ORDER BY document_id, space_id"),
            "categories": {r[0]: r[1] for r in all_("SELECT id, COALESCE(category_label, '') FROM documents "
                                                   "WHERE tenant_id = ? AND category_source = 'user'")},
            "profile": {},
        }


def write_rows(tenant_id: str, owner_id: str, plan: dict) -> None:
    """Replaces the workspace's catalog rows with `plan`'s, in one transaction. Hand-set categories go onto the documents."""
    with db._connect() as conn:
        for table in ("catalog_collection_documents", "catalog_placements", "catalog_collections", "catalog_folders", "catalog_spaces"):
            conn.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (tenant_id,))
        for space_id, name, order in plan["spaces"]:
            conn.execute("INSERT INTO catalog_spaces (tenant_id, space_id, owner_id, name, sort_order) VALUES (?, ?, ?, ?, ?)",
                         (tenant_id, space_id, owner_id, name, order))
        for space_id, folder_id, name, order in plan["folders"]:
            conn.execute("INSERT INTO catalog_folders (tenant_id, folder_id, space_id, owner_id, name, sort_order) VALUES (?, ?, ?, ?, ?, ?)",
                         (tenant_id, folder_id, space_id, owner_id, name, order))
        for space_id, collection_id, name, order in plan["collections"]:
            conn.execute("INSERT INTO catalog_collections (tenant_id, collection_id, space_id, owner_id, name, sort_order) VALUES (?, ?, ?, ?, ?, ?)",
                         (tenant_id, collection_id, space_id, owner_id, name, order))
        for collection_id, document_id, order in plan["collection_documents"]:
            conn.execute("INSERT INTO catalog_collection_documents (tenant_id, collection_id, document_id, owner_id, sort_order) VALUES (?, ?, ?, ?, ?)",
                         (tenant_id, collection_id, document_id, owner_id, order))
        for document_id, space_id, folder_id in plan["placements"]:
            conn.execute("INSERT INTO catalog_placements (tenant_id, document_id, space_id, folder_id, owner_id) VALUES (?, ?, ?, ?, ?)",
                         (tenant_id, document_id, space_id, folder_id, owner_id))
        for document_id, label in plan["categories"].items():
            db.set_user_category_in(conn, document_id, tenant_id, label)


def ensure_default_space(tenant_id: str, owner_id: str) -> None:
    """A workspace that has never had a catalog (a new team) starts with the one default space. Idempotent."""
    with db._connect() as conn:
        conn.execute("INSERT INTO catalog_spaces (tenant_id, space_id, owner_id, name, sort_order) VALUES (?, 'org', ?, 'My workspace', 0) "
                     "ON CONFLICT (tenant_id, space_id) DO NOTHING", (tenant_id, owner_id))


# ---- the person's profile (the same in every workspace) -----------------------------------------------------------------
def read_profile(user_id: str) -> tuple[dict, int]:
    with db.as_tenant(user_id, user_id):
        value, revision = db.read_state(user_id, PROFILE_KEY)
    return (json.loads(value) if value else {}), revision


def write_profile(user_id: str, profile: dict, expected_revision: int) -> int | None:
    with db.as_tenant(user_id, user_id):
        return db.write_state(user_id, PROFILE_KEY, json.dumps(profile), expected_revision)


# ---- reading the catalog in the browser's shape ---------------------------------------------------------------------------
def catalog_for(user_id: str, tenant_id: str) -> dict:
    """The catalog of the workspace the request is bound to, in the shape the browser reads."""
    ensure_default_space(tenant_id, user_id)
    rows = read_rows(tenant_id)
    rows["profile"] = read_profile(user_id)[0]
    documents = [dict(r) for r in db.list_documents(user_id)]
    return catalog.rebuild(rows, documents)


# ---- the migration ---------------------------------------------------------------------------------------------------------
def migrate(user_id: str) -> str:
    """Moves one person (their personal workspace) onto the server catalog. Returns their state: `verified`, `failed`, or
    `migrating` when another request is already doing it. Safe to call again: a verified person is left alone."""
    with db.as_tenant(user_id, user_id):
        ensure(user_id)
        expire_stale(user_id)
        with db._immediate() as conn:                                # the lock write_state takes: no legacy write between read and flip
            state = conn.execute("SELECT state FROM catalog_migration WHERE owner_id = ?", (user_id,)).fetchone()["state"]
            if state in ("verified", "migrating"):
                return state
            legacy = conn.execute("SELECT value, revision FROM user_state WHERE tenant_id = ? AND owner_id = ? AND key = 'catalog'",
                                  (user_id, user_id)).fetchone()
            if not _move(conn, user_id, state, "migrating", source_revision=legacy["revision"] if legacy else 0):
                return "migrating"
        try:
            record = json.loads(legacy["value"]) if legacy else EMPTY
            owned = {d["id"]: d for d in (dict(r) for r in db.list_documents(user_id))}
            plan = catalog.plan(record, owned)
            write_rows(user_id, user_id, plan)
            profile = plan["profile"]
            stored, revision = read_profile(user_id)
            if stored != profile and write_profile(user_id, profile, revision) is None:
                raise RuntimeError("the profile changed while it was being moved")
            problems = catalog.verify(record, catalog_for(user_id, user_id), owned)
            if problems:
                raise RuntimeError("verification failed: " + "; ".join(problems))
        except Exception as exc:                                     # becomes a visible, retryable `failed`, and is logged
            logger.warning("catalog_migration_failed", error=str(exc)[:200])
            move(user_id, "migrating", "failed", error=str(exc)[:500])
            return "failed"
        move(user_id, "migrating", "verified")
        return "verified"
