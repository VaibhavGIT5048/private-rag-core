"""The catalog changed one small step at a time (Epic 03, T3.1.2; docs/EPIC3-3.1-DESIGN.md, section 16).

Each function is one action the browser used to save as a whole record, run in the workspace the request is bound to. Each is a
guarded write: a name that is taken is refused by a unique index (so two requests at once cannot both win), a missing parent or
document is a 404, and the id the caller supplies is the retry key: sending the same id with the same content again changes nothing.
Who may call them (`organize`) and whether the person is on the server catalog are decided in the routes."""
from __future__ import annotations

import re
import unicodedata

from APP import db
from APP.accounts import catalog

_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")        # matched with fullmatch: `$` would also accept a trailing newline
MAX_NAME, MAX_CATEGORY = 120, 80
_UNIQUE, _FOREIGN_KEY = "23505", "23503"
_UNSAFE = {"Cc", "Cf", "Cs", "Zl", "Zp"}            # control, format (zero-width, direction marks), surrogate, line and paragraph separators
_BLANK = {0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800}   # letters and symbols that draw nothing: Hangul fillers, braille blank


class CatalogError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _id(value) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value) or not value.strip("."):      # "." and ".." are path segments in a URL
        raise CatalogError(422, "That id is not valid.")
    return value


def _text(value, limit: int) -> str | None:
    """The text trimmed and composed (NFC), or None when it is not text, too long, or holds a control, format or separator character."""
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFC", value.strip())
    if len(text) > limit or any(unicodedata.category(c) in _UNSAFE for c in text):
        return None
    return text


def _visible(text: str) -> bool:
    return any(unicodedata.category(c)[0] in "LNPS" and ord(c) not in _BLANK for c in text)


def _name(value, limit: int = MAX_NAME) -> str:
    """Whether two names are the same is decided by the unique indexes, on the name composed (NFKC) and lowercased."""
    text = _text(value, limit)
    if not text or not _visible(text):
        raise CatalogError(422, f"A name is required, up to {limit} characters, on one line.")
    return text


def _label(value) -> str:
    text = _text(value, MAX_CATEGORY)
    if text is None or (text and not _visible(text)):
        raise CatalogError(422, f"A category is text of up to {MAX_CATEGORY} characters.")
    return text


def _tenant(user_id: str) -> str:
    return db._ws(user_id)


def _taken(exc: Exception, message: str) -> CatalogError:
    return CatalogError(409, message) if getattr(exc, "sqlstate", None) == _UNIQUE else exc


def _vanished(exc: Exception) -> Exception:
    """A row the call points at (a document, folder or space) was deleted by another request after the call checked it: a foreign key
    violation, answered as a 404. The call raises out of its transaction, so none of it is kept."""
    if getattr(exc, "sqlstate", None) != _FOREIGN_KEY:
        return exc
    constraint = getattr(getattr(exc, "diag", None), "constraint_name", None) or ""
    if "folder_id" in constraint:
        return CatalogError(404, "That folder no longer exists.")
    if "space_id" in constraint:
        return CatalogError(404, "That workspace no longer exists.")
    return CatalogError(404, "Document not found")


def _default_space(conn, tenant: str) -> str | None:
    row = conn.execute("SELECT space_id FROM catalog_spaces WHERE tenant_id = ? ORDER BY sort_order, space_id LIMIT 1", (tenant,)).fetchone()
    return row["space_id"] if row else None


def _require_space(conn, tenant: str, space_id: str) -> None:
    if not conn.execute("SELECT 1 FROM catalog_spaces WHERE tenant_id = ? AND space_id = ?", (tenant, space_id)).fetchone():
        raise CatalogError(404, "That workspace no longer exists.")


def _require_documents(conn, tenant: str, ids: list[str]) -> None:
    found = {r["id"] for r in conn.execute("SELECT id FROM documents WHERE tenant_id = ? AND status = 'ready' AND id = ANY(?)", (tenant, ids)).fetchall()}
    if found != set(ids):
        raise CatalogError(404, "Document not found")


