"""Safety alerts (story 3.3, T3.3.5): one email to the admin when spend, sign-ups or one address's requests cross a line in a clock hour.

Four evaluators, each compared with a setting: the site's spend this hour (CITELY_ALERT_SPEND_HOUR_INR, default 40), one person's spend
this hour (CITELY_ALERT_USER_SPEND_HOUR_INR, 25), accounts created this hour (CITELY_ALERT_SIGNUPS_HOUR, 20) and one address's paid-call
attempts this hour (CITELY_ALERT_IP_CALLS_HOUR, 200). They run on the once-a-minute tick (`tick`, called by the request counter's
thread), a sign-up runs `after_signup`, and every paid call is counted in gateway.call (`count_ip_call`). The budget state's warning
and pause alerts come from APP/ai/budget.py and use `send` here.

One email per alert kind per hour: the claim is an `alert_marks` row (kind, hour) inserted with ON CONFLICT DO NOTHING; only the caller
whose insert lands sends. Mail goes through demo_access.notify_admin (the shared hourly cap, and an admin.notified record of the
outcome). A crash between the claim and the mail loses that hour's email; the next hour has a new bucket and alerts again if the figure
is still over its line. The address counter is a Redis INCR keyed by a keyed hash of the address and the hour, two-hour expiry: no raw
address is stored or logged. State design: docs/STATE-REGISTER-3.3.md section 3."""
from __future__ import annotations

import logging
import os
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from APP import db
from APP.ops import metrics, throttle

log = logging.getLogger("citely.alerts")
CLIENT: ContextVar[str | None] = ContextVar("citely_client", default=None)   # the keyed hash of the caller's address (throttle.private), set per request
IP_COUNT_EXPIRY_SECONDS = 2 * 3600
_DEFAULTS = {"CITELY_ALERT_SPEND_HOUR_INR": "40", "CITELY_ALERT_USER_SPEND_HOUR_INR": "25", "CITELY_ALERT_SIGNUPS_HOUR": "20",
             "CITELY_ALERT_IP_CALLS_HOUR": "200"}


def _positive(name: str, raw: str) -> Decimal:
    try:
        value = Decimal(raw)
        if not value.is_finite() or value <= 0:
            raise InvalidOperation
    except InvalidOperation:
        raise ValueError(f"{name} must be a positive number") from None
    return value


def _line(name: str) -> Decimal:
    return _positive(name, os.getenv(name, "").strip() or _DEFAULTS[name])


def _hour(now: datetime) -> datetime:
    return now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _bucket(now: datetime) -> str:
    return f"{_hour(now):%Y-%m-%dT%H}"


def send(kind: str, facts: list[tuple[str, str]]) -> None:
    """The alert email for `kind` (a key of email_templates.SAFETY_ALERT_SUBJECTS), through the admin-notice path. A refused or
    unaddressed send is recorded as an admin.notified failure by notify_admin; it is never raised into the caller."""
    from APP.accounts import demo_access
    from APP.auth import email as mail
    from APP.auth import email_templates as t
    link = demo_access.admin_console_link("safety")
    demo_access.notify_admin(demo_access.SAFETY_ALERT, None, lambda recipient, on_outcome: mail.send_message(
        recipient, t.SAFETY_ALERT_SUBJECTS[kind], t.safety_alert_plaintext(kind, facts, admin_url=link),
        t.safety_alert_html(kind, facts, admin_url=link), wait=False, kind="safety alert (to admin)", on_outcome=on_outcome, admin_notice=True))


def _claim_and_send(kind: str, bucket: str, facts: list[tuple[str, str]]) -> bool:
    if not db.alert_mark(kind, bucket):
        return False
    send(kind, facts)
    return True


def _inr_per_usd() -> Decimal | None:
    raw = os.getenv("CITELY_AZURE_PILOT_INR_PER_USD", "").strip()
    if not raw:
        if os.getenv("CITELY_AZURE_PILOT_START", "").strip():
            log.warning("spend alerts skipped: CITELY_AZURE_PILOT_INR_PER_USD (the exchange rate) is not set")
        return None
    return _positive("CITELY_AZURE_PILOT_INR_PER_USD", raw)


