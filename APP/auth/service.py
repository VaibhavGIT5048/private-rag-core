"""Auth: GitHub/Google OAuth exchange, password hashing, OTP, JWT issuance
and verification. `get_current_user` replaces the old shared-secret check
everywhere — mandatory login supersedes it, so there's no dual mode.

Env vars expected at runtime (plain names, not the _PROD/_DEV suffixed
variants used in local notes for convenience — each deployment's Container
App secrets supply whichever pair is right for that environment):
  GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
  JWT_SECRET_KEY  (generate with: python -c "import secrets; print(secrets.token_urlsafe(32))")
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from APP import db

JWT_ALGORITHM = "HS256"
JWT_EXPIRY_DAYS = 7

GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_EMAILS_URL = "https://api.github.com/user/emails"

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"


class OAuthError(Exception):
    """Raised when a provider's token/userinfo exchange fails or returns no verified email."""


def _jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET_KEY")
    if not secret:
        raise RuntimeError("JWT_SECRET_KEY is not set")
    return secret


# --------------------------------------------------------------------------- #
# GitHub / Google OAuth exchange
# --------------------------------------------------------------------------- #

def exchange_github_code(code: str) -> dict:
    """Exchanges an OAuth code for the GitHub user's id + verified primary email.

    The client secret never leaves this function — it's read from the
    environment and sent directly to GitHub, not passed through from the caller.
    """
    client_id = os.getenv("GITHUB_CLIENT_ID")
    client_secret = os.getenv("GITHUB_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("GITHUB_CLIENT_ID/GITHUB_CLIENT_SECRET are not set")

    with httpx.Client(timeout=10.0) as client:
        token_resp = client.post(
            GITHUB_TOKEN_URL,
            headers={"Accept": "application/json"},
            data={"client_id": client_id, "client_secret": client_secret, "code": code},
        )
        token_resp.raise_for_status()
        access_token = token_resp.json().get("access_token")
        if not access_token:
            raise OAuthError("GitHub did not return an access token")

        auth_headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"}
        user_resp = client.get(GITHUB_USER_URL, headers=auth_headers)
        user_resp.raise_for_status()
        user = user_resp.json()

        # GitHub's /user.email is null unless the user made it public — fall
        # back to /user/emails (requires the user:email scope) for the
        # verified primary address.
        email = user.get("email")
        if not email:
            emails_resp = client.get(GITHUB_EMAILS_URL, headers=auth_headers)
            emails_resp.raise_for_status()
            for entry in emails_resp.json():
                if entry.get("primary") and entry.get("verified"):
                    email = entry.get("email")
                    break

    if not email:
        raise OAuthError("GitHub account has no verified email available")

    return {"provider_user_id": str(user["id"]), "email": email, "name": user.get("name") or user.get("login")}


def exchange_google_code(code: str, redirect_uri: str) -> dict:
    """Exchanges an OAuth code for the Google user's id + verified email."""
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET are not set")

    with httpx.Client(timeout=10.0) as client:
        token_resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        token_resp.raise_for_status()
        access_token = token_resp.json().get("access_token")
        if not access_token:
            raise OAuthError("Google did not return an access token")

        userinfo_resp = client.get(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
        userinfo_resp.raise_for_status()
        userinfo = userinfo_resp.json()

    if not userinfo.get("email") or not userinfo.get("email_verified"):
        raise OAuthError("Google account has no verified email")

    return {"provider_user_id": userinfo["sub"], "email": userinfo["email"], "name": userinfo.get("name")}


# --------------------------------------------------------------------------- #
# Password hashing
# --------------------------------------------------------------------------- #

# bcrypt reads at most 72 bytes of a password. bcrypt 4 dropped the rest
# silently; bcrypt 5 refuses longer input with an error (a 500 on sign-up,
# reset and login). Citely allows up to 128 characters, so the first 72 bytes
# are taken explicitly: the same result bcrypt 4 gave, so every stored hash
# still verifies, whichever bcrypt version is installed.
_BCRYPT_MAX_BYTES = 72


def _bcrypt_input(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_bcrypt_input(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(_bcrypt_input(password), password_hash.encode("utf-8"))


# --------------------------------------------------------------------------- #
# OTP — 6-digit codes, hashed at rest, never stored or logged in plaintext
# --------------------------------------------------------------------------- #

def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def verify_otp_code(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_otp_code(code), code_hash)


# --------------------------------------------------------------------------- #
# Password reset tokens — a link-click credential, not a typed code, so a
# separate generator from the OTP one above: longer, URL-safe, and delivered
# only inside an emailed link.
# --------------------------------------------------------------------------- #

def generate_reset_token() -> str:
    return secrets.token_urlsafe(32)


def hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# JWT
# --------------------------------------------------------------------------- #

# Every session token says what it is. The decoder accepts nothing else, so a
# token minted for another purpose (the sign-in ticket, or anything added
# later) can never pass as a session, even if it were signed with this key.
SESSION_TOKEN_TYPE = "session"
_SESSION_CLAIMS = ("sub", "typ", "tv", "iat", "exp")


def create_access_token(user_id: str, token_version: int = 0) -> str:
    """`tv` records the account's token_version at issuance. A password reset
    increments the stored value, so every token issued before that reset
    stops matching and get_current_user rejects it — real session
    invalidation despite JWTs being otherwise stateless.
    """
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "typ": SESSION_TOKEN_TYPE, "tv": token_version, "jti": secrets.token_urlsafe(16), "iat": now,
               "exp": now + timedelta(days=JWT_EXPIRY_DAYS)}
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """The verified payload of a session token. Raises a jwt exception for
    anything that is not one: a bad signature, an expired token, a missing
    claim, or a token of another type (such as a sign-in ticket)."""
    payload = jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALGORITHM], options={"require": list(_SESSION_CLAIMS)})
    if payload["typ"] != SESSION_TOKEN_TYPE:
        raise jwt.InvalidTokenError("not a session token")
    if not isinstance(payload["sub"], str) or type(payload["tv"]) is not int:
        raise jwt.InvalidTokenError("malformed session token")
    return payload


SESSION_COOKIE = "citely_session"
# The admin console's own session: set when a sign-in comes from the console (X-Citely-Client: admin), sent by
# the browser only to /admin/*, and the only session /admin/* accepts. The workspace's cookie never opens the
# console and the console's never opens the workspace, so the two never replace or end each other.
ADMIN_SESSION_COOKIE = "citely_admin_session"
ADMIN_PATH = "/admin"
TRUSTED_BROWSER_COOKIE = "citely_trusted_browser"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


def bearer_token(headers) -> str | None:
    """The token in an `Authorization: Bearer` header, or None (absent, another scheme, or empty)."""
    scheme, _, value = headers.get("authorization", "").partition(" ")
    return value.strip() or None if scheme.lower() == "bearer" else None


def _admin_path(path: str | None) -> bool:
    return bool(path) and (path == ADMIN_PATH or path.startswith(ADMIN_PATH + "/"))


def _admin_route(request: Request) -> bool:
    return _admin_path(request.scope.get("path"))   # also read by the rate-limit key, which may see a bare request


def _console_session(request: Request) -> bool:
    """Whether this request's session cookie is the console's: an /admin route, or a sign-in from the console."""
    return _admin_route(request) or request.headers.get("x-citely-client", "").strip().lower() == "admin"


def session_token(request: Request) -> str | None:
    """The caller's session token: the Bearer header, else the cookie this route accepts (the console's on
    /admin/*, the workspace's everywhere else). The header wins."""
    cookie = ADMIN_SESSION_COOKIE if _admin_route(request) else SESSION_COOKIE
    return bearer_token(request.headers) or request.cookies.get(cookie) or None


def _cookie_secure(request: Request) -> bool:
    """Secure unless this is plain http to the developer's own machine, or SESSION_COOKIE_SECURE says otherwise."""
    setting = os.getenv("SESSION_COOKIE_SECURE", "").strip().lower()
    if setting in ("1", "true", "yes"):
        return True
    if setting in ("0", "false", "no"):
        return False
    return not (request.url.scheme == "http" and request.url.hostname in _LOCAL_HOSTS)


def _session_cookie_for(request: Request) -> tuple[str, str]:
    return (ADMIN_SESSION_COOKIE, ADMIN_PATH) if _console_session(request) else (SESSION_COOKIE, "/")


def set_session_cookie(response, request: Request, token: str) -> None:
    """Host-only (no Domain), so dev and prod never share it; the console's or the workspace's (see ADMIN_SESSION_COOKIE)."""
    name, path = _session_cookie_for(request)
    response.set_cookie(name, token, max_age=JWT_EXPIRY_DAYS * 86400, path=path, httponly=True,
                        secure=_cookie_secure(request), samesite="lax")


def clear_session_cookie(response, request: Request) -> None:
    name, path = _session_cookie_for(request)
    response.delete_cookie(name, path=path, httponly=True, secure=_cookie_secure(request), samesite="lax")


def set_trusted_browser_cookie(response, request: Request, token: str, days: int) -> None:
    """Keep the trusted-device credential out of JavaScript-readable storage."""
    response.set_cookie(TRUSTED_BROWSER_COOKIE, token, max_age=days * 86400, path="/auth", httponly=True,
                        secure=_cookie_secure(request), samesite="lax")


def clear_trusted_browser_cookie(response, request: Request) -> None:
    response.delete_cookie(TRUSTED_BROWSER_COOKIE, path="/auth", httponly=True,
                           secure=_cookie_secure(request), samesite="lax")


def session_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def revoke_session(token: str, user_id: str) -> None:
    payload = decode_access_token(token)
    expires_at = datetime.fromtimestamp(payload["exp"], timezone.utc).isoformat()
    db.revoke_session(user_id, session_digest(token), expires_at)


# auto_error=False so a missing/!Bearer header falls through to the explicit
# 401 below rather than FastAPI's generic 403 — keeps the response identical
# to the hand-rolled Header() version this replaced, while still declaring a
# real securityScheme so /docs renders a single "Authorize" button instead of
# a raw header field on every endpoint.
_bearer_scheme = HTTPBearer(auto_error=False)


# Paths a signed-in account may reach before it is approved (or after it is
# declined): enough to see its own status, nothing that touches documents.
# Not /me/presence: only an approved account can be in the workspace, so a
# pending, declined or suspended one never reports presence.
ACCOUNT_OPEN_PATHS = frozenset({"/me", "/me/usage", "/me/sign-out-everywhere", "/auth/logout", "/admin/session/logout",
                                "/auth/accept-privacy-policy", "/auth/session",
                                "/me/invitations", "/invitations/accept", "/invitations/decline"})

# The one route a suspended account may reach: ending its own session. Without it the session is never
# revoked on the server, and comes back to life if the account is reinstated.
SUSPENDED_OPEN_PATHS = frozenset({"/auth/logout", "/admin/session/logout"})

# Bump this to re-prompt every signed-in user for consent, even ones who
# already accepted an older version: the gate below compares against this
# exact string, not just "accepted at all".
PRIVACY_POLICY_VERSION = os.getenv("PRIVACY_POLICY_VERSION", "1.4")
PRIVACY_DETAIL = "Please read and accept the privacy policy to continue."

SUSPENDED_DETAIL = "This account is suspended. If you think this is a mistake, contact hello@citelyapp.tech."
STATUS_DETAILS = {
    "pending": "Your account is under review. We'll email you when it's approved.",
    "declined": "Your account wasn't approved this time.",
}


def account_block(user, path: str | None = None) -> HTTPException | None:
    """Why this account may not proceed, or None. A suspended account is
    stopped everywhere except signing itself out; a pending or declined one only outside its own
    account endpoints."""
    state = user["status"] if "status" in user.keys() else "approved"
    if state == "suspended" and path not in SUSPENDED_OPEN_PATHS:
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=SUSPENDED_DETAIL,
                             headers={"X-Citely-Account": "suspended"})
    if state in STATUS_DETAILS and path not in ACCOUNT_OPEN_PATHS:
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=STATUS_DETAILS[state],
                             headers={"X-Citely-Account": state})
    # The workspace needs the current policy accepted; the admin console is the operator's, not a user's workspace.
    if (user["privacy_policy_version"] != PRIVACY_POLICY_VERSION and path not in ACCOUNT_OPEN_PATHS
            and not _admin_path(path)):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=PRIVACY_DETAIL,
                             headers={"X-Citely-Account": "privacy"})
    return None


