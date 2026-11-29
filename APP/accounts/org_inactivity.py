"""Warn the owner of a quiet organization, and expire it once the warning's deadline has passed (O1, O2, O5).

No state of its own. The one owner of the state is the org_warning_outbox row together with workspaces.org_last_activity_at, and every move
goes through db.org_claim_warning, db.org_record_warning and db.org_expire_if_due, which are atomic and tested. This module only sends the
email and maps what the provider said to an outcome those functions know:

    accepted   the provider confirmed it took the message: the 24-hour clock starts now
    capped     our own email budget refused it: deferred, and it does not use up one of the five sends
    definitive the provider rejected it for good (or there is no verified owner address): the cycle ends, the admin is told
    (nothing)  anything unclear (timeout, 5xx, 429, missing configuration): not recorded; the claim's own backoff retries it,
               and a duplicate email is accepted as the price of never deleting on a guess
"""
from __future__ import annotations

import os
import time

import structlog
from azure.core.exceptions import HttpResponseError

from APP import db
from APP.accounts import demo_access
from APP.auth import email

log = structlog.get_logger(__name__)

# shortcut: every send waits for the provider (3 to 10 s), so one tick handles a few organizations and the rest follow on the next
# ticks; raise it only if the once-a-minute job can be moved off the request path
MAX_PER_TICK = 4
ADMIN_KIND = "organization inactivity"


def _page_url(org_id: str) -> str:
    return os.getenv("APP_PUBLIC_URL", "").rstrip("/") + f"/studio.html?org={org_id}"      # opens the organization; performs no action


def _warning_text(claim: dict) -> tuple[str, str]:
    name = claim["org_name"]
    subject = f"{name} will be deleted in 24 hours"
    plain = (
        f"Nobody has used {name} for 3 days. If you want to keep it, open it and choose Keep it. "
        f"You can also export everything first.\n\n{_page_url(claim['org_id'])}\n\n"
        f"You get this because you own {name}. Any activity by a member also keeps it."
    )
    return subject, plain


def _send(claim: dict) -> str | None:
    """The outcome to record, or None when it is unclear."""
    if not claim.get("recipient"):
        return "definitive"                       # no verified owner address: nobody can be warned, so the organization is never deleted on it
    subject, plain = _warning_text(claim)
    try:
        result = email.send_message(claim["recipient"], subject, plain, kind="org_inactivity_warning", wait=True,
                                    user_facing=True, budget="org-warning")
    except email.EmailCapped:
        return "capped"
    except HttpResponseError as error:
        status = getattr(error, "status_code", None)
        return "definitive" if status and 400 <= status < 500 and status not in (408, 429) else None
    except Exception:  # noqa: BLE001 — unclear on purpose: logged, retried by the claim's backoff, never recorded as a rejection
        log.warning("org_inactivity_send_unclear", org_id=claim["org_id"], exc_info=True)
        return None
    return "accepted" if (result or {}).get("status") == "Succeeded" else None


def _tell_admin(org_id: str, why: str) -> None:
    """The existing capped admin notice (hourly cap, recorded either way). The organization stays fully usable."""
    demo_access.notify_admin(ADMIN_KIND, org_id, lambda recipient, on_outcome: email.send_message(
        recipient, "An organization could not be warned about its inactivity",
        f"Organization {org_id}: {why}. It stays active and nothing was deleted.", kind="org inactivity (to admin)",
        wait=False, on_outcome=on_outcome, admin_notice=True))


def maintain(now: float | None = None) -> None:
    """The once-a-minute pass: expire what is due, warn what is quiet. Safe to run twice at once: every move is a locked, guarded write."""
    clock = (lambda: now) if now is not None else time.time
    for candidate in db.org_warning_candidates(clock(), MAX_PER_TICK):
        org_id = candidate["id"]
        if db.org_expire_if_due(org_id, clock()):
            continue                                                          # deleting is the existing close and purge path
        claim = db.org_claim_warning(org_id, clock())
        if claim is None:
            continue
        if claim.get("failed"):
            _tell_admin(org_id, "the warning email was not accepted after five sends")
            continue
        outcome = _send(claim)
        if outcome is not None and db.org_record_warning(org_id, claim["cycle"], claim["attempt"], outcome, clock()):
            _tell_admin(org_id, "the provider rejected the warning email" if claim.get("recipient") else "the owner has no verified email address")
