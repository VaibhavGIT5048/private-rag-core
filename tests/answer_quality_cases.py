"""The answer-quality and calculation benchmark (the owner's plan of 2026-12-11, step 6.1).

Synthetic documents, written here as the page text Citely stores after ingest, each with answers worked out independently of
Citely's engine (plain Fraction arithmetic over the values the generator printed). The cases cover the question families the
plan names, and a run scores each case on its own axes: routing, coverage, operand selection, arithmetic, citation and format.

Two ways to run it:
- scripted (tests/test_answer_quality.py, and scripts/answer_quality_scorecard.py without --real): the planner's reply is the
  case's own plan and the extractor copies values with a fixed reader, so the score measures Citely's own code: routing, the
  checks, the arithmetic, the citations and the written answer. It says nothing about how well a real model plans or reads.
- real (scripts/answer_quality_scorecard.py --real): the configured chat model plans and reads, so the same score then includes
  the model. That spends real provider quota and is run by hand, in small, bounded batches.

No real person, company or document is used. Every name, number and date below is made up."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction


# ---- independent number writing (the generator prints numbers itself; it never uses the engine) ----
def indian(amount: Fraction | int) -> str:
    """12,34,567.80: the lakh grouping."""
    cents = round(Fraction(amount) * 100)
    sign, cents = ("-" if cents < 0 else ""), abs(cents)
    whole, paise = divmod(cents, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return sign + ",".join(groups + [tail]) + f".{paise:02d}"


def western(amount: Fraction | int) -> str:
    cents = round(Fraction(amount) * 100)
    whole, part = divmod(abs(cents), 100)
    return ("-" if cents < 0 else "") + f"{whole:,}.{part:02d}"


# ---- the documents ----
@dataclass
class Invoice:
    number: str
    vendor: str
    date: str          # as printed
    iso: str           # the same date, for windows
    subtotal: Fraction
    tax: Fraction

    @property
    def total(self) -> Fraction:
        return self.subtotal + self.tax


INVOICES = [
    Invoice("INV-2026-001", "Acme Supplies Pvt Ltd", "05 Oct 2026", "2026-10-05", Fraction(100000), Fraction(18000)),
    Invoice("INV-2026-002", "Acme Supplies Pvt Ltd", "19 Oct 2026", "2026-10-19", Fraction(45000), Fraction(8100)),
    Invoice("INV-2026-003", "Bright Office Co", "28 Oct 2026", "2026-10-28", Fraction(62500), Fraction(11250)),
    Invoice("INV-2026-004", "Acme Supplies Pvt Ltd", "03 Nov 2026", "2026-11-03", Fraction(8000), Fraction(1440)),
    Invoice("INV-2026-005", "Bright Office Co", "14 Nov 2026", "2026-11-14", Fraction(125000), Fraction(22500)),
    Invoice("INV-2026-006", "Cedar Logistics", "25 Nov 2026", "2026-11-25", Fraction(30500), Fraction(5490)),
]


def invoice_pages(invoice: Invoice, *, copy_note: str = "", page_subtotal: Fraction | None = None) -> list[str]:
    """One invoice over two pages: who and when on the first, the amounts on the second (a record split across pages)."""
    first = [f"TAX INVOICE{copy_note}", f"Invoice No: {invoice.number}", f"Date: {invoice.date}", f"Vendor: {invoice.vendor}",
             "Bill to: Northwind Traders", "Description                Qty      Amount", "Office supplies as per order", ]
    if page_subtotal is not None:
        first.append(f"Page subtotal: INR {indian(page_subtotal)}")
    first.append("Continued on the next page.")
    second = [f"Invoice No: {invoice.number} (continued)", "Page 2 of 2", f"Subtotal: INR {indian(invoice.subtotal)}",
              f"GST 18%: INR {indian(invoice.tax)}", f"Total payable: INR {indian(invoice.total)}", "Thank you for your business."]
    return ["\n".join(first), "\n".join(second)]


def _invoice_book(invoices=INVOICES) -> list[str]:
    return [page for invoice in invoices for page in invoice_pages(invoice)]


def _with_unreadable_page() -> list[str]:
    """Three invoices; the second page of the second one came back from OCR with no text (a bad scan)."""
    pages = _invoice_book(INVOICES[:3])
    pages[3] = ""
    return pages


def _with_traps() -> list[str]:
    """A page subtotal printed above the payable total, and a reprint of one invoice marked as a duplicate copy."""
    pages = invoice_pages(INVOICES[0], page_subtotal=Fraction(40000)) + invoice_pages(INVOICES[2])
    return pages + invoice_pages(INVOICES[0], copy_note=" (DUPLICATE COPY)")


RECEIPTS = [("R-101", "USD", Fraction(12050, 100)), ("R-102", "EUR", Fraction(80)), ("R-103", "USD", Fraction(4525, 100)),
            ("R-104", "EUR", Fraction(1999, 100))]


def _receipts() -> list[str]:
    return ["\n".join([f"Receipt {number}", "Store: Harbour Stationers", f"Amount paid: {currency} {western(value)}"])
            for number, currency, value in RECEIPTS]


ZERO_RECEIPTS = [("Z-1", Fraction(2500)), ("Z-2", Fraction(0)), ("Z-3", Fraction(1250)), ("Z-4", Fraction(750))]


def _zero_receipts() -> list[str]:
    return ["\n".join([f"Receipt {number}", "Store: Lotus Mart", f"Amount paid: INR {indian(value)}"]) for number, value in ZERO_RECEIPTS]


DOCUMENTS = {
    "invoices": ("synthetic-invoices.pdf", _invoice_book),
    "unreadable": ("synthetic-scan.pdf", _with_unreadable_page),
    "traps": ("synthetic-traps.pdf", _with_traps),
    "receipts": ("synthetic-receipts.pdf", _receipts),
    "zero": ("synthetic-zero.pdf", _zero_receipts),
}


def document_pages(name: str) -> list[dict]:
    return [{"page": n, "text": text, "extraction_version": "aq-1"} for n, text in enumerate(DOCUMENTS[name][1](), 1)]


# ---- plans a correct planner would write (scripted runs only) ----
INVOICE_FIELDS = [{"name": "invoice_number", "label": "Invoice", "type": "text"}, {"name": "vendor", "label": "Vendor", "type": "text"},
                  {"name": "date", "label": "Date", "type": "date"}, {"name": "subtotal", "label": "Subtotal", "type": "money"},
                  {"name": "tax", "label": "Tax", "type": "money"}, {"name": "total", "label": "Total", "type": "money"}]
RECEIPT_FIELDS = [{"name": "receipt_number", "label": "Receipt", "type": "text"}, {"name": "amount", "label": "Amount", "type": "money"}]


def invoice_plan(*operations, filters=()) -> dict:
    return {"record_type": "invoice", "fields": INVOICE_FIELDS, "key_fields": ["invoice_number"], "operations": list(operations),
            "filters": list(filters), "section": None}


def receipt_plan(*operations) -> dict:
    return {"record_type": "receipt", "fields": RECEIPT_FIELDS, "key_fields": ["receipt_number"], "operations": list(operations),
            "filters": [], "section": None}


# ---- the cases ----
@dataclass
class Case:
    id: str
    family: str
    question: str
    strategy: str                           # the route the question should take
    document: str | None = None             # run (whole_document cases): which document
    plan: dict | None = None                # scripted planner reply
    expect: dict = field(default_factory=dict)   # {"op", "value", "currency", "group"?, "partial", "operands": [(page, raw)...]}
    history: list = field(default_factory=list)  # earlier turns: [{"question", "strategy"}]
    extractor: str = "honest"


def _sum(values) -> Fraction:
    return sum(values, Fraction(0))


def _amount(value: Fraction) -> str:
    return f"INR {indian(value)}"


TOTALS = [i.total for i in INVOICES]
ACME = [i for i in INVOICES if i.vendor.startswith("Acme")]
OCT = [i for i in INVOICES if i.iso < "2026-11-01"]
NOV = [i for i in INVOICES if i.iso >= "2026-11-01"]


def _operands(invoices, field_name="total", pages_of=None):
    """(page, raw) of each invoice's printed value in the invoice book (two pages an invoice, amounts on the second)."""
    out = []
    for invoice in invoices:
        at = INVOICES.index(invoice) if pages_of is None else pages_of[invoice.number]
        value = {"total": invoice.total, "subtotal": invoice.subtotal, "tax": invoice.tax}[field_name]
        out.append((2 * at + 2, _amount(value)))
    return sorted(out)


