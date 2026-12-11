"""Personal organizations over HTTP (Story A; docs/EPIC3-ORG-STORY-A-DESIGN.md).

Creating one, listing mine and answering an invitation are about the caller's own account. Every route that names an organization
goes through the one permission check (`authorized_org`): a refusal is a 404, the same as an organization that does not exist. The
moves themselves are in APP/db.py; a refused move answers its stable `code` with the status below."""
from __future__ import annotations

import time
import json
import unicodedata
from datetime import datetime, timezone
from typing import Annotated, Literal

import jwt
import redis
import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator, model_validator

from APP import db, org_answers, org_live
from APP.accounts import authz, avatars, org_exports, org_logos
from APP.accounts.authz import authorized_org
from APP.auth import email as mail, email_templates as templates, get_current_user
from APP.auth.service import session_token
from APP.ops import metrics, throttle
from APP.rag.evidence import codepoint_offset
from APP.schemas import BoundingBox, PptxAnchor, XlsxAnchor

router = APIRouter(tags=["organizations"])
log = structlog.get_logger("rag_api")
OrgId = Path(pattern=r"^[^\x00]{1,64}$")
DocId = Path(pattern=r"^[^\x00]{1,64}$")
STATUS = {"name_invalid": 422, "email_invalid": 422, "bad_role": 422, "bad_action": 400, "not_approved": 403, "already_owner": 409,
          "already_member": 409, "already_invited": 409, "org_full": 409, "last_owner": 409, "closed": 404, "unavailable": 409,
          "not_found": 404, "too_many": 429, "used": 409, "revoked": 409, "expired": 410, "wrong_email": 403, "email_unverified": 403,
          "not_allowed": 403, "not_closed": 409, "owns_organization": 409, "unlock_limit": 403, "id_reused": 409, "export_active": 409, "bad_recipients": 422}
ROLE_LABEL = {"owner": "owner", "content_manager": "editor", "member": "reader"}
LOCKS = ("list_documents", "upload", "delete_document", "organize", "manage_members", "manage_workspace", "view_activity", "ask", "leave_organization", "chat_read", "chat_post")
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


class MessageBody(Body):
    client_message_id: StrictStr = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    body: StrictStr = Field(max_length=4000)
    quoted_message_id: StrictStr | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")   # a reply: the message it quotes

    @field_validator("body")
    @classmethod
    def plain_text(cls, value: str) -> str:
        if not value.strip() or any(c not in "\n\t\r" and unicodedata.category(c) in {"Cc", "Cf"} for c in value):
            raise ValueError("Enter a message in plain text.")
        return value.strip()


class SharedNoteBody(Body):
    content: StrictStr = Field(max_length=20_000, pattern=r"^[^\x00]*$")
    expected_revision: int = Field(ge=0, le=2**63 - 1, strict=True)


class HighlightBoundingBox(BoundingBox):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")


class HighlightBody(Body):
    client_id: StrictStr = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    page_number: int = Field(ge=1)
    quote: StrictStr = Field(min_length=1, max_length=20_000)
    # Text highlights carry page offsets; a spreadsheet cell or slide highlight carries its anchor instead, never both.
    page_char_start: int | None = Field(default=None, ge=0)
    page_char_end: int | None = Field(default=None, ge=0)
    extraction_version: StrictStr = Field(min_length=1, max_length=100)
    bounding_boxes: list[HighlightBoundingBox] | None = Field(default=None, max_length=500)
    anchor: Annotated[XlsxAnchor | PptxAnchor, Field(discriminator="format")] | None = None

    @model_validator(mode="after")
    def _text_or_anchor(self):
        offsets = (self.page_char_start is not None, self.page_char_end is not None)
        if self.anchor is None:
            if not all(offsets) or len(self.quote) < 2:
                raise ValueError("A highlight needs page offsets and a quote of at least 2 characters, or an anchor.")
        elif any(offsets) or self.bounding_boxes:
            raise ValueError("A cell or slide highlight carries its anchor, not page offsets or boxes.")
        elif self.anchor.format == "pptx" and (self.anchor.row is None) != (self.anchor.col is None):
            raise ValueError("A table cell needs both row and col.")
        return self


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
            "organize": "Only editors and the owner can arrange files.", "chat_post": "Only editors and the owner can post messages."}.get(action, "You do not have access to this.")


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
                           "icon": org["icon"], "actions": actions_for(uid, org["id"], org["role"])})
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