def _lock(conn, tenant: str) -> None:
    """One lock per workspace for the catalog's creating calls, so a count and the insert it allows cannot be split by another request."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("catalog-ws:" + tenant,))


def _room(conn, tenant: str, table: str, id_column: str, new_id: str, limit: int, what: str) -> None:
    """Refuses (409) a NEW row once the workspace holds `limit` of them. A row that already exists is a retry and is let through."""
    if conn.execute(f"SELECT 1 FROM {table} WHERE tenant_id = ? AND {id_column} = ?", (tenant, new_id)).fetchone():
        return
    if conn.execute(f"SELECT COUNT(*) FROM {table} WHERE tenant_id = ?", (tenant,)).fetchone()[0] >= limit:
        raise CatalogError(409, f"This workspace has reached its limit of {limit} {what}.")


def _insert_once(conn, sql: str, params: tuple, same_sql: str, same_params: tuple, name_message: str) -> None:
    """Inserts; if the id already exists with the same content that is a retry and succeeds, otherwise 409."""
    try:
        if conn.execute(sql, params).rowcount == 1:
            return
    except db.IntegrityError as exc:
        raise _taken(exc, name_message) from exc
    if not conn.execute(same_sql, same_params).fetchone():
        raise CatalogError(409, "That id is already used.")


def _space_in(conn, tenant: str, user_id: str, space_id: str, name: str) -> None:
    _room(conn, tenant, "catalog_spaces", "space_id", space_id, catalog.MAX_SPACES, "workspaces")
    _insert_once(conn,
                 "INSERT INTO catalog_spaces (tenant_id, space_id, owner_id, name, sort_order) "
                 "SELECT ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_spaces WHERE tenant_id = ? ON CONFLICT (tenant_id, space_id) DO NOTHING",
                 (tenant, space_id, user_id, name, tenant),
                 "SELECT 1 FROM catalog_spaces WHERE tenant_id = ? AND space_id = ? AND name = ?", (tenant, space_id, name),
                 "A workspace with that name already exists.")


def create_space(user_id: str, space_id: str, name: str) -> None:
    space_id, name, tenant = _id(space_id), _name(name), _tenant(user_id)
    with db._connect() as conn:
        _lock(conn, tenant)
        _space_in(conn, tenant, user_id, space_id, name)


def rename_space(user_id: str, space_id: str, name: str) -> None:
    name, tenant = _name(name), _tenant(user_id)
    with db._connect() as conn:
        try:
            changed = conn.execute("UPDATE catalog_spaces SET name = ? WHERE tenant_id = ? AND space_id = ?", (name, tenant, space_id)).rowcount
        except db.IntegrityError as exc:
            raise _taken(exc, "That name is already used. Choose another.") from exc
    if not changed:
        raise CatalogError(404, "That workspace no longer exists.")


def _folder_in(conn, tenant: str, user_id: str, folder_id: str, space_id: str, name: str) -> None:
    _room(conn, tenant, "catalog_folders", "folder_id", folder_id, catalog.MAX_FOLDERS, "folders")
    _insert_once(conn,
                 "INSERT INTO catalog_folders (tenant_id, folder_id, space_id, owner_id, name, sort_order) "
                 "SELECT ?, ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_folders WHERE tenant_id = ? AND space_id = ? "
                 "ON CONFLICT (tenant_id, folder_id) DO NOTHING",
                 (tenant, folder_id, space_id, user_id, name, tenant, space_id),
                 "SELECT 1 FROM catalog_folders WHERE tenant_id = ? AND folder_id = ? AND space_id = ? AND name = ?", (tenant, folder_id, space_id, name),
                 "A folder with that name already exists.")


def create_folder(user_id: str, folder_id: str, space_id: str, name: str, document_ids: list[str] | None = None) -> None:
    """Creates a folder and, in the same transaction, moves the given documents into it (a new folder made from a selection)."""
    folder_id, name, tenant = _id(folder_id), _name(name), _tenant(user_id)
    ids = list(dict.fromkeys(document_ids or []))
    with db._connect() as conn:
        _lock(conn, tenant)
        _require_space(conn, tenant, _id(space_id))
        _require_documents(conn, tenant, ids)
        _folder_in(conn, tenant, user_id, folder_id, space_id, name)
        for doc_id in ids:
            _place(conn, tenant, user_id, doc_id, space_id, folder_id)


def delete_folder(user_id: str, folder_id: str) -> bool:
    """Deletes a folder. Its documents are kept: in the same transaction they move to the root of the folder's space."""
    tenant = _tenant(user_id)
    with db._connect() as conn:
        row = conn.execute("SELECT space_id FROM catalog_folders WHERE tenant_id = ? AND folder_id = ?", (tenant, folder_id)).fetchone()
        if row is None:
            return False
        conn.execute("UPDATE catalog_placements SET folder_id = NULL WHERE tenant_id = ? AND folder_id = ?", (tenant, folder_id))
        return conn.execute("DELETE FROM catalog_folders WHERE tenant_id = ? AND folder_id = ?", (tenant, folder_id)).rowcount == 1


