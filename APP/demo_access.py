"""Approval-only onboarding. A demo request never creates an account."""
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


def require_approved_access(email, provider=None, provider_user_id=None):
    from APP.access_control import is_admin_email
    # Provider identity takes precedence: a member can change their provider email.
    if provider and db.get_user_by_identity(provider, provider_user_id) is not None:
        return
    if db.get_user_by_email(email) is not None:
        return
    # The admin, and anyone the admin approved from a request email.
    if is_admin_email(email) or db.is_access_approved(email):
        return
    approved = {value.strip().casefold() for value in os.getenv("CITELY_APPROVED_EMAILS", "").split(",") if value.strip()}
    if email.strip().casefold() in approved:
        return
    raise HTTPException(status_code=403, detail="Citely access is by approval. Please request demo access on the website.")


def deliver_demo_request(payload, approve_url=None):
    recipient = os.getenv("CITELY_DEMO_RECIPIENT", "").strip()
    sender = os.getenv("ACS_SENDER_ADDRESS", "")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", recipient) or not sender:
        raise HTTPException(status_code=503, detail="Demo requests are temporarily unavailable. Please try again later.")
    # Recipient and subject are server-controlled. The visitor's text is
    # escaped by the template; no PII logging, account creation or automatic
    # approval. Replying answers the person who asked.
    from APP.auth import email_templates as t
    fields = dict(name=payload.name, email=payload.email, phone=payload.phone, reason=payload.comment, approve_url=approve_url)
    message = {
        "senderAddress": sender,
        "recipients": {"to": [{"address": recipient}]},
        "replyTo": [{"address": payload.email}],
        "content": {"subject": t.access_request_subject(payload.name),
                    "plainText": t.access_request_plaintext(**fields),
                    "html": t.access_request_html(**fields)},
    }
    try:
        result = mail._get_client().begin_send(message).result()
        if result.get("status") != "Succeeded":
            raise RuntimeError("Email service did not accept request")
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
                     f"and {usage.max_pages()} pages each) and {lim[usage.QUESTION]['account']} questions")
    try:
        mail.send_message(email_address, t.ACCESS_APPROVED_SUBJECT,
                          t.access_approved_plaintext(email=email_address, allowance=allowance),
                          t.access_approved_html(email=email_address, allowance=allowance))
    except Exception:  # noqa: BLE001
        structlog.get_logger("rag_api").warning("approval_email_failed")