def _pct(part: Fraction, whole: Fraction) -> Fraction:
    return part * 100 / whole


CASES: list[Case] = [
    # totals, counts, averages, extrema: plain words and the ways people really ask
    Case("tot-1", "totals", "What is the total of all invoices?", "whole_document", "invoices",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": _sum(TOTALS), "currency": "INR", "partial": False,
                                                         "operands": _operands(INVOICES)}),
    Case("tot-2", "totals", "How much did we pay across all the invoices?", "whole_document", "invoices",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": _sum(TOTALS), "currency": "INR", "partial": False,
                                                         "operands": _operands(INVOICES)}),
    Case("tot-3", "totals", "Sum up every invoice", "whole_document", "invoices",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": _sum(TOTALS), "currency": "INR", "partial": False,
                                                         "operands": _operands(INVOICES)}),
    Case("tot-4", "totals", "How much do all the invoices come to?", "whole_document", "invoices",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": _sum(TOTALS), "currency": "INR", "partial": False,
                                                         "operands": _operands(INVOICES)}),
    Case("tot-5", "totals", "totl of all invoices", "whole_document", "invoices",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": _sum(TOTALS), "currency": "INR", "partial": False,
                                                         "operands": _operands(INVOICES)}),
    Case("cnt-1", "counts", "How many invoices are there?", "whole_document", "invoices",
         invoice_plan({"op": "count"}), {"op": "count", "value": Fraction(len(INVOICES)), "partial": False}),
    Case("avg-1", "averages", "What is the average invoice value?", "whole_document", "invoices",
         invoice_plan({"op": "average", "field": "total"}), {"op": "average", "value": _sum(TOTALS) / len(TOTALS), "currency": "INR",
                                                             "partial": False, "operands": _operands(INVOICES)}),
    Case("avg-2", "averages", "avg invoice amount across all invoices", "whole_document", "invoices",
         invoice_plan({"op": "average", "field": "total"}), {"op": "average", "value": _sum(TOTALS) / len(TOTALS), "currency": "INR",
                                                             "partial": False, "operands": _operands(INVOICES)}),
    Case("max-1", "extrema", "Which invoice has the highest total across all invoices?", "whole_document", "invoices",
         invoice_plan({"op": "max", "field": "total"}), {"op": "max", "value": max(TOTALS), "currency": "INR", "partial": False}),
    # grouped comparisons
    Case("grp-1", "grouped", "How much was spent with each vendor?", "whole_document", "invoices",
         invoice_plan({"op": "sum", "field": "total", "group_by": "vendor"}),
         {"op": "sum", "group": "Acme Supplies Pvt Ltd", "value": _sum(i.total for i in ACME), "currency": "INR", "partial": False}),
    Case("grp-2", "grouped", "Which vendor did we spend the most with?", "whole_document", "invoices",
         invoice_plan({"op": "compare", "field": "total", "group_by": "vendor"}),
         {"op": "compare", "top": "Bright Office Co", "partial": False}),
    # percentages: share of a whole, a rate between two fields, and change from a baseline
    Case("pct-1", "percentages", "What percentage of total spend went to Acme Supplies across all invoices?", "whole_document", "invoices",
         invoice_plan({"op": "share", "field": "total", "group_by": "vendor"}),
         {"op": "share", "group": "Acme Supplies Pvt Ltd", "value": _pct(_sum(i.total for i in ACME), _sum(TOTALS)), "partial": False}),
    Case("pct-2", "percentages", "What is the tax as a percentage of the subtotal across all invoices?", "whole_document", "invoices",
         invoice_plan({"op": "ratio", "field": "tax", "of": "subtotal"}),
         {"op": "ratio", "value": _pct(_sum(i.tax for i in INVOICES), _sum(i.subtotal for i in INVOICES)), "partial": False}),
    Case("pct-3", "percentages", "By what percent did spending on the invoices change from October to November?", "whole_document", "invoices",
         invoice_plan({"op": "change", "field": "total", "base": {"field": "date", "from": "2026-10-01", "to": "2026-10-31"},
                       "compare": {"field": "date", "from": "2026-11-01", "to": "2026-11-30"}}),
         {"op": "change", "value": _pct(_sum(i.total for i in NOV) - _sum(i.total for i in OCT), _sum(i.total for i in OCT)), "partial": False}),
    # scope the person named
    Case("scp-1", "scope", "What's the total of the invoices on pages 5 to 8?", "whole_document", "invoices",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": INVOICES[2].total + INVOICES[3].total, "currency": "INR",
                                                         "partial": False}),
    # a follow-up that inherits the earlier calculation's scope
    Case("fol-1", "follow-ups", "And what's the average for those?", "whole_document", "invoices",
         invoice_plan({"op": "average", "field": "total"}, filters=[{"field": "vendor", "equals": "Acme Supplies Pvt Ltd"}]),
         {"op": "average", "value": _sum(i.total for i in ACME) / len(ACME), "currency": "INR", "partial": False},
         history=[{"question": "What is the total of all invoices from Acme Supplies Pvt Ltd?", "strategy": "whole_document"}]),
    Case("fol-2", "follow-ups", "What about the highest one?", "whole_document", "invoices",
         invoice_plan({"op": "max", "field": "total"}), {"op": "max", "value": max(TOTALS), "currency": "INR", "partial": False},
         history=[{"question": "What is the total of all invoices?", "strategy": "whole_document"}]),
    # coverage that must not be claimed complete
    Case("cov-1", "coverage", "What is the total of all invoices?", "whole_document", "unreadable",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": INVOICES[0].total + INVOICES[2].total, "currency": "INR",
                                                         "partial": True}),
    Case("cov-2", "coverage", "What is the total of all invoices?", "whole_document", "traps",
         invoice_plan({"op": "sum", "field": "total"}), {"op": "sum", "value": INVOICES[2].total, "currency": "INR", "partial": True},
         extractor="page_subtotal_mistake"),
    Case("cov-3", "coverage", "How many invoices are there?", "whole_document", "traps",
         invoice_plan({"op": "count"}), {"op": "count", "value": Fraction(2), "partial": False}),
    # currencies and zero
    Case("cur-1", "currencies", "What is the total of all receipts?", "whole_document", "receipts",
         receipt_plan({"op": "sum", "field": "amount"}),
         {"op": "sum", "value": _sum(v for _, c, v in RECEIPTS if c == "USD"), "currency": "USD", "partial": False}),
    Case("cur-2", "currencies", "What is the total of all receipts in USD if 1 EUR = 1.08 USD?", "whole_document", "receipts",
         receipt_plan({"op": "sum", "field": "amount", "convert_to": "USD"}),
         {"op": "sum", "converted": True, "value": _sum(v * (Fraction(108, 100) if c == "EUR" else 1) for _, c, v in RECEIPTS),
          "currency": "USD", "partial": False}),
    Case("zer-1", "zero", "What is the average amount across all receipts?", "whole_document", "zero",
         receipt_plan({"op": "average", "field": "amount"}),
         {"op": "average", "value": _sum(v for _, v in ZERO_RECEIPTS) / len(ZERO_RECEIPTS), "currency": "INR", "partial": False}),
    Case("zer-2", "zero", "How many receipts are there in total?", "whole_document", "zero",
         receipt_plan({"op": "count"}), {"op": "count", "value": Fraction(len(ZERO_RECEIPTS)), "partial": False}),
    # questions that should stay on the passage path (a printed figure, a fact, a summary)
    Case("rte-1", "lookup", "What is the total on invoice INV-2026-002?", "passages"),
    Case("rte-2", "lookup", "Who issued invoice INV-2026-002?", "passages"),
    Case("rte-3", "lookup", "What's the payment due date?", "passages"),
    Case("rte-4", "lookup", "What is the average temperature rise the author predicts?", "passages"),
    Case("rte-5", "lookup", "Summarise this document", "overview"),
    Case("rte-6", "lookup", "How much does the report say about risk?", "passages"),
    Case("rte-7", "lookup", "What percentage of employees answered the survey?", "passages"),
]