def _place(conn, tenant: str, user_id: str, doc_id: str, space_id: str, folder_id: str | None) -> None:
    """Places a document in one space. A document with no row at all is at the root of the default space; giving it its first row in
    another space (a copy or an import) writes that implicit place down first, so it does not silently leave the source."""
    default = _default_space(conn, tenant)
    try:
        if space_id != default and default and not conn.execute("SELECT 1 FROM catalog_placements WHERE tenant_id = ? AND document_id = ?", (tenant, doc_id)).fetchone():
            conn.execute("INSERT INTO catalog_placements (tenant_id, document_id, space_id, folder_id, owner_id) VALUES (?, ?, ?, NULL, ?) "
                         "ON CONFLICT (tenant_id, document_id, space_id) DO NOTHING", (tenant, doc_id, default, user_id))
        conn.execute("INSERT INTO catalog_placements (tenant_id, document_id, space_id, folder_id, owner_id) VALUES (?, ?, ?, ?, ?) "
                     "ON CONFLICT (tenant_id, document_id, space_id) DO UPDATE SET folder_id = excluded.folder_id",
                     (tenant, doc_id, space_id, folder_id, user_id))
    except db.IntegrityError as exc:
        raise _vanished(exc) from exc


def move_documents(user_id: str, space_id: str, folder_id: str | None, document_ids: list[str]) -> None:
    """Puts the documents in a folder (or at the root) of one space, all or none. Their place in any other space is untouched."""
    ids, tenant = list(dict.fromkeys(document_ids)), _tenant(user_id)
    with db._connect() as conn:
        _require_space(conn, tenant, space_id)
        if folder_id is not None and not conn.execute("SELECT 1 FROM catalog_folders WHERE tenant_id = ? AND folder_id = ? AND space_id = ?",
                                                      (tenant, folder_id, space_id)).fetchone():
            raise CatalogError(404, "That folder no longer exists.")
        _require_documents(conn, tenant, ids)
        for doc_id in ids:
            _place(conn, tenant, user_id, doc_id, space_id, folder_id)


def _add_members(conn, tenant: str, user_id: str, collection_id: str, ids: list[str]) -> None:
    for doc_id in ids:
        try:
            conn.execute("INSERT INTO catalog_collection_documents (tenant_id, collection_id, document_id, owner_id, sort_order) "
                         "SELECT ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_collection_documents WHERE tenant_id = ? AND collection_id = ? "
                         "ON CONFLICT (tenant_id, collection_id, document_id) DO NOTHING", (tenant, collection_id, doc_id, user_id, tenant, collection_id))
        except db.IntegrityError as exc:
            raise _vanished(exc) from exc


def _collection_in(conn, tenant: str, user_id: str, collection_id: str, space_id: str, name: str, ids: list[str]) -> None:
    _room(conn, tenant, "catalog_collections", "collection_id", collection_id, catalog.MAX_COLLECTIONS, "collections")
    try:
        created = conn.execute("INSERT INTO catalog_collections (tenant_id, collection_id, space_id, owner_id, name, sort_order) "
                               "SELECT ?, ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_collections WHERE tenant_id = ? AND space_id = ? "
                               "ON CONFLICT (tenant_id, collection_id) DO NOTHING",
                               (tenant, collection_id, space_id, user_id, name, tenant, space_id)).rowcount == 1
    except db.IntegrityError as exc:
        raise _taken(exc, "A collection with that name already exists.") from exc
    if not created:                                                                     # a retry of the same request, or a clash of ids
        members = {r["document_id"] for r in conn.execute("SELECT document_id FROM catalog_collection_documents WHERE tenant_id = ? AND collection_id = ?",
                                                          (tenant, collection_id)).fetchall()}
        if members != set(ids) or not conn.execute("SELECT 1 FROM catalog_collections WHERE tenant_id = ? AND collection_id = ? AND space_id = ? AND name = ?",
                                                    (tenant, collection_id, space_id, name)).fetchone():
            raise CatalogError(409, "That id is already used.")
        return
    _add_members(conn, tenant, user_id, collection_id, ids)


