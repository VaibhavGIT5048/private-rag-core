"""The calculation engine (Epic 04 T4.1.6.4, .5, .8; design: docs/EPIC4-4.1.6-CALCULATION-DESIGN.md).

The model only reads and labels: it returns records whose every value is a piece of text copied from a page. This module checks
that text is on that page, reads the number in it, and does every sum with Decimal. Nothing is guessed: a value that is missing,
unreadable, unverified or in conflict is left out with its reason, and the result then says it is partial. Two currencies are
never added unless the person gave the rate. Pure functions: no model, network or database here.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

from APP.analysis import expression as ex
from APP.analysis import finance

MAX_RECORDS = 2000
MAX_DIGITS = 24
OPERATIONS = ("sum", "count", "average", "min", "max", "compare", "share", "ratio", "change",
              "median", "variance", "stdev", "quantile", "weighted_average", "add_tax", "remove_tax", "discount", "margin", "markup",
              "simple_interest", "compound_interest", "loan_payment", "present_value", "probability", "expected_value",
              "what_if", "scenarios", "trend", "expression", "convert_units")
MAX_SCENARIOS, MAX_MONTHS_AHEAD, MIN_PERIODS_FOR_TREND = 3, 24, 3
INTEREST_OPERATIONS = ("simple_interest", "compound_interest", "loan_payment", "present_value")
MAX_TAX_RATE = 1000                     # a tax or duty rate in percent; a discount is at most 100
BASES = ("sample", "population")       # what a variance or a deviation is of: the figures read are a sample, or all there is
PERCENT_OPERATIONS = ("share", "ratio", "change")
_SYMBOLS = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}
_CODES = ("INR", "USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "CNY", "SGD", "AED", "NZD", "HKD", "SEK", "NOK", "DKK", "ZAR")
# Currencies written with commas between thousands, so "INR 7,042" is seven thousand. A euro or an unmarked amount stays ambiguous.
_COMMA_GROUPING = frozenset(("INR", "USD", "GBP", "JPY", "AUD", "CAD", "SGD", "HKD", "NZD", "CNY", "AED"))
_CURRENCY = re.compile(r"(?<![A-Za-z])(?:" + "|".join(_CODES) + r")(?![A-Za-z])|Rs\.?(?![A-Za-z])|[₹$€£¥]")
_NUMBER = re.compile(r"\d[\d.,  ]*\d|\d")
_DATE_FORMATS = ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y")


class PlanError(ValueError):
    """The plan asks for something the engine does not do. Raised before anything is computed."""


class NeedsNumber(PlanError):
    """A calculation needs a number (a rate, a percentile) that the question does not state. It is never taken from the model: the
    answer asks for it."""


@dataclass(frozen=True)
class Amount:
    number: Decimal | None
    currency: str | None
    problem: str | None


# An amount written against its currency: "INR 57,417.62", "$-4.50", "1.234,56 EUR".
_SIGNED = r"-?\s?(?:" + _NUMBER.pattern + r")"
_AGAINST = re.compile(r"(?:(?:" + _CURRENCY.pattern + r")\s?\(?" + _SIGNED + r"\)?)|(?:\(?" + _SIGNED + r"\)?\s?(?:" + _CURRENCY.pattern + r"))")


def _unlabelled(text: str) -> str:
    """A value a model copied with its label (found on a real invoice: "TOTAL AMOUNT DUE INR 57,417.62") is read only where it
    cannot be mistaken: exactly one currency in the text and one number written against it; or, with no currency, one number
    after the label's last colon. Anything else is left as it is, to be reported unreadable, never guessed."""
    if len(_CURRENCY.findall(text)) == 1:
        against = [m.group(0) for m in _AGAINST.finditer(text)]
        return against[0] if len(against) == 1 else text
    if not _CURRENCY.search(text) and ":" in text:
        after = text.rsplit(":", 1)[1].strip()
        return after if re.fullmatch(r"\(?" + _SIGNED + r"\)?", after) else text
    return text


def parse_amount(raw: str, currency: str | None = None) -> Amount:
    """`currency` is the record's own stated currency, used when the amount itself names none."""
    text = _unlabelled((raw or "").strip())
    if not text:
        return Amount(None, None, "empty")
    found = [_SYMBOLS.get(m, "INR" if m.startswith("Rs") else m) for m in _CURRENCY.findall(text)]
    rest = _CURRENCY.sub(" ", text)
    if re.search(r"\d[eE][+-]?\d", rest):
        return Amount(None, None, "not_a_number")                      # scientific notation is not how amounts are written
    tokens = [t.strip() for t in _NUMBER.findall(rest)]
    if not tokens:
        return Amount(None, None, "not_a_number")
    if len(tokens) > 1:
        return Amount(None, None, "several_amounts")
    if len(set(found)) > 1:
        return Amount(None, None, "several_amounts")
    leftover = rest.replace(tokens[0], "", 1)
    negative = leftover.strip().startswith("-") or (text.startswith("(") and text.endswith(")"))
    if re.sub(r"[\s()\-.:]", "", leftover):
        return Amount(None, None, "not_a_number")
    known = found[0] if found else currency
    number, problem = _read_number(tokens[0].replace('\u00a0', ' ').replace(' ', ''), known in _COMMA_GROUPING)
    if problem:
        return Amount(None, None, problem)
    return Amount(-number if negative else number, known, None)


def _read_number(token: str, commas_group: bool = False) -> tuple[Decimal | None, str | None]:
    if len(re.sub(r"\D", "", token)) > MAX_DIGITS:
        return None, "too_large"
    dots, commas = token.count("."), token.count(",")
    if dots and commas:
        decimal_sep = "." if token.rfind(".") > token.rfind(",") else ","
        group_sep = "," if decimal_sep == "." else "."
        whole, _, fraction = token.rpartition(decimal_sep)
        if decimal_sep in whole or not _grouped(whole, group_sep):
            return None, "not_a_number"
        token = whole.replace(group_sep, "") + "." + fraction
    elif commas:
        whole, _, fraction = token.rpartition(",")
        if commas == 1 and len(fraction) == 3 and not commas_group:
            return None, "ambiguous_separator"                      # 1,234 is a thousand in one country and 1.234 in another
        if commas == 1 and len(fraction) in (1, 2):
            token = whole + "." + fraction
        elif _grouped(token, ","):
            token = token.replace(",", "")
        else:
            return None, "not_a_number"
    elif dots > 1:
        if not _grouped(token, "."):
            return None, "not_a_number"
        token = token.replace(".", "")
    try:
        number = Decimal(token)
    except InvalidOperation:
        return None, "not_a_number"
    return (number, None) if number.is_finite() else (None, "not_a_number")


def _grouped(whole: str, sep: str) -> bool:
    """Thousands groups of three (1,234,567), or the Indian lakh grouping (12,34,567)."""
    parts = whole.split(sep)
    if len(parts) == 1:
        return parts[0].isdigit()
    if not all(p.isdigit() for p in parts) or not 1 <= len(parts[0]) <= 3 or len(parts[-1]) != 3:
        return False
    middle = parts[1:-1]
    return all(len(p) == 3 for p in middle) or (len(parts[0]) <= 2 and all(len(p) == 2 for p in middle))


