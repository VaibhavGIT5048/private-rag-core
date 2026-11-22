"""Demo requests and approvals. A demo request never creates an account; an
approval clears an address to use Citely (and approves its account, if one
already exists)."""
import os
import re

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from APP import db
from APP.auth import email as mail


class DemoRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    phone: str = Field(min_length=7, max_length=40)
    comment: str = Field(min_length=1, max_length=2000)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value

    @field_validator("phone")
    @classmethod
    def valid_phone(cls, value):
        if not re.fullmatch(r"[+\d ().-]+", value) or len(re.sub(r"\D", "", value)) < 7:
            raise ValueError("Enter a valid phone number")
        return value


def admin_console_link(section: str) -> str:
    """The admin console, opened on this environment's section (e.g.
    https://admin.citelyapp.tech/#prod/pending): no page in between."""
    from APP.admin import _environment
    base = os.getenv("ADMIN_CONSOLE_URL", "https://admin.citelyapp.tech/").rstrip("/") + "/"
    env = _environment()["name"]
    return f"{base}#{'this' if env == 'local' else env}/{section}"


def deliver_demo_request(payload):
    # The request is already stored (the admin console lists it), so the
    # email is the notice: sent without waiting for the service's
    # confirmation. A missing address or a refused send fails here (and is
    # recorded); the outcome of the rest is recorded when it is known.
    # Recipient and subject are server-controlled; the visitor's text is
    # escaped by the template. No account creation or automatic approval.
    from APP.auth import email_templates as t
    fields = dict(name=payload.name, email=payload.email, phone=payload.phone, reason=payload.comment,
                  review_url=admin_console_link("requests"))
    if notify_admin(DEMO_REQUEST, payload.email, lambda recipient, on_outcome: mail.send_message(
            recipient, t.access_request_subject(), t.access_request_plaintext(**fields), t.access_request_html(**fields),
            wait=False, kind="demo request (to admin)", on_outcome=on_outcome, admin_notice=True)) is not None:
        raise HTTPException(status_code=503, detail="We could not confirm your request. Please try again later.")


def send_access_approved_email(email_address: str) -> None:
    """The "you can now sign up" email. Best effort: the approval is recorded
    either way, and the person can sign up from the site without it."""
    import structlog
    from APP.accounts import usage
    from APP.auth import email_templates as t
    allowance = None
    if usage.enabled():
        lim = usage.limits()
        allowance = (f"{lim[usage.UPLOAD]['account']} uploads (up to {usage.max_upload_bytes() // (1024 * 1024)} MB "
                     f"and {usage.max_pages()} pages each) and {lim[usage.QUESTION]['account']} questions" + (" a day" if usage.period() == "daily" else ""))
    try:
        mail.send_message(email_address, t.ACCESS_APPROVED_SUBJECT,
                          t.access_approved_plaintext(email=email_address, allowance=allowance),
                          t.access_approved_html(email=email_address, allowance=allowance), wait=False, kind="access approved")
    except Exception:  # noqa: BLE001
        structlog.get_logger("rag_api").warning("approval_email_failed")


def approve_email(email_address: str, *, actor=None, country: str | None = None, audit: dict | None = None) -> dict:
    """Approves an address. A pending or declined account for it is approved
    through the account machine and told so; an approved one only has its
    requests marked approved; a suspended one is left exactly as it is and
    db.TransitionRefused is raised. Without an account the person is invited
    to sign up. `audit` is the admin's event for an approval that does not move an account (an inbox with no account, or an account
    already approved), written in the same transaction as the approval; a move through the account machine writes its own.
    Returns {"newly": bool, "account": bool}."""
    from APP.accounts.access_control import canonical_email
    user = db.get_user_by_canonical_email(canonical_email(email_address))
    if user is not None:
        try:
            db.transition_account(user["id"], "approve", actor=actor, country=country, detail={"via": "request"})
        except db.TransitionRefused as refused:
            if refused.current != "approved":
                raise
            db.approve_access(user["email"], audit)
            return {"newly": False, "account": True}
        _send(mail.send_account_approved_email, user["email"])
        return {"newly": True, "account": True}
    newly = db.approve_access(email_address, audit)
    if newly:
        send_access_approved_email(email_address)
    return {"newly": newly, "account": False}


# --------------------------------------------------------------------------- #
# Admin notifications: "new account awaiting review", "new demo request" and
# the admin console's test. Each one's outcome is recorded as an
# "admin.notified" event (sent or failed, with the reason), so a notice that
# never went out shows in the admin console instead of passing unnoticed.
# --------------------------------------------------------------------------- #

NEW_ACCOUNT, DEMO_REQUEST, UPGRADE_FEEDBACK, TEST = "new account", "demo request", "upgrade feedback", "test"
SAFETY_ALERT = "safety alert"          # APP/ops/alerts.py: budget, spend, sign-up and address alerts


def admin_recipient() -> str | None:
    """Where admin notifications go (CITELY_DEMO_RECIPIENT), if it's a usable address."""
    recipient = os.getenv("CITELY_DEMO_RECIPIENT", "").strip()
    return recipient if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", recipient) else None


def _record_notice(kind: str, about: str | None, sent: bool, reason: str | None = None, message_id: str | None = None,
                   test_id: str | None = None, submission_id: str | None = None) -> None:
    from APP.ops import activity
    detail = {"kind": kind, "outcome": "sent" if sent else "failed"}
    if reason:
        detail["reason"] = reason
    if message_id:
        detail["message_id"] = message_id
    if test_id:
        detail["test_id"] = test_id
    if submission_id:
        detail["submission_id"] = submission_id          # which Plus-form submission a failed notice was about
    activity.record("admin.notified", email=about, detail=detail)


