"""The gateway every paid call goes through (Epic 03, story 3.2, T3.2.4 core). No provider is called here.

`call(...)` checks policy and the workspace's state, then reserves credit points under the plan's limits (db.ledger_reserve). The
caller calls `paid()` just before the provider call (refused if the reservation expired) and `settle()` with what the call cost.
On exit the reservation is settled (normal exit, or an exception after paid) or released (an exception before paid). A request
whose entry already exists and is not reserved is a replay: it does nothing on exit and its paid() is refused. A request whose
entry already exists and is still reserved is a joined attempt: only one attempt's paid() succeeds (the other is refused
"in_progress"), and a joined attempt changes the entry on exit only if its own paid() succeeded. The creator that did not pay itself also leaves
the entry alone on exit when another attempt marked it paid (the database refuses to release a paid entry).
A settle or release that finds the entry already moved (the reaper got there first) is logged as a warning, never raised."""
from __future__ import annotations

import logging
import math
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

from APP import db
from APP.accounts import allowance
from APP.ai import switches
from APP.ai.credits import charge_points
from APP.ops import alerts

log = logging.getLogger("citely.gateway")
CONCURRENT_RETRY_SECONDS = 5                    # a question in flight usually ends within seconds: a short wait, not a reset time
_WORKSPACE_REFUSALS = {"closed": "workspace_closed", "suspended": "workspace_suspended", "provisioning": "workspace_provisioning"}


@dataclass(frozen=True)
class Context:
    """Who is asking. `workspace_id` MUST come from the authorization decision (Decision.tenant_id, APP/accounts/authz.py), never
    from request input: the ledger writes run in service mode, so the database does not check the workspace for us."""
    workspace_id: str
    user_id: str | None
    request_id: str
    call_seq: int = 0
    document_ids: tuple = ()                    # the documents a question names, recorded on its entry and counted per document


class Refused(Exception):
    """A paid call that may not go out. `key` is a limit key from db.LedgerLimitReached, or one of workspace_closed,
    workspace_suspended, workspace_provisioning, workspace_unknown, expired, in_progress, replay, policy."""

    def __init__(self, key: str, detail: str = "", *, retry_after_seconds: int = 0, used: int = 0, limit: int = 0, public_detail: str | None = None,
                 resets_at: datetime | None = None):
        super().__init__(detail or key)
        self.key, self.retry_after_seconds, self.used, self.limit = key, retry_after_seconds, used, limit
        self.public_detail, self.resets_at = public_detail, resets_at


def policy_check(ctx: Context, feature: str, model) -> None:
    """Story 3.3: raises Refused to deny a call before anything is reserved. ONE database read per call (db.safety_gate): a switch that
    is on for this call, whatever it names, answers Refused("policy") with a plain message that never says which switch; a budget
    paused_free refuses a workspace on the Free plan only (APP/ai/budget.py). A database error is not caught: a call whose switches
    could not be read is not admitted."""
    gate = db.safety_gate(ctx.workspace_id, ctx.user_id, feature)
    if gate["blocked"] is not None:
        raise Refused("policy", "a switch is on for this call",
                      public_detail=switches.USER_PAUSED if gate["blocked"] == "user" else switches.PAUSED)
    if gate["plan"] in db.FREE_TIER_PLANS and gate["budget"] != "open":
        from APP.ai import budget          # budget imports this module: imported when needed

        budget.refuse_if_paused(gate)


def before_paid(ctx: Context, feature: str) -> None:
    """The check that can stop a paid call BEFORE it goes out (an embedding request, say): the same switches and budget pause as
    `call`, raising Refused("policy" or a budget key). Nothing is reserved or written. Its caller then asks for the call's own line
    with `record_only` once the provider has answered."""
    policy_check(ctx, feature, None)


class Call:
    def __init__(self, entry: dict, *, replay: bool, now: datetime | None, joined: bool = False):
        self.entry, self.replay, self.joined = entry, replay, joined
        self._now, self._paid = now, False
        self._settled = dict(input_tokens=0, output_tokens=0, charged_points=None, measured=False, micro_usd=0)
        self._recorded = False                          # settle() was called: what the call really cost is known

    def paid(self, *, now: datetime | None = None) -> None:
        if self._paid:
            return
        if self.replay:
            raise Refused("replay", "this request was already handled, the paid call must not go out again")
        if not db.ledger_mark_paid(self.entry["id"], now=now or self._now or datetime.now(timezone.utc)):
            latest = db.ledger_entry(self.entry["id"])
            if latest is not None and latest["paid_started_at"] is not None:
                self.joined = True                      # another attempt is paying: this one must not touch the entry on exit
                raise Refused("in_progress", "another attempt of this request is making the paid call")
            raise Refused("expired", "the reservation expired before the paid call")
        self._paid = True

    def settle(self, input_tokens: int = 0, output_tokens: int = 0, charged_points: int | None = None, measured: bool = False,
               micro_usd: int = 0) -> None:
        self._recorded = True
        self._settled = dict(input_tokens=input_tokens, output_tokens=output_tokens, charged_points=charged_points,
                             measured=measured, micro_usd=micro_usd)


