"""The folder catalog over HTTP (Epic 03, T3.1.2; docs/EPIC3-3.1-DESIGN.md, section 16).

`GET /catalog` says which of three modes the caller is in and, in `server` mode, returns the catalog in the shape the browser already
uses. `legacy`: keep using the browser-written record (the switch is off, the caller is an old frontend, or the move failed).
`migrating`: a move is running, reload. `server`: the rows are the truth. A team workspace is always `server`."""
from __future__ import annotations

import json

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field, StrictStr

from APP import db
from APP.accounts import catalog_ops as ops, catalog_store as store
from APP.accounts.authz import authorized
from APP.auth import get_current_user

router = APIRouter(tags=["catalog"])
PathId = Annotated[str, Path(pattern=r"^[^\x00]+$")]   # an id the old browser wrote may be odd, but a NUL byte is not storable: a 422, not a 500
CLIENT = "catalog-1"          # the value the new frontend sends in X-Citely-Client; an old build sends nothing


@router.get("/catalog", dependencies=[Depends(authorized("list_documents"))])
def get_catalog(request: Request, current_user=Depends(get_current_user)) -> dict:
    user, tenant = current_user["id"], db._ws(current_user["id"])
    if tenant != user:
        return {"mode": "server", "catalog": store.catalog_for(user, tenant), "profile_revision": store.read_profile(user)[1]}
    row = store.current(user)
    if row and row["state"] == "migrating" and store.expire_stale(user):      # a move nobody finished (a restart) is failed by age
        row = store.current(user)
    state = row["state"] if row else "pending"
    if state in ("pending", "failed") and request.headers.get("X-Citely-Client") == CLIENT:
        store.migrate(user)
        row = store.current(user)
        state = row["state"]
    if state == "verified":
        return {"mode": "server", "catalog": store.catalog_for(user, tenant), "profile_revision": store.read_profile(user)[1]}
    if state == "migrating":
        return {"mode": "migrating"}
    return {"mode": "legacy", "migration": state, "error": (row or {}).get("error")}


# ---- changing it: one small call per action; needs `organize`, and the person on the server catalog -------------------------------
def on_server(current_user=Depends(get_current_user)) -> None:
    """A person whose folders have not moved yet still has the browser-written record as the truth, so the server catalog is not theirs
    to change. (A team workspace is always on the server.) Runs after authorized(), which has bound the workspace."""
    user = current_user["id"]
    if db._ws(user) == user and (store.current(user) or {}).get("state") != "verified":
        raise HTTPException(status_code=409, detail="Your folders have not moved to the new version yet.")
    store.ensure_default_space(db._ws(user), user)         # a team nobody has opened yet has no space to put a folder in; idempotent


def _run(action, *args):
    try:
        return action(*args)
    except ops.CatalogError as exc:
        if exc.status == 404 and exc.message == "Document not found":
            db.record_denial(args[0], "document", "organize", "unknown_document")      # a guess at an id counts toward the burst alert
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


def _organize(*extra):
    return [Depends(authorized("organize")), Depends(on_server), *extra]


class SpaceIn(BaseModel):
    id: StrictStr
    name: StrictStr


class NameIn(BaseModel):
    name: StrictStr


class FolderIn(BaseModel):
    id: StrictStr
    space_id: StrictStr
    name: StrictStr
    document_ids: list[StrictStr] = Field(default_factory=list, max_length=500)    # a folder made from a selection takes them with it


class PlacementIn(BaseModel):
    space_id: StrictStr
    folder_id: StrictStr | None = None
    document_ids: list[StrictStr] = Field(max_length=500)


class CollectionIn(BaseModel):
    id: StrictStr
    space_id: StrictStr
    name: StrictStr
    document_ids: list[StrictStr] = Field(default_factory=list, max_length=500)


class CollectionEdit(BaseModel):
    name: StrictStr | None = None
    document_ids: list[StrictStr] | None = Field(default=None, max_length=500)


class DocumentsIn(BaseModel):
    document_ids: list[StrictStr] = Field(max_length=500)


class BundleFolder(BaseModel):
    id: StrictStr
    name: StrictStr


class BundleCollection(BaseModel):
    id: StrictStr
    name: StrictStr
    document_ids: list[StrictStr] = Field(default_factory=list, max_length=500)


