"""Price and reserve Azure chat calls against the configured pilot budget."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import logging
import math
import os

from APP import db
from APP.accounts import allowance
from APP.ai import gateway, meter

# USD micros per 1,000 tokens, from the MIT-licensed Azure GPT-5 mini entry in
# LiteLLM v1.110.2. Select this profile only after matching the Azure deployment's
# rates. The uncached rate is a conservative estimate for cached prompt tokens too.
_RATES = {"azure/gpt-5-mini": (250, 2000)}
BUDGET_KEYS = ("azure_daily_budget", "azure_monthly_budget", "azure_unavailable")
log = logging.getLogger(__name__)
_SCOPE: ContextVar[tuple[str, str | None, str]] = ContextVar("azure_scope", default=("system", None, "system"))


@dataclass(frozen=True)
class Pilot:
    starts: datetime
    daily: int
    monthly: int
    rates: tuple[int, int]
    deployment: str


def _positive(name: str, fallback: str) -> Decimal:
    try:
        value = Decimal(os.getenv(name, fallback))
        if not value.is_finite() or value <= 0:
            raise InvalidOperation
    except InvalidOperation:
        raise ValueError(f"{name} must be a positive number") from None
    return value


def configured() -> Pilot | None:
    start = os.getenv("CITELY_AZURE_PILOT_START")
    profile = os.getenv("CITELY_AZURE_RATE_PROFILE")
    exchange = os.getenv("CITELY_AZURE_PILOT_INR_PER_USD")
    if not any((start, profile, exchange, os.getenv("CITELY_AZURE_DAILY_BUDGET_INR"), os.getenv("CITELY_AZURE_MONTHLY_BUDGET_INR"))):
        return None
    if not all((start, profile, exchange)) or profile not in _RATES:
        raise ValueError("Azure pilot needs a start date, INR per USD and a verified rate profile")
    day = date.fromisoformat(start)
    zone = allowance.zone()
    rate = _positive("CITELY_AZURE_PILOT_INR_PER_USD", "")
    daily = int(_positive("CITELY_AZURE_DAILY_BUDGET_INR", "20") * 1_000_000 / rate)
    monthly = int(_positive("CITELY_AZURE_MONTHLY_BUDGET_INR", "400") * 1_000_000 / rate)
    if not (0 < daily <= monthly <= 2**31 - 1):
        raise ValueError("Azure pilot budget exceeds the supported range")
    return Pilot(
        datetime.combine(day, time.min, zone).astimezone(timezone.utc),
        daily, monthly, _RATES[profile],
        os.getenv("AZURE_OPENAI_MODEL", "gpt-5-mini"),
    )


@contextmanager
def scope(workspace: str, user: str | None, feature: str):
    token = _SCOPE.set((workspace, user, feature))
    try:
        yield
    finally:
        _SCOPE.reset(token)


def _cost(rates: tuple[int, int], input_tokens: int, output_tokens: int) -> int:
    numerator = input_tokens * rates[0] + output_tokens * rates[1]
    return (numerator + 999) // 1000


@dataclass
class Charge:
    id: str
    maximum: int
    rates: tuple[int, int]
    actual: int | None = None

    def record(self, usage) -> None:
        tokens = (getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None))
        if all(type(count) is int and 0 <= count <= meter.MAX_LEDGER_TOKENS for count in tokens):
            cost = _cost(self.rates, *tokens)
            if cost <= 2**31 - 1:
                if cost > self.maximum:
                    log.warning("azure_usage_exceeded_quote", extra={"quoted_micro_usd": self.maximum, "actual_micro_usd": cost})
                self.actual = cost


def month_window(now: datetime) -> tuple[datetime, datetime]:
    local = now.astimezone(allowance.zone())
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    following = (start + timedelta(days=32)).replace(day=1)
    return start.astimezone(timezone.utc), following.astimezone(timezone.utc)


@contextmanager
def reserve(model: str, kwargs: dict):
    pilot = configured()
    if pilot is None:
        yield None
        return
    now = datetime.now(timezone.utc)
    if now < pilot.starts:
        raise gateway.Refused("azure_unavailable", "Azure questions are paused until the pilot starts.")
    if model != pilot.deployment:
        raise gateway.Refused("azure_unavailable", "Azure questions are paused for this model.")
    completion = kwargs.get("max_completion_tokens")
    if type(completion) is not int or completion <= 0:
        raise gateway.Refused("azure_unavailable", "Azure questions are paused for this request.")
    # Serialized UTF-8 bytes cover the input token count with room for message framing.
    # Reserve uncached input plus the requested output cap, including reasoning tokens.
    input_ceiling = len(json.dumps(kwargs, ensure_ascii=True).encode()) + 256
    maximum = _cost(pilot.rates, input_ceiling, completion)
    windows = allowance.windows(now)
    month_start, month_reset = month_window(now)
    workspace, user, feature = _SCOPE.get()
    try:
        entry_id = db.ledger_reserve_azure(
            workspace, user, feature, model, maximum,
            now=now, day_start=windows["day_start"], daily=pilot.daily,
            month_start=max(month_start, pilot.starts), monthly=pilot.monthly,
        )
    except db.LedgerLimitReached as exc:
        if exc.key == "azure_daily_budget":
            wait = max(1, math.ceil((windows["day_reset"] - now).total_seconds()))
            raise gateway.Refused(exc.key, "New AI answers are paused for today. They reset at midnight.",
                                  retry_after_seconds=wait) from exc
        wait = max(1, math.ceil((month_reset - now).total_seconds()))
        local_reset = month_reset.astimezone(allowance.zone())
        raise gateway.Refused(exc.key, f"New AI answers are paused until the monthly budget resets on {local_reset:%B %d}.",
                              retry_after_seconds=wait) from exc
    charge = Charge(entry_id, maximum, pilot.rates)
    try:
        yield charge
    finally:
        # After dispatch, missing usage or a transport error can still be billable.
        db.ledger_settle_azure(charge.id, charge.actual if charge.actual is not None else charge.maximum, charge.actual is not None)
        from APP.ai import budget          # budget imports this module: imported when needed

        budget.safe_evaluate("settle")      # the budget state follows the spend; a failure is logged and counted, never raised into the answer
