"""Authentication: OAuth exchange, password/OTP handling, JWT issuance.

Re-exports the service surface so callers import from APP.auth rather than
reaching into submodules.
"""

from APP.auth.service import (
    JWT_ALGORITHM,
    JWT_EXPIRY_DAYS,
    OAuthError,
    SESSION_COOKIE,
    bearer_token,
    clear_session_cookie,
    session_token,
    set_session_cookie,
    create_access_token,
    decode_access_token,
    exchange_github_code,
    exchange_google_code,
    generate_otp_code,
    generate_reset_token,
    get_current_user,
    hash_otp_code,
    hash_password,
    hash_reset_token,
    verify_otp_code,
    verify_password,
)

__all__ = [
    "JWT_ALGORITHM",
    "JWT_EXPIRY_DAYS",
    "OAuthError",
    "SESSION_COOKIE",
    "bearer_token",
    "clear_session_cookie",
    "session_token",
    "set_session_cookie",
    "create_access_token",
    "decode_access_token",
    "exchange_github_code",
    "exchange_google_code",
    "generate_otp_code",
    "generate_reset_token",
    "get_current_user",
    "hash_otp_code",
    "hash_password",
    "hash_reset_token",
    "verify_otp_code",
    "verify_password",
]
