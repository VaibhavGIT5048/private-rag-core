"""The catalog on the server: its tables, the per-person migration machine, and the migration itself (Epic 03, T3.1.2,
docs/EPIC3-3.1-DESIGN.md, sections 16 and 17).

Spaces, folders, collections and where each document sits are workspace-level rows (every member reads them; what a role may
change is `authorize()`'s decision). Moving a person from the browser-written record to these rows is one machine:

    pending -> migrating -> verified | failed;  failed -> migrating (a retry)

`catalog_migration.state` is the only owner of "is this person on the server catalog", and it is written ONLY by the service-mode
functions in APP/db.py (catalog_claim, catalog_finish, catalog_fail, catalog_expire, catalog_move). The claim reads the old record and
flips to `migrating` in one transaction under the person's lock; the whole move (rows, profile, categories, verification, the flip to
`verified`) is ONE transaction, so a failure leaves nothing behind; a run nobody finished is failed by age."""
from __future__ import annotations

import json

import structlog

from APP import db
from APP.accounts import avatars, catalog

logger = structlog.get_logger("catalog")

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_spaces (
    tenant_id TEXT NOT NULL, space_id TEXT NOT NULL, owner_id TEXT NOT NULL,
    name TEXT NOT NULL, sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, space_id)
);
CREATE TABLE IF NOT EXISTS catalog_folders (
    tenant_id TEXT NOT NULL, folder_id TEXT NOT NULL, space_id TEXT NOT NULL, owner_id TEXT NOT NULL,
    name TEXT NOT NULL, parent_id TEXT, sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, folder_id),
    FOREIGN KEY (tenant_id, space_id) REFERENCES catalog_spaces (tenant_id, space_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS catalog_collections (
    tenant_id TEXT NOT NULL, collection_id TEXT NOT NULL, space_id TEXT NOT NULL, owner_id TEXT NOT NULL,
    name TEXT NOT NULL, sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, collection_id),
    FOREIGN KEY (tenant_id, space_id) REFERENCES catalog_spaces (tenant_id, space_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS catalog_collection_documents (
    tenant_id TEXT NOT NULL, collection_id TEXT NOT NULL, document_id TEXT NOT NULL, owner_id TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    PRIMARY KEY (tenant_id, collection_id, document_id),
    FOREIGN KEY (tenant_id, collection_id) REFERENCES catalog_collections (tenant_id, collection_id) ON DELETE CASCADE,
    FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) ON DELETE CASCADE
);
-- A document is placed in each space that lists it (a copied workspace lists it in two), in one folder or at that space's root. A
-- document with no row at all sits at the root of the default space.
CREATE TABLE IF NOT EXISTS catalog_placements (
    tenant_id TEXT NOT NULL, document_id TEXT NOT NULL, space_id TEXT NOT NULL, folder_id TEXT, owner_id TEXT NOT NULL,
    PRIMARY KEY (tenant_id, document_id, space_id),
    FOREIGN KEY (document_id, tenant_id) REFERENCES documents (id, tenant_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, space_id) REFERENCES catalog_spaces (tenant_id, space_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, folder_id) REFERENCES catalog_folders (tenant_id, folder_id)
);
-- A name is unique inside its space (a workspace's spaces, a space's folders and collections), compared composed (NFKC) and lowercased,
-- so a lookalike spelling is the same name. The new indexes are made before the old ones are dropped.
CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_spaces_name_nfkc ON catalog_spaces (tenant_id, lower(normalize(name, NFKC)));
CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_folders_name_nfkc ON catalog_folders (tenant_id, space_id, lower(normalize(name, NFKC)));
CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_collections_name_nfkc ON catalog_collections (tenant_id, space_id, lower(normalize(name, NFKC)));
DROP INDEX IF EXISTS idx_catalog_spaces_name;
DROP INDEX IF EXISTS idx_catalog_folders_name;
DROP INDEX IF EXISTS idx_catalog_collections_name;
-- One row per person: whether they are on the server catalog. The only owner of that fact.
CREATE TABLE IF NOT EXISTS catalog_migration (
    owner_id TEXT PRIMARY KEY REFERENCES users(id),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'migrating', 'verified', 'failed')),
    source_revision INTEGER, started_at TEXT, finished_at TEXT, error TEXT, run_id TEXT
);
-- A person's own settings (display name, layout): the same in every workspace they belong to, so an ACCOUNT table with one writer
-- (catalog_store.write_profile), its shape and size checked there.
CREATE TABLE IF NOT EXISTS person_profile (
    owner_id TEXT PRIMARY KEY REFERENCES users(id),
    value TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL
);
"""

WORKSPACE_TABLES = ("catalog_spaces", "catalog_folders", "catalog_collections", "catalog_collection_documents", "catalog_placements")
# The creator column of a workspace row is a plain "created by", with no foreign key to users: removing a person must not remove
# or block what a team keeps. Needed for databases made before this was decided; harmless on a new one.
_DROP_CREATOR_KEYS = tuple(f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS {t}_owner_id_fkey" for t in WORKSPACE_TABLES)
_MACHINE_COLUMNS = ("ALTER TABLE catalog_migration ADD COLUMN run_id TEXT",)
MOVES = {("pending", "migrating"), ("migrating", "verified"), ("migrating", "failed"), ("failed", "migrating")}
STALE_MINUTES = db.CATALOG_STALE_MINUTES
EMPTY = {"orgs": [{"id": catalog.DEFAULT_ORG, "name": "Personal", "spaces": [{"id": "org", "name": "My workspace", "docs": [], "folders": []}]}]}
MAX_PROFILE_BYTES = 8192
GENERIC_FAILURE = "The move could not be completed. Try again."
DEFAULT_SPACE_ID, DEFAULT_SPACE_NAME = "org", "My workspace"


class ProfileError(ValueError):
    """A profile that is not an object, or is too large."""


class MoveFailed(Exception):
    """A move that must fail with this FIXED text (never a stored value or database text)."""


def _use(conn):
    """The caller's transaction when given one, otherwise a new one."""
    from contextlib import nullcontext
    return nullcontext(conn) if conn is not None else db._connect()