class IconBody(BaseModel):
    model_config = ConfigDict(extra="allow")      # extra keys are kept only so the validator can refuse them by name


_LOGO_HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300", "Content-Disposition": "inline"}


def _drop_old_logo(org_id: str, previous: dict, keep: str | None = None) -> None:
    if previous.get("kind") == "photo":
        org_logos.remove(org_id, keep=keep)


@router.put("/orgs/{org_id}/icon", dependencies=[Depends(authorized_org("manage_workspace"))])
def set_organization_icon(body: IconBody, org_id: str = OrgId, current_user=Depends(get_current_user)):
    """An icon on a colour, or initials on a colour. Choosing one replaces an uploaded logo (its file is deleted)."""
    try:
        icon = avatars.clean_org_icon(body.model_dump())
    except avatars.AvatarError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    try:
        _drop_old_logo(org_id, db.org_set_icon(org_id, current_user["id"], icon))
    except db.OrgError as error:
        return refuse(error)
    return {"icon": icon}


@router.post("/orgs/{org_id}/icon/logo", dependencies=[Depends(authorized_org("manage_workspace"))])
async def upload_organization_logo(request: Request, org_id: str = OrgId, current_user=Depends(get_current_user)):
    """The logo is the raw image as the request body: checked by its bytes, re-encoded, stored under a new address."""
    if (slow := too_fast(RATES["name"], "org-logo", current_user["id"])) is not None:
        return slow
    if request.headers.get("content-type", "").split(";")[0].strip().lower() not in org_logos.ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Use a PNG, JPEG or WebP image.")
    data = await request.body()
    try:
        png = org_logos.process(data)
    except org_logos.LogoError as error:
        raise HTTPException(status_code=error.status, detail=str(error)) from None
    version = org_logos.store(org_id, png)
    icon = {"kind": "photo", "v": version}
    try:
        previous = db.org_set_icon(org_id, current_user["id"], icon)
    except db.OrgError as error:
        (org_logos.path_for(org_id, version)).unlink(missing_ok=True)      # the upload was refused: the file just written is not pointed to
        return refuse(error)
    _drop_old_logo(org_id, previous, keep=version)
    return {"icon": icon}


@router.delete("/orgs/{org_id}/icon/logo", dependencies=[Depends(authorized_org("manage_workspace"))])
def remove_organization_logo(org_id: str = OrgId, current_user=Depends(get_current_user)):
    try:
        previous = db.org_set_icon(org_id, current_user["id"], dict(db.DEFAULT_ORG_ICON))
    except db.OrgError as error:
        return refuse(error)
    _drop_old_logo(org_id, previous)
    return {"icon": dict(db.DEFAULT_ORG_ICON)}


def _logo_file(org_id: str, version: str | None) -> FileResponse:
    try:
        file = org_logos.path_for(org_id, version or "0" * 16)
    except org_logos.LogoError:
        raise HTTPException(status_code=404, detail="Not found") from None
    if not version or not file.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(file, media_type="image/png", headers=_LOGO_HEADERS)


@router.get("/orgs/{org_id}/icon/logo", dependencies=[Depends(authorized_org("list_documents"))])
def organization_logo(org_id: str = OrgId):
    icon = db.org_icon(org_id)
    return _logo_file(org_id, icon.get("v") if icon.get("kind") == "photo" else None)


