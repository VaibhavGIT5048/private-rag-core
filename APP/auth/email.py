"""Azure Communication Services Email client for OTP delivery."""

from __future__ import annotations

import os
import queue
import threading
import time
from typing import Callable

import structlog
from azure.communication.email import EmailClient

from APP.ops import metrics
from APP.auth.email_templates import (
    CONTACT_EMAIL,
    OAUTH_ONLY_RESET_SUBJECT,
    RESET_SUBJECT,
    build_reset_url,
    oauth_only_reset_html,
    oauth_only_reset_plaintext,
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
CONFIRM_TIMEOUT_SECONDS = 180

logger = structlog.get_logger("rag_api.email")

# (sent, reason when not sent, the email service's message id)
Outcome = Callable[[bool, str | None, str | None], None]

_client: EmailClient | None = None


def _get_client() -> EmailClient:
    global _client
    if _client is None:
        connection_string = os.getenv("ACS_PRIMARY_CONNECTION_STRING")
        if not connection_string:
            raise RuntimeError("ACS_PRIMARY_CONNECTION_STRING is not set")
        _client = EmailClient.from_connection_string(connection_string)
    return _client


# --------------------------------------------------------------------------- #
# Caps. Counted in the shared limits store (APP/ops/throttle.py), so they hold
# across restarts and API processes. Read on each send, so a deploy can tune them.
#   per recipient: user-facing mail to one inbox (canonical address), in two
#                  separate budgets: anonymous mail, and sign-in codes
#   anonymous:     all mail that anonymous requests trigger, every recipient
#   admin notices: "new account" and "demo request" mail to the admin inbox
# Sign-in codes are user-facing but not anonymous (a correct password came
# first) and have their own budget, so no amount of anonymous mail to an
# address, or to everyone, can stop its owner signing in.
# Caps are checked, then taken: under heavy concurrency one may be passed by
# at most one send per request in flight, which is harmless for a cap.
# --------------------------------------------------------------------------- #

CAPPED_REASON = "Not sent: the hourly email cap was reached."


class EmailCapped(Exception):
    """A send refused by a cap. Raised only to callers that can tell the
    person (sign-in codes); anonymous and admin sends are skipped and recorded."""


def _cap(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _cap_rules(to_address: str, *, user_facing: bool, anonymous: bool, admin_notice: bool) -> list[tuple[str, tuple[str, ...], str]]:
    from APP.accounts.access_control import canonical_email
    rules = []
    if user_facing:
        from APP.ops.throttle import private
        inbox = private(canonical_email(to_address))
        budget = "anonymous" if anonymous else "code"
        rules.append((f"{_cap('EMAIL_PER_RECIPIENT_HOURLY', 6)} per hour", (f"mail-{budget}-to-hour", inbox), "per-recipient hourly cap"))
        rules.append((f"{_cap('EMAIL_PER_RECIPIENT_DAILY', 20)} per day", (f"mail-{budget}-to-day", inbox), "per-recipient daily cap"))
    if anonymous:
        rules.append((f"{_cap('EMAIL_ANONYMOUS_HOURLY', 300)} per hour", ("mail-anonymous",), "anonymous hourly cap"))
    if admin_notice:
        rules.append((f"{_cap('EMAIL_ADMIN_NOTICES_HOURLY', 60)} per hour", ("mail-admin-notice",), "admin notice hourly cap"))
    return rules


def _take_caps(to_address: str, kind: str, **scope) -> str | None:
    """Uses one of each applicable cap, or none: returns which cap is full,
    or None when the send may go. All or none in one atomic step
    (throttle.take_all), so sends arriving together can never pass a cap and a
    refused send uses nothing."""
    from APP.ops import throttle
    rules = _cap_rules(to_address, **scope)
    full = throttle.take_all([(rule, key) for rule, key, _label in rules])
    return None if full is None else rules[full][2]


def _record_suppressed(to_address: str, kind: str, why: str) -> None:
    from APP.ops import activity
    logger.warning("email_suppressed", kind=kind, reason=why)
    activity.record("email.suppressed", email=to_address, detail={"kind": kind, "reason": why})


# --------------------------------------------------------------------------- #
# Background sender, for mail triggered by anonymous requests. One thread per
# API process; the queue is bounded (EMAIL_QUEUE_MAX), and a message that does
# not fit is dropped and recorded. A queued message lives only in memory: one
# lost to a crash in the moment before it is sent is a code the person asks
# for again (codes expire in 10 minutes anyway), and nothing that holds a code
# or a reset link is ever written to disk.
# --------------------------------------------------------------------------- #

_queue: "queue.Queue[tuple[str, dict, str]]" = queue.Queue()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()


def _queue_max() -> int:
    return _cap("EMAIL_QUEUE_MAX", 1000)


def _ensure_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="email-sender", daemon=True)
            _worker.start()


def _work() -> None:
    while True:
        to_address, message, kind = _queue.get()
        try:
            poller = _get_client().begin_send(message)
            _confirm_in_background(poller, to_address, kind)
        except Exception as exc:  # noqa: BLE001 — a background thread has no caller: logged and recorded
            reason = f"{type(exc).__name__}: {exc}"[:300]
            logger.error("email_send_failed", kind=kind, error=reason)
            metrics.incr("email.failed", kind=kind)
            try:
                from APP.ops import activity
                activity.record("email.failed", email=to_address, detail={"kind": kind, "error": reason})
            except Exception:  # noqa: BLE001
                logger.exception("email_failure_record_failed", kind=kind)
        finally:
            _queue.task_done()


def drain(timeout: float = 10.0) -> None:
    """Waits until every queued message has been handed to the email service.
    Tests, and a clean shutdown."""
    deadline = time.monotonic() + timeout
    while _queue.unfinished_tasks and time.monotonic() < deadline:
        time.sleep(0.01)


def _message(to_address: str, subject: str, plain: str, html: str | None, reply_to: str | None) -> dict:
    sender_address = os.getenv("ACS_SENDER_ADDRESS")
    if not sender_address:
        raise RuntimeError("ACS_SENDER_ADDRESS is not set")
    content = {"subject": subject, "plainText": plain}
    if html:
        content["html"] = html
    message = {"senderAddress": sender_address, "recipients": {"to": [{"address": to_address}]}, "content": content}
    if reply_to:
        message["replyTo"] = [{"address": reply_to}]
    return message


def send_message(to_address: str, subject: str, plain: str, html: str | None = None, *, reply_to: str | None = CONTACT_EMAIL,
                 wait: bool = True, kind: str = "message", on_outcome: Outcome | None = None,
                 background: bool = False, user_facing: bool = False, anonymous: bool = False,
                 admin_notice: bool = False, refusal_raises: bool = False) -> dict | None:
    """Sends one email with both an HTML and a plain-text part (HTML-only mail
    scores worse with spam filters). Replies go to a monitored inbox rather
    than the no-reply sender.

    Missing configuration always raises here. Then the caps (above): a capped
    background or admin-notice send is skipped and recorded; any other capped
    send raises EmailCapped.

    background=True hands the message to the background sender and returns at
    once: for mail an anonymous request triggers, whose answer must not
    change with the email service. A refusal is then logged and recorded.

    Otherwise the send request is made here, so a message the email service
    refuses (sender, recipient, credentials) raises to the caller.
    wait=False skips waiting for the service to confirm the send (3-10 s),
    for codes someone is waiting on; that confirmation is then checked in the
    background and a failure is logged and shown in the admin activity feed.
    on_outcome(sent, reason, message_id) is then called with the result
    instead of the generic "email.failed" record (admin notifications record
    their own outcome, sent or failed).

    refusal_raises: a background send that is not accepted (queue full, a cap)
    raises EmailCapped too, for a caller that must undo what it prepared for
    this message (a sign-up code is withdrawn rather than left live unsent)."""
    message = _message(to_address, subject, plain, html, reply_to)
    client = _get_client()          # a missing connection string raises here, on the request
    if background and _queue.qsize() >= _queue_max():
        _record_suppressed(to_address, kind, "background queue full")      # before any cap is used
        if refusal_raises:
            raise EmailCapped("background queue full")
        return None
    full = _take_caps(to_address, kind, user_facing=user_facing, anonymous=anonymous, admin_notice=admin_notice)
    if full is not None:
        _record_suppressed(to_address, kind, full)
        if on_outcome is not None:
            _report(on_outcome, False, CAPPED_REASON, None, kind)
        if (background or admin_notice) and not refusal_raises:
            return None
        raise EmailCapped(full)
    if background:
        _ensure_worker()
        _queue.put((to_address, message, kind))
        return None
    poller = client.begin_send(message)
    if wait:
        return poller.result()
    _confirm_in_background(poller, to_address, kind, on_outcome)
    return None


def _confirm_in_background(poller, to_address: str, kind: str, on_outcome: Outcome | None = None) -> threading.Thread:
    """"Succeeded" from the email service means it accepted the message and
    handed it on; it does not say whether the recipient's provider put it in
    the inbox or in spam (that is in the service's delivery logs, matched by
    the message id logged here)."""
    def confirm() -> None:
        message_id = None
        try:
            result = poller.result(timeout=CONFIRM_TIMEOUT_SECONDS)
            message_id = (result or {}).get("id")
            status = (result or {}).get("status")
            if status != "Succeeded":
                error = (result or {}).get("error") or f"not confirmed within {CONFIRM_TIMEOUT_SECONDS} s"
                raise RuntimeError(f"status {status}: {error}")
        except Exception as exc:  # noqa: BLE001 — reported, not swallowed: logged and recorded
            reason = f"{type(exc).__name__}: {exc}"[:300]
            logger.error("email_send_failed", kind=kind, error=reason, message_id=message_id)
            metrics.incr("email.failed", kind=kind)
            if on_outcome is not None:
                _report(on_outcome, False, reason, message_id, kind)
            else:
                from APP.ops import activity
                activity.record("email.failed", email=to_address, detail={"kind": kind, "error": reason})
            return
        logger.info("email_sent", kind=kind, message_id=message_id)
        if on_outcome is not None:
            _report(on_outcome, True, None, message_id, kind)

    thread = threading.Thread(target=confirm, name=f"email-confirm-{kind}", daemon=True)
    thread.start()
    return thread


def _report(on_outcome: Outcome, sent: bool, reason: str | None, message_id: str | None, kind: str) -> None:
    try:
        on_outcome(sent, reason, message_id)
    except Exception:  # noqa: BLE001 — a background thread has no caller to raise to: logged
        logger.exception("email_outcome_record_failed", kind=kind)


def send_signup_link_email(to_address: str, url: str) -> None:
    """Anonymous: in the background, so sign-up answers the same whether or not a link went out. Raises
    EmailCapped when the message is not accepted, so the caller withdraws the link."""
    from APP.auth import email_templates as t
    send_message(to_address, t.SIGNUP_LINK_SUBJECT, t.signup_link_plaintext(url), t.signup_link_html(url),
                 kind="sign-up link", background=True, user_facing=True, anonymous=True, refusal_raises=True)


def send_signin_link_email(to_address: str, url: str) -> None:
    """To an account holder who just gave the right password: on the request, so a refused send is said to them."""
    from APP.auth import email_templates as t
    send_message(to_address, t.SIGNIN_LINK_SUBJECT, t.signin_link_plaintext(url), t.signin_link_html(url),
                 wait=False, kind="sign-in link", user_facing=True)


def send_password_reset_email(to_address: str, token: str, *, from_admin: bool = False) -> None:
    """Asked for anonymously: in the background, so the reset request answers
    the same for every address. Sent by the admin: on the request, so a
    refusal shows in the admin console."""
    reset_url = build_reset_url(to_address, token)
    if from_admin:
        send_message(to_address, RESET_SUBJECT, reset_password_plaintext(reset_url, OTP_EXPIRY_MINUTES),
                     reset_password_html(reset_url, OTP_EXPIRY_MINUTES), wait=False, kind="password reset (by admin)")
    else:
        send_message(to_address, RESET_SUBJECT, reset_password_plaintext(reset_url, OTP_EXPIRY_MINUTES),
                     reset_password_html(reset_url, OTP_EXPIRY_MINUTES), kind="password reset",
                     background=True, user_facing=True, anonymous=True)


def send_oauth_only_reset_notice(to_address: str) -> None:
    """Sent instead of send_password_reset_email when the account has no
    password to reset — no token is generated or issued for this path.
    """
    send_message(to_address, OAUTH_ONLY_RESET_SUBJECT, oauth_only_reset_plaintext(), oauth_only_reset_html(),
                 kind="oauth-only reset notice", background=True, user_facing=True, anonymous=True)


def send_login_code_email(to_address: str, code: str) -> None:
    from APP.auth import email_templates as t
    send_message(to_address, t.LOGIN_CODE_SUBJECT, t.login_code_plaintext(code, OTP_EXPIRY_MINUTES), t.login_code_html(code, OTP_EXPIRY_MINUTES),
                 wait=False, kind="sign-in code", user_facing=True)


def send_new_account_review_email(admin_address: str, email: str, method: str, review_url: str, *, test: bool = False,
                                  on_outcome: Outcome | None = None) -> None:
    """To the admin. Replies go to the Citely inbox like every other Citely
    email, never to the new account's address: an unknown (often temporary)
    address as Reply-To is a phishing signal to spam filters."""
    from APP.auth import email_templates as t
    send_message(admin_address, t.new_account_subject(test=test), t.new_account_plaintext(email=email, method=method, review_url=review_url, test=test),
                 t.new_account_html(email=email, method=method, review_url=review_url, test=test), wait=False,
                 kind="test notification (to admin)" if test else "new account (to admin)", on_outcome=on_outcome,
                 admin_notice=not test)


def send_account_approved_email(to_address: str) -> None:
    from APP.auth import email_templates as t
    send_message(to_address, t.ACCOUNT_APPROVED_SUBJECT, t.account_approved_plaintext(email=to_address), t.account_approved_html(email=to_address),
                 wait=False, kind="account approved")


def send_account_declined_email(to_address: str) -> None:
    from APP.auth import email_templates as t
    send_message(to_address, t.ACCOUNT_DECLINED_SUBJECT, t.account_declined_plaintext(email=to_address), t.account_declined_html(email=to_address),
                 wait=False, kind="account declined")
