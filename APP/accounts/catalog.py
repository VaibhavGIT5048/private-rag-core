"""The catalog (spaces, folders, collections, where each document sits) between the browser's old record and server rows.

Pure functions, no database (docs/EPIC3-3.1-DESIGN.md, section 16):
  repair(record)        the old record with every name, id and label the API would refuse put right (the move never fails on these)
  plan(record, owned)   the old record, repaired -> rows; an unknown key raises CatalogShapeError naming it, nothing is dropped silently
  rebuild(rows, docs)   rows + the documents list -> the same JSON shape the browser reads today
  verify(source, rebuilt, owned)   what differs between the REPAIRED source and the rebuilt catalog, as the migration checks before it switches a person over
What is derived from the documents list (name, pages, status, dates, size) is never stored; uploads in flight are not migrated."""
from __future__ import annotations

import hashlib
import re
import unicodedata

DEFAULT_ORG = "personal"
# What one workspace may hold (docs/EPIC3-3.1-DESIGN.md, section 17). The browser's own bundle limits are far below these.
MAX_SPACES, MAX_FOLDERS, MAX_COLLECTIONS, MAX_IMPORT_MEMBERSHIPS = 100, 1000, 500, 5000
_CATALOG, _ORG, _SPACE = {"orgs", "profile"}, {"id", "name", "spaces"}, {"id", "name", "docs", "folders", "collections"}
_FOLDER, _COLLECTION = {"id", "name"}, {"id", "name", "documentIds"}
# What the browser has ever put on a document entry. Derived ones are dropped on purpose; the rest are placement or a hand-set category.
_DOC = {"id", "name", "size", "pages", "kind", "status", "folder", "added", "ingestedAt", "category", "categorySource",
        "jobId", "uploadNote", "uploadError"}
_UPLOAD_STATES = {"Queued", "Processing", "Failed"}

# What the API accepts as an id, a name and a category label (docs/EPIC3-3.1-DESIGN.md, sections 17 and 18). `catalog_ops` checks new
# input with these; `repair` puts an old record right with the same ones, so the two can never disagree.
ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")        # matched with fullmatch: `$` would also accept a trailing newline
MAX_NAME, MAX_CATEGORY, UNTITLED = 120, 80, "Untitled"
_UNSAFE = {"Cc", "Cf", "Cs", "Zl", "Zp"}            # control, format (zero-width, direction marks), surrogate, line and paragraph separators
_BLANK = {0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800}   # letters and symbols that draw nothing: Hangul fillers, braille blank
_JOINERS = {0x200C, 0x200D}                         # ZWNJ and ZWJ: format characters, allowed only between two visible characters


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


# ---- the rules a name, an id and a label must meet ---------------------------------------------------------------------------
def valid_id(value) -> bool:
    return isinstance(value, str) and bool(ID.fullmatch(value)) and bool(value.strip("."))      # "." and ".." are path segments in a URL


def _shows(char: str) -> bool:
    return unicodedata.category(char)[0] in "LNPS" and ord(char) not in _BLANK


def visible(text: str) -> bool:
    return any(_shows(c) for c in text)


def _joins(text: str, i: int) -> bool:
    """A joiner is kept when a visible character follows it and a visible one precedes it. A mark before it (a virama, an emoji
    variation selector) belongs to the character it marks, so the joiner is judged by that character."""
    if i + 1 >= len(text) or not _shows(text[i + 1]):
        return False
    j = i - 1
    while j >= 0 and unicodedata.category(text[j])[0] == "M":
        j -= 1
    return j >= 0 and _shows(text[j])


def _refused(text: str) -> list[int]:
    """Where `text` holds a character the rules refuse: control, format, surrogate or separator, and a joiner that is not between two visible ones."""
    return [i for i, c in enumerate(text)
            if (not _joins(text, i) if ord(c) in _JOINERS else unicodedata.category(c) in _UNSAFE)]


def clean_text(value, limit: int) -> str | None:
    """The text trimmed and composed (NFC), or None when it is not text, too long, or holds a character the rules refuse."""
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFC", value.strip())
    return None if len(text) > limit or _refused(text) else text


def _tidy(text: str) -> str:
    text = unicodedata.normalize("NFC", text.strip())
    text = "".join(c for c in text if ord(c) in _JOINERS or unicodedata.category(c) not in _UNSAFE)
    refused = set(_refused(text))                                    # only joiners can be left: judged on what the removal left
    return unicodedata.normalize("NFC", "".join(c for i, c in enumerate(text) if i not in refused).strip())


