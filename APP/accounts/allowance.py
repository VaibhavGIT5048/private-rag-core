"""The allowance a workspace may spend right now (Epic 03, story 3.2, T3.2.3; docs/EPIC3-3.2-PLAN.md section 9).

Questions are metered in credit points (100 = one average question) over a DAY window and a WEEK window; uploads have an optional
per-day count. This module turns a workspace's entitlements into the limits `db.ledger_reserve` checks, and computes the windows
in ONE timezone (QUOTA_TIMEZONE, as the old counter did) so no meter runs on another clock. It reads entitlements on every call
(nothing is cached), so a plan change or an override applies to the very next request."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from APP import db
from APP.accounts import entitlements

UTC = timezone.utc


def zone() -> ZoneInfo:
    """The one timezone every allowance window (and the time a refusal names) is computed in."""
    try:
        return ZoneInfo(os.getenv("QUOTA_TIMEZONE", "Asia/Kolkata"))
    except Exception:  # noqa: BLE001 — an unknown zone name falls back to UTC, as usage.today() does
        return ZoneInfo("UTC")


def windows(now: datetime | None = None) -> dict:
    """Start and reset instants (UTC, timezone-aware) of the current day and week: a day runs from local midnight to the next local
    midnight, a week from Monday local midnight to the next Monday. The boundary instant belongs to the new window."""
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    tz = zone()
    local = now.astimezone(tz)
    day = local.date()
    monday = day - timedelta(days=day.weekday())

    def midnight(d) -> datetime:                       # local midnight of a calendar date, as a UTC instant (daylight saving safe)
        return datetime(d.year, d.month, d.day, tzinfo=tz).astimezone(UTC)

    return {"day_start": midnight(day), "day_reset": midnight(day + timedelta(days=1)),
            "week_start": midnight(monday), "week_reset": midnight(monday + timedelta(days=7))}


def limits_for(workspace_id: str, feature: str, now: datetime | None = None) -> list:
    """The limits a new reservation of this feature must fit under, from the workspace's effective entitlements right now."""
    values, w = entitlements.effective(workspace_id), windows(now)
    out = [db.LedgerLimit("credits_per_day", "credits", values["credits_per_day"], w["day_start"]),
           db.LedgerLimit("credits_per_week", "credits", values["credits_per_week"], w["week_start"])]
    if feature == "upload":
        out.append(db.LedgerLimit("uploads_per_day", "units", values["uploads_per_day"], w["day_start"], "upload"))
    return out