def _inr(micro_usd: int, rate: Decimal) -> Decimal:
    return Decimal(micro_usd) / Decimal(1_000_000) * rate


def check_site_spend(now: datetime) -> bool:
    """Alerts (once per clock hour) when the site's spend this hour reached CITELY_ALERT_SPEND_HOUR_INR. True when this call sent it."""
    rate = _inr_per_usd()
    if rate is None:
        return False
    start = _hour(now)
    total, _ = db.spend_since(start, start + timedelta(hours=1))
    spent, line = _inr(total, rate), _line("CITELY_ALERT_SPEND_HOUR_INR")
    return spent >= line and _claim_and_send("spend_spike", _bucket(now), [("Spent this hour", f"{spent:.2f} INR"), ("Alert line", f"{line} INR")])


def check_user_spend(now: datetime) -> bool:
    """Alerts when one person's spend this hour reached CITELY_ALERT_USER_SPEND_HOUR_INR; the email names the person who spent most."""
    rate = _inr_per_usd()
    if rate is None:
        return False
    start = _hour(now)
    _, top = db.spend_since(start, start + timedelta(hours=1))
    if top is None:
        return False
    spent, line = _inr(top["micro_usd"], rate), _line("CITELY_ALERT_USER_SPEND_HOUR_INR")
    return spent >= line and _claim_and_send("user_spend_spike", _bucket(now),
                                             [("Person", top["email"]), ("Spent this hour", f"{spent:.2f} INR"), ("Alert line", f"{line} INR")])


def check_signups(now: datetime) -> bool:
    """Alerts when CITELY_ALERT_SIGNUPS_HOUR accounts or more were created this clock hour."""
    made, line = db.signups_since(_hour(now).isoformat()), _line("CITELY_ALERT_SIGNUPS_HOUR")
    return made >= line and _claim_and_send("signup_spike", _bucket(now), [("Accounts created this hour", str(made)), ("Alert line", f"{line}")])


def count_ip_call() -> None:
    """Counts one paid-call attempt from the caller's address (CLIENT; none for background work) and alerts, once, when the hour's
    count reaches CITELY_ALERT_IP_CALLS_HOUR. Called at the top of gateway.call, so a refused attempt counts too. The store is a
    keyed hash and an hour, INCR and decide on the returned value; a failure is logged and counted, never raised into the paid call."""
    who = CLIENT.get()
    if who is None:
        return
    try:
        now = datetime.now(timezone.utc)
        attempts, line = throttle.count("ipcalls", f"{who}:{_bucket(now)}", IP_COUNT_EXPIRY_SECONDS), _line("CITELY_ALERT_IP_CALLS_HOUR")
        if attempts == int(line):
            _claim_and_send("ip_calls", _bucket(now), [("Paid-call attempts from one address this hour", str(attempts)), ("Alert line", f"{line}")])
    except Exception:  # noqa: BLE001 — an alert must never fail the paid call; logged and counted
        _failed("ip_counter")


def _failed(where: str) -> None:
    log.error("safety evaluation failed (where=%s)", where, exc_info=True)
    metrics.incr("safety.evaluate_failed", where=where)


def after_signup() -> None:
    """Called when an account was created: the sign-up alert's own check (the tick finds the same spike if this fails)."""
    try:
        check_signups(datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001 — never into the sign-up; logged and counted
        _failed("signups")


def tick(now: datetime | None = None) -> None:
    """The once-a-minute evaluation: the budget state and the three hourly alerts. One failing never stops the others."""
    from APP.ai import budget
    now = now or datetime.now(timezone.utc)
    from APP.accounts import org_exports, org_inactivity, org_logos, orgs
    for where, evaluate in (("budget", lambda: budget.evaluate(now)), ("site_spend", lambda: check_site_spend(now)),
                            ("user_spend", lambda: check_user_spend(now)), ("signups", lambda: check_signups(now)),
                            ("org_exports", org_exports.maintain), ("org_inactivity", org_inactivity.maintain), ("org_purge", orgs.purge_due), ("org_logos", org_logos.maintain)):
        try:
            evaluate()
        except Exception:  # noqa: BLE001 — see _failed
            _failed(where)
