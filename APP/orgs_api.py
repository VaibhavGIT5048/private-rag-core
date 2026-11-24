"""Personal organizations over HTTP (Story A; docs/EPIC3-ORG-STORY-A-DESIGN.md).

Creating one, listing mine and answering an invitation are about the caller's own account. Every route that names an organization
goes through the one permission check (`authorized_org`): a refusal is a 404, the same as an organization that does not exist. The
moves themselves are in APP/db.py; a refused move answers its stable `code` with the status below."""
from __future__ import annotations

from typing import Literal

import structlog
from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from APP import db
from APP.accounts import authz
from APP.accounts.authz import authorized_org
from APP.auth import email as mail, email_templates as templates, get_current_user
from APP.ops import metrics, throttle

router = APIRouter(tags=["organizations"])
log = structlog.get_logger("rag_api")
OrgId = Path(pattern=r"^[^\x00]{1,64}$")
STATUS = {"name_invalid": 422, "email_invalid": 422, "bad_role": 422, "bad_action": 400, "not_approved": 403, "already_owner": 409,
          "already_member": 409, "already_invited": 409, "org_full": 409, "last_owner": 409, "closed": 404, "unavailable": 409,
          "not_found": 404, "too_many": 429, "used": 409, "revoked": 409, "expired": 410, "wrong_email": 403, "email_unverified": 403,
          "not_allowed": 403, "not_closed": 409, "owns_organization": 409, "unlock_limit": 403}
ROLE_LABEL = {"owner": "owner", "content_manager": "editor", "member": "reader"}
LOCKS = ("list_documents", "upload", "delete_document", "organize", "manage_members", "manage_workspace", "view_activity", "ask", "leave_organization")
OWNER_ONLY = {"manage_members": "Only the owner can do this.", "manage_workspace": "Only the owner can do this.",
              "view_activity": "Only the owner can see this."}
RATES = {"create": "5/hour", "invite": "20/hour", "answer": "30/hour", "name": "30/hour"}


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NameBody(Body):
    name: StrictStr


class PersonNameBody(Body):
    name: StrictStr | None


class ConfirmBody(Body):
    confirm: StrictStr


class RoleBody(Body):
    role: Literal["editor", "reader"]


class InviteBody(Body):
    email: StrictStr
    role: Literal["editor", "reader"]


class RefBody(Body):
    id: StrictStr = Field(max_length=64, pattern=r"^[^\x00]+$")


def refuse(error: db.OrgError) -> JSONResponse:
    return JSONResponse(status_code=STATUS.get(error.code, 400), content={"detail": str(error), "code": error.code})


def too_fast(rule: str, name: str, key: str) -> JSONResponse | None:
    return None if throttle.take(rule, name, key) else JSONResponse(status_code=429, content={"detail": "Too many requests. Try again later.", "code": "too_many"})


def lock_reason(role: str, action: str, allowed: bool) -> str | None:
    """The words for a control the browser draws as a lock (or as limited): the server decides, the browser only shows them."""
    if action == "ask":
        return "Asking comes with the shared workspace."
    if allowed:
        return "You can delete only the files you uploaded." if action == "delete_document" and role == "content_manager" else None
    if action in OWNER_ONLY:
        return OWNER_ONLY[action]
    return {"upload": "Only editors and the owner can upload.", "delete_document": "Only the owner can delete files.",
            "organize": "Only editors and the owner can arrange files."}.get(action, "You do not have access to this.")


def actions_for(user_id: str, workspace_id: str, role: str) -> dict:
    out = {}
    for action in LOCKS:
        allowed = authz.authorize(user_id, action, tenant_id=workspace_id, record=False).allowed
        out[action] = {"allowed": allowed, "reason": lock_reason(role, action, allowed)}
    return out


def iso(value) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value


@router.patch("/me/name")
def set_my_name(body: PersonNameBody, current_user=Depends(get_current_user)):
    """The person's own name (never the email: that belongs to the sign-in and is not editable here). An empty name clears it."""
    if (slow := too_fast(RATES["name"], "person-name", current_user["id"])) is not None:
        return slow
    try:
        return {"name": db.set_display_name(current_user["id"], body.name)}
    except db.OrgError as error:
        return refuse(error)


