"""The platform budget state (story 3.3, T3.3.2): open, warning or paused_free, one row in `platform_budget`.

`evaluate(now)` compares what was spent against the Azure pilot's caps (the larger of the day's and the month's percent) and moves the
state to match, through `move` only (db.budget_move, a compare-and-set). The state is a decision the owner can undo only by changing the
cap or using a kill switch: there is no route that sets it. warning changes nothing for users (they are still answered; the owner gets
one email). paused_free refuses new paid calls from workspaces on the Free plan and nobody else; the provider-level cap in
azure_cost.reserve still stops everyone at 100 percent.

Where it runs: after every Azure settle, in gateway.policy_check for a free workspace while the state is not open (so a day or month
rollover lets free users back in by itself), and on the once-a-minute tick (APP/ops/alerts.py). A failed evaluation is never raised
into a user's answer: `safe_evaluate` logs it at error level and counts it, and the next settle, free call or tick evaluates again.
State design: docs/STATE-REGISTER-3.3.md section 1."""
from __future__ import annotations

import logging
import math
import os
import re
from datetime import datetime, timezone

from APP import db
from APP.accounts import allowance
from APP.ai import azure_cost, gateway
from APP.ops import metrics

log = logging.getLogger("citely.budget")
WARNING_PERCENT, FREE_PAUSE_PERCENT = 80, 95                    # defaults; CITELY_BUDGET_WARNING_PERCENT, CITELY_BUDGET_FREE_PAUSE_PERCENT
_ALERT_FOR = {"warning": "budget_warning", "paused_free": "budget_paused"}      # a move back to open sends nothing


def _percent(name: str, fallback: int) -> int:
    raw = os.getenv(name, "").strip() or str(fallback)
    if not re.fullmatch(r"\d{1,3}", raw):
        raise ValueError(f"{name} must be a whole number of percent")
    return int(raw)


def lines() -> tuple[int, int]:
    """(warning percent, free-pause percent) from the settings. A nonsense pair is refused, never guessed."""
    warning, pause = _percent("CITELY_BUDGET_WARNING_PERCENT", WARNING_PERCENT), _percent("CITELY_BUDGET_FREE_PAUSE_PERCENT", FREE_PAUSE_PERCENT)
    if not 0 < warning < pause <= 100:
        raise ValueError("CITELY_BUDGET_WARNING_PERCENT must be above 0 and below CITELY_BUDGET_FREE_PAUSE_PERCENT, which is at most 100")
    return warning, pause


def current() -> dict:
    """The stored decision: {"state", "window", "since", "reason"}."""
    return db.budget_row()


def percents(now: datetime) -> tuple[float, float] | None:
    """(percent of the daily cap, percent of the monthly cap) spent, holds included; None when no Azure pilot is configured."""
    pilot = azure_cost.configured()
    if pilot is None:
        return None
    month_start, _ = azure_cost.month_window(now)
    day, month = db.azure_spend(allowance.windows(now)["day_start"], max(month_start, pilot.starts))
    return 100 * day / pilot.daily, 100 * month / pilot.monthly


def _windows(now: datetime) -> tuple[str, str]:
    local = now.astimezone(allowance.zone())
    return f"{local:%Y-%m-%d}/day", f"{local:%Y-%m}/month"


def status(now: datetime | None = None) -> dict:
    """The budget as the admin Safety page shows it (docs/EPIC3-3.3-DESIGN.md section 6)."""
    now = now or datetime.now(timezone.utc)
    warning, pause = lines()
    row, figures = db.budget_row(), percents(now)
    return {"configured": figures is not None, "state": row["state"], "since": row["since"].isoformat() if row["since"] else None,
            "warning_percent": warning, "pause_percent": pause,
            "day_percent": round(figures[0], 1) if figures else 0, "month_percent": round(figures[1], 1) if figures else 0}


def move(frm: str, to: str, window: str, reason: str, facts: list[tuple[str, str]] | None = None) -> bool:
    """The ONE way the state changes. True when this call moved it; False when it was no longer in `frm` (another evaluator moved it
    first). The move, its budget.moved event and its alert mark are one transaction (db.budget_move); the caller whose mark landed
    sends the email."""
    moved, alerted = db.budget_move(frm, to, window, reason, alert_kind=_ALERT_FOR.get(to))
    if alerted:
        from APP.ops import alerts
        alerts.send(_ALERT_FOR[to], facts or [("Window", window)])
    return moved


def evaluate(now: datetime | None = None) -> str:
    """Moves the state to what the spend says and returns the state now (another evaluator's move included). Raises when the settings
    or the database fail: callers that must not fail use safe_evaluate."""
    now = now or datetime.now(timezone.utc)
    warning, pause = lines()
    figures, row = percents(now), db.budget_row()
    if figures is None:
        target, window, why = "open", row["window"], "no Azure pilot is configured"
    else:
        day, month = figures
        day_window, month_window = _windows(now)
        window = day_window if day >= month else month_window
        target = "paused_free" if max(day, month) >= pause else "warning" if max(day, month) >= warning else "open"
        why = f"day {day:.1f} % and month {month:.1f} % of the Azure caps (warning at {warning} %, free pause at {pause} %)"
    if target == row["state"]:
        return target
    facts = None if figures is None else [("Daily spend", f"{figures[0]:.1f} % of the daily cap"), ("Monthly spend", f"{figures[1]:.1f} % of the monthly cap"),
                                          ("Warning line", f"{warning} %"), ("Free-pause line", f"{pause} %"), ("Window", window)]
    return target if move(row["state"], target, window, why, facts) else db.budget_row()["state"]


def safe_evaluate(where: str, now: datetime | None = None) -> str | None:
    """evaluate for a caller that must not fail (a user's answer): a failure is logged at error level and counted, and None is
    returned. Nothing is hidden: the next settle, free call or tick evaluates again, which heals the state."""
    try:
        return evaluate(now)
    except Exception:  # noqa: BLE001 — never into a user's answer; logged and counted, and the next evaluation repairs it
        log.error("budget evaluate failed (where=%s)", where, exc_info=True)
        metrics.incr("safety.evaluate_failed", where=where)
        return None


def refuse_if_paused(gate: dict, now: datetime | None = None) -> None:
    """For a call from a Free workspace while the stored state is not open: evaluates first (a new day or month lets free users back
    in by itself), then raises gateway.Refused if the state is paused_free. If the evaluation fails the stored state is used."""
    now = now or datetime.now(timezone.utc)
    state = safe_evaluate("policy", now)
    window = gate["window"]
    if state is None:
        state = gate["budget"]
    elif state != "open":
        window = db.budget_row()["window"]
    if state != "paused_free":
        return
    if window.endswith("/month"):
        _, reset = azure_cost.month_window(now)
        key, ends = "azure_monthly_budget", " They resume when the monthly budget resets."
    else:
        reset = allowance.windows(now)["day_reset"]
        key, ends = "azure_daily_budget", ""                    # the refusal adds the exact wait: midnight here is not the reader's
    raise gateway.Refused(key, f"Free answers are paused to protect the budget.{ends}",
                          retry_after_seconds=max(1, math.ceil((reset - now).total_seconds())), resets_at=reset)
