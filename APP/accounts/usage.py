"""Demo usage limits: how many documents and questions an account gets, and
how many the whole app serves per day.

Everything is counted on the server before any cost is incurred (parsing,
embedding, the chat model), so the limits hold however the API is called.
The admin (CITELY_ADMIN_EMAILS) is never limited.

Settings (environment):
  QUOTA_ENABLED           "true" to apply the limits (default off)
  QUOTA_UPLOADS           documents per account, in total        (3)
  QUOTA_QUESTIONS         questions per account, in total        (5)
  QUOTA_DAILY_UPLOADS     documents across everyone, per day     (3)
  QUOTA_DAILY_QUESTIONS   questions across everyone, per day     (10)
  QUOTA_MAX_UPLOAD_MB     largest file a limited account may send (10)
  QUOTA_MAX_PAGES         most pages/slides/sheets per document   (30)
  QUOTA_TIMEZONE          when "a day" starts                     (Asia/Kolkata)

These are defaults. Once the admin saves limits in the admin console they
are kept in the database (app_settings "limits") and take precedence,
including whether an account's limit is a total ("total") or resets every
day ("daily").
"""

from __future__ import annotations

import io
import os
import contextvars
import math
import re
import threading
import time
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

import structlog

from APP import db
from APP.accounts.access_control import is_admin_email
from APP.ops import metrics

logger = structlog.get_logger("rag_api.usage")

UPLOAD, QUESTION = "upload", "question"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


PERIODS = ("total", "daily")
SETTING_KEY = "limits"
# Saved settings, per database file, re-read every few seconds.
_saved: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def defaults() -> dict:
    """The limits from the environment, used until the admin saves others."""
    return {
        "enabled": os.getenv("QUOTA_ENABLED", "false").strip().lower() in ("1", "true", "yes"),
        "uploads": _int("QUOTA_UPLOADS", 3),
        "questions": _int("QUOTA_QUESTIONS", 5),
        "period": "total",
        "daily_uploads": _int("QUOTA_DAILY_UPLOADS", 3),
        "daily_questions": _int("QUOTA_DAILY_QUESTIONS", 10),
        "max_upload_mb": _int("QUOTA_MAX_UPLOAD_MB", 10),
        "max_pages": _int("QUOTA_MAX_PAGES", 30),
        "storage_mb": None,  # None preserves the original-file storage default.
    }


def _saved_settings() -> dict:
    key = str(db.DB_PATH)
    with _cache_lock:
        hit = _saved.get(key)
        if hit and time.monotonic() - hit[0] < 5:
            return hit[1]
    saved = db.get_setting(SETTING_KEY) or {}
    with _cache_lock:
        _saved[key] = (time.monotonic(), saved)
    return saved


def settings() -> dict:
    """The limits in force: saved ones over the defaults. Saved settings are
    re-read every few seconds (and right after a save), so a change applies
    without a restart."""
    return {**defaults(), **_saved_settings()}


def save_settings(values: dict) -> dict:
    db.set_setting(SETTING_KEY, values)
    with _cache_lock:
        _saved.pop(str(db.DB_PATH), None)
    return settings()


def enabled() -> bool:
    return bool(settings()["enabled"])


def period() -> str:
    """"total": an account's uploads/questions are for good; "daily": they reset each day."""
    return settings()["period"] if settings()["period"] in PERIODS else "total"


def limits() -> dict:
    s = settings()
    return {
        UPLOAD: {"account": int(s["uploads"]), "daily": int(s["daily_uploads"])},
        QUESTION: {"account": int(s["questions"]), "daily": int(s["daily_questions"])},
    }


def max_upload_bytes() -> int:
    return int(settings()["max_upload_mb"]) * 1024 * 1024


def storage_limit_bytes() -> int:
    """Retained-source cap per account, independent of daily usage quotas."""
    from APP.rag import originals
    value = settings().get("storage_mb")
    return originals.ORIGINALS_MAX_BYTES_PER_OWNER if value is None else int(value) * 1024 * 1024


def storage_snapshot(user) -> dict:
    from APP.rag import originals
    used, reserved = db.storage_usage(user["id"])
    cap = storage_limit_bytes()
    return {"used_bytes": used, "reserved_bytes": reserved, "limit_bytes": cap,
            "remaining_bytes": max(0, cap - used - reserved), "enabled": originals.ORIGINALS_ENABLED}


def max_pages() -> int:
    return int(settings()["max_pages"])


def today() -> str:
    try:
        zone = ZoneInfo(os.getenv("QUOTA_TIMEZONE", "Asia/Kolkata"))
    except Exception:  # noqa: BLE001 — unknown zone name: fall back to UTC
        zone = ZoneInfo("UTC")
    return datetime.now(zone).date().isoformat()


def _email(user) -> str | None:
    try:
        return user["email"]
    except (KeyError, IndexError, TypeError):
        return None


def is_limited(user) -> bool:
    return enabled() and not is_admin_email(_email(user))


