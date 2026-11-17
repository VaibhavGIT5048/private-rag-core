"""The catalog (spaces, folders, collections, where each document sits) between the browser's old record and server rows.

Pure functions, no database (docs/EPIC3-3.1-DESIGN.md, section 16):
  plan(record, owned)   the old record -> rows; an unknown key raises CatalogShapeError naming it, nothing is dropped silently
  rebuild(rows, docs)   rows + the documents list -> the same JSON shape the browser reads today
  verify(source, rebuilt, owned)   what differs between the two, as the migration checks before it switches a person over
What is derived from the documents list (name, pages, status, dates, size) is never stored; uploads in flight are not migrated."""
from __future__ import annotations

import re

DEFAULT_ORG = "personal"
# What one workspace may hold (docs/EPIC3-3.1-DESIGN.md, section 17). The browser's own bundle limits are far below these.
MAX_SPACES, MAX_FOLDERS, MAX_COLLECTIONS, MAX_IMPORT_MEMBERSHIPS = 100, 1000, 500, 5000
_CATALOG, _ORG, _SPACE = {"orgs", "profile"}, {"id", "name", "spaces"}, {"id", "name", "docs", "folders", "collections"}
_FOLDER, _COLLECTION = {"id", "name"}, {"id", "name", "documentIds"}
# What the browser has ever put on a document entry. Derived ones are dropped on purpose; the rest are placement or a hand-set category.
_DOC = {"id", "name", "size", "pages", "kind", "status", "folder", "added", "ingestedAt", "category", "categorySource",
        "jobId", "uploadNote", "uploadError"}
_UPLOAD_STATES = {"Queued", "Processing", "Failed"}


class CatalogShapeError(ValueError):
    """The record is not something this migration knows how to move. The message names the key or the problem."""


def _shown(key) -> str:
    """A key name that may be put in a message: plain names only, anything else is not echoed (it is the person's own text)."""
    return repr(key) if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", key) else "an unreadable name"


def _keys(obj, allowed: set, where: str):
    if not isinstance(obj, dict):
        raise CatalogShapeError(f"{where} is not an object")
    extra = sorted(set(obj) - allowed, key=str)
    if extra:
        raise CatalogShapeError(f"unknown key {_shown(extra[0])} in {where}")


def _list(obj: dict, key: str, where: str) -> list:
    value = obj.get(key, [])
    if not isinstance(value, list):
        raise CatalogShapeError(f"{_shown(key)} in {where} is not a list")
    return value


def plan(record, owned: dict) -> dict:
    """`owned` maps each document id that exists on the server to anything (its keys are what matters)."""
    _keys(record, _CATALOG, "the catalog")
    orgs = _list(record, "orgs", "the catalog")
    if len(orgs) != 1:
        raise CatalogShapeError(f"expected exactly one organization, found {len(orgs)}")
    org = orgs[0]
    _keys(org, _ORG, "an organization")
    if org.get("id") != DEFAULT_ORG:
        raise CatalogShapeError("the organization has an id this version does not know")
    spaces = _list(org, "spaces", "the organization")
    if not spaces:
        raise CatalogShapeError("the organization has no space")
    profile = record.get("profile", {})
    if not isinstance(profile, dict):
        raise CatalogShapeError("'profile' is not an object")
    out = {"spaces": [], "folders": [], "collections": [], "collection_documents": [], "placements": [], "categories": {},
           "profile": dict(profile), "dropped": {"in_flight": 0, "missing_documents": 0}}
    placed: set[tuple[str, str]] = set()          # (document, space): a document may be placed in several spaces (a copied workspace)
    default_space = spaces[0].get("id") if isinstance(spaces[0], dict) else None
    for s_pos, space in enumerate(spaces):
        _keys(space, _SPACE, "a space")
        space_id = space["id"]
        out["spaces"].append((space_id, space["name"], s_pos))
        folder_ids = set()
        for f_pos, folder in enumerate(_list(space, "folders", "a space")):
            _keys(folder, _FOLDER, "a folder")
            folder_ids.add(folder["id"])
            out["folders"].append((space_id, folder["id"], folder["name"], f_pos))
        for entry in _list(space, "docs", "a space"):
            _keys(entry, _DOC, "a document entry")
            doc_id = entry["id"]
            if doc_id not in owned:
                out["dropped"]["in_flight" if entry.get("jobId") or entry.get("status") in _UPLOAD_STATES else "missing_documents"] += 1
                continue
            if (doc_id, space_id) in placed:
                raise CatalogShapeError("a document is listed twice in one space")
            placed.add((doc_id, space_id))
            folder = entry.get("folder")
            if folder is not None and folder not in folder_ids:
                raise CatalogShapeError("a document is in a folder that does not exist")
            out["placements"].append((doc_id, space_id, folder))
            if entry.get("categorySource") == "user" or (entry.get("category") and entry.get("categorySource") != "auto"):
                label = entry.get("category") or ""                          # "" is a category a person cleared by hand
                if out["categories"].setdefault(doc_id, label) != label:
                    raise CatalogShapeError("a document has two different categories in two spaces")
        for c_pos, collection in enumerate(_list(space, "collections", "a space")):
            _keys(collection, _COLLECTION, "a collection")
            out["collections"].append((space_id, collection["id"], collection["name"], c_pos))
            ids = [i for i in _list(collection, "documentIds", "a collection") if i in owned]
            out["collection_documents"].extend((collection["id"], doc_id, pos) for pos, doc_id in enumerate(ids))
    if len(out["spaces"]) > MAX_SPACES or len(out["folders"]) > MAX_FOLDERS or len(out["collections"]) > MAX_COLLECTIONS:
        raise CatalogShapeError("the catalog is larger than this version supports")
    return out