@router.post("/orgs", status_code=201)
def create_organization(body: NameBody, current_user=Depends(get_current_user)):
    if (slow := too_fast(RATES["create"], "org-create", current_user["id"])) is not None:
        return slow
    try:
        org_id = db.create_org(current_user["id"], body.name)
    except db.OrgError as error:
        return refuse(error)
    return {"id": org_id, "name": body.name.strip()}


@router.get("/me/workspaces")
def my_workspaces(current_user=Depends(get_current_user)) -> dict:
    uid = current_user["id"]
    workspaces = [{"id": uid, "name": "Personal", "kind": "personal", "role": "owner", "state": "active",
                   "actions": actions_for(uid, uid, "owner")}]
    for org in db.my_workspaces(uid):
        workspaces.append({"id": org["id"], "name": org["name"], "kind": "org", "role": ROLE_LABEL[org["role"]], "state": org["state"],
                           "actions": actions_for(uid, org["id"], org["role"])})
    return {"workspaces": workspaces, "invitations": [{**i, "expires_at": iso(i["expires_at"])} for i in db.my_invitations(uid)]}


@router.get("/me/invitations")
def my_invitations(current_user=Depends(get_current_user)) -> dict:
    return {"invitations": [{**i, "expires_at": iso(i["expires_at"])} for i in db.my_invitations(current_user["id"])]}


@router.post("/invitations/accept")
def accept_invitation(body: RefBody, current_user=Depends(get_current_user)):
    if (slow := too_fast(RATES["answer"], "org-answer", current_user["id"])) is not None:
        return slow
    try:
        return {"org_id": db.accept_invitation(current_user["id"], body.id)}
    except db.OrgError as error:
        return refuse(error)


@router.post("/invitations/decline")
def decline_invitation(body: RefBody, current_user=Depends(get_current_user)):
    if (slow := too_fast(RATES["answer"], "org-answer", current_user["id"])) is not None:
        return slow
    return {"declined": db.decline_invitation(current_user["id"], body.id)}


