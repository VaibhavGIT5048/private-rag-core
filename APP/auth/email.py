"""Azure Communication Services Email client for OTP delivery."""

from __future__ import annotations

import os

from azure.communication.email import EmailClient

from APP.auth.email_templates import (
    OAUTH_ONLY_RESET_SUBJECT,
    OTP_SUBJECT,
    RESET_SUBJECT,
    build_reset_url,
    oauth_only_reset_plaintext,
    otp_html,
    otp_plaintext,
    reset_password_html,
    reset_password_plaintext,
)

# NOTE: the "From" display name recipients see (currently the bare
# "DoNotReply") is NOT settable per-message — ACS rejects the RFC 5322
# "Name <addr>" form on senderAddress with a 400 (verified). It's domain
# configuration on the sender username instead:
#   az communication email domain sender-username update \
#     --email-service-name <acs-email-resource> -g rag-api-rg \
#     --domain-name <domain> --sender-username DoNotReply \
#     --display-name "Citely"
# (or Portal: Email Communication Service -> Provision domains -> <domain>
#  -> MailFrom addresses -> edit Display name).
OTP_EXPIRY_MINUTES = 10

_client: EmailClient | None = None


def _get_client() -> EmailClient:
    global _client
    if _client is None:
        connection_string = os.getenv("ACS_PRIMARY_CONNECTION_STRING")
        if not connection_string:
            raise RuntimeError("ACS_PRIMARY_CONNECTION_STRING is not set")
        _client = EmailClient.from_connection_string(connection_string)
    return _client


def send_otp_email(to_address: str, code: str) -> None:
    sender_address = os.getenv("ACS_SENDER_ADDRESS")
    if not sender_address:
        raise RuntimeError("ACS_SENDER_ADDRESS is not set")

    message = {
        "senderAddress": sender_address,
        "recipients": {"to": [{"address": to_address}]},
        "content": {
            "subject": OTP_SUBJECT,
            "plainText": otp_plaintext(code, OTP_EXPIRY_MINUTES),
            "html": otp_html(code, OTP_EXPIRY_MINUTES),
        },
    }
    poller = _get_client().begin_send(message)
    poller.result()


def send_password_reset_email(to_address: str, token: str) -> None:
    sender_address = os.getenv("ACS_SENDER_ADDRESS")
    if not sender_address:
        raise RuntimeError("ACS_SENDER_ADDRESS is not set")

    reset_url = build_reset_url(to_address, token)
    message = {
        "senderAddress": sender_address,
        "recipients": {"to": [{"address": to_address}]},
        "content": {
            "subject": RESET_SUBJECT,
            "plainText": reset_password_plaintext(reset_url, OTP_EXPIRY_MINUTES),
            "html": reset_password_html(reset_url, OTP_EXPIRY_MINUTES),
        },
    }
    poller = _get_client().begin_send(message)
    poller.result()


def send_oauth_only_reset_notice(to_address: str) -> None:
    """Sent instead of send_password_reset_email when the account has no
    password to reset — no token is generated or issued for this path.
    """
    sender_address = os.getenv("ACS_SENDER_ADDRESS")
    if not sender_address:
        raise RuntimeError("ACS_SENDER_ADDRESS is not set")

    message = {
        "senderAddress": sender_address,
        "recipients": {"to": [{"address": to_address}]},
        "content": {
            "subject": OAUTH_ONLY_RESET_SUBJECT,
            "plainText": oauth_only_reset_plaintext(),
        },
    }
    poller = _get_client().begin_send(message)
    poller.result()