def repair_text(value: str, limit: int) -> str:
    """`value` with what the rules refuse removed, cut to `limit` code points. Repeated until nothing changes: a cut can expose a space or
    leave a joiner at the end, so a repaired text is always one `clean_text` accepts, and repairing it again changes nothing."""
    text = value
    while True:
        fixed = _tidy(text)[:limit]
        if fixed == text:
            return fixed
        text = fixed


def repair_name(value: str, limit: int = MAX_NAME) -> str:
    text = repair_text(value, limit)
    return text if visible(text) else UNTITLED


def repair_label(value: str) -> str:
    text = repair_text(value, MAX_CATEGORY)
    return text if visible(text) else ""                          # "" is a category cleared by hand: what an invisible one amounts to


def name_key(name: str) -> str:
    """What the unique indexes compare: `lower(normalize(name, NFKC))`. Letter by letter, like the database (the dotted capital I is the
    one letter Python lowers to two characters; a final sigma is lowered by context in Python only)."""
    return "".join("i" if c == "\u0130" else c.lower() for c in unicodedata.normalize("NFKC", name))


# ---- repairing an old record --------------------------------------------------------------------------------------------------
class _Count:
    def __init__(self):
        self.n = 0

    def __call__(self, before, after):
        self.n += before != after
        return after


def _text_of(obj, key: str, where: str) -> str:
    value = obj.get(key) if isinstance(obj, dict) else None
    if not isinstance(value, str):
        raise CatalogShapeError(f"{where} has no {key} as text")
    return value


def _unique_names(originals: list[str], count: _Count) -> list[str]:
    """Each name repaired; a later one that the database would call the same as an earlier one gets " (2)", " (3)"... (the base is cut so
    the result stays within the limit). The record's order decides who keeps the plain name."""
    seen, last, out = set(), {}, []                          # last: the highest number given to each plain name, so a long run of equal names is not rescanned
    for original in originals:
        name = repair_name(original)
        plain = name_key(name)
        number = last.get(plain, 1) if plain in seen else 1
        while name_key(name) in seen:
            number += 1
            suffix = f" ({number})"
            name = repair_name(original, MAX_NAME - len(suffix)) + suffix
        if number > 1:
            last[plain] = number
        seen.add(name_key(name))
        out.append(count(original, name))
    return out


def _new_ids(originals: list[str], count: _Count) -> list[str]:
    """An id the API would refuse, or one already used, gets `r-` and 20 hex digits of a hash of the original (a repeat of the same
    original gets another). Ids that are fine are claimed first, so a replacement can never land on one the record uses."""
    claimed, out = set(), [None] * len(originals)
    for i, original in enumerate(originals):
        if valid_id(original) and original not in claimed:
            claimed.add(original)
            out[i] = original
    for i, original in enumerate(originals):
        if out[i] is None:
            attempt = 0
            while True:
                digest = hashlib.sha1((original if not attempt else f"{original}#{attempt}").encode("utf-8", "surrogatepass")).hexdigest()
                if f"r-{digest[:20]}" not in claimed:
                    break
                attempt += 1
            out[i] = f"r-{digest[:20]}"
            claimed.add(out[i])
            count(original, out[i])
    return out