@router.patch("/orgs/{org_id}", dependencies=[Depends(authorized_org("manage_workspace"))])
def rename_organization(body: NameBody, org_id: str = OrgId, current_user=Depends(get_current_user)):
    try:
        db.rename_org(org_id, body.name, actor=current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    return {"name": body.name.strip()}


@router.delete("/orgs/{org_id}", dependencies=[Depends(authorized_org("manage_workspace"))])
def delete_organization(body: ConfirmBody, org_id: str = OrgId, current_user=Depends(get_current_user)):
    name = next((o["name"] for o in db.my_workspaces(current_user["id"]) if o["id"] == org_id), None)
    if name is None or body.confirm != name:
        return JSONResponse(status_code=400, content={"detail": "Type the organization's name exactly to confirm.", "code": "confirm"})
    try:
        db.transition_org(org_id, "close", actor=current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    return {"deleted": True}


@router.post("/orgs/{org_id}/leave", dependencies=[Depends(authorized_org("leave_organization"))])
def leave_organization(org_id: str = OrgId, current_user=Depends(get_current_user)):
    try:
        return {"left": db.membership_leave(org_id, current_user["id"])}
    except db.OrgError as error:
        return refuse(error)


@router.get("/orgs/{org_id}/members", dependencies=[Depends(authorized_org("list_documents"))])
def organization_members(org_id: str = OrgId, current_user=Depends(get_current_user)) -> dict:
    out = {"members": [{"id": m["id"], "email": m["email"], "name": m["name"], "role": ROLE_LABEL[m["role"]], "joined_at": iso(m["joined_at"])} for m in db.org_members(org_id)]}
    if authz.authorize(current_user["id"], "manage_members", tenant_id=org_id, record=False).allowed:       # the owner's extras
        out["invitations"] = [{**i, "created_at": iso(i["created_at"]), "expires_at": iso(i["expires_at"])} for i in db.org_invitations(org_id)]
        out["seats"] = db.org_seats(org_id)
    return out


@router.patch("/orgs/{org_id}/members/{user_id}", dependencies=[Depends(authorized_org("manage_members"))])
def set_member_role(body: RoleBody, org_id: str = OrgId, user_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    try:
        db.membership_set_role(org_id, user_id, body.role, actor=current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    return {"role": body.role}


@router.delete("/orgs/{org_id}/members/{user_id}", dependencies=[Depends(authorized_org("manage_members"))])
def remove_member(org_id: str = OrgId, user_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    try:
        removed = db.membership_remove(org_id, user_id, actor=current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    return {"removed": True} if removed else JSONResponse(status_code=404, content={"detail": "Not found"})


def send_invitation_email(org_id: str, invitation: dict, inviter_email: str) -> bool:
    """Mails the invited person (a fixed subject; the names are escaped in the body). A refusal is logged and counted and the
    invitation stays: the owner sees `emailed: false` and can resend."""
    name, url = _org_name(org_id), templates.APP_PUBLIC_URL
    label = {"editor": "an editor", "reader": "read-only"}[invitation["role"]]
    try:
        mail.send_message(invitation["email"], templates.ORG_INVITATION_SUBJECT,
                          templates.org_invitation_plaintext(inviter=inviter_email, org_name=name, role=label, url=url),
                          templates.org_invitation_html(inviter=inviter_email, org_name=name, role=label, url=url),
                          wait=False, kind="organization invitation", user_facing=True, budget="invitation")
        return True
    except Exception:  # noqa: BLE001 — never undoes the invitation; logged at error level and counted, the owner can resend
        log.error("organization_invitation_email_failed", org=org_id, exc_info=True)
        metrics.incr("email.failed", kind="organization invitation")
        return False


def _org_name(org_id: str) -> str:
    return db.org_name(org_id) or "an organization"


@router.get("/orgs/{org_id}/invitations", dependencies=[Depends(authorized_org("manage_members"))])
def list_invitations(org_id: str = OrgId) -> dict:
    return {"invitations": [{**i, "created_at": iso(i["created_at"]), "expires_at": iso(i["expires_at"])} for i in db.org_invitations(org_id)]}


@router.post("/orgs/{org_id}/invitations", status_code=201, dependencies=[Depends(authorized_org("manage_members"))])
def invite(body: InviteBody, org_id: str = OrgId, current_user=Depends(get_current_user)):
    if (slow := too_fast(RATES["invite"], "org-invite", current_user["id"])) is not None:       # per person: closing and re-creating cannot reset it
        return slow
    try:
        invitation = db.issue_invitation(org_id, body.email, body.role, actor=current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    emailed = send_invitation_email(org_id, invitation, current_user["email"])
    return {"id": invitation["id"], "email": invitation["email"], "role": invitation["role"], "expires_at": iso(invitation["expires_at"]), "emailed": emailed}


@router.post("/orgs/{org_id}/invitations/{invitation_id}/resend", dependencies=[Depends(authorized_org("manage_members"))])
def resend(org_id: str = OrgId, invitation_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    try:
        moved = db.resend_invitation(org_id, invitation_id, actor=current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    found = next((i for i in db.org_invitations(org_id) if i["id"] == invitation_id), None)
    if not moved or found is None:
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    return {"resent": True, "emailed": send_invitation_email(org_id, found, current_user["email"])}


@router.delete("/orgs/{org_id}/invitations/{invitation_id}", dependencies=[Depends(authorized_org("manage_members"))])
def revoke(org_id: str = OrgId, invitation_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    if not db.revoke_invitation(org_id, invitation_id, actor=current_user["id"]):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    return {"revoked": True}


def _documents(org_id: str, with_activity: bool) -> dict:
    return {"documents": [{**d, **({"last_viewed_at": iso(d["last_viewed_at"])} if with_activity else {})} for d in db.org_library(org_id, with_activity=with_activity)]}


@router.get("/orgs/{org_id}/library", dependencies=[Depends(authorized_org("list_documents"))])
def library(org_id: str = OrgId, current_user=Depends(get_current_user)) -> dict:
    owner = authz.authorize(current_user["id"], "view_activity", tenant_id=org_id, record=False).allowed
    return _documents(org_id, owner)                    # last viewed goes to the owner only


@router.get("/orgs/{org_id}/activity", dependencies=[Depends(authorized_org("view_activity"))])
def activity(org_id: str = OrgId) -> dict:
    return _documents(org_id, True)
