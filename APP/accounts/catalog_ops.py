"""The catalog changed one small step at a time (Epic 03, T3.1.2; docs/EPIC3-3.1-DESIGN.md, section 16).

Each function is one action the browser used to save as a whole record, run in the workspace the request is bound to. Each is a
guarded write: a name that is taken is refused by a unique index (so two requests at once cannot both win), a missing parent or
document is a 404, and the id the caller supplies is the retry key: sending the same id with the same content again changes nothing.
Who may call them (`organize`) and whether the person is on the server catalog are decided in the routes."""
from __future__ import annotations

import re

from APP import db

_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
MAX_NAME, MAX_CATEGORY = 120, 80
_UNIQUE = "23505"


class CatalogError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _id(value) -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise CatalogError(422, "That id is not valid.")
    return value


def _name(value, limit: int = MAX_NAME) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > limit or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise CatalogError(422, f"A name is required, up to {limit} characters, on one line.")
    return text


def _tenant(user_id: str) -> str:
    return db._ws(user_id)


def _taken(exc: Exception, message: str) -> CatalogError:
    return CatalogError(409, message) if getattr(exc, "sqlstate", None) == _UNIQUE else exc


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


def _insert_once(conn, sql: str, params: tuple, same_sql: str, same_params: tuple, name_message: str) -> None:
    """Inserts; if the id already exists with the same content that is a retry and succeeds, otherwise 409."""
    try:
        if conn.execute(sql, params).rowcount == 1:
            return
    except db.IntegrityError as exc:
        raise _taken(exc, name_message) from exc
    if not conn.execute(same_sql, same_params).fetchone():
        raise CatalogError(409, "That id is already used.")


def create_space(user_id: str, space_id: str, name: str) -> None:
    space_id, name, tenant = _id(space_id), _name(name), _tenant(user_id)
    with db._connect() as conn:
        _insert_once(conn,
                     "INSERT INTO catalog_spaces (tenant_id, space_id, owner_id, name, sort_order) "
                     "SELECT ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_spaces WHERE tenant_id = ? ON CONFLICT (tenant_id, space_id) DO NOTHING",
                     (tenant, space_id, user_id, name, tenant),
                     "SELECT 1 FROM catalog_spaces WHERE tenant_id = ? AND space_id = ? AND name = ?", (tenant, space_id, name),
                     "A workspace with that name already exists.")


def rename_space(user_id: str, space_id: str, name: str) -> None:
    name, tenant = _name(name), _tenant(user_id)
    with db._connect() as conn:
        try:
            changed = conn.execute("UPDATE catalog_spaces SET name = ? WHERE tenant_id = ? AND space_id = ?", (name, tenant, space_id)).rowcount
        except db.IntegrityError as exc:
            raise _taken(exc, "That name is already used. Choose another.") from exc
    if not changed:
        raise CatalogError(404, "That workspace no longer exists.")


def create_folder(user_id: str, folder_id: str, space_id: str, name: str, document_ids: list[str] | None = None) -> None:
    """Creates a folder and, in the same transaction, moves the given documents into it (a new folder made from a selection)."""
    folder_id, name, tenant = _id(folder_id), _name(name), _tenant(user_id)
    ids = list(dict.fromkeys(document_ids or []))
    with db._connect() as conn:
        _require_space(conn, tenant, _id(space_id))
        _require_documents(conn, tenant, ids)
        _insert_once(conn,
                     "INSERT INTO catalog_folders (tenant_id, folder_id, space_id, owner_id, name, sort_order) "
                     "SELECT ?, ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_folders WHERE tenant_id = ? AND space_id = ? "
                     "ON CONFLICT (tenant_id, folder_id) DO NOTHING",
                     (tenant, folder_id, space_id, user_id, name, tenant, space_id),
                     "SELECT 1 FROM catalog_folders WHERE tenant_id = ? AND folder_id = ? AND space_id = ? AND name = ?", (tenant, folder_id, space_id, name),
                     "A folder with that name already exists.")
        for doc_id in ids:
            conn.execute("INSERT INTO catalog_placements (tenant_id, document_id, space_id, folder_id, owner_id) VALUES (?, ?, ?, ?, ?) "
                         "ON CONFLICT (tenant_id, document_id) DO UPDATE SET space_id = excluded.space_id, folder_id = excluded.folder_id",
                         (tenant, doc_id, space_id, folder_id, user_id))