MESSAGES = {
    (UPLOAD, "account_daily"): "You've used today's {limit} document uploads. They reset tomorrow.",
    (QUESTION, "account_daily"): "You've used today's {limit} questions. They reset tomorrow.",
    (UPLOAD, "account"): "You've used all {limit} document uploads in this demo. Thank you for trying Citely!",
    (UPLOAD, "daily"): "The live demo has reached today's upload limit. Please try again tomorrow, or explore the guided demo.",
    (UPLOAD, "share"): "You've used your share of today's live demo uploads, so everyone gets a turn. Please try again tomorrow.",
    (QUESTION, "share"): "You've used your share of today's live demo questions, so everyone gets a turn. Please try again tomorrow.",
    (QUESTION, "account"): "You've used all {limit} questions in this demo. Thank you for trying Citely!",
    (QUESTION, "daily"): "The live demo has reached today's question limit. Please try again tomorrow, or explore the guided demo.",
}


def message(kind: str, scope: str) -> str:
    key = "account_daily" if scope == "account" and period() == "daily" else scope
    limit = day_share(kind) if scope == "share" else limits()[kind][scope]
    return MESSAGES[(kind, key)].format(limit=limit)


# One account may use at most this share of a day's shared budget (at least one use).
ACCOUNT_DAY_SHARE_PERCENT = _int("ACCOUNT_DAY_SHARE_PERCENT", 50)
# A warning event the monitoring alerts on, once when a day's budget passes this share.
BUDGET_WARNING_PERCENT = 80


# A pool smaller than this is not split: it is too small to share (with 3 uploads a day, half is one),
# and each account's own limit already bounds what it can take.
MIN_DAILY_TO_SHARE = 20


def day_share(kind: str) -> int | None:
    """The most one account may use of today's shared budget, or None when the budget is too small to split."""
    daily = limits()[kind]["daily"]
    return None if daily < MIN_DAILY_TO_SHARE else max(1, daily * ACCOUNT_DAY_SHARE_PERCENT // 100)


def reserve(user, kind: str) -> str | None:
    """Counts one use for a limited account and returns the day it was
    counted against (needed to give it back); None if not limited. Raises
    db.UsageLimitReached when a limit is reached."""
    if not is_limited(user):
        return None
    day = today()
    lim = limits()[kind]
    used_today = db.reserve_usage(user["id"], kind, per_account=lim["account"], daily=lim["daily"], day=day,
                                  account_resets_daily=period() == "daily", account_day_share=day_share(kind))
    if used_today == math.ceil(lim["daily"] * BUDGET_WARNING_PERCENT / 100):
        logger.warning("daily_budget_warning", kind=kind, used=used_today, limit=lim["daily"], percent=BUDGET_WARNING_PERCENT)
        metrics.incr("budget.warning", kind=kind)
    return day


# A use is reserved up front and given back when the work fails, but not once paid work has
# started: a failure after the first OCR or model call still cost money, and "fail it after the
# paid call" must not be a way to use the service for free. Code that is about to make the first
# paid call says so with paid(); the request's reservation carries the marker in a context
# variable, so the service needs no extra parameters.
_work = contextvars.ContextVar("citely_paid_work", default=None)


def track() -> dict:
    """Starts watching one reserved use. Call in the thread or task that will do the work."""
    box = {"paid": False}
    _work.set(box)
    return box


def paid() -> None:
    """The work is about to make a paid call: from here a failure no longer gives the use back."""
    box = _work.get()
    if box is not None:
        box["paid"] = True


def release(user, kind: str, day: str | None, box: dict | None = None) -> None:
    """Gives back a reserved use, unless `box` says paid work had started."""
    if day is not None and not (box and box["paid"]):
        db.release_usage(user["id"], kind, day=day)


def snapshot(user) -> dict:
    """What the workspace shows: remaining uses, or unlimited."""
    if not is_limited(user):
        return {"limited": False, "storage": storage_snapshot(user)}
    day = today()
    counts = db.usage_counts(user["id"], day)
    lim = limits()
    daily_account = period() == "daily"
    out = {"storage": storage_snapshot(user), "limited": True, "period": period(), "max_upload_mb": max_upload_bytes() // (1024 * 1024), "max_pages": max_pages()}
    for kind in (UPLOAD, QUESTION):
        used = (counts["account_today"] if daily_account else counts["account"]).get(kind, 0)
        daily_used = counts["daily"].get(kind, 0)
        out[kind + "s"] = {"used": used, "limit": lim[kind]["account"],
                           "remaining": max(0, min(lim[kind]["account"] - used, lim[kind]["daily"] - daily_used)),
                           "daily_exhausted": daily_used >= lim[kind]["daily"]}
    return out


def page_count(raw: bytes, filename: str) -> int | None:
    """A cheap page count taken before parsing, so a document over the limit
    is refused before it costs anything (Word files and scans are parsed by a
    paid service). None when the format doesn't say; the parsed page count is
    checked afterwards in that case."""
    name = filename.lower()
    try:
        if name.endswith(".pdf"):
            from pypdf import PdfReader
            return len(PdfReader(io.BytesIO(raw)).pages)
        if name.endswith((".pptx", ".xlsx", ".docx")):
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = archive.namelist()
                if name.endswith(".pptx"):
                    return sum(1 for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
                if name.endswith(".xlsx"):
                    return sum(1 for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
                if "docProps/app.xml" in names and archive.getinfo("docProps/app.xml").file_size <= 64 * 1024:
                    found = re.search(rb"<Pages>(\d+)</Pages>", archive.read("docProps/app.xml"))
                    return int(found.group(1)) if found else None
                return None            # absent, or too large to be the small summary it should be
        if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".heif")):
            return 1
    except Exception:  # noqa: BLE001 — unreadable here; the parser decides
        return None
    return None
