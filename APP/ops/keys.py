"""The key register (story 3.3, T3.3.1): when the owner last rotated each provider key.

The app never sees a key here. This module holds the fixed list of key NAMES (the settings each environment's app.env carries) with a
human label, and the date the owner recorded for each in `key_rotations` after rotating it on the provider (docs/KEY-ROTATION-RUNBOOK.md).
A key never recorded, or recorded more than OVERDUE_DAYS ago, is flagged overdue. There is no state machine: a date is a fact the owner
states, and each recording writes one key.rotated event."""
from __future__ import annotations

from datetime import date, datetime

from APP import db
from APP.accounts import allowance
from APP.ai.switches import Invalid, NotFound, check_operation_id, check_reason

OVERDUE_DAYS = 90
LABELS = {
    "AZURE_OPENAI_API_KEY": "Azure OpenAI (answers)",
    "AZURE_DOC_INTEL_KEY": "Azure Document Intelligence (page reading)",
    "CLOUDFLARE_API_TOKEN": "Cloudflare Workers AI (embeddings)",
    "CLOUDFLARE_ANALYTICS_TOKEN": "Cloudflare Web Analytics (read only)",
    "ACS_PRIMARY_CONNECTION_STRING": "Azure Communication Services (email)",
    "GOOGLE_CLIENT_SECRET": "Google sign-in",
    "GITHUB_CLIENT_SECRET": "GitHub sign-in",
    "JWT_SECRET_KEY": "Session signing secret",
    "TURNSTILE_SECRET_KEY": "Cloudflare Turnstile (sign-up bot check)",
    "TYPESAFE_API_KEY": "Typesafe Jev (document tagging)",
    "MISTRAL_API_KEY": "Mistral OCR",
    "UPTIMEROBOT_READONLY_KEY": "UptimeRobot (read only)",
    "DEV_API_KEY": "Dev environment gate key",
    "APP_ROLE_PASSWORD": "Database password of the app role",
    "RELEASE_SIGNING_KEY": "Release record signing key (GitHub secret)",
}
NAMES = tuple(LABELS)


def record(name, rotated_on, reason, by: str, operation_id=None) -> bool:
    """Records that `name` was rotated on `rotated_on` (a date, not in the future), with its key.rotated event, in one transaction.
    True when something changed; False when that date was already recorded or this operation id was already applied. NotFound for a
    name not in NAMES; Invalid for a wrong type, a future date or a bad reason."""
    if not isinstance(name, str) or name not in LABELS:
        raise NotFound("Unknown key.")
    if type(rotated_on) is not date:
        raise Invalid("rotated_on must be a date.")
    if rotated_on > datetime.now(allowance.zone()).date():
        raise Invalid("The rotation date cannot be in the future.")
    return db.key_record(name, rotated_on, check_reason(reason), by, check_operation_id(operation_id))


def listing(today: date | None = None) -> list[dict]:
    """Every key with its last recorded rotation, as GET /admin/safety shows them."""
    today = today or datetime.now(allowance.zone()).date()
    rotated = db.key_rotation_rows()
    out = []
    for name in NAMES:
        on = rotated.get(name)
        age = None if on is None else (today - on).days
        out.append({"name": name, "label": LABELS[name], "rotated_on": None if on is None else on.isoformat(), "age_days": age,
                    "overdue": age is None or age > OVERDUE_DAYS})
    return out