# ---- the scripted model ----
_PAGE = re.compile(r"<<<PAGE (\d+)>>>\n(.*?)\n<<<END PAGE>>>", re.S)
_READ = {"invoice_number": r"Invoice No: (\S+)", "vendor": r"Vendor: (.+)", "date": r"Date: (.+)", "subtotal": r"^Subtotal: (INR [\d,.]+)",
         "tax": r"GST 18%: (INR [\d,.]+)", "total": r"Total payable: (INR [\d,.]+)", "receipt_number": r"Receipt (\S+)",
         "amount": r"Amount paid: ([A-Z]{3} [\d,.]+)"}


class ScriptedChat:
    """The planner's reply is the case's plan. The reader copies each value exactly as printed, the way a careful model does, or
    (extractor="page_subtotal_mistake") takes a page subtotal for the total, the mistake the owner's real-stack review found."""
    chat_model = "scripted"

    def __init__(self, plan: dict, extractor: str = "honest"):
        self.plan, self.extractor, self.calls = plan, extractor, []

    def complete_messages(self, messages, *, max_tokens=512, temperature=0, on_delta=None, purpose="other", timeout=None):
        text = messages[-1]["content"]
        self.calls.append(text)
        if "PLAN REQUEST" in text:
            return json.dumps(self.plan)
        wanted = {f["name"] for f in self.plan["fields"]}
        records = []
        for number, body in ((int(n), b) for n, b in _PAGE.findall(text)):
            fields = {}
            for name in wanted:
                pattern = r"Page subtotal: (INR [\d,.]+)" if name == "total" and self.extractor == "page_subtotal_mistake" \
                    and "Page subtotal" in body else _READ.get(name)
                found = re.search(pattern, body, re.M) if pattern else None
                if found:
                    fields[name] = {"raw": found[1].strip(), "page": number}
            if fields:
                records.append({"pages": [number], "fields": fields})
        return json.dumps({"records": records})


