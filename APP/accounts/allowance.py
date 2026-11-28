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
LEGACY_QUESTION_POINTS = 100
MAX_UNANSWERED_REFUNDS = 5
SITE_DAILY_LIMITS = {"question": 1000, "upload": 10}


def pool_limits(feature: str) -> tuple[int, int] | None:
    from APP.accounts.usage import ACCOUNT_DAY_SHARE_PERCENT

    if feature == "question":
        from APP.ai import azure_cost

        if azure_cost.configured() is not None:
            return 4000, 800
    limit = SITE_DAILY_LIMITS.get(feature)
    return None if limit is None else (limit, max(1, limit * ACCOUNT_DAY_SHARE_PERCENT // 100))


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


def limits_for(workspace_id: str, feature: str, now: datetime | None = None, *, rates: bool = False, document_ids: tuple = ()) -> list:
    """The limits a new reservation of this feature must fit under, from the workspace's effective entitlements right now.
    `rates` adds, for a question, the plan's request caps (T3.2.5): questions in flight (`max_concurrent_ai`), questions in the last
    rolling hour, and questions per named document today. The gateway always requests these caps."""
    now = now or datetime.now(UTC)
    values, w = entitlements.effective(workspace_id), windows(now)
    # In an organization every member has their own daily and hourly windows (the plan's numbers are per member), so one member
    # cannot use up the group's day. A personal workspace has one person, so its limits are unchanged.
    each = db.workspace_kind(workspace_id) == "org"
    out = [db.LedgerLimit("credits_per_day", "credits", values["credits_per_day"], w["day_start"], per_member=each),
           db.LedgerLimit("credits_per_week", "credits", values["credits_per_week"], w["week_start"], per_member=each)]
    if feature == "upload":
        out.append(db.LedgerLimit("uploads_per_day", "units", values["uploads_per_day"], w["day_start"], "upload", per_member=each))
    if rates and feature == "question":
        out.append(db.LedgerLimit("concurrent", "concurrent", values["max_concurrent_ai"], now, "question"))
        out.append(db.LedgerLimit("questions_per_hour", "units", values["questions_per_hour"], now - timedelta(hours=1), "question",
                                  window_seconds=3600, per_member=each))
        if document_ids:
            # The entitlement does not name a window: per allowance day (docs/decisions.md, 2026-11-21, T3.2.5).
            out.append(db.LedgerLimit("questions_per_document", "units", values["questions_per_document"], w["day_start"], "question",
                                      documents=tuple(document_ids), per_member=each))
    return out


def _limit(values: dict, key: str):
    """A limit as the page shows it: the number, or None when it is the key's registry maximum (no limit, so no meter)."""
    return None if values[key] >= entitlements.KEYS[key].max else values[key]


def _percent(used: int, limit) -> int | None:
    return None if limit is None else max(0, min(100, 100 * used // limit if limit else 100))


def _utc(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot(workspace_id: str, now: datetime | None = None, *, user_id: str | None = None) -> dict:
    """What GET /workspace/allowance returns (docs/EPIC3-3.2-API.md): the workspace, its plan, the day and week question meters as
    whole percentages (rounded down, 0 to 100; None when the plan has no limit), what it holds against its limits, and storage in
    whole megabytes (rounded up). Read-only: derived from the ledger and entitlements on every call. Call inside the request's workspace binding."""
    now = now or datetime.now(UTC)
    summary = db.workspace_summary(workspace_id)
    if summary is None:
        raise LookupError("unknown workspace")
    values, w, held = entitlements.effective(workspace_id), windows(now), db.workspace_holdings(workspace_id)
    committed, reserved = db.storage_usage(workspace_id)

    is_org = summary["workspace"]["kind"] == "org"
    if is_org and user_id is None:
        raise ValueError("organization allowance requires a member id")

    def meters(*, member_id: str | None = None, seats: int = 1) -> dict:
        result = {}
        for period in ("day", "week"):
            limit = _limit(values, f"credits_per_{period}")
            capacity = None if limit is None else limit * seats
            used = db.ledger_balance(workspace_id, w[f"{period}_start"], user_id=member_id)["credits"]
            result[period] = {"used_percent": _percent(used, capacity), "resets_at": _utc(w[f"{period}_reset"])}
        return result

    storage_limit = _limit(values, "storage_mb")
    result = {
        **summary,
        "questions": meters(member_id=user_id if is_org else None),
        "documents": {"used": held["documents"], "limit": _limit(values, "uploads")},
        "pages": {"used": held["pages"], "limit": _limit(values, "pages_held")},
        "storage": {"used_mb": -(-(committed + reserved) // (1024 * 1024)), "limit_mb": storage_limit},
        "questions_per_document": {"limit": _limit(values, "questions_per_document")},
        "members": {"limit": _limit(values, "members")},
        "upgrade": {"payments": False, "interest_form": True},
    }
    if is_org:
        members = db.org_seats(workspace_id)["members"]
        result["scope"] = "member"
        result["organization"] = {"members": members, "questions": meters(seats=members)}
    return result