def notify_admin(kind: str, about: str | None, send, *, test_id: str | None = None, submission_id: str | None = None) -> str | None:
    """Sends one admin notification with send(recipient, on_outcome). Returns
    why it failed (also logged and recorded) when there is no recipient or
    the email service refuses the send, or None once the service accepted it;
    the result, sent or failed, is then recorded when the service confirms."""
    import structlog
    log = structlog.get_logger("rag_api")
    recipient = admin_recipient()
    if recipient is None:
        reason = "No admin notification address is set (CITELY_DEMO_RECIPIENT)."
        log.error("admin_notification_failed", kind=kind, error=reason)
        _record_notice(kind, about, False, reason, test_id=test_id, submission_id=submission_id)
        return reason
    try:
        send(recipient, lambda sent, reason, message_id: _record_notice(kind, about, sent, reason, message_id, test_id, submission_id))
    except Exception as exc:  # noqa: BLE001 — recorded and logged; the caller decides what the visitor sees
        reason = f"Refused by the email service: {type(exc).__name__}: {exc}"[:300]
        log.error("admin_notification_failed", kind=kind, error=reason)
        _record_notice(kind, about, False, reason, test_id=test_id, submission_id=submission_id)
        return reason
    return None


def notify_admin_of_pending_account(email_address: str, method: str) -> str | None:
    """"New account awaiting review" to the admin inbox, linking straight to
    Pending review in the admin console. Never fails the sign-up (the account
    exists and Pending review lists it); a failure is recorded instead."""
    return notify_admin(NEW_ACCOUNT, email_address, lambda recipient, on_outcome: mail.send_new_account_review_email(
        recipient, email_address, method, admin_console_link("pending"), on_outcome=on_outcome))


def notify_upgrade_feedback(user_id: str, email_address: str, workspace_id: str, submission_id: str, feedback: str, pay: list[str],
                            notify: bool) -> str | None:
    """Mails one claimed Plus-form submission to the admin address (db.claim_feedback_notice made the caller its owner) and ends the
    notice: sent or failed, once the email service answers. The feedback is already saved, so this never fails the request; a
    refused or unaddressed send is recorded as an "admin.notified" event naming the submission (shown in the admin activity) and
    returned. The subject is fixed, so nothing typed can reach a header; the mail is built in email_templates (their words escaped,
    direction-changing characters removed, each plain-text line quoted). The address is not the reply-to."""
    from APP.auth import email_templates as t
    from APP.schemas import UPGRADE_CHOICES
    fields = dict(email=email_address, workspace_id=workspace_id, pay=[UPGRADE_CHOICES[k] for k in pay], notify=notify, feedback=feedback)

    def send(recipient, record):
        def outcome(sent, reason, message_id):
            record(sent, reason, message_id)
            db.finish_feedback_notice(user_id, submission_id, bool(sent))
        mail.send_message(recipient, t.UPGRADE_FEEDBACK_SUBJECT, t.upgrade_feedback_plaintext(**fields),
                          t.upgrade_feedback_html(**fields, admin_url=admin_console_link("activity")), wait=False, kind="upgrade feedback (to admin)", on_outcome=outcome, admin_notice=True)

    reason = notify_admin(UPGRADE_FEEDBACK, email_address, send, submission_id=submission_id)
    if reason is not None:                       # refused at once, or no address: no answer will come later
        db.finish_feedback_notice(user_id, submission_id, False)
    return reason


def send_test_notification() -> dict:
    """The admin console's "Send test notification": a sample "new account
    awaiting review" to the configured address. Returns its test id, to
    look up the outcome by, and why it failed if the service refused it."""
    import uuid
    test_id = uuid.uuid4().hex[:12]
    failed = notify_admin(TEST, None, lambda recipient, on_outcome: mail.send_new_account_review_email(
        recipient, "sample.person@example.com", "email", admin_console_link("pending"), test=True, on_outcome=on_outcome), test_id=test_id)
    return {"test_id": test_id, "failed": failed}


def send_test_alert() -> dict:
    """The Safety page's "Send test alert": one sample alert in the real alert layout to the configured address. It claims no alert
    mark, so it never uses up a real alert of the hour. Returns its test id, to look up the outcome by, and why it failed if the
    email service refused it (same shape as send_test_notification)."""
    import uuid
    from APP.auth import email_templates as t
    test_id = uuid.uuid4().hex[:12]
    facts, link = [("Sent", "from the admin console, on request")], admin_console_link("safety")
    failed = notify_admin(TEST, None, lambda recipient, on_outcome: mail.send_message(
        recipient, t.SAFETY_ALERT_SUBJECTS["test"], t.safety_alert_plaintext("test", facts, admin_url=link),
        t.safety_alert_html("test", facts, admin_url=link), wait=False, kind="test alert (to admin)", on_outcome=on_outcome, admin_notice=True),
        test_id=test_id)
    return {"test_id": test_id, "failed": failed}


def _send(fn, *args) -> None:
    import structlog
    try:
        fn(*args)
    except Exception:  # noqa: BLE001 — the change is recorded either way; logged, not hidden
        structlog.get_logger("rag_api").warning("account_email_failed", kind=fn.__name__)