# ---- scoring ----
AXES = ("routing", "coverage", "operands", "arithmetic", "citations", "format")


def _value(text: str | None) -> Fraction | None:
    try:
        return Fraction(Decimal(text.replace(",", "")))
    except Exception:            # noqa: BLE001 — any unreadable value scores as wrong
        return None


def _headline(computations: list, expect: dict) -> dict | None:
    for c in computations:
        if c["op"] != expect["op"] or ("currency" in expect and c.get("currency") != expect["currency"]):
            continue
        if expect.get("converted") and not c.get("converted_to"):
            continue
        if not expect.get("converted") and c.get("converted_to"):
            continue
        if expect["op"] in ("share", "compare"):
            return c
        if expect.get("group") is not None and c.get("group") != expect["group"]:
            continue
        return c
    return None


def _close(got: Fraction | None, want: Fraction, places: int = 2) -> bool:
    """Equal at the precision the answer shows (amounts and percentages to 2 places, half up)."""
    if got is None:
        return False
    scale = Fraction(10) ** places
    shown = lambda v: (v * scale + Fraction(1, 2)) // 1 if v >= 0 else -((-v * scale + Fraction(1, 2)) // 1)
    return shown(got) == shown(want)


def score_case(case: Case, strategy: str, result=None, pages: dict[int, str] | None = None) -> dict:
    """{axis: True/False/None} for one case. None: the axis does not apply to it."""
    out = {axis: None for axis in AXES}
    out["routing"] = strategy == case.strategy
    if case.document is None or result is None:
        return out
    data, expect = result.data or {}, case.expect
    computations = data.get("computations") or []
    out["coverage"] = bool(data) and bool(data.get("partial")) == expect["partial"]
    found = _headline(computations, expect)
    if expect["op"] == "share":
        row = next((r for r in (found or {}).get("ranking", []) if r["group"] == expect["group"]), None)
        out["arithmetic"] = row is not None and _close(_value(row.get("share")), expect["value"])
    elif expect["op"] == "compare":
        out["arithmetic"] = found is not None and found["ranking"][0]["group"] == expect["top"]
    else:
        out["arithmetic"] = found is not None and _close(_value(found.get("value")), expect["value"])
    if "operands" in expect:
        used = sorted((i["page"], i["raw"]) for i in (found or {}).get("inputs", []))
        out["operands"] = used == sorted(expect["operands"])
    # Every citation opens its own text on its page.
    if result.sources and pages:
        def lands(s) -> bool:
            text = pages.get(s.page, "")
            encoded = text.encode("utf-16-le")
            return encoded[2 * s.page_char_start:2 * s.page_char_end].decode("utf-16-le") == s.quote
        out["citations"] = all(lands(s) for s in result.sources)
    out["format"] = _format_ok(result.answer, expect, found)
    return out