def _size_text(n):
    if not n:
        return "—"
    for unit, step in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= step:
            return f"{n / step:.1f} {unit}"
    return f"{n} B"


def rebuild(rows: dict, documents: list) -> dict:
    """The browser's catalog shape. `documents` are the server's ready documents (id, filename, pages, ingested_at, category_label,
    category_source, original_bytes). A document with no placement sits at the root of the default space."""
    spaces = sorted(rows["spaces"], key=lambda r: r[2])
    default_space = spaces[0][0]
    placed: dict[str, list] = {}                         # document -> [(space, folder)]; none at all means the root of the default space
    for doc_id, space_id, folder in rows["placements"]:
        placed.setdefault(doc_id, []).append((space_id, folder))
    by_space: dict[str, list] = {space_id: [] for space_id, _, _ in spaces}
    for doc in sorted(documents, key=lambda d: (d["ingested_at"] or "", d["id"])):
        for space_id, folder in placed.get(doc["id"]) or [(default_space, None)]:
            if space_id not in by_space:
                continue
            entry = {"id": doc["id"], "name": doc["filename"], "pages": doc["pages"] or 1, "size": _size_text(doc.get("original_bytes")),
                     "kind": "document", "status": "Ready", "folder": folder, "ingestedAt": doc["ingested_at"]}
            if doc["id"] in rows["categories"]:
                entry.update(category=rows["categories"][doc["id"]], categorySource="user")
            elif doc.get("category_label"):
                entry.update(category=doc["category_label"], categorySource="auto")
            by_space[space_id].append(entry)
    existing = {d["id"] for d in documents}
    collection_docs: dict[str, list] = {}
    for collection_id, doc_id, pos in sorted(rows["collection_documents"], key=lambda r: (r[0], r[2])):
        if doc_id in existing:
            collection_docs.setdefault(collection_id, []).append(doc_id)
    return {"orgs": [{"id": DEFAULT_ORG, "name": "Personal", "spaces": [
        {"id": space_id, "name": name, "docs": by_space[space_id],
         "folders": [{"id": f[1], "name": f[2]} for f in sorted(rows["folders"], key=lambda r: r[3]) if f[0] == space_id],
         "collections": [{"id": c[1], "name": c[2], "documentIds": collection_docs.get(c[1], [])}
                         for c in sorted(rows["collections"], key=lambda r: r[3]) if c[0] == space_id]}
        for space_id, name, _ in spaces]}], "profile": dict(rows["profile"])}


def _comparable(record: dict, owned_ids: set) -> dict:
    """What a catalog says that is not derived: spaces, folders, collections, where each existing document sits, hand-set categories, profile."""
    spaces = record["orgs"][0]["spaces"]
    default_space = spaces[0]["id"]
    docs: dict[tuple, str | None] = {}                    # (document, space) -> folder
    categories: dict[str, str] = {}                       # document -> the category a person set by hand (one per document, not per space)
    for space in spaces:
        for entry in space.get("docs", []):
            if entry["id"] in owned_ids:
                docs[(entry["id"], space["id"])] = entry.get("folder")
                if entry.get("categorySource") == "user" or (entry.get("category") and entry.get("categorySource") != "auto"):
                    categories.setdefault(entry["id"], entry.get("category") or "")
    for doc_id in owned_ids - {d for d, _ in docs}:
        docs[(doc_id, default_space)] = None
    return {
        "spaces": [(s["id"], s["name"]) for s in spaces],
        "folders": {s["id"]: [(f["id"], f["name"]) for f in s.get("folders", [])] for s in spaces},
        "collections": {s["id"]: [(c["id"], c["name"], [i for i in c.get("documentIds", []) if i in owned_ids]) for c in s.get("collections", [])] for s in spaces},
        "docs": docs, "categories": categories, "profile": dict(record.get("profile") or {}),
    }


def verify(source: dict, rebuilt: dict, owned) -> list[str]:
    """The differences, each one a line naming the part. Empty means the server rows say what the old record said."""
    owned_ids = set(owned)
    before, after = _comparable(source, owned_ids), _comparable(rebuilt, owned_ids)
    return [f"{part} differ" for part in ("spaces", "folders", "collections", "docs", "categories", "profile") if before[part] != after[part]]
