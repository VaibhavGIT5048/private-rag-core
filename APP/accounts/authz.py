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

from APP import db
from APP.auth import get_current_user

ROLES = ("owner", "admin", "content_manager", "member")
ACTIONS = ("list_documents", "read_document", "download_original", "read_citation_passage", "ask", "use_private_chat",
           "upload", "delete_document", "export", "manage_members", "manage_workspace")

# role -> what it may do. The one place that says so; the tests are driven by it.
_MEMBER = {"list_documents", "ask", "read_citation_passage", "use_private_chat"}                      # chat-only by default
_CONTENT_MANAGER = _MEMBER | {"read_document", "download_original", "upload", "delete_document"}
_ADMIN = set(ACTIONS) - {"manage_workspace"}
CAPABILITIES: dict[str, set[str]] = {
    "owner": set(ACTIONS),
    "admin": _ADMIN,
    "content_manager": _CONTENT_MANAGER,
    "member": _MEMBER,
}


class Resource(NamedTuple):
    kind: str          # document | annotation | job
    id: str


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = "ok"

    @property
    def http_status(self) -> int:
        return 200 if self.allowed else 404            # a refusal and a missing id are indistinguishable from outside


def _deny(user_id: str, action: str, kind: str, reason: str) -> Decision:
    db.record_denial(user_id, kind, action, reason)
    return Decision(False, reason)


def authorize(user_id: str, action: str, *, resource: Resource | None = None, tenant_id: str | None = None) -> Decision:
    kind = resource.kind if resource else "workspace"
    if action not in ACTIONS:
        return _deny(user_id, str(action)[:60], kind, "unknown_action")
    if resource is not None:
        tenant_id = db.resource_tenant(resource.kind, resource.id)
        if tenant_id is None:
            return _deny(user_id, action, kind, "not_found")
    elif tenant_id is None:
        tenant_id = user_id                              # no resource named: the caller's own personal workspace
    membership = db.membership_of(user_id, tenant_id)
    if membership is None:
        return _deny(user_id, action, kind, "not_a_member")
    role, workspace_state = membership
    if workspace_state != "active":
        return _deny(user_id, action, kind, "workspace_unavailable")
    if action not in CAPABILITIES.get(role, ()):
        return _deny(user_id, action, kind, "role_lacks_action")
    return Decision(True)


def authorized(action: str, kind: str | None = None, param: str | None = None):
    """A route dependency: the route needs `action` on the workspace that owns the `kind` named by path parameter `param`
    (or on the caller's own workspace when it names none). Runs after the sign-in check, answers 404 on any refusal, and
    carries what it declares so the route-coverage test can read it."""
    async def dependency(request: Request, current_user=Depends(get_current_user)):
        resource = Resource(kind, request.path_params[param]) if kind else None
        decision = authorize(current_user["id"], action, resource=resource)
        if not decision.allowed:
            raise HTTPException(status_code=decision.http_status, detail="Not found")
    dependency.__authz__ = (action, kind, param)
    return dependency