def refuse_suspended(user) -> None:
    """Sign-in step: a suspended account is given no token."""
    if (user["status"] if "status" in user.keys() else "approved") == "suspended":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=SUSPENDED_DETAIL,
                            headers={"X-Citely-Account": "suspended"})


async def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme)):
    """FastAPI dependency replacing the old require_api_key check everywhere.

    Every route that used to depend on require_api_key now depends on this
    instead — mandatory login supersedes the shared-secret deterrent.

    The database read runs in the threadpool (a coroutine would freeze every other request while it read
    the user row). The coroutine itself then binds the verified user as this request's tenant for
    PostgreSQL row-level security: set here, in the request's own task, the endpoint's threadpool call
    inherits it.
    """
    user = await run_in_threadpool(_authenticate, request, credentials)
    db.bind_tenant(user["id"])
    return user


def _authenticate(request: Request, credentials: HTTPAuthorizationCredentials | None):
    token = session_token(request)
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or malformed Authorization header")
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    if db.session_is_revoked(session_digest(token)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has been signed out")

    user = db.get_user_by_id(payload["sub"])
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    # Rejects every token issued before the account's latest password reset or
    # "sign out everywhere". decode_access_token guarantees `tv` is present.
    if payload["tv"] != user["token_version"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session no longer valid — please sign in again")

    blocked = account_block(user, request.url.path)
    if blocked is not None:
        raise blocked
    # No "last seen" here: presence comes only from the workspace's own
    # signals (POST /me/presence), not from any authenticated request.
    return user
