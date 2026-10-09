"""Azure Communication Services Email client for OTP delivery."""

from __future__ import annotations

import os

from azure.communication.email import EmailClient

from APP.auth.email_templates import (
    CONTACT_EMAIL,
    OAUTH_ONLY_RESET_SUBJECT,
    OTP_SUBJECT,
    RESET_SUBJECT,
    build_reset_url,
    oauth_only_reset_html,
    oauth_only_reset_plaintext,
    otp_html,
    otp_plaintext,
    reset_password_html,
    reset_password_plaintext,
)

# NOTE: the "From" display name recipients see ("Citely") is NOT settable per-message — ACS rejects the RFC 5322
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


def send_message(to_address: str, subject: str, plain: str, html: str | None = None, *, reply_to: str | None = CONTACT_EMAIL) -> dict:
    """Sends one email with both an HTML and a plain-text part (HTML-only mail
    scores worse with spam filters). Replies go to a monitored inbox rather
    than the no-reply sender."""
    sender_address = os.getenv("ACS_SENDER_ADDRESS")
    if not sender_address:
        raise RuntimeError("ACS_SENDER_ADDRESS is not set")
    content = {"subject": subject, "plainText": plain}
    if html:
        content["html"] = html
    message = {"senderAddress": sender_address, "recipients": {"to": [{"address": to_address}]}, "content": content}
    if reply_to:
        message["replyTo"] = [{"address": reply_to}]
    return _get_client().begin_send(message).result()


def send_otp_email(to_address: str, code: str) -> None:
    send_message(to_address, OTP_SUBJECT, otp_plaintext(code, OTP_EXPIRY_MINUTES), otp_html(code, OTP_EXPIRY_MINUTES))


def send_password_reset_email(to_address: str, token: str) -> None:
    reset_url = build_reset_url(to_address, token)
    send_message(to_address, RESET_SUBJECT, reset_password_plaintext(reset_url, OTP_EXPIRY_MINUTES),
                 reset_password_html(reset_url, OTP_EXPIRY_MINUTES))


def send_oauth_only_reset_notice(to_address: str) -> None:
    """Sent instead of send_password_reset_email when the account has no
    password to reset — no token is generated or issued for this path.
    """
    send_message(to_address, OAUTH_ONLY_RESET_SUBJECT, oauth_only_reset_plaintext(), oauth_only_reset_html())


def send_login_code_email(to_address: str, code: str) -> None:
    from APP.auth import email_templates as t
    send_message(to_address, t.LOGIN_CODE_SUBJECT, t.login_code_plaintext(code, OTP_EXPIRY_MINUTES), t.login_code_html(code, OTP_EXPIRY_MINUTES))


def send_new_account_review_email(admin_address: str, email: str, method: str, approve_url: str) -> None:
    from APP.auth import email_templates as t
    send_message(admin_address, t.new_account_subject(email), t.new_account_plaintext(email=email, method=method, approve_url=approve_url),
                 t.new_account_html(email=email, method=method, approve_url=approve_url), reply_to=email)


def send_account_approved_email(to_address: str) -> None:
    from APP.auth import email_templates as t
    send_message(to_address, t.ACCOUNT_APPROVED_SUBJECT, t.account_approved_plaintext(email=to_address), t.account_approved_html(email=to_address))


def send_account_declined_email(to_address: str) -> None:
    from APP.auth import email_templates as t
    send_message(to_address, t.ACCOUNT_DECLINED_SUBJECT, t.account_declined_plaintext(email=to_address), t.account_declined_html(email=to_address))