def delete_folder(user_id: str, folder_id: str) -> bool:
    """Deletes a folder. Its documents are kept: in the same transaction they move to the root of the folder's space."""
    tenant = _tenant(user_id)
    with db._connect() as conn:
        row = conn.execute("SELECT space_id FROM catalog_folders WHERE tenant_id = ? AND folder_id = ?", (tenant, folder_id)).fetchone()
        if row is None:
            return False
        if row["space_id"] == _default_space(conn, tenant):          # the root of the default space needs no row
            conn.execute("DELETE FROM catalog_placements WHERE tenant_id = ? AND folder_id = ?", (tenant, folder_id))
        else:
            conn.execute("UPDATE catalog_placements SET folder_id = NULL WHERE tenant_id = ? AND folder_id = ?", (tenant, folder_id))
        return conn.execute("DELETE FROM catalog_folders WHERE tenant_id = ? AND folder_id = ?", (tenant, folder_id)).rowcount == 1


def move_documents(user_id: str, space_id: str, folder_id: str | None, document_ids: list[str]) -> None:
    """Puts the documents in a folder (or at the root of a space), all or none."""
    ids, tenant = list(dict.fromkeys(document_ids)), _tenant(user_id)
    with db._connect() as conn:
        _require_space(conn, tenant, space_id)
        if folder_id is not None and not conn.execute("SELECT 1 FROM catalog_folders WHERE tenant_id = ? AND folder_id = ? AND space_id = ?",
                                                      (tenant, folder_id, space_id)).fetchone():
            raise CatalogError(404, "That folder no longer exists.")
        _require_documents(conn, tenant, ids)
        at_root = folder_id is None and space_id == _default_space(conn, tenant)          # the root of the default space needs no row
        for doc_id in ids:
            if at_root:
                conn.execute("DELETE FROM catalog_placements WHERE tenant_id = ? AND document_id = ?", (tenant, doc_id))
            else:
                conn.execute("INSERT INTO catalog_placements (tenant_id, document_id, space_id, folder_id, owner_id) VALUES (?, ?, ?, ?, ?) "
                             "ON CONFLICT (tenant_id, document_id) DO UPDATE SET space_id = excluded.space_id, folder_id = excluded.folder_id",
                             (tenant, doc_id, space_id, folder_id, user_id))


def _add_members(conn, tenant: str, user_id: str, collection_id: str, ids: list[str]) -> None:
    for doc_id in ids:
        conn.execute("INSERT INTO catalog_collection_documents (tenant_id, collection_id, document_id, owner_id, sort_order) "
                     "SELECT ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_collection_documents WHERE tenant_id = ? AND collection_id = ? "
                     "ON CONFLICT (tenant_id, collection_id, document_id) DO NOTHING", (tenant, collection_id, doc_id, user_id, tenant, collection_id))


def create_collection(user_id: str, collection_id: str, space_id: str, name: str, document_ids: list[str]) -> None:
    collection_id, name, tenant = _id(collection_id), _name(name), _tenant(user_id)
    ids = list(dict.fromkeys(document_ids))
    with db._connect() as conn:
        _require_space(conn, tenant, _id(space_id))
        _require_documents(conn, tenant, ids)
        try:
            created = conn.execute("INSERT INTO catalog_collections (tenant_id, collection_id, space_id, owner_id, name, sort_order) "
                                   "SELECT ?, ?, ?, ?, ?, COALESCE(MAX(sort_order), -1) + 1 FROM catalog_collections WHERE tenant_id = ? AND space_id = ? "
                                   "ON CONFLICT (tenant_id, collection_id) DO NOTHING",
                                   (tenant, collection_id, space_id, user_id, name, tenant, space_id)).rowcount == 1
        except db.IntegrityError as exc:
            raise _taken(exc, "A collection with that name already exists.") from exc
        if not created:                                                                     # a retry of the same request, or a clash of ids
            if not conn.execute("SELECT 1 FROM catalog_collections WHERE tenant_id = ? AND collection_id = ? AND space_id = ? AND name = ?",
                                (tenant, collection_id, space_id, name)).fetchone():
                raise CatalogError(409, "That id is already used.")
            return
        _add_members(conn, tenant, user_id, collection_id, ids)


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
    if not isinstance(label, str) or len(label.strip()) > MAX_CATEGORY or any(ord(c) < 32 for c in label):
        raise CatalogError(422, f"A category is text of up to {MAX_CATEGORY} characters.")
    if not db.set_user_category(document_id, user_id, label.strip()):
        raise CatalogError(404, "Document not found")
