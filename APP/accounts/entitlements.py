"""What a workspace is allowed, as data (Epic 03, story 3.2, docs/EPIC3-3.2-PLAN.md).

A fixed registry of keys lives here: each has a type, a default and a range. A workspace's effective value of a key is its own
override if it has one, else its plan's value, else the registry default, resolved by `effective()` from the database on EVERY
call (never cached, so a plan change applies to the very next request). The tables are written only by the named service-mode
functions in APP/db.py (assign_plan, set_override, clear_override), which check every value with `validate()` here first.

Nothing enforces these values yet: the limits in force are still APP/accounts/usage.py's (enforcement moves here in T3.2.7).
Where a limit exists today the default equals it; where none exists the default is the registry maximum ("no limit").
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

from APP import db


class EntitlementError(ValueError):
    """An unknown key, a value the registry refuses, or a missing reason. Raised before anything is written. `key` names what was
    refused (an entitlement key, or "reason"), so the admin console can show the message next to the right field."""

    def __init__(self, message: str, key: str | None = None):
        super().__init__(message)
        self.key = key


class NotFound(EntitlementError):
    """The workspace or plan a change names does not exist (the admin API answers 404, not 422)."""


# "No limit": the registry maximum of the key, not a special value. The same range check covers it, no caller has to treat it
# as a case, and the hidden Internal plan is simply every number at its maximum.
COUNT_MAX = 1_000_000_000
LIST_MAX = 64            # entries in a list value
ITEM_MAX = 64            # characters in one entry


@dataclass(frozen=True)
class Key:
    type: str                   # "int", "enum" or "list"
    default: Any
    min: int = 0                # for a list: the fewest entries
    max: int = COUNT_MAX        # for a list: the most entries
    choices: tuple = ()         # for an enum


KEYS: dict[str, Key] = {
    "uploads": Key("int", 3),                                               # documents held in total (usage.py QUOTA_UPLOADS)
    "pages_held": Key("int", COUNT_MAX),                                    # pages across all documents (no limit today)
    "questions_per_document": Key("int", COUNT_MAX),
    "questions_per_hour": Key("int", 60),                                   # main.py QUERY_RATE_LIMIT, "60/hour"
    "uploads_per_day": Key("int", COUNT_MAX),
    "max_upload_mb": Key("int", 10, min=1, max=10_240),                     # usage.py QUOTA_MAX_UPLOAD_MB
    "max_pages_per_document": Key("int", 30, min=1, max=100_000),           # usage.py QUOTA_MAX_PAGES
    "storage_mb": Key("int", 1024, max=1_048_576),                          # rag/originals.py, 1 GiB per owner
    "members": Key("int", 1, min=1, max=10_000),
    "features": Key("list", [], max=LIST_MAX),
    "max_concurrent_ai": Key("int", COUNT_MAX, min=1),
    # Questions are metered in credit points (100 = one average question) over a daily and a weekly window; either at its
    # limit blocks new questions. Users see only percentages. No limit today, so the default is the maximum.
    "credits_per_day": Key("int", COUNT_MAX),
    "credits_per_week": Key("int", COUNT_MAX),
    "models_allowed": Key("list", [], max=LIST_MAX),                        # empty: the deployment's default model only
}


def validate(key: str, value: Any) -> Any:
    """The value, if the registry accepts it for this key; EntitlementError otherwise."""
    spec = KEYS.get(key)
    if spec is None:
        raise EntitlementError(f"unknown entitlement key: {key!r}", key)
    if spec.type == "int":
        if isinstance(value, bool) or not isinstance(value, int) or not spec.min <= value <= spec.max:
            raise EntitlementError(f"{key} must be a whole number from {spec.min} to {spec.max}", key)
    elif spec.type == "enum":
        if value not in spec.choices:
            raise EntitlementError(f"{key} must be one of {', '.join(spec.choices)}", key)
    else:
        if (not isinstance(value, list) or not spec.min <= len(value) <= spec.max
                or not all(isinstance(v, str) and 0 < len(v) <= ITEM_MAX for v in value)):
            raise EntitlementError(f"{key} must be a list of at most {spec.max} short names", key)
    return value


REASON_MAX = 500


def check_audit(by: Any, reason: Any) -> None:
    """Who did it and why are required for every change: they are what the activity event records."""
    if not isinstance(by, str) or not by.strip():
        raise EntitlementError("who made this change is required")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > REASON_MAX:
        raise EntitlementError(f"a reason of 1 to {REASON_MAX} characters is required", "reason")


def _unlimited() -> dict:
    return {k: s.max for k, s in KEYS.items() if s.type == "int"}


# The plans and their values, seeded once (INSERT ... ON CONFLICT DO NOTHING in db.init_db: an admin's later edit is never
# overwritten by a restart). (id, name, sort_order, visible, values). The numbers are the owner's "Case A" (plan, section 3);
# a key a plan does not name (features, models_allowed, Free's uploads_per_day) takes the registry default.
# Updated 2026-11-21 (plan section 9): credit points per day and per week, Free held cap of 10 with no per-day upload limit.
PLANS: tuple = (
    ("free", "Free", 10, True, {"uploads": 10, "pages_held": 300, "max_upload_mb": 10, "max_pages_per_document": 30,
                                "questions_per_document": 10, "questions_per_hour": 20,
                                "storage_mb": 100, "members": 1, "max_concurrent_ai": 1,
                                "credits_per_day": 4000, "credits_per_week": 10_000}),    # owner, 2026-12-01: a 100-page calculation fits
    ("plus", "Plus", 20, True, {"uploads": 50, "pages_held": 3000, "max_upload_mb": 25, "max_pages_per_document": 100,
                                "questions_per_document": 50, "questions_per_hour": 60,
                                "uploads_per_day": 10, "storage_mb": 1024, "members": 1, "max_concurrent_ai": 2,
                                "credits_per_day": 1000, "credits_per_week": 3500}),
    ("team", "Team", 30, True, {"uploads": 100, "pages_held": 5000, "max_upload_mb": 25, "max_pages_per_document": 100,
                                "questions_per_document": 50, "questions_per_hour": 60,
                                "uploads_per_day": 20, "storage_mb": 2048, "members": 5, "max_concurrent_ai": 2,
                                "credits_per_day": 2000, "credits_per_week": 7000}),
    # A personal organization (docs/EPIC3-ORG-STORY-A-DESIGN.md): the owner plus 5, 10 documents, Free's size and storage caps. Not for
    # picking by hand (hidden); the question limits are Free's until the shared workspace gives each member their own.
    ("organization", "Organization", 25, False, {"uploads": 10, "pages_held": 300, "max_upload_mb": 10, "max_pages_per_document": 30,
                                                 "questions_per_document": 10, "questions_per_hour": 20,
                                                 "storage_mb": 100, "members": 6, "max_concurrent_ai": 1,
                                                 "credits_per_day": 4000, "credits_per_week": 10_000}),
    # What admins' workspaces get: no limits (every number at its maximum), still recorded. Hidden from any plan picker.
    ("internal", "Internal", 99, False, _unlimited()),
)
DEFAULT_PLAN = "free"
INTERNAL_PLAN = "internal"


def effective(workspace_id: str) -> dict:
    """Every key's value for this workspace: its override, else its plan's value, else the registry default. Reads the database
    on every call; nothing is remembered between calls. A stored value for a key the registry no longer has is ignored."""
    values = {key: copy.deepcopy(spec.default) for key, spec in KEYS.items()}    # a copy: a caller may change what it gets
    plan, override = {}, {}
    for kind, key, raw in db.entitlement_rows(workspace_id):
        if key in KEYS:
            (override if kind == "workspace" else plan)[key] = json.loads(raw)
    values.update(plan)
    values.update(override)
    return values