# ---- the machine: reads, and declared moves (the writes are service-mode functions in db.py) -------------------------------
def ensure(user_id: str) -> None:
    db.catalog_ensure(user_id)


def current(user_id: str) -> dict | None:
    with db._connect() as conn:
        row = conn.execute("SELECT * FROM catalog_migration WHERE owner_id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def move(user_id: str, expected: str, to: str, *, error: str | None = None) -> bool:
    """A declared move, by compare-and-set: True only if the person was in `expected`."""
    if (expected, to) not in MOVES:
        raise ValueError(f"catalog migration cannot move from {expected} to {to}")
    return db.catalog_move(user_id, expected, to, error=error)


def expire_stale(user_id: str) -> bool:
    return db.catalog_expire(user_id)


# ---- the rows ------------------------------------------------------------------------------------------------------------
def read_rows(tenant_id: str, conn=None) -> dict:
    with _use(conn) as c:
        def all_(sql):
            return [tuple(r) for r in c.execute(sql, (tenant_id,)).fetchall()]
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


def _insert_many(c, table: str, columns: list[str], types: list[str], rows: list[tuple]) -> None:
    """All the rows of one table in ONE statement (arrays), however many there are."""
    if not rows:
        return
    arrays = ", ".join(f"?::{t}[]" for t in types)
    c.execute(f"INSERT INTO {table} ({', '.join(columns)}) SELECT * FROM unnest({arrays})",
              tuple([r[i] for r in rows] for i in range(len(columns))))


def write_rows(tenant_id: str, owner_id: str, plan: dict, conn=None) -> None:
    """Replaces the workspace's catalog rows with `plan`'s, in the caller's transaction (or its own). A handful of statements, never
    one per row. Hand-set categories go onto the documents."""
    with _use(conn) as c:
        for table in ("catalog_collection_documents", "catalog_placements", "catalog_collections", "catalog_folders", "catalog_spaces"):
            c.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (tenant_id,))
        T, O = tenant_id, owner_id
        _insert_many(c, "catalog_spaces", ["tenant_id", "space_id", "owner_id", "name", "sort_order"], ["text"] * 4 + ["int"],
                     [(T, sid, O, name, order) for sid, name, order in plan["spaces"]])
        _insert_many(c, "catalog_folders", ["tenant_id", "folder_id", "space_id", "owner_id", "name", "sort_order"], ["text"] * 5 + ["int"],
                     [(T, fid, sid, O, name, order) for sid, fid, name, order in plan["folders"]])
        _insert_many(c, "catalog_collections", ["tenant_id", "collection_id", "space_id", "owner_id", "name", "sort_order"], ["text"] * 5 + ["int"],
                     [(T, cid, sid, O, name, order) for sid, cid, name, order in plan["collections"]])
        _insert_many(c, "catalog_collection_documents", ["tenant_id", "collection_id", "document_id", "owner_id", "sort_order"], ["text"] * 4 + ["int"],
                     [(T, cid, did, O, order) for cid, did, order in plan["collection_documents"]])
        _insert_many(c, "catalog_placements", ["tenant_id", "document_id", "space_id", "folder_id", "owner_id"], ["text"] * 5,
                     [(T, did, sid, fid, O) for did, sid, fid in plan["placements"]])
        db.set_user_categories_in(c, tenant_id, plan["categories"])


def ensure_default_space(tenant_id: str, owner_id: str) -> None:
    """A workspace that has never had a catalog (a new team) starts with the one default space. Idempotent."""
    with db._connect() as conn:
        conn.execute("INSERT INTO catalog_spaces (tenant_id, space_id, owner_id, name, sort_order) VALUES (?, ?, ?, ?, 0) "
                     "ON CONFLICT (tenant_id, space_id) DO NOTHING", (tenant_id, DEFAULT_SPACE_ID, owner_id, DEFAULT_SPACE_NAME))