@contextmanager
def call(ctx: Context, feature: str, *, model: str | None = None, units: int = 1, points: int, min_points: int | None = None,
         ttl_seconds: int = 600, now: datetime | None = None, site_limited: bool = False, record_only: bool = False):
    """`min_points` lets the reservation shrink to the room left in the plan's windows, never below it (db.ledger_reserve
    min_credits); a feature charged zero always has a minimum of 0.

    `record_only` is for the line of a paid call that ALREADY went out (an embedding or an OCR read the provider billed): it skips
    the policy and workspace-state checks, because a switch or a suspension must never erase the record of money already spent
    (it would be invisible to the budget, the hourly alerts and the Ledger page). The check that can stop such a call is
    `before_paid`, made before it goes out."""
    fixed_now = now
    now = now or datetime.now(timezone.utc)
    if not record_only:
        alerts.count_ip_call()                      # every attempt from an address counts, the refused ones too (the address alert)
        policy_check(ctx, feature, model)
        state = db.workspace_state(ctx.workspace_id)
        if state != "active":
            raise Refused(_WORKSPACE_REFUSALS.get(state, "workspace_unknown"), f"workspace is {state or 'unknown'}")
    try:
        charged = charge_points(feature, points)
        entry = db.ledger_reserve(ctx.workspace_id, ctx.user_id, feature, ctx.request_id, ctx.call_seq, units,
                                  charged, ttl_seconds, model=model, now=now,
                                  limits=allowance.limits_for(ctx.workspace_id, feature, now, rates=True,
                                                              document_ids=ctx.document_ids),
                                  min_credits=None if min_points is None else (min_points if charged else 0),
                                  document_ids=ctx.document_ids, pool_limits=allowance.pool_limits(feature) if site_limited else None)
    except db.LedgerLimitReached as full:
        # The ledger says when the limit that refused frees up (the five hours, the week, the day); else the day ends it.
        resets_at = full.resets_at or (None if full.retry_after_seconds or full.key == "concurrent" else allowance.windows(now)["day_reset"])
        wait = full.retry_after_seconds or (CONCURRENT_RETRY_SECONDS if full.key == "concurrent"
                                            else max(1, math.ceil((resets_at - now).total_seconds())))
        public_detail = None
        if full.pool_scope:
            from APP.accounts.usage import MESSAGES

            public_detail = MESSAGES[(feature, full.pool_scope)]
        raise Refused(full.key, str(full), retry_after_seconds=wait, used=full.used, limit=full.limit,
                      public_detail=public_detail, resets_at=resets_at) from full

    if entry["pool_warning"]:
        from APP.accounts.usage import report_budget_warning

        report_budget_warning(feature, *entry["pool_warning"])
    handle = Call(entry, replay=entry["state"] != "reserved", now=fixed_now, joined=not entry["created"])
    if handle.replay:
        yield handle
        return
    try:
        yield handle
    except BaseException:
        if handle._paid and handle._recorded:
            # The caller measured what the call really used before it failed: charge that (never above the reservation).
            figures = handle._settled
            charged = entry["reserved_credits"] if figures["charged_points"] is None else figures["charged_points"]
            _moved(db.ledger_settle(entry["id"], units, charged, figures["input_tokens"], figures["output_tokens"],
                                    figures["micro_usd"], figures["measured"], measured_pool=figures["charged_points"] is not None), entry, feature, "settle")
        elif handle._paid:
            _moved(db.ledger_settle(entry["id"], entry["reserved_units"], entry["reserved_credits"], 0, 0, 0, False, measured_pool=False),
                   entry, feature, "settle")
        elif not handle.joined and not _paid_by_another(entry):
            _moved(db.ledger_release(entry["id"], "failed before the call"), entry, feature, "release")
        raise
    if handle.joined and not handle._paid:
        return                                                  # the entry belongs to the attempt that created it
    if not handle._paid and _paid_by_another(entry):
        return                                                  # another attempt of the request is paying: it settles
    figures = handle._settled
    charged = entry["reserved_credits"] if figures["charged_points"] is None else figures["charged_points"]
    _moved(db.ledger_settle(entry["id"], units, charged, figures["input_tokens"], figures["output_tokens"], figures["micro_usd"],
                            figures["measured"], measured_pool=figures["charged_points"] is not None), entry, feature, "settle")


def _paid_by_another(entry: dict) -> bool:
    """True when the entry is marked paid. Called only by an attempt that did not mark it itself, so the mark is another attempt's."""
    latest = db.ledger_entry(entry["id"])
    return latest is not None and latest["paid_started_at"] is not None


def _moved(done: bool, entry: dict, feature: str, what: str) -> None:
    """A settle or release that finds the entry already moved (the reaper got there first) is a warning, never an error."""
    if not done:
        log.warning("gateway: %s after the entry was already moved (entry %s, feature %s)", what, entry["id"], feature)
