"""One permission service (Epic 03, T3.1.3; docs/EPIC3-3.1-DESIGN.md, section 5).

`authorize(user, action, resource)` answers one question: may this user do this action on a thing owned by this workspace?
  1. whose is the thing (its workspace; a request with no resource acts on the caller's own personal workspace);
  2. what is the user there (an active member with a role, or nothing; a personal workspace is its user's);
  3. is the workspace in a state that allows anything (not suspended, closed or still provisioning);
  4. does that role have that action (the CAPABILITIES table: deny by default).
Everything is read from the database on every call: nothing is cached or put in a token, so a removal or a role change is
in force on the next request. A refusal is logged (who, kind, action, why; never content) and every refusal looks the same
from outside, a 404, so an id cannot be probed.

It owns no state: it is a function of rows that other machines own (membership, workspace state). The database rules in
APP/rls.py back it up with "member of this workspace or personal owner"; the role x action decision lives only here."""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from fastapi import Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from APP import db
from APP.auth import get_current_user

ROLES = ("owner", "admin", "content_manager", "member")
ACTIONS = ("list_documents", "read_document", "download_original", "read_citation_passage", "ask", "use_private_chat",
           "upload", "delete_document", "organize", "export", "manage_members", "manage_workspace", "view_activity", "leave_organization",
           "chat_read", "chat_post")

# role -> what it may do. The one place that says so; the tests are driven by it.
_MEMBER = {"list_documents", "ask", "read_citation_passage", "use_private_chat"}                      # chat-only by default
_CONTENT_MANAGER = _MEMBER | {"read_document", "download_original", "upload", "delete_document", "organize"}   # organize: folders, collections, placement, categories
_PERSONAL = set(ACTIONS) - {"leave_organization", "chat_read", "chat_post"}
_ADMIN = _PERSONAL - {"manage_workspace"}
CAPABILITIES: dict[str, set[str]] = {
    "owner": _PERSONAL,
    "admin": _ADMIN,
    "content_manager": _CONTENT_MANAGER,
    "member": _MEMBER,
}


# A personal organization (docs/EPIC3-ORG-STORY-A-DESIGN.md) has its own table; the one above is the enterprise's and is untouched.
# Reader: read only (the stored role is `member`). Editor (`content_manager`): the same plus upload and organize, and delete only their
# own uploads (checked in authorize). Owner: everything but asking. Nobody asks or uses private chat in an organization until the shared
# workspace (Story B): asking would write private chat rows inside the organization.
_ORG_READER = {"list_documents", "read_document", "download_original", "read_citation_passage", "leave_organization"}
ORG_CAPABILITIES: dict[str, set[str]] = {
    "owner": set(ACTIONS) - {"ask", "use_private_chat"},
    "content_manager": _ORG_READER | {"upload", "organize", "delete_document", "chat_read", "chat_post"},
    "member": _ORG_READER,
}


class Resource(NamedTuple):
    kind: str          # document | annotation | job
    id: str


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = "ok"
    tenant_id: str | None = None          # the workspace that decided it, when allowed

    @property
    def http_status(self) -> int:
        return 200 if self.allowed else 404            # a refusal and a missing id are indistinguishable from outside


def _deny(user_id: str, action: str, kind: str, reason: str, record: bool = True) -> Decision:
    if record:
        db.record_denial(user_id, kind, action, reason)
    return Decision(False, reason)