def parse_date(raw: str) -> date | None:
    text = re.sub(r"\s+", " ", (raw or "").strip())
    for candidate in dict.fromkeys((text, text.rsplit(":", 1)[-1].strip())):      # "Invoice date: 01 Nov 2026"
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return None                                                     # 05/11/2026 is May or November: never guessed


def verify(value: dict, pages: dict[int, str]) -> bool:
    """True if the value's text is on its page. Sets its exact place (page_char_start, page_char_end). A given place is used
    only to choose between several occurrences of the same text; it is never trusted on its own."""
    raw, page = value.get("raw"), value.get("page")
    if not isinstance(raw, str) or not raw or type(page) is not int or page not in pages:
        return False
    text, starts, at = pages[page], [], -1
    while (at := pages[page].find(raw, at + 1)) >= 0:
        starts.append(at)
    if not starts:
        return False
    given = value.get("page_char_start")
    if len(starts) > 1 and given not in starts:
        return False
    start = starts[0] if len(starts) == 1 else given
    value["page_char_start"], value["page_char_end"] = start, start + len(raw)
    return text[start:start + len(raw)] == raw


def _text(value: dict) -> str:
    return re.sub(r"\s+", " ", value.get("raw", "")).strip().casefold()


def _check_plan(records: list, plan: dict) -> None:
    if len(records) > MAX_RECORDS:
        raise PlanError(f"At most {MAX_RECORDS} records can be calculated at once.")
    for rule in plan.get("filters") or []:
        _check_filter(rule)
    operations = plan.get("operations") or []
    if not operations:
        raise PlanError("No calculation was asked for.")
    for op in operations:
        if op.get("op") not in OPERATIONS:
            raise PlanError(f"Unknown calculation: {op.get('op')!r}.")
        if op["op"] not in ("count", "share", "probability", "expression", "convert_units") + INTEREST_OPERATIONS and not op.get("field"):
            raise PlanError(f"{op['op']} needs a field.")
        if op["op"] in ("compare", "share") and not op.get("group_by"):
            raise PlanError(f"{op['op']} needs something to group by.")
        if op["op"] == "ratio" and (not isinstance(op.get("of"), str) or op["of"] == op["field"]):
            raise PlanError("A ratio needs a second field to divide by.")
        if op["op"] == "weighted_average" and (not isinstance(op.get("weight"), str) or op["weight"] == op["field"]):
            raise PlanError("A weighted average needs a second field to weight by.")
        if op["op"] in ("variance", "stdev") and op.get("basis") not in BASES:
            raise PlanError("A variance or deviation is of a sample or of a population.")
        if op["op"] == "quantile" and _percentile(op.get("p")) is None:
            raise PlanError("A percentile is a number from 0 to 100.")
        if op["op"] in ("add_tax", "remove_tax", "discount") and _bounded(op.get("rate"), 100 if op["op"] == "discount" else MAX_TAX_RATE) is None:
            raise PlanError("A rate is a number in percent" + (" from 0 to 100." if op["op"] == "discount" else f" up to {MAX_TAX_RATE}."))
        if op["op"] == "what_if" and _bounded(op.get("change"), 1000, low=-100) is None:
            raise PlanError("A what-if change is a percentage from -100 to 1000.")
        if op["op"] == "scenarios" and (not isinstance(op.get("growth"), list) or not 1 <= len(op["growth"]) <= MAX_SCENARIOS
                                        or any(_bounded(r, 1000, low=-100) is None for r in op["growth"])):
            raise PlanError(f"Scenarios take one to {MAX_SCENARIOS} percentages from -100 to 1000.")
        if op["op"] == "trend" and (not isinstance(op.get("by"), str) or op["by"] == op["field"] or type(op.get("ahead")) is not int
                                    or not 1 <= op["ahead"] <= MAX_MONTHS_AHEAD):
            raise PlanError(f"A trend needs a date field and a number of months ahead from 1 to {MAX_MONTHS_AHEAD}.")
        if op["op"] == "expression":
            try:
                ex.shape(op.get("expression"), {f["name"] for f in plan.get("fields") or () if f.get("type") in ("money", "number")})
            except ex.BadExpression as exc:
                raise PlanError(str(exc)) from None
        if op["op"] == "convert_units":
            if not (op.get("field") or _bounded(op.get("value"), ex.MAX_RESULT, low=-ex.MAX_RESULT) is not None):
                raise PlanError("A conversion needs a number you wrote or a figure from the document.")
            try:
                ex.convert(Decimal(1), op.get("from"), op.get("to"))
            except ex.BadExpression as exc:
                raise PlanError(str(exc)) from None
        if op["op"] in INTEREST_OPERATIONS:
            _check_interest(op)
        if op["op"] == "probability":
            if not isinstance(op.get("event"), dict):
                raise PlanError("A probability needs the event to count.")
            _check_filter(op["event"])
            if op.get("given") is not None:
                if not isinstance(op["given"], dict):
                    raise PlanError("A condition for a probability is a filter.")
                _check_filter(op["given"])
        if op["op"] == "expected_value" and (not isinstance(op.get("weight"), str) or op["weight"] == op["field"]):
            raise PlanError("An expected value needs the field that holds each outcome's probability.")
        if op["op"] in ("margin", "markup") and (not isinstance(op.get("cost"), str) or op["cost"] == op["field"]):
            raise PlanError(f"A {op['op']} needs the field that holds the cost.")
        if op["op"] == "change":
            for side in ("base", "compare"):
                if not isinstance(op.get(side), dict):
                    raise PlanError("A change needs the records to start from and the records to compare.")
                _check_filter(op[side])
        for currency, rate in (op.get("rates") or {}).items():
            try:
                if Decimal(str(rate)) <= 0:
                    raise InvalidOperation
            except InvalidOperation:
                raise PlanError(f"The rate for {currency} is not a positive number.") from None


def _record_currency(fields: dict) -> str | None:
    value = fields.get("currency")
    if not value or not value.get("_verified"):
        return None
    found = {_SYMBOLS.get(m, "INR" if m.startswith("Rs") else m) for m in _CURRENCY.findall(value["raw"])}
    return found.pop() if len(found) == 1 else None


def _check_filter(rule) -> None:
    try:
        if "pages" in rule:
            low, high = rule["pages"]
            if type(low) is not int or type(high) is not int:
                raise ValueError
            return
        if not isinstance(rule["field"], str) or not ({"equals", "from", "to"} & set(rule)):
            raise ValueError
        for edge in ("from", "to"):
            if edge in rule:
                date.fromisoformat(rule[edge])
    except (KeyError, TypeError, ValueError):
        raise PlanError("A filter could not be understood.") from None