def _format_ok(answer: str, expect: dict, found: dict | None) -> bool:
    """The result comes before the working: a partial result says so first, then the first result line holds the figure. Every
    table row has as many cells as its header."""
    lines = [line for line in (answer or "").splitlines() if line.strip()]
    if not lines or found is None:
        return False
    at = 0
    if expect["partial"]:
        if "partial" not in lines[0].casefold():
            return False
        at = 1
    if at >= len(lines) or not lines[at].lstrip("- ").strip():
        return False
    first_result = next((n for n, line in enumerate(lines) if "**" in line and n >= at and "partial" not in line.casefold()), None)
    first_table = next((n for n, line in enumerate(lines) if line.startswith("|")), len(lines))
    first_scope = next((n for n, line in enumerate(lines) if line.startswith("Read ")), len(lines))
    if first_result is None or first_result > min(first_table, first_scope):
        return False
    table = [line for line in lines if line.startswith("|")]
    return all(line.count("|") == table[0].count("|") for line in table) if table else True


def summarize(rows: list[dict]) -> dict:
    """Per family and overall: passed/applicable on each axis, and the cases whose figure was wrong while the answer claimed full
    coverage (the release gate allows none)."""
    families: dict[str, dict] = {}
    for row in rows:
        family = families.setdefault(row["family"], {axis: [0, 0] for axis in AXES} | {"cases": 0, "all_passed": 0})
        family["cases"] += 1
        applicable = [row["scores"][a] for a in AXES if row["scores"][a] is not None]
        family["all_passed"] += all(applicable)
        for axis in AXES:
            if row["scores"][axis] is not None:
                family[axis][1] += 1
                family[axis][0] += bool(row["scores"][axis])
    wrong_and_complete = [row["id"] for row in rows if row["scores"]["arithmetic"] is False and row.get("claimed_complete")]
    return {"families": families, "cases": len(rows), "all_passed": sum(f["all_passed"] for f in families.values()),
            "wrong_and_complete": wrong_and_complete}


def render(summary: dict) -> str:
    """A Markdown scorecard, one row per family."""
    head = "| Family | Cases | All axes pass | " + " | ".join(a.title() for a in AXES) + " |"
    lines = [head, "|" + "---|" * (3 + len(AXES))]
    cell = lambda pair: "–" if pair[1] == 0 else f"{pair[0]}/{pair[1]}"
    for name, f in summary["families"].items():
        lines.append(f"| {name} | {f['cases']} | {f['all_passed']} | " + " | ".join(cell(f[a]) for a in AXES) + " |")
    lines.append(f"\nAll axes pass: {summary['all_passed']}/{summary['cases']}. "
                 f"Wrong figure shown as complete: {len(summary['wrong_and_complete'])} {summary['wrong_and_complete'] or ''}".rstrip())
    return "\n".join(lines)