class BundlePlacement(BaseModel):
    document_id: StrictStr
    folder_id: StrictStr | None = None


class BundleIn(BaseModel):
    new_space: SpaceIn | None = None
    target_space_id: StrictStr | None = None
    folders: list[BundleFolder] = Field(default_factory=list, max_length=100)
    collections: list[BundleCollection] = Field(default_factory=list, max_length=200)
    placements: list[BundlePlacement] = Field(default_factory=list, max_length=500)


class CategoryIn(BaseModel):
    label: StrictStr


class ProfileIn(BaseModel):
    profile: dict
    revision: int = Field(ge=0)


@router.post("/catalog/spaces", dependencies=_organize())
def create_space(body: SpaceIn, current_user=Depends(get_current_user)) -> dict:
    _run(ops.create_space, current_user["id"], body.id, body.name)
    return {"ok": True}


@router.patch("/catalog/spaces/{space_id}", dependencies=_organize())
def rename_space(space_id: PathId, body: NameIn, current_user=Depends(get_current_user)) -> dict:
    _run(ops.rename_space, current_user["id"], space_id, body.name)
    return {"ok": True}


@router.post("/catalog/folders", dependencies=_organize())
def create_folder(body: FolderIn, current_user=Depends(get_current_user)) -> dict:
    _run(ops.create_folder, current_user["id"], body.id, body.space_id, body.name, body.document_ids)
    return {"ok": True}


@router.delete("/catalog/folders/{folder_id}", dependencies=_organize())
def delete_folder(folder_id: PathId, current_user=Depends(get_current_user)) -> dict:
    return {"deleted": _run(ops.delete_folder, current_user["id"], folder_id)}


@router.put("/catalog/placements", dependencies=_organize())
def move_documents(body: PlacementIn, current_user=Depends(get_current_user)) -> dict:
    _run(ops.move_documents, current_user["id"], body.space_id, body.folder_id, body.document_ids)
    return {"ok": True}


@router.post("/catalog/collections", dependencies=_organize())
def create_collection(body: CollectionIn, current_user=Depends(get_current_user)) -> dict:
    _run(ops.create_collection, current_user["id"], body.id, body.space_id, body.name, body.document_ids)
    return {"ok": True}


@router.put("/catalog/collections/{collection_id}", dependencies=_organize())
def update_collection(collection_id: PathId, body: CollectionEdit, current_user=Depends(get_current_user)) -> dict:
    _run(ops.update_collection, current_user["id"], collection_id, body.name, body.document_ids)
    return {"ok": True}


@router.post("/catalog/collections/{collection_id}/documents", dependencies=_organize())
def add_to_collection(collection_id: PathId, body: DocumentsIn, current_user=Depends(get_current_user)) -> dict:
    _run(ops.add_to_collection, current_user["id"], collection_id, body.document_ids)
    return {"ok": True}


@router.delete("/catalog/collections/{collection_id}", dependencies=_organize())
def delete_collection(collection_id: PathId, current_user=Depends(get_current_user)) -> dict:
    return {"deleted": _run(ops.delete_collection, current_user["id"], collection_id)}


@router.post("/catalog/import", dependencies=_organize())
def import_bundle(body: BundleIn, current_user=Depends(get_current_user)) -> dict:
    """A copied or imported workspace bundle, applied all or none."""
    _run(ops.import_bundle, current_user["id"], body.new_space.model_dump() if body.new_space else None, body.target_space_id,
         [f.model_dump() for f in body.folders], [c.model_dump() for c in body.collections], [p.model_dump() for p in body.placements])
    return {"ok": True}


@router.patch("/documents/{document_id}/category",
              dependencies=[Depends(authorized("organize", "document", "document_id")), Depends(on_server)])
def set_category(document_id: str, body: CategoryIn, current_user=Depends(get_current_user)) -> dict:
    _run(ops.set_category, current_user["id"], document_id, body.label)
    return {"ok": True}


@router.put("/me/profile")
def save_profile(body: ProfileIn, current_user=Depends(get_current_user)) -> dict:
    """The person's own settings (display name, layout): the same in every workspace, so no workspace action applies."""
    try:
        revision = store.write_profile(current_user["id"], body.profile, body.revision)
    except store.ProfileError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if revision is None:
        raise HTTPException(status_code=409, detail="Your profile was saved elsewhere. Reload to continue.")
    return {"revision": revision}