def _matches(record: dict, filters: list) -> bool | None:
    """True or False, or None when the record lacks a field a filter needs (it is then left out with that reason)."""
    for rule in filters:
        if "pages" in rule:
            low, high = rule["pages"]
            if not any(low <= p <= high for p in record["pages"]):
                return False
            continue
        value = record["fields"].get(rule.get("field"))
        if value is None or not value.get("_verified"):
            return None
        if "equals" in rule and _text(value) != str(rule["equals"]).strip().casefold():
            return False
        if "from" in rule or "to" in rule:
            when = parse_date(value["raw"])
            if when is None:
                return None
            if ("from" in rule and when < date.fromisoformat(rule["from"])) or ("to" in rule and when > date.fromisoformat(rule["to"])):
                return False
    return True


def _label(text: str, at: int) -> str:
    """The words before a number on its line, without a currency in front of it: "Total INR 5.00" and "Total: 7.00" both give
    "total". How a document labels its amounts, so one printed like the ones used can be found."""
    before = text[text.rfind("\n", 0, at) + 1:at]
    before = re.sub(r"(?:" + _CURRENCY.pattern + r")\s*$", "", before.rstrip())
    return re.sub(r"[\W_]+", " ", before).strip().casefold()


MAX_UNACCOUNTED_SHOWN = 20


def _unaccounted(rows: list[dict], fields: list[str], pages: dict[int, str], unread: dict) -> list[tuple[int, str]]:
    """Amounts on read pages labelled like an amount that was used ("Total ...") that belong to no record: the model may have
    left a record out. A line item, a subtotal or tax has its own label and is not listed. (page, line) pairs."""
    taken, labels = defaultdict(list), set()
    for row in rows:
        for name, value in row["fields"].items():
            if value["_verified"]:
                taken[value["page"]].append((value["page_char_start"], value["page_char_end"]))
                numbers = list(_NUMBER.finditer(value["raw"]))
                digits = numbers[-1] if numbers else None               # the amount, after any label's own numbers ("(18%)")
                if name in fields and digits:
                    labels.add(_label(pages[value["page"]], value["page_char_start"] + digits.start()))
    labels.discard("")
    found = []
    for page, text in sorted(pages.items()):
        if page in unread or not labels:
            continue
        for number in _NUMBER.finditer(text):
            at = number.start()
            if any(s <= at < e for s, e in taken[page]) or _label(text, at) not in labels:
                continue
            line = text[text.rfind("\n", 0, at) + 1:].split("\n", 1)[0].strip()
            found.append((page, line[:80]))
    return found


_ADJUSTMENT = re.compile(r"discount|shipping|freight|delivery|rounding|round.?off|adjustment|credit|advance|deposit|fee|charge|previous balance", re.I)


def _adjusted(difference: Decimal, texts: list[str]) -> bool:
    """True when the record's pages write an adjustment (a discount, shipping, rounding…) of exactly the difference, on the amount's
    own line or the line above it (a scan often puts the label and the amount on two lines). The sign is not required: a discount is
    often printed without its minus."""
    for text in texts:
        lines = [line for line in text.split("\n") if line.strip()]
        for at, line in enumerate(lines):
            if not (_ADJUSTMENT.search(line) or at and _ADJUSTMENT.search(lines[at - 1])):
                continue
            for number in _NUMBER.findall(line):
                value, problem = _read_number(number.replace("\u00a0", "").replace(" ", ""), True)
                if not problem and value == abs(difference):
                    return True
    return False


def _q(number: Decimal, places: int) -> Decimal:
    return number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


# Every figure read has at most MAX_DIGITS digits, so a quotient of two of them, rounded to places, needs about twice that and a sum of
# MAX_RECORDS of them a few more. The default 28-digit arithmetic is narrower, so a ratio of a huge figure to a tiny one failed
# with an uncaught decimal error (pen test of PR 213, finding 1); this is wide enough for anything that can be read.
_PRECISION = 4 * MAX_DIGITS + 20


def compute(records: list[dict], plan: dict, pages: dict[int, str], unread: dict[int, str] | None = None) -> dict:
    """The calculation (see _compute) in wide arithmetic. A figure that still cannot be handled is the plan's problem: the answer says
    so in words instead of failing the request."""
    with localcontext() as context:
        context.prec = _PRECISION
        try:
            return _compute(records, plan, pages, unread)
        except ArithmeticError as exc:       # InvalidOperation and Overflow are both ArithmeticErrors
            raise PlanError("a figure here is too large or too small to calculate with") from exc


