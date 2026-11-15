"""Who gets in, and how sign-in is confirmed.

ACCESS_MODE
  review (default; dev and prod): anyone may create an account, but a new one
         starts "pending" until the admin approves it, unless that address was
         approved already (an approved demo request, CITELY_APPROVED_EMAILS) or
         is the admin's.
  open   (the hackathon environment): every new account is approved at once.

LOGIN_EMAIL_CODE
  on (dev and prod): an approved account confirms each sign-in by email, unless
     the browser was trusted in the last TRUSTED_BROWSER_DAYS (30): a password
     sign-in with a link to its verified address (opened on the device to sign
     in), a Google or GitHub sign-in with a 6-digit code (the admin console
     keeps the code for both). Pending and declined accounts sign in without
     one: they can only see their own status.
  off (default; the hackathon environment and tests).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import date, datetime, timedelta, timezone

import jwt

from APP.accounts import access_control as ac
from APP import db

LOGIN_CODE_MINUTES = 10
MAX_LOGIN_CODE_ATTEMPTS = 5
_TICKET_TYPE = "login_ticket"
_TICKET_AUDIENCE = "citely-login-code"
_TICKET_KEY_LABEL = b"citely-login-ticket-key-v1"


def access_mode() -> str:
    mode = os.getenv("ACCESS_MODE", "review").strip().lower()
    return mode if mode in ("review", "open") else "review"


def login_code_required() -> bool:
    return os.getenv("LOGIN_EMAIL_CODE", "off").strip().lower() in ("1", "on", "true", "yes")


def trusted_browser_days() -> int:
    try:
        return max(1, int(os.getenv("TRUSTED_BROWSER_DAYS", "30")))
    except ValueError:
        return 30


# Until this date a sign-in body may still carry the trusted-browser credential from before it moved to an
# HttpOnly cookie (phase 4). After it, that copy is ignored and the user is asked for the emailed code.
LEGACY_TRUST_SUNSET = date(2027, 1, 31)


def today() -> date:
    return datetime.now(timezone.utc).date()


def legacy_trust_sunset() -> date:
    try:
        return date.fromisoformat(os.getenv("LEGACY_TRUST_SUNSET", "").strip())
    except ValueError:
        return LEGACY_TRUST_SUNSET


def legacy_trust_open() -> bool:
    return today() <= legacy_trust_sunset()


def pre_approved(email: str) -> bool:
    approved = {ac.canonical_email(e) for e in os.getenv("CITELY_APPROVED_EMAILS", "").split(",") if e.strip()}
    return ac.is_admin_email(email) or db.is_access_approved(email) or ac.canonical_email(email) in approved


def initial_status(email: str) -> str:
    """The status a brand-new account starts with."""
    return "approved" if access_mode() == "open" or pre_approved(email) else "pending"


def mask_email(email: str) -> str:
    """v••••@gmail.com: enough to recognise, not to read."""
    local, _, domain = email.partition("@")
    return (local[:1] + "••••" if local else "") + "@" + domain


# --------------------------------------------------------------------------- #
# Sign-in tickets: what the browser holds between "password right" and "code
# right". A ticket alone signs nobody in: it is signed with its own key,
# derived from JWT_SECRET_KEY, so it never verifies as a session token (and a
# session token never verifies as a ticket), whatever claims either carries.
# --------------------------------------------------------------------------- #

def _ticket_key() -> str:
    from APP.auth.service import _jwt_secret
    return hmac.new(_jwt_secret().encode("utf-8"), _TICKET_KEY_LABEL, hashlib.sha256).hexdigest()


def make_ticket(user_id: str, code_id: str) -> str:
    now = datetime.now(timezone.utc)
    claims = {"typ": _TICKET_TYPE, "aud": _TICKET_AUDIENCE, "sub": user_id, "cid": code_id, "iat": now,
              "exp": now + timedelta(minutes=LOGIN_CODE_MINUTES)}
    return jwt.encode(claims, _ticket_key(), algorithm="HS256")


def read_ticket(ticket: str) -> tuple[str, str] | None:
    try:
        claims = jwt.decode(ticket, _ticket_key(), algorithms=["HS256"], audience=_TICKET_AUDIENCE,
                            options={"require": ["typ", "aud", "sub", "cid", "iat", "exp"]})
    except jwt.PyJWTError:
        return None
    if claims["typ"] != _TICKET_TYPE or not isinstance(claims["sub"], str) or not isinstance(claims["cid"], str):
        return None
    return claims["sub"], claims["cid"]


# --------------------------------------------------------------------------- #
# Trusted browsers
# --------------------------------------------------------------------------- #

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def trust_browser(user_id: str, label: str | None) -> str:
    token = secrets.token_urlsafe(32)
    db.add_trusted_browser(user_id, _hash(token), (label or "").strip()[:120] or None, trusted_browser_days())
    return token


def browser_is_trusted(user_id: str, tokens: list[str]) -> bool:
    tokens = [t for t in tokens if isinstance(t, str) and 20 <= len(t) <= 200][:10]
    return db.use_trusted_browser(user_id, [_hash(t) for t in tokens])


def trusted_browser_token(user_id: str, tokens: list[str]) -> str | None:
    """Return the matching credential so legacy body tokens can be migrated
    into the HttpOnly cookie without returning them to JavaScript again."""
    for token in [t for t in tokens if isinstance(t, str) and 20 <= len(t) <= 200][:10]:
        if db.use_trusted_browser(user_id, [_hash(token)]):
            return token
    return None
