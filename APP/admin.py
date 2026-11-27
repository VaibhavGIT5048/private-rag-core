"""Admin console API. Every route here is for the admin only: the verified
account whose address is in CITELY_ADMIN_EMAILS (the Citely address). Anyone
else gets 403, whether signed in or not.

Each environment (prod, dev, hack) serves this from its own database; the
admin page asks each one and combines the answers.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import resource
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from APP.accounts import access_control as ac
from APP import db
from APP.ai import budget, switches
from APP.ops import activity, keys, traffic, uptime
from APP.accounts import allowance, entitlements, presence, usage
from APP.ops.refreshing import Refreshing
from APP.auth import generate_reset_token, get_current_user, hash_reset_token
from APP.auth import email as mail
from APP.accounts import demo_access
from APP.accounts.account_access import mask_email
from APP.accounts.demo_access import _send, approve_email
from APP.rag import originals
from APP.rag.vector_store import document_index_dir

import structlog

logger = structlog.get_logger("rag_api.admin")

SAMPLES_DIR = Path("data/samples")
SAMPLE_KINDS = {".pdf": "PDF", ".docx": "DOCX", ".pptx": "PPTX", ".xlsx": "XLSX"}
MAX_SAMPLE_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))


async def require_admin(current_user=Depends(get_current_user)):
    if not current_user["email_verified"] or not ac.is_admin_email(current_user["email"]):
        raise HTTPException(status_code=403, detail="Admin only.")
    db.bind_service()           # the admin pages read every tenant (PostgreSQL row-level security)
    return current_user


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _event(row) -> dict:
    out = dict(row)
    out["detail"] = json.loads(out["detail"]) if out.get("detail") else None
    return out


def _audit(type: str, admin, request: Request, reason: str | None, **detail) -> dict:
    """The event for an admin action that changes state: who (the admin), which action, the reason when one was given, and what only
    the change knows. The db.py function that makes the change writes it in the SAME transaction, so a change never exists without its
    event and an event that cannot be written stops the change (the request fails visibly). Story 3.3, T3.3.4."""
    reason = (reason or "").strip()
    return {"type": type, "user_id": admin["id"], "email": admin["email"], "country": activity.country_of(ac.client_ip(request)),
            "detail": {**detail, **({"reason": reason} if reason else {})}}


# The reason an admin gives for an action that has no reason field of its own: optional (the console does not send one yet), kept on the event.
Reason = Query(default=None, max_length=300)


def _user_summary(row) -> dict:
    out = dict(row)
    out["providers"] = sorted(set((out.get("providers") or "").split(","))) if out.get("providers") else []
    out["has_password"] = bool(out.get("has_password"))
    out["email_verified"] = bool(out.get("email_verified"))
    out["is_admin"] = ac.is_admin_email(out["email"])
    return out


def _environment() -> dict:
    url = os.getenv("APP_PUBLIC_URL", "")
    host_path = url.split("://", 1)[-1]
    name = ("hack" if "/hack" in host_path or host_path.startswith("hack.") else "dev" if host_path.startswith("dev.") or "/dev" in host_path
            else "prod" if url else "local")
    return {"name": name, "public_url": url or None}


# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #

@router.get("/overview")
def overview(days: int = 14) -> dict:
    days = max(1, min(days, 90))
    now = datetime.now(timezone.utc)
    since_day = (now - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    counts = db.admin_user_counts(presence.online_user_ids(), _iso(now - timedelta(days=1)),
                                  _iso(now - timedelta(days=7)))
    per_day = db.per_day_counts(since_day)
    api_traffic: dict[str, dict] = {}
    for r in db.api_requests_since(since_day):
        t = api_traffic.setdefault(r["day"], {"requests": 0, "errors": 0})
        t["requests"] += r["requests"]
        t["errors"] += r["errors"]
    for (day, _bucket), (n, e) in activity.requests_counter.unflushed().items():
        t = api_traffic.setdefault(day, {"requests": 0, "errors": 0})
        t["requests"] += n
        t["errors"] += e
    series = []
    for i in range(days):
        day = (now - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        series.append({"day": day, **per_day.get(day, {"uploads": 0, "questions": 0, "signups": 0}),
                       **api_traffic.get(day, {"requests": 0, "errors": 0})})
    lim = usage.limits()
    return {
        "environment": _environment(),
        "generated_at": _iso(now),
        "users": counts,
        "per_day": series,
        "limits": {
            "enabled": usage.enabled(), "period": usage.period(),
            "uploads_per_account": lim[usage.UPLOAD]["account"], "questions_per_account": lim[usage.QUESTION]["account"],
            "uploads_per_day": lim[usage.UPLOAD]["daily"], "questions_per_day": lim[usage.QUESTION]["daily"],
            "max_upload_mb": usage.max_upload_bytes() // (1024 * 1024), "max_pages": usage.max_pages(),
        },
        "usage_today": db.usage_counts("", usage.today())["daily"],
    }


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #

@router.get("/users")
def users(query: str = "", status: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    if status and status not in ("members", "review") and status not in db.ACCOUNT_STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    rows, total = db.admin_user_list(query, status, limit, offset)
    items = []
    for r in rows:
        item = _user_summary(r)
        # online / away / offline from the workspace's presence signals; None
        # (shown "—") for pending and declined accounts.
        item.update(presence.describe(item))
        items.append(item)
    return {"total": total, "items": items}


@router.get("/users/{user_id}")
def user_detail(user_id: str) -> dict:
    detail = db.admin_user_detail(user_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="User not found.")
    user = detail.pop("user")
    user["has_password"] = bool(user.pop("password_hash", None))
    user["is_admin"] = ac.is_admin_email(user["email"])
    user.update(presence.describe(user))
    events = [_event(e) for e in db.list_events(user_id=user_id, limit=100)]
    browsers = [dict(b) for b in db.list_trusted_browsers(user_id)]
    windows = allowance.windows()
    usage_counts = {
        period: {kind: db.ledger_balance(user_id, windows[start], feature=kind)["units"] for kind in ("upload", "question")}
        for period, start in (("total", "week_start"), ("today", "day_start"))
    }
    return {"user": user, **detail, "trusted_browsers": browsers, "events": events, "usage": usage_counts}


class StatusChange(BaseModel):
    action: str = Field(pattern="^(approve|decline|suspend|unsuspend)$")
    reason: str | None = Field(default=None, max_length=300)


def _target(user_id: str, admin) -> dict:
    user = db.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if user["id"] == admin["id"] or ac.is_admin_email(user["email"]):
        raise HTTPException(status_code=400, detail="The admin account can't be changed here.")
    return user


@router.post("/users/{user_id}/status")
def change_status(user_id: str, change: StatusChange, request: Request, admin=Depends(require_admin)) -> dict:
    user = _target(user_id, admin)
    try:
        db.transition_account(user_id, change.action, actor=admin, reason=change.reason,
                              country=activity.country_of(ac.client_ip(request)))
    except db.TransitionRefused as refused:
        raise HTTPException(status_code=409, detail=f"This account is {refused.current}, so it can't be given "
                                                    f"'{change.action}'. Reload to see its current status.") from refused
    status = db.ACCOUNT_TRANSITIONS[change.action][1]
    if change.action == "approve":
        _send(mail.send_account_approved_email, user["email"])
    elif change.action == "decline":
        _send(mail.send_account_declined_email, user["email"])
    if status != "approved":
        presence.end(user_id)                     # blocked from now on: offline at once
    return {"id": user_id, "status": status}


@router.post("/users/{user_id}/revoke-browsers")
def revoke_browsers(user_id: str, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    user = db.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    removed = db.forget_trusted_browsers(user_id, audit=_audit("admin.revoke_browsers", admin, request, reason, target=user["email"]))
    return {"id": user_id, "removed": removed}


@router.post("/users/{user_id}/password-reset")
def send_password_reset(user_id: str, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    """Emails the account a one-time link to choose a new password. Work
    accounts can only reset this way; the admin never sees the password."""
    user = _target(user_id, admin)
    if not user["password_hash"]:
        raise HTTPException(status_code=400, detail="This account signs in with Google or GitHub, so it has no password to reset.")
    token = generate_reset_token()
    db.create_password_reset_token(user_id, hash_reset_token(token), audit=_audit("admin.password_reset", admin, request, reason, target=user["email"]))
    mail.send_password_reset_email(user["email"], token, from_admin=True)
    return {"id": user_id, "sent_to": user["email"]}


class AllowanceReset(BaseModel):
    reason: str = Field(min_length=1, max_length=entitlements.REASON_MAX)
    operation_id: UUID | None = None


def _reason(body: AllowanceReset) -> str:
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="A reason is required.")
    return reason


@router.post("/users/{user_id}/reset-usage")
def reset_usage(user_id: str, body: AllowanceReset, admin=Depends(require_admin)) -> dict:
    user = db.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    cleared = db.ledger_reset_allowance(user_id, actor=admin["id"], reason=_reason(body), key=str(body.operation_id or uuid4()))
    return {"id": user_id, "email": user["email"], "cleared": cleared, "shared": _shared_today()}


def _shared_today() -> dict:
    used = db.ledger_pool_usage(allowance.windows()["day_start"])["site"]
    return {kind: {"used": used[kind], "limit": limit, "left": max(0, limit - used[kind])}
            for kind, limit in allowance.SITE_DAILY_LIMITS.items()}


@router.post("/limits/reset-today")
def reset_today(body: AllowanceReset, admin=Depends(require_admin)) -> dict:
    before = db.ledger_reset_allowance(admin["id"], actor=admin["id"], reason=_reason(body), key=str(body.operation_id or uuid4()), site=True)
    return {"cleared": before, "shared": _shared_today()}


class DeleteAccount(BaseModel):
    confirm: str = Field(min_length=3, max_length=254)


@router.post("/users/{user_id}/delete")
def delete_account(user_id: str, body: DeleteAccount, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    """Removes the account and everything in it: documents (rows, vectors,
    original files), chats, notes, highlights, workspace state, usage. The
    activity log keeps its history. Confirmed by typing the account's email."""
    user = _target(user_id, admin)
    if body.confirm.strip().lower() != user["email"].lower():
        raise HTTPException(status_code=400, detail="Type the account's email address to confirm.")
    service = request.app.state.rag_service
    from APP.accounts import orgs as org_jobs
    org_jobs.purge_owned(user_id, service, actor=admin["id"])         # an organization this account owns goes first (its members lose it)
    removed = 0
    for doc in db.list_documents(user_id):
        if service.remove_document(doc["id"], user_id):
            removed += 1
    owner_dir = document_index_dir(user_id, "x").parent
    if owner_dir.exists():
        originals.remove_tree(owner_dir)
    db.delete_user_rows(user_id, audit=_audit("admin.delete", admin, request, reason, target=user["email"], documents=removed))
    presence.forget(user_id)
    return {"id": user_id, "deleted": True, "documents": removed}