def repair(record) -> tuple[dict, int]:
    """The record with every name, id and category label the API would refuse put right, and how many fields that changed.

    Names and labels lose what the rules refuse, are cut to their limit, and a name that is empty is "Untitled"; names that the unique
    indexes would call the same are numbered; ids are replaced and every reference to them (a document's folder) follows. A record that
    is valid comes back equal, with 0. What cannot be repaired (unknown keys, wrong types, two organizations) raises CatalogShapeError."""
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
    if not isinstance(record.get("profile", {}), dict):
        raise CatalogShapeError("'profile' is not an object")
    if len(spaces) > MAX_SPACES:                                    # before any work: the size of the work is bounded by these
        raise CatalogShapeError("the catalog is larger than this version supports")
    count = _Count()
    folders, collections = [], []                                   # per space, the entries as they are
    for space in spaces:
        _keys(space, _SPACE, "a space")
        folders.append(_list(space, "folders", "a space"))
        collections.append(_list(space, "collections", "a space"))
        for folder in folders[-1]:
            _keys(folder, _FOLDER, "a folder")
        for collection in collections[-1]:
            _keys(collection, _COLLECTION, "a collection")
    if sum(map(len, folders)) > MAX_FOLDERS or sum(map(len, collections)) > MAX_COLLECTIONS:
        raise CatalogShapeError("the catalog is larger than this version supports")
    # Ids are made unique across the whole record (a folder's id is a key for the workspace, not for its space); names inside their scope.
    space_ids = _new_ids([_text_of(s, "id", "a space") for s in spaces], count)
    space_names = _unique_names([_text_of(s, "name", "a space") for s in spaces], count)
    flat_folders = [f for fs in folders for f in fs]
    folder_ids = iter(_new_ids([_text_of(f, "id", "a folder") for f in flat_folders], count))
    flat_collections = [c for cs in collections for c in cs]
    collection_ids = iter(_new_ids([_text_of(c, "id", "a collection") for c in flat_collections], count))
    new_spaces = []
    for space, space_id, space_name, fs, cs in zip(spaces, space_ids, space_names, folders, collections):
        names = _unique_names([_text_of(f, "name", "a folder") for f in fs], count)
        moved, new_folders = {}, []
        for folder, name in zip(fs, names):
            new_id = next(folder_ids)
            moved.setdefault(folder["id"], new_id)                  # a repeated id: the first folder is the one documents mean
            new_folders.append({**folder, "id": new_id, "name": name})
        names = _unique_names([_text_of(c, "name", "a collection") for c in cs], count)
        new_collections = [{**c, "id": next(collection_ids), "name": name} for c, name in zip(cs, names)]
        new_docs = []
        for entry in _list(space, "docs", "a space"):
            _keys(entry, _DOC, "a document entry")
            changed = {}
            if isinstance(entry.get("folder"), str) and moved.get(entry["folder"], entry["folder"]) != entry["folder"]:
                changed["folder"] = moved[entry["folder"]]
            if entry.get("categorySource") == "user" or (entry.get("category") and entry.get("categorySource") != "auto"):
                label = entry.get("category")                        # only a category a person set is moved
                if label is not None and not isinstance(label, str):
                    raise CatalogShapeError("a document's category is not text")
                if label is not None:
                    fixed = count(label, repair_label(label))
                    if fixed != label:
                        changed["category"] = fixed
            new_docs.append({**entry, **changed} if changed else entry)
        new_spaces.append({**space, "id": space_id, "name": space_name, "folders": new_folders, "collections": new_collections, "docs": new_docs})
    return {**record, "orgs": [{**org, "spaces": new_spaces}]}, count.n


def plan(record, owned: dict) -> dict:
    """`owned` maps each document id that exists on the server to anything (its keys are what matters). The record is repaired first
    (see `repair`); `repairs` is how many fields that changed."""
    record, repairs = repair(record)
    spaces = record["orgs"][0]["spaces"]
    out = {"spaces": [], "folders": [], "collections": [], "collection_documents": [], "placements": [], "categories": {},
           "profile": dict(record.get("profile", {})), "dropped": {"in_flight": 0, "missing_documents": 0}, "repairs": repairs}
    placed: set[tuple[str, str]] = set()          # (document, space): a document may be placed in several spaces (a copied workspace)
    for s_pos, space in enumerate(spaces):
        space_id = space["id"]
        out["spaces"].append((space_id, space["name"], s_pos))
        folder_ids = set()
        for f_pos, folder in enumerate(space["folders"]):
            folder_ids.add(folder["id"])
            out["folders"].append((space_id, folder["id"], folder["name"], f_pos))
        for entry in space["docs"]:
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
        for c_pos, collection in enumerate(space["collections"]):
            out["collections"].append((space_id, collection["id"], collection["name"], c_pos))
            ids = list(dict.fromkeys(i for i in _list(collection, "documentIds", "a collection") if i in owned))      # a document twice in one collection is kept once, in its first place
            out["collection_documents"].extend((collection["id"], doc_id, pos) for pos, doc_id in enumerate(ids))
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
        "collections": {s["id"]: [(c["id"], c["name"], list(dict.fromkeys(i for i in c.get("documentIds", []) if i in owned_ids))) for c in s.get("collections", [])] for s in spaces},
        "docs": docs, "categories": categories, "profile": dict(record.get("profile") or {}),
    }


def verify(source: dict, rebuilt: dict, owned) -> list[str]:
    """The differences, each one a line naming the part. Empty means the server rows say what the old record said."""
    owned_ids = set(owned)
    before, after = _comparable(repair(source)[0], owned_ids), _comparable(rebuilt, owned_ids)
    return [f"{part} differ" for part in ("spaces", "folders", "collections", "docs", "categories", "profile") if before[part] != after[part]]
