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
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

from APP import db
from APP.access_control import is_admin_email

UPLOAD, QUESTION = "upload", "question"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def enabled() -> bool:
    return os.getenv("QUOTA_ENABLED", "false").strip().lower() in ("1", "true", "yes")


def limits() -> dict:
    return {
        UPLOAD: {"account": _int("QUOTA_UPLOADS", 3), "daily": _int("QUOTA_DAILY_UPLOADS", 3)},
        QUESTION: {"account": _int("QUOTA_QUESTIONS", 5), "daily": _int("QUOTA_DAILY_QUESTIONS", 10)},
    }


def max_upload_bytes() -> int:
    return _int("QUOTA_MAX_UPLOAD_MB", 10) * 1024 * 1024


def max_pages() -> int:
    return _int("QUOTA_MAX_PAGES", 30)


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
    (UPLOAD, "account"): "You've used all {limit} document uploads in this demo. Thank you for trying Citely!",
    (UPLOAD, "daily"): "The live demo has reached today's upload limit. Please try again tomorrow, or explore the guided demo.",
    (QUESTION, "account"): "You've used all {limit} questions in this demo. Thank you for trying Citely!",
    (QUESTION, "daily"): "The live demo has reached today's question limit. Please try again tomorrow, or explore the guided demo.",
}


def message(kind: str, scope: str) -> str:
    return MESSAGES[(kind, scope)].format(limit=limits()[kind][scope])


def reserve(user, kind: str) -> str | None:
    """Counts one use for a limited account and returns the day it was
    counted against (needed to give it back); None if not limited. Raises
    db.UsageLimitReached when a limit is reached."""
    if not is_limited(user):
        return None
    day = today()
    lim = limits()[kind]
    db.reserve_usage(user["id"], kind, per_account=lim["account"], daily=lim["daily"], day=day)
    return day


def release(user, kind: str, day: str | None) -> None:
    if day is not None:
        db.release_usage(user["id"], kind, day=day)


def snapshot(user) -> dict:
    """What the workspace shows: remaining uses, or unlimited."""
    if not is_limited(user):
        return {"limited": False}
    day = today()
    counts = db.usage_counts(user["id"], day)
    lim = limits()
    out = {"limited": True, "max_upload_mb": max_upload_bytes() // (1024 * 1024), "max_pages": max_pages()}
    for kind in (UPLOAD, QUESTION):
        used = counts["account"].get(kind, 0)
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
                if "docProps/app.xml" in names:
                    found = re.search(rb"<Pages>(\d+)</Pages>", archive.read("docProps/app.xml"))
                    return int(found.group(1)) if found else None
                return None
        if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".heif")):
            return 1
    except Exception:  # noqa: BLE001 — unreadable here; the parser decides
        return None
    return None