# ---- the person's profile (the same in every workspace) -----------------------------------------------------------------
def read_profile(user_id: str, conn=None) -> tuple[dict, int]:
    with _use(conn) as c:
        row = c.execute("SELECT value, revision FROM person_profile WHERE owner_id = ?", (user_id,)).fetchone()
    return (json.loads(row["value"]), row["revision"]) if row else ({}, 0)


def write_profile(user_id: str, profile, expected_revision: int, conn=None) -> int | None:
    """Saves the profile if it is still at `expected_revision` (0 = never saved); returns the new revision, or None when stale."""
    if not isinstance(profile, dict):
        raise ProfileError("A profile is an object.")
    if "avatar" in profile:                                    # settings, not an image: only what the picker can produce
        try:
            profile = {**profile, "avatar": avatars.clean_avatar(profile["avatar"])}
        except avatars.AvatarError as exc:
            raise ProfileError(str(exc)) from None
    text = json.dumps(profile)
    if len(text) > MAX_PROFILE_BYTES:
        raise ProfileError("That profile is too large.")
    with _use(conn) as c:
        if expected_revision == 0:
            created = c.execute("INSERT INTO person_profile (owner_id, value, revision, updated_at) VALUES (?, ?, 1, ?) "
                                "ON CONFLICT (owner_id) DO NOTHING", (user_id, text, db._now())).rowcount == 1
            return 1 if created else None
        updated = c.execute("UPDATE person_profile SET value = ?, revision = revision + 1, updated_at = ? "
                            "WHERE owner_id = ? AND revision = ?", (text, db._now(), user_id, expected_revision)).rowcount == 1
        return expected_revision + 1 if updated else None


# ---- reading the catalog in the browser's shape ---------------------------------------------------------------------------
def catalog_for(user_id: str, tenant_id: str, conn=None) -> dict:
    """The catalog of the workspace the request is bound to, in the shape the browser reads."""
    rows = read_rows(tenant_id, conn)
    if not rows["spaces"]:                                     # a read writes nothing: a workspace nobody has organized yet shows the default space
        rows["spaces"] = [(DEFAULT_SPACE_ID, DEFAULT_SPACE_NAME, 0)]
    rows["profile"] = read_profile(user_id, conn)[0]
    documents = [dict(r) for r in db.list_documents(user_id, conn)]
    return catalog.rebuild(rows, documents)


# ---- the migration ---------------------------------------------------------------------------------------------------------
def migrate(user_id: str) -> str:
    """Moves one person (their personal workspace) onto the server catalog. Returns their state: `verified`, `failed`, or `migrating`
    when another request is already doing it. Safe to call again: a verified person is left alone."""
    with db.as_personal(user_id):
        claim = db.catalog_claim(user_id)
        if claim[0] != "claimed":
            return claim[0]
        _, old_text, revision, run_id = claim
        try:
            record = json.loads(old_text) if old_text else EMPTY
            with db._connect() as conn:                       # ONE transaction: all of it, or none of it
                owned = {d["id"]: d for d in db.list_documents(user_id, conn)}
                plan = catalog.plan(record, owned)
                if plan["repairs"]:
                    logger.info("catalog_move_repaired", repairs=plan["repairs"])      # how many, never which name or id
                write_rows(user_id, user_id, plan, conn)
                stored, stored_revision = read_profile(user_id, conn)
                if stored != plan["profile"] and write_profile(user_id, plan["profile"], stored_revision, conn) is None:
                    raise MoveFailed("The profile changed while the folders were moving.")
                problems = catalog.verify(record, catalog_for(user_id, user_id, conn), owned)
                if problems:
                    raise MoveFailed("The moved folders did not match the old ones (" + ", ".join(problems) + ").")
                now = conn.execute("SELECT revision FROM user_state WHERE tenant_id = ? AND owner_id = ? AND key = ?",
                                   (user_id, user_id, db.CATALOG_KEY)).fetchone()
                if (now["revision"] if now else 0) != revision:
                    raise MoveFailed("The folders changed while they were moving.")
                db.catalog_finish(conn, user_id, run_id)       # the last statement: the flip to verified
            return "verified"
        except db.CatalogRunLost:
            logger.warning("catalog_move_run_lost")
            return (current(user_id) or {}).get("state", "failed")          # failed by age meanwhile: say what is true
        except BaseException as exc:
            if isinstance(exc, (MoveFailed, catalog.CatalogShapeError)):
                reason = str(exc)
            elif isinstance(exc, Exception):
                logger.warning("catalog_move_failed", error_type=type(exc).__name__)      # the type is logged, never the text
                reason = GENERIC_FAILURE
            else:                                                  # SystemExit, KeyboardInterrupt: say so, then let it go on
                db.catalog_fail(user_id, run_id, GENERIC_FAILURE)
                raise

        db.catalog_fail(user_id, run_id, reason[:300])
        return "failed"
