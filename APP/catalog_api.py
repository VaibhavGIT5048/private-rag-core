"""The folder catalog over HTTP (Epic 03, T3.1.2; docs/EPIC3-3.1-DESIGN.md, section 16).

`GET /catalog` says which of three modes the caller is in and, in `server` mode, returns the catalog in the shape the browser already
uses. `legacy`: keep using the browser-written record (the switch is off, the caller is an old frontend, or the move failed).
`migrating`: a move is running, reload. `server`: the rows are the truth. A team workspace is always `server`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from APP import db
from APP.accounts import catalog_store as store
from APP.accounts.authz import authorized
from APP.auth import get_current_user

router = APIRouter(tags=["catalog"])
CLIENT = "catalog-1"          # the value the new frontend sends in X-Citely-Client; an old build sends nothing


@router.get("/catalog", dependencies=[Depends(authorized("list_documents"))])
def get_catalog(request: Request, current_user=Depends(get_current_user)) -> dict:
    user, tenant = current_user["id"], db._ws(current_user["id"])
    if tenant != user:
        return {"mode": "server", "catalog": store.catalog_for(user, tenant)}
    row = store.current(user)
    state = row["state"] if row else "pending"
    if state in ("pending", "failed") and store.switch_on() and request.headers.get("X-Citely-Client") == CLIENT:
        store.migrate(user)
        row = store.current(user)
        state = row["state"]
    if state == "verified":
        return {"mode": "server", "catalog": store.catalog_for(user, tenant)}
    if state == "migrating":
        return {"mode": "migrating"}
    return {"mode": "legacy", "migration": state, "error": (row or {}).get("error")}
