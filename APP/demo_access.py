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
    recipient = os.getenv("CITELY_DEMO_RECIPIENT", "").strip()
    sender = os.getenv("ACS_SENDER_ADDRESS", "")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", recipient) or not sender:
        raise HTTPException(status_code=503, detail="Demo requests are temporarily unavailable. Please try again later.")
    # Recipient and subject are server-controlled. The visitor's text is
    # escaped by the template; no PII logging, account creation or automatic
    # approval. Replying answers the person who asked.
    from APP.auth import email_templates as t
    fields = dict(name=payload.name, email=payload.email, phone=payload.phone, reason=payload.comment,
                  review_url=admin_console_link("requests"))
    # The request is already stored (the admin console lists it), so the
    # email is the notice: sent without waiting for the service's
    # confirmation; a refused send still fails here, a later failure is
    # logged and shown in the admin activity feed.
    try:
        mail.send_message(recipient, t.access_request_subject(payload.name), t.access_request_plaintext(**fields),
                          t.access_request_html(**fields), reply_to=payload.email, wait=False, kind="demo request (to admin)")
    except Exception:
        raise HTTPException(status_code=503, detail="We could not confirm your request. Please try again later.") from None


def send_access_approved_email(email_address: str) -> None:
    """The "you can now sign up" email. Best effort: the approval is recorded
    either way, and the person can sign up from the site without it."""
    import structlog
    from APP import usage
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


def approve_email(email_address: str) -> dict:
    """Approves an address. If it already has a pending or declined account,
    that account is approved and told so; otherwise the person is invited to
    sign up. Returns {"newly": bool, "account": bool}."""
    from APP.access_control import canonical_email
    newly = db.approve_access(email_address)
    user = db.get_user_by_canonical_email(canonical_email(email_address))
    if user is not None:
        if user["status"] in ("pending", "declined"):
            db.set_user_status(user["id"], "approved")
            _send(mail.send_account_approved_email, user["email"])
            return {"newly": True, "account": True}
        return {"newly": newly, "account": True}
    if newly:
        send_access_approved_email(email_address)
    return {"newly": newly, "account": False}


def notify_admin_of_pending_account(email_address: str, method: str) -> None:
    """"New account awaiting review" to the admin inbox, linking straight to
    Pending review in the admin console. Best effort."""
    recipient = os.getenv("CITELY_DEMO_RECIPIENT", "").strip()
    if not recipient:
        return
    _send(mail.send_new_account_review_email, recipient, email_address, method, admin_console_link("pending"))


def _send(fn, *args) -> None:
    import structlog
    try:
        fn(*args)
    except Exception:  # noqa: BLE001 — the change is recorded either way; logged, not hidden
        structlog.get_logger("rag_api").warning("account_email_failed", kind=fn.__name__)