def create_collection(user_id: str, collection_id: str, space_id: str, name: str, document_ids: list[str]) -> None:
    collection_id, name, tenant = _id(collection_id), _name(name), _tenant(user_id)
    ids = list(dict.fromkeys(document_ids))
    with db._connect() as conn:
        _lock(conn, tenant)
        _require_space(conn, tenant, _id(space_id))
        _require_documents(conn, tenant, ids)
        _collection_in(conn, tenant, user_id, collection_id, space_id, name, ids)


def import_bundle(user_id: str, new_space: dict | None, target_space_id: str | None, folders: list[dict], collections: list[dict],
                  placements: list[dict]) -> None:
    """A workspace bundle (a copy or an import): its space (new or existing), folders, collections and placements, all or none. The
    ids the caller supplies are the retry key, so sending the same bundle again changes nothing."""
    tenant = _tenant(user_id)
    if sum(len(c.get("document_ids") or []) for c in collections) > catalog.MAX_IMPORT_MEMBERSHIPS:
        raise CatalogError(422, f"A bundle may place at most {catalog.MAX_IMPORT_MEMBERSHIPS} documents in collections.")
    with db._connect() as conn:
        _lock(conn, tenant)
        if new_space is not None:
            space_id = _id(new_space.get("id"))
            _space_in(conn, tenant, user_id, space_id, _name(new_space.get("name")))
        elif target_space_id is not None:
            space_id = _id(target_space_id)
            _require_space(conn, tenant, space_id)
        else:
            raise CatalogError(422, "Choose a workspace to import into.")
        folder_ids = set()
        for folder in folders:
            folder_id = _id(folder.get("id"))
            _folder_in(conn, tenant, user_id, folder_id, space_id, _name(folder.get("name")))
            folder_ids.add(folder_id)
        _require_documents(conn, tenant, list(dict.fromkeys(p["document_id"] for p in placements)))
        for placement in placements:
            folder_id = placement.get("folder_id")
            if folder_id is not None and folder_id not in folder_ids and not conn.execute(
                    "SELECT 1 FROM catalog_folders WHERE tenant_id = ? AND folder_id = ? AND space_id = ?", (tenant, folder_id, space_id)).fetchone():
                raise CatalogError(404, "That folder no longer exists.")
            _place(conn, tenant, user_id, placement["document_id"], space_id, folder_id)
        for collection in collections:
            ids = list(dict.fromkeys(collection.get("document_ids") or []))
            _require_documents(conn, tenant, ids)
            _collection_in(conn, tenant, user_id, _id(collection.get("id")), space_id, _name(collection.get("name")), ids)


def update_collection(user_id: str, collection_id: str, name: str | None, document_ids: list[str] | None) -> None:
    tenant = _tenant(user_id)
    with db._connect() as conn:
        if not conn.execute("SELECT 1 FROM catalog_collections WHERE tenant_id = ? AND collection_id = ?", (tenant, collection_id)).fetchone():
            raise CatalogError(404, "That collection no longer exists.")
        if name is not None:
            try:
                conn.execute("UPDATE catalog_collections SET name = ? WHERE tenant_id = ? AND collection_id = ?", (_name(name), tenant, collection_id))
            except db.IntegrityError as exc:
                raise _taken(exc, "A collection with that name already exists.") from exc
        if document_ids is not None:
            ids = list(dict.fromkeys(document_ids))
            _require_documents(conn, tenant, ids)
            conn.execute("DELETE FROM catalog_collection_documents WHERE tenant_id = ? AND collection_id = ?", (tenant, collection_id))
            _add_members(conn, tenant, user_id, collection_id, ids)


def add_to_collection(user_id: str, collection_id: str, document_ids: list[str]) -> None:
    tenant, ids = _tenant(user_id), list(dict.fromkeys(document_ids))
    with db._connect() as conn:
        if not conn.execute("SELECT 1 FROM catalog_collections WHERE tenant_id = ? AND collection_id = ?", (tenant, collection_id)).fetchone():
            raise CatalogError(404, "That collection no longer exists.")
        _require_documents(conn, tenant, ids)
        _add_members(conn, tenant, user_id, collection_id, ids)


def delete_collection(user_id: str, collection_id: str) -> bool:
    with db._connect() as conn:
        return conn.execute("DELETE FROM catalog_collections WHERE tenant_id = ? AND collection_id = ?", (_tenant(user_id), collection_id)).rowcount == 1


def set_category(user_id: str, document_id: str, label) -> None:
    """A person's own category, which may be empty (cleared by hand). Not a state of its own: see db.set_user_category_in."""
    if not db.set_user_category(document_id, user_id, _label(label)):
        raise CatalogError(404, "Document not found")