def authorize(user_id: str, action: str, *, resource: Resource | None = None, tenant_id: str | None = None, record: bool = True,
              only_kind: str | None = None) -> Decision:
    """`record=False` is for asking what a person MAY do (to choose between two behaviours), never for guarding a route: a refusal
    that actually stops a request must be recorded, or probing leaves no trace."""
    kind = resource.kind if resource else "workspace"
    if action not in ACTIONS:
        return _deny(user_id, str(action)[:60], kind, "unknown_action", record)
    if resource is not None:
        tenant_id = None if "\x00" in resource.id else db.resource_tenant(resource.kind, resource.id)      # a NUL cannot be stored, so it names nothing
        if tenant_id is None:
            return _deny(user_id, action, kind, "not_found", record)
    elif tenant_id is None:
        tenant_id = user_id                              # no resource named: the caller's own personal workspace
    if "\x00" in tenant_id:                             # a NUL cannot be stored: it names nothing
        return _deny(user_id, action, kind, "not_found", record)
    membership = db.membership_info(user_id, tenant_id)
    if membership is None:
        return _deny(user_id, action, kind, "not_a_member", record)
    role, workspace_state, workspace_kind = membership
    # A suspended organization is closed to everything but leaving it (a member must never be stuck in one); a closed one is gone.
    if workspace_state != "active" and not (workspace_state == "suspended" and action == "leave_organization"):
        return _deny(user_id, action, kind, "workspace_unavailable", record)
    if only_kind is not None and workspace_kind != only_kind:
        return _deny(user_id, action, kind, "not_a_member", record)       # a route for organizations never answers for a personal workspace
    organization = workspace_kind == "org"
    if action not in (ORG_CAPABILITIES if organization else CAPABILITIES).get(role, ()):
        return _deny(user_id, action, kind, "role_lacks_action", record)
    if organization and role == "content_manager" and action == "delete_document" and resource is not None \
            and db.resource_uploader(resource.kind, resource.id) != user_id:
        return _deny(user_id, action, kind, "not_uploader", record)           # an editor deletes only what they uploaded
    return Decision(True, tenant_id=tenant_id)


def authorized_org(action: str, param: str = "org_id"):
    """A route dependency for a route that names an organization in its path: the caller needs `action` there, else 404 (the same
    answer for an organization that does not exist and one they are not in). It binds nothing: these routes read through named
    functions in db.py. It carries what it declares so the route-coverage test can read it."""
    async def dependency(request: Request, current_user=Depends(get_current_user)):
        decision = await run_in_threadpool(authorize, current_user["id"], action, tenant_id=request.path_params[param], only_kind="org")
        if not decision.allowed:
            raise HTTPException(status_code=404, detail="Not found")
    dependency.__authz__ = (action, "organization", param)
    return dependency


def authorized(action: str, kind: str | None = None, param: str | None = None):
    """A route dependency: the route needs `action` in the workspace that owns the `kind` named by path parameter `param`,
    or, when it names no resource, in the workspace the request names with the X-Citely-Workspace header (the caller's own
    personal workspace when there is none). It checks, and only then BINDS (user, workspace) for the handler and the database
    rules. It must stay `async def`: the binding is set in the request's own task, and a plain def would run in a thread with a
    copy of the context and lose it. Any refusal is a 404: for a resource, "Not found"; for a named workspace, "Workspace not
    available." (the same for one that does not exist and one the caller is not in). It carries what it declares so the
    route-coverage test can read it."""
    async def dependency(request: Request, current_user=Depends(get_current_user)):
        user_id = current_user["id"]
        requested = (request.headers.get("X-Citely-Workspace") or "").strip() or None
        if kind:
            # The check and the denial log are database work: in a worker thread, never on the event loop (one slow query would stop
            # every other request). The binding below is set back in this coroutine, so it survives into the handler.
            decision = await run_in_threadpool(authorize, user_id, action, resource=Resource(kind, request.path_params[param]))
            if decision.allowed and requested and requested != decision.tenant_id:
                # Naming a different workspace than the one that owns the thing is a probe, not a switch.
                await run_in_threadpool(db.record_denial, user_id, kind, action, "workspace_mismatch")
                raise HTTPException(status_code=404, detail="Not found")
            if not decision.allowed:
                raise HTTPException(status_code=decision.http_status, detail="Not found")
        else:
            decision = await run_in_threadpool(authorize, user_id, action, tenant_id=requested or user_id)
            if not decision.allowed:
                raise HTTPException(status_code=decision.http_status, detail="Workspace not available." if requested else "Not found")
        db.bind_workspace(user_id, decision.tenant_id)
    dependency.__authz__ = (action, kind, param)
    return dependency