def _compute(records: list[dict], plan: dict, pages: dict[int, str], unread: dict[int, str] | None = None) -> dict:
    """Records: [{fields: {name: {raw, page, page_char_start?, page_char_end?, kind}}, pages: [...]}]. Plan: {operations,
    filters, key_fields}. Returns the result the person sees: computations with their inputs and steps, what was left out and
    why, warnings, coverage and whether the result is partial."""
    _check_plan(records, plan)
    unread = unread or {}
    warnings, excluded = [], []
    note = lambda code, message, **more: warnings.append({"code": code, "message": message, **more})
    # A summed value or a key is cited, so its exact place must be known. Other text (a currency, a vendor) only has to be on
    # its page: a real invoice writes "INR" many times, and which copy it came from changes nothing.
    exact = {f for op in plan["operations"] for f in _fields(op)} | set(plan.get("key_fields") or [])
    rows = []
    for index, record in enumerate(records):
        fields = {}
        for name, value in (record.get("fields") or {}).items():
            value = dict(value)
            if name not in exact and isinstance(value.get("raw"), str) and value["raw"] and type(value.get("page")) is int \
                    and value["raw"] in pages.get(value["page"], "") and value.get("page_char_start") is None:
                value["page_char_start"] = pages[value["page"]].find(value["raw"])
            value["_verified"] = verify(value, pages)
            fields[name] = value
        rows.append({"index": index, "fields": fields, "pages": sorted({int(p) for p in record.get("pages") or []})})

    kept = []
    for row in rows:
        verdict = _matches(row, plan.get("filters") or [])
        if verdict is None:
            excluded.append({"record": row["index"], "field": None, "reason": "filter_field_missing"})
        elif verdict:
            kept.append(row)

    # One record per key (T4.1.6.3): the same invoice seen twice is counted once; one key with different amounts is a conflict.
    money_fields = sorted({f for op in plan["operations"] for f in _fields(op)})
    def amounts(row):
        return tuple(parse_amount(row["fields"][f]["raw"], _record_currency(row["fields"])).number if f in row["fields"] else None for f in money_fields)
    keys = plan.get("key_fields") or []
    groups = defaultdict(list)
    for row in kept:
        key = tuple(_text(row["fields"][k]) if k in row["fields"] and row["fields"][k]["_verified"] else None for k in keys)
        groups[key if keys and None not in key else ("row", row["index"])].append(row)
    unique, conflicted = [], False
    for key, same in groups.items():
        # Copies conflict only when two of them state different amounts. A copy without an amount contradicts nothing: it is a
        # part of the record (on the owner's real invoice, page 1 carries only a page subtotal and page 2 the total).
        stated = [{a[i] for a in map(amounts, same) if a[i] is not None} for i in range(len(money_fields))]
        # They must also agree on every name and date they both state: one key on two different records is a conflict.
        kinds = {f["name"]: f["type"] for f in plan.get("fields") or ()}
        named = [{_text(r["fields"][n]) for r in same if n in r["fields"] and r["fields"][n]["_verified"]}
                 for n, kind in kinds.items() if kind in ("text", "date")]
        if len(same) > 1 and any(len(values) > 1 for values in named):
            stated.append({"disagree", "disagree-too"})
        if len(same) == 1:
            unique.append(same[0])
        elif all(len(values) <= 1 for values in stated):
            base = max(same, key=lambda r: sum(a is not None for a in amounts(r)))
            merged = {**base, "fields": dict(base["fields"]), "pages": sorted({p for r in same for p in r["pages"]})}
            for other in same:
                for name, value in other["fields"].items():
                    merged["fields"].setdefault(name, value)
            unique.append(merged)
            if any(sum(amounts(r)[i] is not None for r in same) > 1 for i in range(len(money_fields))):      # an amount written twice
                note("duplicate_record", "The same record appears more than once; it was counted once.",
                     records=[r["index"] for r in same], pages=merged["pages"])
        else:
            conflicted = True
            excluded.extend({"record": r["index"], "field": None, "reason": "conflict"} for r in same)
            note("conflicting_records", "Records with the same key disagree on an amount, a name or a date. Neither was used.",
                 records=[r["index"] for r in same], pages=sorted({p for r in same for p in r["pages"]}))

    # A record's own lines that do not add up to its stated total (T4.1.6.8).
    for row in unique:
        parts = [row["fields"].get(k) for k in ("subtotal", "tax", "total")]
        if all(p and p["_verified"] for p in parts):
            sub, tax, total = (parse_amount(p["raw"], _record_currency(row["fields"])) for p in parts)
            if None not in (sub.number, tax.number, total.number) and len({sub.currency, tax.currency, total.currency} - {None}) <= 1 \
                    and sub.number + tax.number != total.number \
                    and not _adjusted(total.number - sub.number - tax.number, [pages.get(p, "") for p in row["pages"]]):
                note("total_mismatch", f"Subtotal {sub.number} + tax {tax.number} is not the stated total {total.number}.",
                     records=[row["index"]], pages=row["pages"])

    # One printed amount belongs to one record. If two records point at the same text (the model repeating or inventing a
    # record), which one it is cannot be told, so neither uses it.
    used = defaultdict(list)
    for row in unique:
        for name in money_fields:
            value = row["fields"].get(name)
            if value and value["_verified"]:
                used[(name, value["page"], value["page_char_start"])].append(row)
    for (name, page, _), owners in used.items():
        if len(owners) > 1:
            note("shared_amount", "One amount on a page was given to more than one record, so it was not used.",
                 records=[r["index"] for r in owners], pages=[page])
            for row in owners:
                row["fields"][name]["_shared"] = True

    # T4.1.6.8: a record the model left out. Its amount is on a read page, labelled like the amounts used, and in no record. It is
    # named, and the result is partial: a total never looks complete when part of it may be missing.
    missed = _unaccounted(rows, money_fields, pages, unread)
    if missed:
        shown = "; ".join(f"“{line}”" for _, line in missed[:MAX_UNACCOUNTED_SHOWN])        # the pages are listed after it
        more = f" and {len(missed) - MAX_UNACCOUNTED_SHOWN} more" if len(missed) > MAX_UNACCOUNTED_SHOWN else ""
        note("unaccounted_amounts", f"These amounts are printed like the ones used but are in no record, so a record may be missing "
             f"from the figures: {shown}{more}.", pages=sorted({page for page, _ in missed}))

    computations, left_out = [], set()
    for op in plan["operations"]:
        if op["op"] == "count":
            computations.append({"op": "count", "field": None, "currency": None, "group": None, "value": str(len(unique)),
                                 "inputs": [{"record": r["index"]} for r in unique], "steps": [f"{len(unique)} records"]})
            continue
        field, group_by = op.get("field"), op.get("group_by")

        def leave_out(row, field, reason, value=None, amount=None):
            if (row["index"], field) not in left_out:
                left_out.add((row["index"], field))
                excluded.append({"record": row["index"], "field": field, "reason": reason,
                                 **({"problem": amount.problem} if reason == "unreadable" else {}),
                                 **({"raw": value["raw"], "page": value.get("page")} if value else {})})

        def read(row, field):
            """(the value's input, its currency), or None after leaving the record out with the reason."""
            value = row["fields"].get(field)
            reason = "missing" if value is None else "unverified" if not value["_verified"] else "shared" if value.get("_shared") else None
            amount = None if reason else parse_amount(value["raw"], _record_currency(row["fields"]))
            if amount is not None and amount.problem:
                reason = "unreadable"
            if reason:
                leave_out(row, field, reason, value, amount)
                return None
            return ({"record": row["index"], "page": value["page"], "raw": value["raw"], "page_char_start": value["page_char_start"],
                     "page_char_end": value["page_char_end"], "value": amount.number}, amount.currency)

        if op["op"] == "ratio":
            computations.extend(_ratio(field, op["of"], unique, read, leave_out, note))
            continue
        if op["op"] in INTEREST_OPERATIONS:
            computations.extend(_interest(op, unique, read, note))
            continue
        if op["op"] == "probability":
            computations.extend(_probability(op, unique, leave_out, note))
            continue
        if op["op"] in ("expression", "convert_units"):
            computations.extend(_expression(op, unique, read, note))
            continue
        if op["op"] == "trend":
            computations.extend(_trend(field, op["by"], op["ahead"], unique, read, leave_out, note))
            continue
        if op["op"] == "expected_value":
            computations.extend(_expected(field, op["weight"], unique, read, leave_out, note))
            continue
        if op["op"] in ("margin", "markup"):
            computations.extend(_margins(op["op"], field, op["cost"], unique, read, leave_out, note))
            continue
        if op["op"] == "weighted_average":
            computations.extend(_weighted(field, op["weight"], unique, read, leave_out, note))
            continue
        rows_used = unique
        if op["op"] == "change":
            sides = {}
            for side in ("base", "compare"):
                sides[side] = []
                for row in unique:
                    verdict = _matches(row, [op[side]])
                    if verdict is None:
                        leave_out(row, op[side].get("field"), "filter_field_missing")
                    elif verdict:
                        sides[side].append(row["index"])
            rows_used = [r for r in unique if r["index"] in sides["base"] or r["index"] in sides["compare"]]
        buckets = defaultdict(list)
        for row in rows_used:
            found = read(row, field) if field else ({"record": row["index"], "value": Decimal(1)}, None)   # a share of records counts them
            if found is None:
                continue
            item, currency = found
            group = row["fields"][group_by]["raw"].strip() if group_by and group_by in row["fields"] else None
            buckets[(group, currency)].append(item)
        if len({c for _, c in buckets}) > 1:
            note("mixed_currencies", "These values are in different currencies; each currency is totalled on its own.", field=field)
        if op["op"] == "share":
            for currency in sorted({c for _, c in buckets}, key=str):
                made = _share(field, currency, {g: items for (g, c), items in buckets.items() if c == currency})
                if made is None:
                    note("zero_whole", f"The {field} values in {currency or 'an unnamed currency'} add up to zero or less, so no share of them can be given.", field=field)
                else:
                    computations.append(made)
            continue
        if op["op"] == "change":
            for currency in sorted({c for _, c in buckets}, key=str):
                items = [i for (_, c), its in buckets.items() if c == currency for i in its]
                made = _change(field, currency, [i for i in items if i["record"] in sides["base"]],
                               [i for i in items if i["record"] in sides["compare"]])
                if made["value"] is None:
                    if Decimal(made["base_value"]) == 0:
                        note("no_baseline", "Nothing was found to start from, so only the difference is given, not a percentage.", field=field)
                    else:
                        note("negative_baseline", "The starting figure is below zero, so a percentage change would mislead; only the difference is given.", field=field)
                computations.append(made)
            continue
        if op["op"] == "compare":
            for currency in sorted({c for _, c in buckets}, key=str):
                groups_here = {g: items for (g, c), items in buckets.items() if c == currency}
                if len(groups_here) < 2:
                    note("nothing_to_compare", f"Only one group has values in {currency or 'an unnamed currency'}, so there is nothing to compare it with.", field=field)
                computations.append(_compare(field, currency, groups_here))
        else:
            for (group, currency), inputs in sorted(buckets.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
                made = _calculate(op["op"], field, group, currency, inputs, op)
                if made["value"] is None:
                    note("too_few", f"A {op.get('basis', '')} {op['op']} of {field} needs at least two figures.".replace("  ", " "), field=field)
                computations.append(made)
        target = op.get("convert_to")
        if target and op["op"] == "sum" and buckets:          # nothing to convert: no converted total, least of all a zero
            rates = {k: Decimal(str(v)) for k, v in (op.get("rates") or {}).items()}
            needed = sorted({c for _, c in buckets if c not in (target, None) and c not in rates})
            if any(c is None for _, c in buckets):
                note("unknown_currency", "Some amounts name no currency, so they cannot be converted or added to another currency.", field=field)
            elif needed:
                note("rate_needed", f"Give the rate for {', '.join(needed)} to {target} to add them together. No rate is assumed.", field=field)
            else:
                computations.append(_convert(field, target, rates, [i for (_, c), items in buckets.items() for i in items
                                                                    for i in [dict(i, currency=c)]]))
    coverage = {"pages_total": len(pages), "pages_read": len(pages) - len([p for p in unread if p in pages]),
                "unread": [{"page": p, "reason": r} for p, r in sorted(unread.items())],
                "pages_without_records": sorted(p for p in pages if p not in unread and not any(p in r["pages"] for r in rows))}
    return {"computations": computations, "excluded": excluded, "warnings": warnings, "coverage": coverage,
            "records": [{"record": r["index"], "pages": r["pages"],
                         "fields": {k: {key: v[key] for key in ("raw", "page", "page_char_start", "page_char_end") if key in v} | {"verified": v["_verified"]}
                                    for k, v in r["fields"].items()}} for r in unique],
            "partial": bool(excluded or conflicted or unread or missed)}


def _fields(op: dict) -> list[str]:
    """The fields a calculation reads: its own, and for a ratio the one it divides by."""
    if op.get("op") == "expression":
        return _expression_names(op)
    second = op.get("of") if op.get("op") == "ratio" else op.get("weight") if op.get("op") in ("weighted_average", "expected_value") else \
        op.get("cost") if op.get("op") in ("margin", "markup") else None
    return [f for f in (op.get("field"), second) if isinstance(f, str) and f]


def _bounded(value, top: int, low: int = 0) -> Decimal | None:
    """A number from `low` (0) to `top`, or None (a word, a boolean, NaN or anything out of range is not one)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and low <= number <= top else None


def _expression_names(op: dict) -> list[str]:
    """The fields an expression refers to (from its text alone); a text that is not an expression refers to none and fails its own check."""
    text = op.get("expression")
    if not isinstance(text, str):
        raise PlanError("An expression is text.")
    try:
        return sorted({v for kind, v in ex._tokens(text) if kind == "name"} - {"sqrt", "root"})
    except ex.BadExpression as exc:
        raise PlanError(str(exc)) from None


def needs_pages(op: dict) -> bool:
    """False for a calculation whose every figure is in the question: no page has to be read for it."""
    if op.get("op") == "expression":
        return bool(_expression_names(op))
    if op.get("op") in INTEREST_OPERATIONS or op.get("op") == "convert_units":
        return bool(op.get("field"))
    return True


def _percentile(p) -> Decimal | None:
    return _bounded(p, 100)


def _shown(number: Decimal):
    """A rate or percentile as the person wrote it: 18, or 12.5."""
    return int(number) if number == number.to_integral_value() else float(number)


def _percent(part: Decimal, whole: Decimal) -> Decimal:
    return _q(part / whole * 100, 2)


def _as_text(inputs: list[dict]) -> list[dict]:
    return [{k: (str(v) if k == "value" else v) for k, v in i.items()} for i in inputs]


def _share(field: str, currency, groups: dict) -> dict | None:
    """Each group's total and its share of the whole, highest first. Its value is the whole. None when the whole is not above zero."""
    whole = sum((i["value"] for items in groups.values() for i in items), Decimal(0))
    if whole <= 0:
        return None
    totals = sorted(((sum((i["value"] for i in items), Decimal(0)), group or "(not stated)") for group, items in groups.items()),
                    key=lambda pair: (-pair[0], pair[1]))
    ranking = [{"group": group, "value": str(total), "share": str(_percent(total, whole))} for total, group in totals]
    steps = [f"{r['value']} / {whole} × 100 = {r['share']}% ({r['group']})" for r in ranking]
    return {"op": "share", "field": field, "currency": currency, "group": None, "value": str(whole), "unit": "percent",
            "ranking": ranking, "inputs": _as_text([i for items in groups.values() for i in items]), "steps": steps}


def _ratio(field: str, of: str, rows: list[dict], read, leave_out, note) -> list[dict]:
    """field / of as a percentage, over the records where both are read and in one currency; one result per currency."""
    sides = defaultdict(lambda: ([], []))
    for row in rows:
        top, bottom = read(row, field), read(row, of)
        if top is None or bottom is None:
            continue
        if top[1] != bottom[1]:
            leave_out(row, of, "mixed_currency")
            continue
        sides[top[1]][0].append(top[0])
        sides[top[1]][1].append(bottom[0])
    if len(sides) > 1:
        note("mixed_currencies", "These values are in different currencies; each currency is worked out on its own.", field=field)
    made = []
    for currency in sorted(sides, key=str):
        tops, bottoms = sides[currency]
        part, whole = sum((i["value"] for i in tops), Decimal(0)), sum((i["value"] for i in bottoms), Decimal(0))
        if whole == 0:
            note("zero_whole", f"The {of} values add up to zero, so {field} cannot be given as a share of them.", field=field)
            continue
        value = _percent(part, whole)
        made.append({"op": "ratio", "field": field, "of": of, "currency": currency, "group": None, "value": str(value), "unit": "percent",
                     "part": str(part), "whole": str(whole), "inputs": _as_text(tops + bottoms),
                     "steps": [f"{field}: {' + '.join(str(i['value']) for i in tops)} = {part}",
                               f"{of}: {' + '.join(str(i['value']) for i in bottoms)} = {whole}",
                               f"{part} / {whole} × 100 = {value}%"]})
    return made


def _change(field: str, currency, base: list[dict], compare: list[dict]) -> dict:
    """The compared total against the starting total: the difference always, the percentage only from a starting total above zero."""
    start, end = sum((i["value"] for i in base), Decimal(0)), sum((i["value"] for i in compare), Decimal(0))
    difference = end - start
    steps = [f"start: {' + '.join(str(i['value']) for i in base) or 'nothing'} = {start}",
             f"compared: {' + '.join(str(i['value']) for i in compare) or 'nothing'} = {end}"]
    value = None
    if start > 0:
        value = _percent(difference, start)
        steps.append(f"({end} - {start}) / {start} × 100 = {value}%")
    else:
        steps.append(f"{end} - {start} = {difference}")
    return {"op": "change", "field": field, "currency": currency, "group": None, "value": None if value is None else str(value),
            "unit": "percent", "base_value": str(start), "compare_value": str(end), "difference": str(difference),
            "inputs": _as_text(base + compare), "steps": steps}


def _weighted(field: str, weight: str, rows: list[dict], read, leave_out, note) -> list[dict]:
    """sum(value × weight) / sum(weight) over the records where both are read, one result per currency of the value."""
    pairs = defaultdict(list)
    for row in rows:
        value, w = read(row, field), read(row, weight)
        if value is None or w is None:
            continue
        if w[0]["value"] < 0:
            leave_out(row, weight, "negative_weight")
            continue
        pairs[value[1]].append((value[0], w[0]))
    if len(pairs) > 1:
        note("mixed_currencies", "These values are in different currencies; each currency is worked out on its own.", field=field)
    made = []
    for currency in sorted(pairs, key=str):
        items = pairs[currency]
        whole = sum((w["value"] for _, w in items), Decimal(0))
        if whole == 0:
            note("zero_weight", f"The {weight} values add up to zero, so {field} cannot be averaged by them.", field=field)
            continue
        top = sum((v["value"] * w["value"] for v, w in items), Decimal(0))
        places = max((-v["value"].as_tuple().exponent for v, _ in items), default=0)
        result = _q(top / whole, max(places, 2))
        weighted_sum = " + ".join(str(v["value"]) + " × " + str(w["value"]) for v, w in items)
        weights = " + ".join(str(w["value"]) for _, w in items)
        made.append({"op": "weighted_average", "field": field, "weight": weight, "currency": currency, "group": None, "value": str(result),
                     "inputs": _as_text([i for pair in items for i in pair]),
                     "steps": [f"({weighted_sum}) / ({weights}) = {result}"]})
    return made


def _check_interest(op: dict) -> None:
    """Every input of an interest, loan or present-value calculation is checked before any is used (APP/analysis/finance.py)."""
    rate, term = _bounded(op.get("rate"), finance.MAX_RATE), _bounded(op.get("term"), finance.MAX_PERIODS)
    if rate is None or term is None or term == 0 or op.get("unit") not in finance.UNITS or op.get("frequency") not in finance.PER_YEAR:
        raise PlanError("An interest calculation needs a rate, a term in years or months, and a compounding period.")
    if not op.get("field") and _bounded(op.get("principal"), finance.MAX_PRINCIPAL) is None:
        raise PlanError("An interest calculation needs an amount: a figure in the document or a number you wrote.")
    try:
        finance._periods(term, op["unit"], op["frequency"])
    except finance.OutOfRange as exc:
        raise PlanError(str(exc)) from None


def _interest(op: dict, rows: list[dict], read, note) -> list[dict]:
    """Interest, a loan payment or a present value on an amount read from the pages (one result per currency) or one the person wrote."""
    if op.get("field"):
        by_currency = defaultdict(list)
        for row in rows:
            found = read(row, op["field"])
            if found is not None:
                by_currency[found[1]].append(found[0])
        starts = [(currency, sum((i["value"] for i in items), Decimal(0)), items) for currency, items in sorted(by_currency.items(), key=lambda kv: str(kv[0]))]
        if len(starts) > 1:
            note("mixed_currencies", "These values are in different currencies; each currency is worked out on its own.", field=op["field"])
    else:
        starts = [(None, Decimal(str(op["principal"])), [])]
    rate, term = Decimal(str(op["rate"])), Decimal(str(op["term"]))
    kind, unit, frequency = op["op"], op["unit"], op["frequency"]
    made = []
    for currency, amount, items in starts:
        try:
            if kind == "simple_interest":
                got, main = finance.simple_interest(amount, rate, term, unit), "interest"
            elif kind == "compound_interest":
                got, main = finance.compound_interest(amount, rate, term, unit, frequency), "interest"
            elif kind == "loan_payment":
                got, main = finance.loan_payment(amount, rate, term, unit, frequency), "payment"
            else:
                got, main = finance.present_value(amount, rate, term, unit, frequency), "value"
        except finance.OutOfRange as exc:
            raise PlanError(str(exc)) from None
        made.append({"op": kind, "field": op.get("field"), "currency": currency, "group": None, "value": got[main], "amount": str(amount),
                     "rate": _shown(rate), "term": _shown(term), "unit": unit, "frequency": frequency, "frequency_stated": bool(op.get("frequency_stated")),
                     **{k: v for k, v in got.items() if k not in ("steps", main)}, "inputs": _as_text(items), "steps": got["steps"]})
    return made


def _expression(op: dict, rows: list[dict], read, note) -> list[dict]:
    """An expression over figures from the pages (their sums) or numbers the person wrote, or a unit conversion, one result per currency."""
    convert = op["op"] == "convert_units"
    names = [op["field"]] if convert and op.get("field") else [] if convert else _expression_names(op)
    sums = {}
    for name in names:
        per_currency = defaultdict(list)
        for row in rows:
            found = read(row, name)
            if found is not None:
                per_currency[found[1]].append(found[0])
        sums[name] = per_currency
    if names:
        shared = set.intersection(*(set(s) for s in sums.values())) if sums else set()
        if len({c for s in sums.values() for c in s}) > 1 and not shared:
            note("mixed_currencies", "These values are in different currencies, so they cannot be combined in one expression.")
        currencies = sorted(shared, key=str)
    else:
        currencies = [None]
    made = []
    for currency in currencies:
        values = {n: sum((i["value"] for i in sums[n][currency]), Decimal(0)) for n in names}
        items = [i for n in names for i in sums[n][currency]]
        try:
            if convert:
                got = ex.convert(values[op["field"]] if names else Decimal(str(op["value"])), op["from"], op["to"])
                extra = {"unit": got["unit"], "from_unit": got["from_unit"], "numbers": []}
            else:
                got = ex.evaluate(op["expression"], values)
                extra = {"expression": op["expression"].strip(), "numbers": got["numbers"]}
        except ex.BadExpression as exc:
            raise PlanError(str(exc)) from None
        made.append({"op": op["op"], "field": op.get("field"), "currency": currency, "group": None, "value": got["value"], **extra,
                     "inputs": _as_text(items), "steps": got["steps"]})
    return made


def _trend(field: str, by: str, ahead: int, rows: list[dict], read, leave_out, note) -> list[dict]:
    """A straight line (least squares) through the monthly totals of `field`, carried `ahead` months past the last month read. An
    estimate from the records read, kept apart from the totals they state. A month with no record is a gap in the line, not a zero."""
    months = defaultdict(lambda: defaultdict(Decimal))
    inputs = defaultdict(list)
    for row in rows:
        found = read(row, field)
        if found is None:
            continue
        stamp = row["fields"].get(by)
        when = parse_date(stamp["raw"]) if stamp and stamp.get("_verified") else None
        if when is None:
            leave_out(row, by, "unreadable_date" if stamp else "missing")
            continue
        months[found[1]][when.year * 12 + when.month - 1] += found[0]["value"]
        inputs[found[1]].append(found[0])
    made = []
    for currency in sorted(months, key=str):
        series = sorted(months[currency].items())
        if len(series) < MIN_PERIODS_FOR_TREND:
            note("too_few_periods", f"A trend needs at least {MIN_PERIODS_FOR_TREND} different months; {len(series)} found.", field=field)
            continue
        first = series[0][0]
        xs, ys = [Decimal(m - first) for m, _ in series], [v for _, v in series]
        n = Decimal(len(series))
        sx, sy = sum(xs), sum(ys)
        sxy, sxx = sum(x * y for x, y in zip(xs, ys)), sum(x * x for x in xs)
        slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
        intercept = (sy - slope * sx) / n
        last = series[-1][0]
        target = Decimal(last - first + ahead)
        value = _q(intercept + slope * target, 2)
        period = lambda index: f"{index // 12:04d}-{index % 12 + 1:02d}"
        made.append({"op": "trend", "field": field, "by": by, "currency": currency, "group": None, "value": str(value), "points": len(series),
                     "first_period": period(first), "last_period": period(last), "next_period": period(last + ahead), "ahead": ahead,
                     "slope": str(_q(slope, 2)), "series": [{"period": period(m), "value": str(v)} for m, v in series],
                     "inputs": _as_text(inputs[currency]),
                     "steps": [f"straight line through {len(series)} monthly totals, {period(first)} to {period(last)}: slope {_q(slope, 2)} a month, "
                               f"intercept {_q(intercept, 2)}", f"{_q(intercept, 2)} + {_q(slope, 2)} × {target} = {value} for {period(last + ahead)}"]})
    return made


def _probability(op: dict, rows: list[dict], leave_out, note) -> list[dict]:
    """How often an event happened among the records read: its count over the count of the records given (all of them when none is
    given). An observed frequency of those records, not a prediction. A record that lacks the field it is judged by is left out."""
    pool = []
    for row in rows:
        verdict = True if not op.get("given") else _matches(row, [op["given"]])
        if verdict is None:
            leave_out(row, op["given"].get("field"), "filter_field_missing")
        elif verdict:
            pool.append(row)
    hits, counted = [], []
    for row in pool:
        verdict = _matches(row, [op["event"]])
        if verdict is None:
            leave_out(row, op["event"].get("field"), "filter_field_missing")
            continue
        counted.append(row)
        if verdict:
            hits.append(row)
    if not counted:
        note("empty_population", "No record could be counted for that probability.")
        return []
    value = _percent(Decimal(len(hits)), Decimal(len(counted)))
    return [{"op": "probability", "field": None, "currency": None, "group": None, "value": str(value), "unit": "percent", "successes": len(hits),
             "population": len(counted), "conditional": bool(op.get("given")), "inputs": [{"record": r["index"]} for r in counted],
             "steps": [f"{len(hits)} / {len(counted)} × 100 = {value}%"]}]


def _expected(field: str, weight: str, rows: list[dict], read, leave_out, note) -> list[dict]:
    """The probability-weighted sum of the outcomes' values. The probabilities must each be from 0 to 1 (or 0 to 100) and add up to 1
    (or 100); otherwise no value is given."""
    items = defaultdict(list)
    for row in rows:
        value, chance = read(row, field), read(row, weight)
        if value is None or chance is None:
            continue
        if not 0 <= chance[0]["value"] <= 100:
            leave_out(row, weight, "not_a_probability")
            continue
        items[value[1]].append((value[0], chance[0]))
    made = []
    for currency in sorted(items, key=str):
        pairs = items[currency]
        total = sum((c["value"] for _, c in pairs), Decimal(0))
        scale = Decimal(1) if abs(total - 1) <= Decimal("0.001") else Decimal(100) if abs(total - 100) <= Decimal("0.1") else None
        if scale is None or (scale == 1 and any(c["value"] > 1 for _, c in pairs)):
            note("probabilities_do_not_add_up", f"The {weight} values add up to {total}, not 1 (or 100%), so no expected value can be given.", field=field)
            continue
        expected = _q(sum((v["value"] * c["value"] / scale for v, c in pairs), Decimal(0)), 2)
        mark = "" if scale == 1 else "%"
        made.append({"op": "expected_value", "field": field, "weight": weight, "currency": currency, "group": None, "value": str(expected),
                     "inputs": _as_text([i for pair in pairs for i in pair]),
                     "steps": [" + ".join(f"{v['value']} × {c['value']}{mark}" for v, c in pairs) + f" = {expected}"]})
    return made


def _margins(kind: str, field: str, cost: str, rows: list[dict], read, leave_out, note) -> list[dict]:
    """Profit as a percentage of the price (a margin) or of the cost (a markup), over the records where both are read, in one currency."""
    sides = defaultdict(lambda: ([], []))
    for row in rows:
        price, spent = read(row, field), read(row, cost)
        if price is None or spent is None:
            continue
        if price[1] != spent[1]:
            leave_out(row, cost, "mixed_currency")
            continue
        sides[price[1]][0].append(price[0])
        sides[price[1]][1].append(spent[0])
    if len(sides) > 1:
        note("mixed_currencies", "These values are in different currencies; each currency is worked out on its own.", field=field)
    made = []
    for currency in sorted(sides, key=str):
        prices, costs = sides[currency]
        price, spent = sum((i["value"] for i in prices), Decimal(0)), sum((i["value"] for i in costs), Decimal(0))
        base, base_name = (price, field) if kind == "margin" else (spent, cost)
        if base == 0:
            note("zero_whole", f"The {base_name} values add up to zero, so a {kind} over them cannot be given.", field=field)
            continue
        profit = price - spent
        value = _percent(profit, base)
        made.append({"op": kind, "field": field, "cost": cost, "currency": currency, "group": None, "value": str(value), "unit": "percent",
                     "price": str(price), "cost_value": str(spent), "profit": str(profit), "base": base_name, "base_value": str(base), "inputs": _as_text(prices + costs),
                     "steps": [f"profit: {price} − {spent} = {profit}", f"{profit} / {base} × 100 = {value}% (over the {base_name})"]})
    return made


def _exact(number: Decimal, places: int) -> Decimal:
    """number shown with at least `places` decimals and as many more as it really has (a median of two cents is half a cent)."""
    needed = max(0, -number.normalize().as_tuple().exponent) if number else 0
    return _q(number, max(places, needed))


def _calculate(op: str, field: str, group, currency, inputs: list[dict], spec: dict | None = None) -> dict:
    spec = spec or {}
    values = [i["value"] for i in inputs]
    places = max((-v.as_tuple().exponent for v in values), default=0)
    places = max(places, 0)
    shown = [f"{v}" for v in values]
    if op == "sum":
        total = sum(values, Decimal(0))
        result, steps = total, [f"{' + '.join(shown)} = {total}"]
    elif op == "average":
        total = sum(values, Decimal(0))
        result = _q(total / len(values), places)
        steps = [f"({' + '.join(shown)}) / {len(values)} = {result}"]
    elif op == "median":
        ordered, n = sorted(values), len(values)
        result = ordered[n // 2] if n % 2 else _exact((ordered[n // 2 - 1] + ordered[n // 2]) / 2, places)
        steps = [f"middle of {n} figures in order ({', '.join(map(str, ordered))}) = {result}"]
    elif op in ("variance", "stdev"):
        basis, n = spec.get("basis", "sample"), len(values)
        extra = {"basis": basis}
        if n < (2 if basis == "sample" else 1):
            result, steps = None, [f"a {basis} {op} needs at least {2 if basis == 'sample' else 1} figures; {n} found"]
        else:
            mean = sum(values, Decimal(0)) / n
            spread = sum(((v - mean) ** 2 for v in values), Decimal(0)) / (n - 1 if basis == "sample" else n)
            result = _q(spread if op == "variance" else spread.sqrt(), max(places, 2))
            steps = [f"mean of {n} figures = {_q(mean, max(places, 2))}; sum of squared distances from the mean / {n - 1 if basis == 'sample' else n} "
                     f"({basis}){'' if op == 'variance' else ', square root'} = {result}"]
    elif op in ("what_if", "scenarios"):
        base = sum(values, Decimal(0))
        extra = {"base_value": str(base)}
        if op == "what_if":
            change = _bounded(spec["change"], 1000, low=-100)
            result = _q(base * (1 + change / 100), 2)
            extra.update(change=_shown(change), difference=str(result - base))
            steps = [f"{base} × (1 {'+' if change >= 0 else '−'} {abs(change)} / 100) = {result}"]
        else:
            rates = sorted(_bounded(r, 1000, low=-100) for r in spec["growth"])
            names = {1: ["base"], 2: ["low", "high"], 3: ["low", "base", "high"]}[len(rates)]
            built = [{"name": n, "rate": _shown(r), "value": str(_q(base * (1 + r / 100), 2))} for n, r in zip(names, rates)]
            extra["scenarios"] = built
            result = base
            steps = [f"{base} × (1 + {s['rate']} / 100) = {s['value']} ({s['name']})" for s in built]
    elif op in ("add_tax", "remove_tax", "discount"):
        rate, base = _bounded(spec["rate"], 100 if op == "discount" else MAX_TAX_RATE), sum(values, Decimal(0))
        factor = 1 + rate / 100 if op != "discount" else 1 - rate / 100
        result = _q(base / factor if op == "remove_tax" else base * factor, 2)
        shown_rate = _shown(rate)
        extra = {"rate": shown_rate, "base_value": str(base)}
        if op == "remove_tax":
            extra["tax_value"] = str(base - result)
            steps = [f"{base} / (1 + {shown_rate} / 100) = {result}", f"tax: {base} − {result} = {base - result}"]
        elif op == "add_tax":
            steps = [f"{base} × (1 + {shown_rate} / 100) = {result}"]
        else:
            extra["discount_value"] = str(base - result)
            steps = [f"{base} × (1 − {shown_rate} / 100) = {result}", f"discount: {base} − {result} = {base - result}"]
    elif op == "quantile":
        p, ordered = _percentile(spec["p"]), sorted(values)
        position = (len(ordered) - 1) * p / 100
        low = int(position)
        low_value = ordered[low]
        high_value = ordered[min(low + 1, len(ordered) - 1)]
        result = _q(low_value + (position - low) * (high_value - low_value), max(places, 2))
        extra = {"p": _shown(p)}
        steps = [f"percentile {p} of {len(ordered)} figures in order: position (n − 1) × p / 100 = {position}; "
                 f"{low_value} + {position - low} × ({high_value} − {low_value}) = {result}"]
    else:
        result = (min if op == "min" else max)(values)
        steps = [f"{op} of {', '.join(shown)} = {result}"]
    return {"op": op, "field": field, "currency": currency, "group": group, "value": None if result is None else str(result),
            **(extra if op in ("variance", "stdev", "quantile", "add_tax", "remove_tax", "discount", "what_if", "scenarios") else {}),
            "inputs": [{k: (str(v) if k == "value" else v) for k, v in i.items()} for i in inputs], "steps": steps}


def _compare(field: str, currency, groups: dict) -> dict:
    """Each group's total, highest first, with how far below the highest it is. Its value is the spread (highest - lowest)."""
    totals = sorted(((sum((i["value"] for i in items), Decimal(0)), group or "(not stated)") for group, items in groups.items()),
                    key=lambda pair: (-pair[0], pair[1]))
    top, ranking, steps = totals[0][0], [], []
    for total, group in totals:
        ranking.append({"group": group, "value": str(total), "below_highest": str(top - total)})
    for total, group in totals[1:]:
        steps.append(f"{top} - {total} = {top - total} ({totals[0][1]} compared with {group})")
    inputs = [i for items in groups.values() for i in items]
    return {"op": "compare", "field": field, "currency": currency, "group": None, "value": str(top - totals[-1][0]), "ranking": ranking,
            "inputs": [{k: (str(v) if k == "value" else v) for k, v in i.items()} for i in inputs], "steps": steps}


def _convert(field: str, target: str, rates: dict, inputs: list[dict]) -> dict:
    steps, total = [], Decimal(0)
    for i in inputs:
        if i["currency"] in (target, None):
            total += i["value"]
            continue
        converted = i["value"] * rates[i["currency"]]
        steps.append(f"{i['value']} × {rates[i['currency']]} ({i['currency']}→{target}, rate given by you) = {converted}")
        total += converted
    result = _q(total, 2)
    steps.append(f"total in {target} = {result}")
    return {"op": "sum", "field": field, "currency": target, "converted_to": target, "group": None, "value": str(result),
            "inputs": [{k: (str(v) if k == "value" else v) for k, v in i.items()} for i in inputs], "steps": steps}
