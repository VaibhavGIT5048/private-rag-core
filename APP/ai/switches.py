"""The kill switches (story 3.3, T3.3.3): a row in `platform_switches` while a switch is ON, set only by `set` below.

What a switch refuses: every paid call that goes through gateway.call (ask, upload processing, OCR, embeddings, categorizer, diagrams),
decided by gateway.policy_check with one query per call. A repeat answer served from the free repeat path costs nothing and is not
blocked. Scopes: `all_free` (every workspace on the Free plan; Internal is never matched), `plan` (a plan id), `feature` (one of
FEATURES), `user` (one person's paid calls in every workspace; sessions are not ended: suspend is the full block).
State design: docs/STATE-REGISTER-3.3.md section 2."""
from __future__ import annotations

import re
import uuid

from APP import db

KINDS = ("all_free", "plan", "feature", "user")
FEATURES = (("question", "Questions"), ("upload", "Uploads"), ("ocr", "Page reading (OCR)"), ("ocr_image", "Picture reading (OCR)"),
            ("embedding", "Embeddings"), ("categorize", "Automatic tagging"))
# Only features some paid path asks the gateway about (tests/pentest_safety.py EverySwitchTheConsoleOffersStopsSomething). Question
# rewriting and answer repair happen inside a question, so the Questions switch covers them; there is no paid diagram path yet.
REASON_MIN, REASON_MAX = 3, 300
PAUSED = "This feature is paused for now."
USER_PAUSED = "Paid features are paused for your account. Contact support."
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")             # newline and tab are allowed in a reason, nothing else below a space


class Invalid(ValueError):
    """The input is wrong (a kind, a type, a reason): refused before anything is written."""


class NotFound(LookupError):
    """The plan, feature, user or key it names does not exist."""


def check_reason(reason) -> str:
    """The reason, trimmed, if it is 3 to 300 characters of text a database and a log can hold; Invalid otherwise."""
    if not isinstance(reason, str):
        raise Invalid("A reason is required.")
    reason = reason.strip()
    if not REASON_MIN <= len(reason) <= REASON_MAX:
        raise Invalid(f"The reason must be {REASON_MIN} to {REASON_MAX} characters.")
    try:
        reason.encode("utf-8")
    except UnicodeEncodeError:
        raise Invalid("The reason is not valid text.") from None
    if _CONTROL.search(reason):
        raise Invalid("The reason may not contain control characters.")
    return reason


def check_operation_id(operation_id) -> str | None:
    if operation_id is None:
        return None
    try:
        return str(uuid.UUID(str(operation_id)))
    except ValueError:
        raise Invalid("The operation id must be a UUID.") from None


def set(kind, scope_id, on, reason, by: str, operation_id=None) -> bool:     # noqa: A001 — the contract's name (switches.set)
    """Turns one switch on or off, with its switch.changed event, in one transaction (db.switch_set). True when this call changed
    something; False when the switch was already in that state or this operation id was already applied (nothing written, no event).
    Invalid for a wrong kind, type or reason; NotFound for a plan, feature or user that does not exist."""
    if kind not in KINDS:
        raise Invalid("Unknown kind of switch.")
    if not isinstance(scope_id, str):
        raise Invalid("The scope must be text.")
    if not isinstance(on, bool):
        raise Invalid("on must be true or false.")
    if kind == "all_free" and scope_id != "":
        raise Invalid("All free usage takes no scope.")
    reason, operation_id = check_reason(reason), check_operation_id(operation_id)
    if kind == "feature" and scope_id not in dict(FEATURES):
        raise NotFound("Unknown feature.")
    try:
        return db.switch_set(kind, scope_id, on, reason, by, operation_id)
    except LookupError as missing:
        raise NotFound(f"Unknown {kind}.") from missing


def label(row: dict) -> str:
    """What the admin sees for a switch: its kind in words, the plan's or feature's name, the person's email."""
    kind, scope = row["scope_kind"], row["scope_id"]
    if kind == "all_free":
        return "All free usage"
    return (dict(FEATURES).get(scope) if kind == "feature" else row["name"]) or scope


def listing() -> list[dict]:
    """The switches that are on, as GET /admin/safety shows them."""
    return [{"scope_kind": r["scope_kind"], "scope_id": r["scope_id"], "label": label(r), "reason": r["reason"], "changed_by": r["changed_by"],
             "changed_at": r["changed_at"].isoformat()} for r in db.switch_rows()]