@router.get("/me/invitations/{invitation_id}/logo")
def invitation_logo(invitation_id: str = Path(pattern=r"^[A-Za-z0-9_-]{1,64}$"), current_user=Depends(get_current_user)):
    """The logo of the organization that invited this person, shown on their invitation (and only to them)."""
    found = db.invitation_logo_org(current_user["id"], invitation_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Not found")
    return _logo_file(*found)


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
    owner = authz.authorize(current_user["id"], "manage_members", tenant_id=org_id, record=False).allowed
    out = {"members": [{"id": m["id"], **({"email": m["email"]} if owner else {}), "name": m["name"], "role": ROLE_LABEL[m["role"]],
                        "joined_at": iso(m["joined_at"]), "avatar": m["avatar"]} for m in db.org_members(org_id)]}
    if owner:                                                                                              # the owner's extras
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
    # #86: the workspace, with the invitation marked (/home sends a signed-out person to sign in first).
    name, url = _org_name(org_id), templates.APP_PUBLIC_URL.rstrip("/") + "/home/?invited=1"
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
    body = _documents(org_id, owner)                    # last viewed goes to the owner only
    body["uploading"] = db.org_uploads_in_progress(org_id)   # files other members are adding, shown before they are ready
    if not owner:                                       # members' email addresses are the owner's to see
        for item in (*body["documents"], *body["uploading"]):
            item["uploaded_by"]["email"] = None      # the field stays, empty: the shape is the same for everyone
    notice = db.org_inactivity_notice(org_id, time.time())
    if notice:                                          # every member sees the warning; only the owner gets Keep, Export and Delete now
        body["inactivity"] = {"deadline": datetime.fromtimestamp(notice["deadline"], timezone.utc).isoformat(), "controls": owner}
    return body


@router.get("/orgs/{org_id}/activity", dependencies=[Depends(authorized_org("view_activity"))])
def activity(org_id: str = OrgId) -> dict:
    return _documents(org_id, True)



@router.get("/orgs/{org_id}/documents/{doc_id}/chat", dependencies=[Depends(authorized_org("chat_read"))])
def document_chat(org_id: str = OrgId, doc_id: str = DocId, after: int | None = Query(None, ge=0, le=2**63 - 1),
                  limit: int = Query(100, ge=1, le=100), current_user=Depends(get_current_user)):
    try:
        return db.org_chat_history(org_id, doc_id, current_user["id"], after, limit)
    except db.OrgError as error:
        return refuse(error)


@router.post("/orgs/{org_id}/documents/{doc_id}/chat/messages", status_code=201,
             dependencies=[Depends(authorized_org("chat_post"))])
def post_document_message(body: MessageBody, request: Request, org_id: str = OrgId, doc_id: str = DocId,
                          current_user=Depends(get_current_user)):
    try:
        message, created = db.org_post_message(org_id, doc_id, current_user["id"], body.client_message_id, body.body, body.quoted_message_id)
    except db.OrgError as error:
        return refuse(error)
    if created:
        org_live.publish_message(org_id, doc_id, message)
        if org_answers.question_text(body.body) is not None:
            org_answers.respond(request, org_id, doc_id, current_user, message["id"])
    return JSONResponse(status_code=201 if created else 200, content=jsonable_encoder(message))



@router.post("/orgs/{org_id}/documents/{doc_id}/live-ticket", dependencies=[Depends(authorized_org("read_document"))])
def document_live_ticket(request: Request, org_id: str = OrgId, doc_id: str = DocId, current_user=Depends(get_current_user)):
    actor = current_user["id"]
    with db.as_tenant(org_id, actor):
        if db.get_document(doc_id, actor) is None:
            return JSONResponse(status_code=404, content={"detail": "Not found"})
    token = session_token(request)
    if token is None:
        return JSONResponse(status_code=401, content={"detail": "Session not available"})
    try:
        if (slow := too_fast("30/minute", "org-live-ticket", actor)) is not None:
            return slow
        ticket = org_live.issue_ticket(token, org_id, doc_id)
    except jwt.PyJWTError:
        return JSONResponse(status_code=401, content={"detail": "Session not available"})
    except redis.RedisError:
        return JSONResponse(status_code=503, content={"detail": "Live updates unavailable"})
    return JSONResponse(content={"ticket": ticket, "expires_in": org_live.TICKET_SECONDS},
                        headers={"Cache-Control": "no-store"})



# ---- reactions on chat messages (#72): the people who may post may react; a change is published live after it is saved ----
def _react(org_id: str, doc_id: str, message_id: str, emoji: str, actor: str, on: bool):
    if emoji not in db.REACTIONS:
        return JSONResponse(status_code=422, content={"detail": "That reaction is not available.", "code": "bad_reaction"})
    if (slow := too_fast("60/minute", "org-chat-reaction", actor)) is not None:
        return slow
    try:
        reactions = db.org_message_react(org_id, doc_id, actor, message_id, emoji, on)
    except db.OrgError as error:
        return refuse(error)
    org_live.publish_event(org_id, doc_id, {"t": "reactions", "message_id": message_id, "reactions": reactions})
    return {"message_id": message_id, "reactions": reactions}


@router.put("/orgs/{org_id}/documents/{doc_id}/chat/messages/{message_id}/reactions/{emoji}", dependencies=[Depends(authorized_org("chat_post"))])
def add_chat_reaction(emoji: Annotated[str, Path(max_length=32)], org_id: str = OrgId, doc_id: str = DocId,
                      message_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    return _react(org_id, doc_id, message_id, emoji, current_user["id"], True)


@router.delete("/orgs/{org_id}/documents/{doc_id}/chat/messages/{message_id}/reactions/{emoji}", dependencies=[Depends(authorized_org("chat_post"))])
def remove_chat_reaction(emoji: Annotated[str, Path(max_length=32)], org_id: str = OrgId, doc_id: str = DocId,
                         message_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    return _react(org_id, doc_id, message_id, emoji, current_user["id"], False)


# ---- kept citations and reference details (#66): private to the member; the people who read the chat ----
class KeepCitationsBody(Body):
    message_id: StrictStr = Field(min_length=1, max_length=64, pattern=r"^[^\x00]*$")
    sources: list[Annotated[int, Field(ge=1, le=50, strict=True)]] = Field(min_length=1, max_length=50)


class ReferenceBody(Body):
    title: StrictStr = Field(max_length=1000, pattern=r"^[^\x00]*$")
    authors: StrictStr = Field(max_length=1000, pattern=r"^[^\x00]*$")
    year: StrictStr = Field(max_length=40, pattern=r"^[^\x00]*$")
    publisher: StrictStr = Field(max_length=1000, pattern=r"^[^\x00]*$")
    url: StrictStr = Field(max_length=2000, pattern=r"^[^\x00]*$")
    expected_revision: int = Field(ge=0, le=2**62, strict=True)


def _kept(row) -> dict:
    return {**{k: row[k] for k in ("id", "document_id", "kind", "citation_id", "page_number", "quote", "page_char_start", "page_char_end", "extraction_version")},
            "anchor": json.loads(row["anchor"]) if row["anchor"] else None, "created_at": iso(row["created_at"])}


@router.post("/orgs/{org_id}/documents/{doc_id}/citations", dependencies=[Depends(authorized_org("chat_post"))])
def keep_citations(body: KeepCitationsBody, org_id: str = OrgId, doc_id: str = DocId, current_user=Depends(get_current_user)):
    if (slow := too_fast("30/minute", "org-keep-citations", current_user["id"])) is not None:
        return slow
    try:
        added, already = db.org_keep_citations(org_id, doc_id, current_user["id"], body.message_id, body.sources)
    except db.OrgError as error:
        if error.code == "bad_source":
            return JSONResponse(status_code=422, content={"detail": str(error), "code": error.code})
        return refuse(error)
    return {"added": added, "already": already}


@router.get("/orgs/{org_id}/citations", dependencies=[Depends(authorized_org("chat_read"))])
def kept_citations(org_id: str = OrgId, current_user=Depends(get_current_user)):
    return {"citations": [_kept(row) for row in db.org_kept_citations(org_id, current_user["id"])]}


@router.delete("/orgs/{org_id}/citations/{citation_row}", dependencies=[Depends(authorized_org("chat_read"))])
def drop_kept_citation(org_id: str = OrgId, citation_row: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    if not db.org_drop_kept_citation(org_id, current_user["id"], citation_row):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    return {"deleted": True}


@router.get("/orgs/{org_id}/documents/{doc_id}/reference", dependencies=[Depends(authorized_org("chat_read"))])
def read_reference(org_id: str = OrgId, doc_id: str = DocId, current_user=Depends(get_current_user)):
    with db.as_tenant(org_id, current_user["id"]):
        if db.get_document(doc_id, current_user["id"]) is None:
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        value, revision = db.read_state(current_user["id"], "bib:" + doc_id)
    return {"reference": json.loads(value) if value else {}, "revision": revision}


@router.put("/orgs/{org_id}/documents/{doc_id}/reference", dependencies=[Depends(authorized_org("chat_read"))])
def save_reference(body: ReferenceBody, org_id: str = OrgId, doc_id: str = DocId, current_user=Depends(get_current_user)):
    if (slow := too_fast("30/minute", "org-reference", current_user["id"])) is not None:
        return slow
    value = {k: v for k, v in body.model_dump().items() if k != "expected_revision"}
    with db.as_tenant(org_id, current_user["id"]):
        if db.get_document(doc_id, current_user["id"]) is None:
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        revision = db.write_state(current_user["id"], "bib:" + doc_id, json.dumps(value), body.expected_revision)
    if revision is None:
        return JSONResponse(status_code=409, content={"detail": "These details were changed somewhere else. Reload and try again.", "code": "revision_conflict"})
    return {"reference": value, "revision": revision}


@router.get("/orgs/{org_id}/documents/{doc_id}/highlights", dependencies=[Depends(authorized_org("read_document"))])
def list_document_highlights(org_id: str = OrgId, doc_id: str = DocId, current_user=Depends(get_current_user)):
    try:
        return {"highlights": db.org_highlights(org_id, doc_id, current_user["id"])}
    except db.OrgError as error:
        return refuse(error)


@router.post("/orgs/{org_id}/documents/{doc_id}/highlights", status_code=201,
             dependencies=[Depends(authorized_org("read_document"))])
def add_document_highlight(body: HighlightBody, request: Request, org_id: str = OrgId, doc_id: str = DocId,
                           current_user=Depends(get_current_user)):
    from APP.main import get_service

    actor = current_user["id"]
    with db.as_tenant(org_id, actor):
        if db.get_document(doc_id, actor) is None:
            raise HTTPException(404, "Not found")
        pages = get_service(request).get_document_pages(doc_id, actor) or []
    page = next((p for p in pages if p["page"] == body.page_number), None)
    if page is None or page["extraction_version"] != body.extraction_version:
        raise HTTPException(409, "The document extraction changed. Reload the page before highlighting.")
    selection = body.model_dump(exclude={"client_id"})
    if body.anchor is None:
        start = codepoint_offset(page["text"], body.page_char_start)
        end = codepoint_offset(page["text"], body.page_char_end)
        if start is None or end is None or start >= end or page["text"][start:end] != body.quote:
            raise HTTPException(422, "Highlight range and quote must match the exact page text (UTF-16 offsets).")
        del selection["anchor"]
    else:
        position = body.anchor.sheet_index if body.anchor.format == "xlsx" else body.anchor.slide_index
        if body.page_number != position + 1:
            raise HTTPException(422, "page_number must be the anchor's sheet or slide position + 1")
        selection = {k: v for k, v in selection.items() if k not in ("page_char_start", "page_char_end", "bounding_boxes")}
        selection["anchor"] = body.anchor.model_dump(exclude_none=True)
    try:
        highlight, created = db.org_add_highlight(org_id, doc_id, actor, body.client_id, selection)
    except db.OrgError as error:
        return refuse(error)
    if created:
        org_live.publish_event(org_id, doc_id, {"t": "highlight", "highlight": highlight})
    return JSONResponse(status_code=201 if created else 200, content=jsonable_encoder(highlight))


@router.delete("/orgs/{org_id}/highlights/{highlight_id}", dependencies=[Depends(authorized_org("read_document"))])
def remove_document_highlight(org_id: str = OrgId, highlight_id: str = Path(pattern=r"^[^\x00]{1,64}$"),
                              current_user=Depends(get_current_user)):
    try:
        doc_id = db.org_delete_highlight(org_id, highlight_id, current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    org_live.publish_event(org_id, doc_id, {"t": "highlight_deleted", "id": highlight_id})
    return {"deleted": True}



@router.get("/orgs/{org_id}/documents/{doc_id}/notes", dependencies=[Depends(authorized_org("chat_read"))])
def list_document_notes(org_id: str = OrgId, doc_id: str = DocId, current_user=Depends(get_current_user)):
    try:
        return {"notes": db.org_notes(org_id, doc_id, current_user["id"])}
    except db.OrgError as error:
        return refuse(error)


@router.get("/orgs/{org_id}/documents/{doc_id}/notes/{note_id}/revisions", dependencies=[Depends(authorized_org("chat_read"))])
def list_note_revisions(org_id: str = OrgId, doc_id: str = DocId, note_id: str = Path(pattern=r"^[^\x00]{1,64}$"),
                        current_user=Depends(get_current_user)):
    try:
        return {"revisions": db.org_notes(org_id, doc_id, current_user["id"], note_id)}
    except db.OrgError as error:
        return refuse(error)


@router.put("/orgs/{org_id}/documents/{doc_id}/notes/mine", dependencies=[Depends(authorized_org("chat_post"))])
def save_my_note(body: SharedNoteBody, org_id: str = OrgId, doc_id: str = DocId, current_user=Depends(get_current_user)):
    try:
        note, result = db.org_save_note(org_id, doc_id, current_user["id"], body.content, body.expected_revision)
    except db.OrgError as error:
        return refuse(error)
    if result == "conflict":
        return JSONResponse(status_code=409, content=jsonable_encoder({"code": "revision_conflict", "note": note}))
    if result == "saved":
        org_live.publish_event(org_id, doc_id, {"t": "note", "note": note})
    return note


@router.delete("/orgs/{org_id}/documents/{doc_id}/notes/{note_id}", dependencies=[Depends(authorized_org("manage_workspace"))])
def delete_document_note(org_id: str = OrgId, doc_id: str = DocId, note_id: str = Path(pattern=r"^[^\x00]{1,64}$"),
                         current_user=Depends(get_current_user)):
    try:
        db.org_delete_note(org_id, doc_id, note_id, current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    org_live.publish_event(org_id, doc_id, {"t": "note_deleted", "id": note_id})
    return {"deleted": True}



@router.post("/orgs/{org_id}/documents/{doc_id}/chat/messages/{message_id}/retry",
             dependencies=[Depends(authorized_org("chat_post"))])
def retry_document_answer(request: Request, org_id: str = OrgId, doc_id: str = DocId,
                          message_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    try:
        reply = org_answers.respond(request, org_id, doc_id, current_user, message_id, retry=True)
    except db.OrgError as error:
        return refuse(error)
    return {"reply": reply}



class ExportBody(Body):
    client_id: StrictStr = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")


@router.post("/orgs/{org_id}/exports", status_code=202, dependencies=[Depends(authorized_org("export"))])
def create_organization_export(body: ExportBody, tasks: BackgroundTasks, org_id: str = OrgId, current_user=Depends(get_current_user)):
    try:
        export, created = db.org_create_export(org_id, current_user["id"], body.client_id)
    except db.OrgError as error:
        return refuse(error)
    if created:
        tasks.add_task(org_exports.build, export)
    return org_exports.public(export)


@router.get("/exports")
def my_organization_exports(current_user=Depends(get_current_user)):
    return {"exports": [org_exports.public(export) for export in db.org_export_rows(current_user["id"])]}


@router.get("/exports/{export_id}/download")
def download_organization_export(export_id: str = Path(pattern=r"^[^\x00]{1,64}$"), current_user=Depends(get_current_user)):
    rows = db.org_export_rows(current_user["id"], export_id)
    if not rows or org_exports.public(rows[0])["status"] != "ready":
        raise HTTPException(404, "Not found")
    path = org_exports.export_path(rows[0]["id"])
    if not path.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type="application/zip", filename="citely-organization.zip",
                        headers={"Cache-Control": "private, no-store"})



@router.post("/orgs/{org_id}/keep", dependencies=[Depends(authorized_org("manage_workspace"))])
def keep_organization(org_id: str = OrgId, current_user=Depends(get_current_user)):
    try:
        db.org_keep(org_id, current_user["id"])
    except db.OrgError as error:
        return refuse(error)
    return {"kept": True}
