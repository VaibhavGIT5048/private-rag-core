"""Interest, loan payments and present value, in exact decimal arithmetic. Pure functions: no model, no database, no network.

Every figure comes from the caller already checked (a figure read from a page, or a number the person wrote); nothing is guessed
here. Out-of-range input is refused before any arithmetic (OutOfRange), so a huge term or an absurd rate cannot cost time or digits.
Money is rounded once, at the end, half up, to two places."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, localcontext

MAX_PERIODS = 1200                      # 100 years of months
MAX_PRINCIPAL = Decimal(10) ** 24       # the largest figure the engine reads has 24 digits
MAX_RATE = Decimal(100)                 # an annual rate in percent
PER_YEAR = {"yearly": 1, "half-yearly": 2, "quarterly": 4, "monthly": 12, "weekly": 52, "daily": 365}
UNITS = ("years", "months")


class OutOfRange(ValueError):
    """An input outside what is calculated: negative, not a number, too large, or a term that is not a whole number of periods."""


def _money(number: Decimal) -> str:
    return str(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _check(principal: Decimal, rate: Decimal, term: Decimal, unit: str) -> None:
    for number in (principal, rate, term):
        if not isinstance(number, Decimal) or not number.is_finite():
            raise OutOfRange("a figure is not a number")
    if not 0 <= principal <= MAX_PRINCIPAL:
        raise OutOfRange("the amount is out of range")
    if not 0 <= rate <= MAX_RATE:
        raise OutOfRange("the rate is a percentage from 0 to 100 a year")
    if unit not in UNITS or term <= 0:
        raise OutOfRange("the term is a number of years or months above zero")


def _periods(term: Decimal, unit: str, frequency: str) -> tuple[int, int]:
    """(periods in the term, periods in a year): the term must be a whole number of periods, and not more than MAX_PERIODS."""
    if frequency not in PER_YEAR:
        raise OutOfRange("the compounding is yearly, half-yearly, quarterly, monthly, weekly or daily")
    n = PER_YEAR[frequency]
    count = term * n if unit == "years" else term * n / 12
    if count != count.to_integral_value() or not 1 <= count <= MAX_PERIODS:
        raise OutOfRange(f"the term must be a whole number of {frequency} periods, at most {MAX_PERIODS}")
    return int(count), n


def simple_interest(principal: Decimal, rate: Decimal, term: Decimal, unit: str) -> dict:
    _check(principal, rate, term, unit)
    with localcontext() as context:
        context.prec = 60
        years = term if unit == "years" else term / 12
        interest = principal * rate / 100 * years
        return {"interest": _money(interest), "total": _money(principal + interest),
                "steps": [f"{principal} × {rate} / 100 × {years.normalize():f} year(s) = {_money(interest)}"]}


def compound_interest(principal: Decimal, rate: Decimal, term: Decimal, unit: str, frequency: str) -> dict:
    _check(principal, rate, term, unit)
    count, n = _periods(term, unit, frequency)
    with localcontext() as context:
        context.prec = 60
        total = principal * (1 + rate / 100 / n) ** count
        return {"total": _money(total), "interest": _money(total - principal), "periods": count, "per_year": n,
                "steps": [f"{principal} × (1 + {rate} / 100 / {n})^{count} = {_money(total)}"]}


def loan_payment(principal: Decimal, rate: Decimal, term: Decimal, unit: str, frequency: str) -> dict:
    """The equal instalment that repays `principal` with interest over the term: P × i / (1 − (1 + i)^−N), i the rate for one period."""
    _check(principal, rate, term, unit)
    count, n = _periods(term, unit, frequency)
    with localcontext() as context:
        context.prec = 60
        i = rate / 100 / n
        payment = principal / count if i == 0 else principal * i / (1 - (1 + i) ** -count)
        paid = payment * count
        return {"payment": _money(payment), "payments": count, "per_year": n, "total_paid": _money(paid), "total_interest": _money(paid - principal),
                "steps": [f"{principal} × {i.normalize():f} / (1 − (1 + {i.normalize():f})^−{count}) = {_money(payment)} a period" if i != 0
                          else f"{principal} / {count} = {_money(payment)} a period (no interest)",
                          f"{_money(payment)} × {count} = {_money(paid)} paid in total, of which interest {_money(paid - principal)}"]}


def present_value(future: Decimal, rate: Decimal, term: Decimal, unit: str, frequency: str) -> dict:
    """What `future` due at the end of the term is worth now at the given annual rate: future / (1 + i)^N."""
    _check(future, rate, term, unit)
    count, n = _periods(term, unit, frequency)
    with localcontext() as context:
        context.prec = 60
        value = future / (1 + rate / 100 / n) ** count
        return {"value": _money(value), "discount": _money(future - value), "periods": count, "per_year": n,
                "steps": [f"{future} / (1 + {rate} / 100 / {n})^{count} = {_money(value)}"]}