# --------------------------------------------------------------------------- #
# Demo requests
# --------------------------------------------------------------------------- #

@router.get("/demo-requests")
def demo_requests(status: str | None = None) -> dict:
    rows = db.list_demo_requests(status)
    return {"items": [dict(r) for r in rows]}


@router.post("/demo-requests/{request_id}/approve")
def approve_demo_request(request_id: str, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    row = db.get_demo_request(request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found.")
    try:
        result = approve_email(row["email"], actor=admin, country=activity.country_of(ac.client_ip(request)),
                               audit=_audit("admin.approve_request", admin, request, reason, target=row["email"]))
    except db.TransitionRefused as refused:
        raise HTTPException(status_code=409, detail=f"This person's account is {refused.current}, so the request "
                                                    "can't be approved. Change the account first.") from refused
    return {"email": row["email"], "approved": True, **result}


# --------------------------------------------------------------------------- #
# Categorization: documents the classifiers could not tag
# --------------------------------------------------------------------------- #
class CategorizationRetry(BaseModel):
    document_ids: list[str] | None = Field(default=None, max_length=100)


@router.get("/categorization")
def categorization() -> dict:
    """How many documents are in each state, and the failed and uncategorized ones (no file names: they are the
    owner's). failed = outages used up the attempts; uncategorized = a classifier answered and nothing fit."""
    return {"counts": db.category_counts(), "items": [dict(r) for r in db.list_stuck_categorizations()]}


@router.post("/categorization/retry")
def categorization_retry(body: CategorizationRetry, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    """The authorized retry: moves failed and uncategorized documents (the named ones, or all) back to todo in one
    guarded update (a second click queues nothing), audits it, and makes sure one worker is running."""
    from APP.categorize import backlog
    moved = db.requeue_categorization(body.document_ids, audit=_audit("admin.categorize_retry", admin, request, reason))
    if moved:
        service = getattr(request.app.state, "rag_service", None)
        if service is not None:
            backlog.ensure_running(service)
    return {"queued": len(moved)}


# --------------------------------------------------------------------------- #
# Activity
# --------------------------------------------------------------------------- #

@router.get("/events")
def events(type: str | None = None, user_id: str | None = None, since: str | None = None,
           before_id: int | None = None, limit: int = 100, group: Literal["audit"] | None = None) -> dict:
    """`group=audit` is the console's Audit filter: only the events that record a decision or an admin's change (db.AUDIT_TYPES)."""
    types = [t.strip() for t in type.split(",") if t.strip()] if type else None
    rows = db.list_events(types=types, user_id=user_id, since=since, before_id=before_id, limit=limit, audit=group == "audit")
    return {"items": [_event(r) for r in rows]}


# --------------------------------------------------------------------------- #
# Admin notifications (new account, demo request): where they go, how the
# recent ones went, and a test
# --------------------------------------------------------------------------- #

NOTICE_DAYS = 7


@router.get("/notifications")
def notifications(test_id: str | None = None) -> dict:
    """The configured address (masked), the recent notifications with their
    outcome, the failures in the last NOTICE_DAYS days (the console's warning
    banner), and, with test_id, how that test went (null while the email
    service hasn't confirmed it yet)."""
    now = datetime.now(timezone.utc)
    recipient = demo_access.admin_recipient()
    recent = [_event(e) for e in db.list_events(types=["admin.notified"], since=_iso(now - timedelta(days=30)), limit=20)]
    # The warning counts every failure in the window, not just the 20 shown:
    # on a busy server an older failure must not drop out of sight.
    failed, last_failed, last_sent = db.admin_notice_summary(_iso(now - timedelta(days=NOTICE_DAYS)))
    out = {"recipient": mask_email(recipient) if recipient else None, "sender": os.getenv("ACS_SENDER_ADDRESS") or None,
           "recent": recent, "days": NOTICE_DAYS, "failed": failed, "last_failed": _event(last_failed) if last_failed else None,
           "last_sent": _event(last_sent) if last_sent else None}
    if test_id:
        found = [_event(e) for e in db.list_events(types=["admin.notified"], since=_iso(now - timedelta(days=1)), limit=200)]
        out["test"] = next((e for e in found if (e["detail"] or {}).get("test_id") == test_id), None)
    return out


@router.post("/notifications/test-alert", status_code=202)
def test_alert(request: Request, admin=Depends(require_admin)) -> dict:
    """Sends a sample safety alert to the configured address, in the real alert layout. Same answer and polling as the test
    notification: 202 once the email service accepted it; poll GET /admin/notifications?test_id=... for sent or failed."""
    result = demo_access.send_test_alert()
    activity.record("admin.alert_test", request=request, user=admin, detail={"test_id": result["test_id"]})
    if result["failed"]:
        raise HTTPException(status_code=502, detail=result["failed"])
    recipient = demo_access.admin_recipient()
    return {"test_id": result["test_id"], "state": "accepted", "recipient": mask_email(recipient) if recipient else None}


@router.post("/notifications/test", status_code=202)
def test_notification(request: Request, admin=Depends(require_admin)) -> dict:
    """Sends a sample "new account awaiting review" to the configured
    address. 202 once the email service accepted it; poll GET
    /admin/notifications?test_id=... for sent or failed."""
    result = demo_access.send_test_notification()
    activity.record("admin.notification_test", request=request, user=admin, detail={"test_id": result["test_id"]})
    if result["failed"]:
        raise HTTPException(status_code=502, detail=result["failed"])
    recipient = demo_access.admin_recipient()
    return {"test_id": result["test_id"], "state": "accepted", "recipient": mask_email(recipient) if recipient else None}


# --------------------------------------------------------------------------- #
# Website traffic (Cloudflare Web Analytics)
# --------------------------------------------------------------------------- #

@router.get("/traffic")
def site_traffic(days: int = 14) -> dict:
    try:
        return traffic.report(days)
    except traffic.TrafficUnavailable as exc:
        # Shown on the page as the reason, and logged: never an empty chart.
        logger.warning("admin_traffic_unavailable", error=str(exc))
        raise HTTPException(status_code=502, detail=str(exc)) from None


# --------------------------------------------------------------------------- #
# Deprecated settings API for older admin builds. The current console edits the Free plan.
# --------------------------------------------------------------------------- #

class Limits(BaseModel):
    storage_mb: int | None = Field(default=None, ge=0, le=1_048_576)
    enabled: bool
    uploads: int = Field(ge=0, le=10_000)
    questions: int = Field(ge=0, le=100_000)
    period: Literal["total", "daily"]
    daily_uploads: int = Field(ge=0, le=1_000_000)
    daily_questions: int = Field(ge=0, le=1_000_000)
    max_upload_mb: int = Field(ge=1, le=max(1, MAX_SAMPLE_BYTES // (1024 * 1024)))
    max_pages: int = Field(ge=1, le=5_000)


@router.get("/limits")
def get_limits() -> dict:
    saved = db.get_setting(usage.SETTING_KEY)
    return {"limits": usage.settings(), "defaults": usage.defaults(), "saved": saved is not None,
            "max_upload_mb_cap": MAX_SAMPLE_BYTES // (1024 * 1024),
            "storage_default_mb": originals.ORIGINALS_MAX_BYTES_PER_OWNER / (1024 * 1024)}


@router.put("/limits")
def put_limits(body: Limits, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    before = usage.settings()
    wanted = {**before, **body.model_dump(exclude_unset=True)}
    changed = {k: [before.get(k), v] for k, v in wanted.items() if before.get(k) != v}
    after = usage.save_settings(wanted, audit=_audit("admin.limits_changed", admin, request, reason,
                                                     **{k: f"{a} → {b}" for k, (a, b) in changed.items()}))
    return {"limits": after, "defaults": usage.defaults(), "saved": True, "max_upload_mb_cap": MAX_SAMPLE_BYTES // (1024 * 1024),
            "storage_default_mb": originals.ORIGINALS_MAX_BYTES_PER_OWNER / (1024 * 1024)}


# --------------------------------------------------------------------------- #
# Plans, per-workspace entitlements and the ledger viewer (T3.2.7; docs/EPIC3-3.2-API.md "Admin")
# --------------------------------------------------------------------------- #
# Every change goes through the one db.py function that owns it (update_plan, assign_plan, set_override, clear_override), which
# writes the activity event in the same transaction. A refused value is 422 {"detail", "key"} (and "errors" for a plan edit, one
# message per key), so the console can show it next to the right field; an unknown workspace or plan is 404.

def _refused(error: entitlements.EntitlementError) -> JSONResponse:
    # A JSONResponse, not an HTTPException: the app's HTTPException handler wraps `detail` as it is, and the console reads the
    # message from `detail` (a string) and the field from `key`.
    if isinstance(error, entitlements.NotFound):
        return JSONResponse(status_code=404, content={"detail": f"{str(error).capitalize()}."})
    return JSONResponse(status_code=422, content={"detail": str(error), "key": error.key})


def _workspace(workspace_id: str) -> str:
    if db.workspace_state(workspace_id) is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return workspace_id


def _entitlements_view(workspace_id: str) -> dict:
    return {"plan": db.workspace_plan_id(workspace_id), "effective": entitlements.effective(workspace_id),
            "overrides": db.workspace_overrides(workspace_id)}


class PlanEdit(BaseModel):
    values: dict
    reason: str = ""


class OverrideSet(BaseModel):
    value: object
    reason: str = ""


class PlanAssign(BaseModel):
    plan_id: str = Field(max_length=64)
    reason: str = ""


@router.get("/plans")
def plans() -> list:
    return db.list_plans()


@router.put("/plans/{plan_id}")
def edit_plan(plan_id: str, body: PlanEdit, admin=Depends(require_admin)):
    errors = {}
    for key, value in body.values.items():
        try:
            entitlements.validate(key, value)
        except entitlements.EntitlementError as e:
            errors[key] = str(e)
    if errors:
        first = next(iter(errors))
        return JSONResponse(status_code=422, content={"detail": errors[first], "key": first, "errors": errors})
    try:
        return db.update_plan(plan_id, body.values, admin["email"], body.reason)
    except entitlements.EntitlementError as e:
        return _refused(e)


@router.get("/workspaces/{workspace_id}/entitlements")
def workspace_entitlements(workspace_id: str) -> dict:
    return _entitlements_view(_workspace(workspace_id))


@router.put("/workspaces/{workspace_id}/overrides/{key}")
def set_workspace_override(workspace_id: str, key: str, body: OverrideSet, admin=Depends(require_admin)):
    try:
        db.set_override(_workspace(workspace_id), key, body.value, admin["email"], body.reason)
    except entitlements.EntitlementError as e:
        return _refused(e)
    return _entitlements_view(workspace_id)


@router.delete("/workspaces/{workspace_id}/overrides/{key}")
def clear_workspace_override(workspace_id: str, key: str, reason: str = "", admin=Depends(require_admin)):
    try:
        cleared = db.clear_override(_workspace(workspace_id), key, admin["email"], reason)
    except entitlements.EntitlementError as e:
        return _refused(e)
    if not cleared:
        raise HTTPException(status_code=404, detail="This workspace has no override for that setting.")
    return _entitlements_view(workspace_id)


@router.put("/workspaces/{workspace_id}/plan")
def set_workspace_plan(workspace_id: str, body: PlanAssign, admin=Depends(require_admin)):
    try:
        db.assign_plan(_workspace(workspace_id), body.plan_id, admin["email"], body.reason)
    except entitlements.EntitlementError as e:
        return _refused(e)
    return _entitlements_view(workspace_id)


@router.get("/ledger")
def ledger(workspace_id: str | None = None, feature: str | None = None, day: str | None = None):
    """What was spent, summed per day and feature (never any document text or name), and today's and this month's totals."""
    if feature is not None and feature not in db.LEDGER_FEATURES:
        return JSONResponse(status_code=422, content={"detail": "Unknown feature.", "key": "feature"})
    if day is not None:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                raise ValueError
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            return JSONResponse(status_code=422, content={"detail": "The day must look like 2026-11-21.", "key": "day"})
    if workspace_id is not None:
        _workspace(workspace_id)
    zone = allowance.zone()
    today = datetime.now(zone).date()
    return db.admin_ledger(workspace_id, feature, day, zone=zone.key, today=today.isoformat(), month_start=today.replace(day=1).isoformat())


# --------------------------------------------------------------------------- #
# Platform safety (story 3.3; docs/EPIC3-3.3-DESIGN.md section 6): the budget state, the kill switches and the key register
# --------------------------------------------------------------------------- #
# GET answers the whole page; each PUT changes one thing through the one function that owns it (switches.set, keys.record), which writes
# the audit event in the same transaction, and answers the same page. A wrong value is 422 {"detail"}; a plan, feature, user or key that
# does not exist is 404 {"detail"}. The state of the budget has no route: it follows the spend (APP/ai/budget.py).

def _safety_view() -> dict:
    return {"budget": budget.status(), "switches": switches.listing(), "keys": keys.listing(),
            "features": [{"id": feature, "label": label} for feature, label in switches.FEATURES],
            "plans": [{"id": p["id"], "label": p["name"]} for p in db.list_plans()]}


class SwitchChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_kind: Literal["all_free", "plan", "feature", "user"]
    scope_id: StrictStr | None = Field(default=None, max_length=128)
    email: StrictStr | None = Field(default=None, max_length=254)
    on: StrictBool
    reason: StrictStr = Field(min_length=3, max_length=300)
    operation_id: UUID | None = None


class KeyRotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr = Field(min_length=1, max_length=64)
    rotated_on: StrictStr = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    reason: StrictStr = Field(min_length=3, max_length=300)
    operation_id: UUID | None = None


def _safety_refused(error: Exception) -> JSONResponse:
    return JSONResponse(status_code=404 if isinstance(error, LookupError) else 422, content={"detail": str(error)})


def _operation_reused() -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": "That request id was already used for a different change. Reload the page and try again."})


@router.get("/safety")
def safety() -> dict:
    return _safety_view()


@router.put("/safety/switch")
def put_safety_switch(body: SwitchChange, admin=Depends(require_admin)):
    scope_id = body.scope_id or ""
    if body.scope_kind == "user" and body.email:
        person = db.get_user_by_canonical_email(ac.canonical_email(body.email))
        if person is None:
            return JSONResponse(status_code=404, content={"detail": "Unknown user."})
        scope_id = person["id"]
    try:
        switches.set(body.scope_kind, scope_id, body.on, body.reason, admin["email"], body.operation_id)
    except (switches.Invalid, switches.NotFound) as error:
        return _safety_refused(error)
    except db.OperationReused:
        return _operation_reused()
    return _safety_view()


@router.put("/safety/key")
def put_safety_key(body: KeyRotation, admin=Depends(require_admin)):
    try:
        rotated_on = date.fromisoformat(body.rotated_on)
    except ValueError:
        return JSONResponse(status_code=422, content={"detail": "rotated_on must be a real date like 2026-11-21."})
    try:
        keys.record(body.name, rotated_on, body.reason, admin["email"], body.operation_id)
    except (switches.Invalid, switches.NotFound) as error:
        return _safety_refused(error)
    except db.OperationReused:
        return _operation_reused()
    return _safety_view()


# --------------------------------------------------------------------------- #
# Uptime (UptimeRobot; production only)
# --------------------------------------------------------------------------- #

@router.get("/uptime")
def uptime_report() -> dict:
    try:
        return uptime.report()
    except uptime.UptimeUnavailable as exc:
        logger.warning("admin_uptime_unavailable", error=str(exc))
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.post("/uptime/check")
def uptime_check(request: Request, admin=Depends(require_admin)) -> dict:
    """On-demand check: this request reaching the API is the API check; the
    website is fetched from here."""
    site = uptime.check_site()
    activity.record("admin.uptime_check", request=request, user=admin, detail={"website_ok": site["ok"], "website_ms": site["ms"]})
    return {"checked_at": datetime.now(timezone.utc).isoformat(), "api": {"ok": True, "started_at": _iso(activity.STARTED_AT),
            "uptime_seconds": activity.uptime_seconds()}, "website": site}


# --------------------------------------------------------------------------- #
# Database and server
# --------------------------------------------------------------------------- #

def _tree_size(path: Path) -> tuple[int, int]:
    total = files = 0
    for root, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
                files += 1
            except OSError:
                pass
    return total, files


def _storage_areas(data_dir: Path) -> dict:
    areas = {}
    if data_dir.exists():
        for child in sorted(data_dir.iterdir()):
            if child.is_dir():
                size, files = _tree_size(child)
                areas[child.name] = {"bytes": size, "files": files}
    return areas


# Walking every file on the share takes most of a second and the totals move
# slowly: kept 5 minutes, then refreshed in the background (an hour at most).
storage_walk = Refreshing("storage_walk", fresh_s=300, stale_s=3600)


@router.get("/database")
def database(request: Request) -> dict:
    data_dir = db.DB_PATH.parent
    areas, walked = storage_walk.get(str(data_dir), lambda: _storage_areas(data_dir))
    disk = None
    try:
        du = shutil.disk_usage(data_dir if data_dir.exists() else ".")
        disk = {"total_bytes": du.total, "used_bytes": du.used, "free_bytes": du.free}
    except OSError:
        pass
    vectors = None
    service = getattr(request.app.state, "rag_service", None)
    if service is not None:
        name = service.settings.qdrant_collection
        try:
            # A new environment has no collection until its first upload creates
            # it; that is an empty store, not a fault. An unreachable Qdrant still
            # raises here and is reported below.
            if not service.qdrant.collection_exists(name):
                vectors = {"collection": name, "status": "empty", "points": 0, "indexed": 0, "segments": 0}
            else:
                info = service.qdrant.get_collection(name)
                vectors = {"collection": name, "status": str(info.status), "points": info.points_count,
                           "indexed": info.indexed_vectors_count, "segments": info.segments_count}
        except Exception as exc:  # noqa: BLE001
            # Qdrant down or unreachable is exactly what this page must show,
            # so it is reported (and logged) rather than failing the whole page.
            logger.exception("admin_vectors_unavailable", collection=name)
            vectors = {"collection": name, "status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
    return {
        "environment": _environment(),
        "database": {**db.database_info(), "tables": db.table_counts()},
        "storage": {"areas": areas, "disk": disk, "measured_at": walked["computed_at"],
                    "refresh_error": walked["refresh_error"]},
        "vectors": vectors,
    }


@router.get("/server")
def server(request: Request) -> dict:
    now = datetime.now(timezone.utc)
    monitor = getattr(request.app.state, "dependency_monitor", None)
    snap = monitor.snapshot() if monitor is not None else {"readiness": "unknown", "dependencies": {}}
    starts = [_event(e) for e in db.list_events(types=["server.start"], since=_iso(now - timedelta(days=7)), limit=500)]
    startup_ms = [s["detail"]["startup_ms"] for s in starts if s.get("detail") and s["detail"].get("startup_ms") is not None]
    since_day = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    errors_24h = sum(r["errors"] for r in db.api_requests_since(since_day)) + sum(e for _n, e in activity.requests_counter.unflushed().values())
    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "environment": _environment(),
        "status": "up",
        "readiness": snap.get("readiness"),
        "dependencies": snap.get("dependencies"),
        "started_at": _iso(activity.STARTED_AT),
        "uptime_seconds": activity.uptime_seconds(),
        "version": os.getenv("IMAGE_VERSION") or os.getenv("GIT_SHA", "unknown"),
        "commit": os.getenv("DEPLOYED_COMMIT", "unknown"),
        "revision": os.getenv("CONTAINER_APP_REVISION"),
        "replica": os.getenv("CONTAINER_APP_REPLICA_NAME"),
        "warm": bool(getattr(request.app.state, "warm", False)),
        "cold_starts_7d": len(starts),
        "cold_starts_24h": sum(1 for s in starts if s["at"] >= _iso(now - timedelta(days=1))),
        "average_startup_ms": round(sum(startup_ms) / len(startup_ms)) if startup_ms else None,
        "requests_since_start": activity.requests_counter.totals(),
        "errors_24h": errors_24h,
        "country_lookup": activity.country_lookup_status(),
        "python": platform.python_version(),
        "memory_peak_mb": round(rss_kb / 1024, 1) if platform.system() == "Linux" else round(rss_kb / 1024 / 1024, 1),
    }


# --------------------------------------------------------------------------- #
# Sample documents (managed here; offered to everyone in Upload)
# --------------------------------------------------------------------------- #

def sample_kind(filename: str) -> str | None:
    return SAMPLE_KINDS.get(Path(filename).suffix.lower())


def _sample_out(row) -> dict:
    out = dict(row)
    out.pop("path", None)
    return out


@router.get("/samples")
def admin_samples() -> dict:
    return {"items": [_sample_out(r) for r in db.list_samples()]}


@router.post("/samples", status_code=201)
def add_sample(request: Request, file: UploadFile = File(...), name: str | None = Form(None, max_length=120),
               reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    filename = Path(file.filename or "").name
    kind = sample_kind(filename)
    if not kind:
        raise HTTPException(status_code=400, detail="Samples can be PDF, Word, PowerPoint or Excel files.")
    if file.size is not None and file.size > MAX_SAMPLE_BYTES:
        raise HTTPException(status_code=413, detail="This file is too large.")
    sample_id = db._new_id()
    folder = SAMPLES_DIR / sample_id
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.\- ()]+", "_", filename)[:150] or f"sample{Path(filename).suffix}"
    target = folder / safe
    digest, size = hashlib.sha256(), 0
    try:
        with target.open("wb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_SAMPLE_BYTES:
                    raise HTTPException(status_code=413, detail="This file is too large.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="The file is empty.")
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    display = (name or Path(filename).stem).strip()[:120] or Path(filename).stem
    db.create_sample(display, safe, kind, size, digest.hexdigest(), str(target), sample_id=sample_id,
                     audit=_audit("admin.sample_added", admin, request, reason, kind=kind, bytes=size))
    return _sample_out(db.get_sample(sample_id))


class SampleRename(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@router.post("/samples/{sample_id}/rename")
def rename_sample(sample_id: str, body: SampleRename, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    if not db.rename_sample(sample_id, body.name.strip(), audit=_audit("admin.sample_renamed", admin, request, reason)):
        raise HTTPException(status_code=404, detail="Sample not found.")
    return _sample_out(db.get_sample(sample_id))


@router.post("/samples/{sample_id}/delete")
def delete_sample(sample_id: str, request: Request, reason: str | None = Reason, admin=Depends(require_admin)) -> dict:
    row = db.delete_sample(sample_id, audit=_audit("admin.sample_deleted", admin, request, reason))
    if row is None:
        raise HTTPException(status_code=404, detail="Sample not found.")
    shutil.rmtree(Path(row["path"]).parent, ignore_errors=True)
    return {"id": sample_id, "deleted": True}


def spool_sample(sample_id: str) -> tuple[str, str]:
    """Copies a sample to a local temp file for the normal upload path.
    Returns (spool path, filename)."""
    row = db.get_sample(sample_id)
    if row is None or not Path(row["path"]).exists():
        raise HTTPException(status_code=404, detail="Sample not found.")
    spool = tempfile.NamedTemporaryFile(prefix="citely-sample-", delete=False)
    with spool, open(row["path"], "rb") as src:
        shutil.copyfileobj(src, spool, length=1024 * 1024)
    return spool.name, row["filename"]
