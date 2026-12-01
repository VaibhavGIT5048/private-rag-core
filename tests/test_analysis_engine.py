"""Epic 04 T4.1.6 phase A: the calculation engine. The model only reads and labels; this code does every sum, and every value it
uses is checked against the page it came from. Nothing here calls a model, the network or the database."""
import unittest
from datetime import date
from decimal import Decimal

from APP.analysis import engine as e

PAGES = {
    1: "Invoice LMT-001\nVendor: Lucerne Office Services\nDate: 01 Nov 2026\nTotal INR 35,162.25",
    2: "Invoice LMT-002\nVendor: Lucerne Office Services\nDate: 05 Nov 2026\nSubtotal INR 1,000.00\nTax INR 180.00\nTotal INR 1,180.00",
    3: "Invoice AB-9\nVendor: Aura Labs\nDate: 10 Dec 2026\nTotal USD 250.50",
    4: "Invoice LMT-001 (copy)\nVendor: Lucerne Office Services\nTotal INR 35,162.25",
}


def value(page, raw, kind="money"):
    start = PAGES[page].find(raw)
    return {"raw": raw, "page": page, "page_char_start": start, "page_char_end": start + len(raw), "kind": kind}


def invoice(key_page, number, vendor, date, total, page=None, **more):
    page = page or key_page
    fields = {"invoice_number": value(page, number, "text"), "vendor": value(page, vendor, "text"), "total": value(page, total)}
    if date:
        fields["date"] = value(page, date, "date")
    fields.update({k: value(page, v) for k, v in more.items()})
    return {"fields": fields, "pages": [page]}


class Amounts(unittest.TestCase):
    def test_amounts_and_currencies(self):
        cases = {"INR 35,162.25": ("35162.25", "INR"), "₹1,180.00": ("1180.00", "INR"), "$250.50": ("250.50", "USD"), "USD 250.5": ("250.5", "USD"),
                 "€1.234,56": ("1234.56", "EUR"), "1 234,56 EUR": ("1234.56", "EUR"), "(1,000.00)": ("-1000.00", None), "-42": ("-42", None),
                 "12": ("12", None), "Rs. 99.90": ("99.90", "INR")}
        for raw, (number, currency) in cases.items():
            with self.subTest(raw=raw):
                got = e.parse_amount(raw)
                self.assertEqual((got.number, got.currency, got.problem), (Decimal(number), currency, None))

    def test_what_cannot_be_read_says_why_and_is_never_guessed(self):
        for raw, problem in (("", "empty"), ("TBD", "not_a_number"), ("1,23,4.5.6", "not_a_number"), ("1,234", "ambiguous_separator"),
                             ("$12 or €14", "several_amounts"), ("1e309", "not_a_number"), ("NaN", "not_a_number"), ("9" * 40, "too_large")):
            with self.subTest(raw=raw):
                got = e.parse_amount(raw)
                self.assertIsNone(got.number)
                self.assertEqual(got.problem, problem)


class Verification(unittest.TestCase):
    """The model names the text and its page; the engine finds it there. A given place only chooses between repeats."""

    def test_a_value_is_used_only_if_its_text_is_on_its_page(self):
        good = value(1, "INR 35,162.25")
        self.assertTrue(e.verify(dict(good), PAGES))
        self.assertTrue(e.verify({"raw": "INR 35,162.25", "page": 1}, PAGES))                # no place given: found once
        for bad in ({**good, "raw": "INR 99,999.00"}, {**good, "page": 2}, {**good, "page": 99}, {**good, "raw": ""}, {**good, "page": "1"}):
            with self.subTest(bad=bad):
                self.assertFalse(e.verify(dict(bad), PAGES))

    def test_a_wrong_place_is_corrected_when_the_text_appears_once_on_that_page(self):
        moved = {**value(3, "USD 250.50"), "page_char_start": 0, "page_char_end": 3}
        self.assertTrue(e.verify(moved, PAGES))
        at = PAGES[3].find("USD 250.50")
        self.assertEqual((moved["page_char_start"], moved["page_char_end"]), (at, at + 10))

    def test_text_repeated_on_a_page_needs_a_place_that_matches_one_of_them(self):
        second = PAGES[2].find("INR", PAGES[2].find("INR") + 1)
        self.assertFalse(e.verify({"raw": "INR", "page": 2}, PAGES))
        self.assertTrue(e.verify({"raw": "INR", "page": 2, "page_char_start": second, "page_char_end": second + 3}, PAGES))
        self.assertFalse(e.verify({"raw": "INR", "page": 2, "page_char_start": 1, "page_char_end": 4}, PAGES))


class Computing(unittest.TestCase):
    def run_plan(self, records, operations, filters=None):
        return e.compute(records, {"operations": operations, "filters": filters or [], "key_fields": ["invoice_number", "vendor"]}, PAGES)

    def records(self):
        return [invoice(1, "LMT-001", "Lucerne Office Services", "01 Nov 2026", "INR 35,162.25"),
                invoice(2, "LMT-002", "Lucerne Office Services", "05 Nov 2026", "INR 1,180.00", subtotal="INR 1,000.00", tax="INR 180.00"),
                invoice(3, "AB-9", "Aura Labs", "10 Dec 2026", "USD 250.50")]

    def test_sum_is_exact_per_currency_and_never_adds_two_currencies(self):
        result = self.run_plan(self.records(), [{"op": "sum", "field": "total"}])
        totals = {c["currency"]: c["value"] for c in result["computations"]}
        self.assertEqual(totals, {"INR": "36342.25", "USD": "250.50"})
        self.assertIn("mixed_currencies", {w["code"] for w in result["warnings"]})
        inr = next(c for c in result["computations"] if c["currency"] == "INR")
        self.assertEqual(len(inr["inputs"]), 2)
        self.assertEqual(inr["steps"], ["35162.25 + 1180.00 = 36342.25"])

    def test_count_average_min_max_and_grouped_totals(self):
        recs = self.records()[:2]
        result = self.run_plan(recs, [{"op": "count"}, {"op": "average", "field": "total"}, {"op": "min", "field": "total"},
                                      {"op": "max", "field": "total"}, {"op": "sum", "field": "total", "group_by": "vendor"}])
        got = {(c["op"], c.get("group")): c["value"] for c in result["computations"]}
        self.assertEqual(got[("count", None)], "2")
        self.assertEqual(got[("average", None)], "18171.13")         # 36342.25 / 2 = 18171.125, rounded half-up at the inputs' precision
        self.assertEqual(got[("min", None)], "1180.00")
        self.assertEqual(got[("max", None)], "35162.25")
        self.assertEqual(got[("sum", "Lucerne Office Services")], "36342.25")

    def test_filters_by_vendor_date_range_and_pages(self):
        result = self.run_plan(self.records(), [{"op": "sum", "field": "total"}],
                               filters=[{"field": "vendor", "equals": "Lucerne Office Services"}, {"field": "date", "from": "2026-11-02", "to": "2026-11-30"}])
        self.assertEqual([(c["currency"], c["value"]) for c in result["computations"]], [("INR", "1180.00")])
        by_page = self.run_plan(self.records(), [{"op": "count"}], filters=[{"pages": [3, 3]}])
        self.assertEqual(by_page["computations"][0]["value"], "1")

    def test_the_same_invoice_twice_is_counted_once_and_reported(self):
        recs = self.records() + [invoice(4, "LMT-001", "Lucerne Office Services", None, "INR 35,162.25")]
        result = self.run_plan(recs, [{"op": "sum", "field": "total"}])
        self.assertEqual(next(c for c in result["computations"] if c["currency"] == "INR")["value"], "36342.25")
        self.assertIn("duplicate_record", {w["code"] for w in result["warnings"]})

    def test_one_key_with_different_amounts_is_a_conflict_and_neither_is_used(self):
        recs = self.records() + [invoice(4, "LMT-001", "Lucerne Office Services", None, "INR 35,162.25")]
        recs[-1]["fields"]["total"] = {**value(2, "INR 1,180.00")}                   # same invoice number, a different total
        result = self.run_plan(recs, [{"op": "sum", "field": "total"}])
        self.assertIn("conflicting_records", {w["code"] for w in result["warnings"]})
        self.assertEqual(next(c for c in result["computations"] if c["currency"] == "INR")["value"], "1180.00")
        self.assertTrue(result["partial"])

    def test_stated_lines_that_do_not_add_up_to_the_stated_total_are_flagged(self):
        recs = [invoice(2, "LMT-002", "Lucerne Office Services", "05 Nov 2026", "INR 1,180.00", subtotal="INR 1,000.00", tax="INR 180.00")]
        self.assertNotIn("total_mismatch", {w["code"] for w in self.run_plan(recs, [{"op": "sum", "field": "total"}])["warnings"]})
        recs[0]["fields"]["tax"] = value(2, "INR 1,000.00")
        self.assertIn("total_mismatch", {w["code"] for w in self.run_plan(recs, [{"op": "sum", "field": "total"}])["warnings"]})

    def test_missing_unreadable_or_unverified_values_are_excluded_with_reasons_and_mark_the_result_partial(self):
        recs = self.records()
        del recs[0]["fields"]["total"]
        recs[1]["fields"]["total"] = {**recs[1]["fields"]["total"], "raw": "INR 9,999.00"}       # not on its page
        result = self.run_plan(recs, [{"op": "sum", "field": "total"}])
        reasons = {x["reason"] for x in result["excluded"]}
        self.assertEqual(reasons, {"missing", "unverified"})
        self.assertTrue(result["partial"])
        self.assertEqual([(c["currency"], c["value"]) for c in result["computations"]], [("USD", "250.50")])

    def test_converting_needs_a_rate_the_person_gave(self):
        result = self.run_plan(self.records(), [{"op": "sum", "field": "total", "convert_to": "INR"}])
        self.assertIn("rate_needed", {w["code"] for w in result["warnings"]})
        self.assertNotIn("INR", {c.get("converted_to") for c in result["computations"]})
        result = e.compute(self.records(), {"operations": [{"op": "sum", "field": "total", "convert_to": "INR", "rates": {"USD": "84.25"}}],
                                            "filters": [], "key_fields": ["invoice_number", "vendor"]}, PAGES)
        converted = next(c for c in result["computations"] if c.get("converted_to") == "INR")
        self.assertEqual(converted["value"], "57446.88")                                      # 36342.25 + 250.50 * 84.25 = 57446.875, half-up
        self.assertIn("250.50 × 84.25 (USD→INR, rate given by you)", " ".join(converted["steps"]))

    def test_an_unknown_operation_or_field_is_refused(self):
        with self.assertRaises(e.PlanError):
            self.run_plan(self.records(), [{"op": "eval", "field": "total"}])
        with self.assertRaises(e.PlanError):
            self.run_plan(self.records(), [{"op": "sum"}])
        with self.assertRaises(e.PlanError):
            e.compute(self.records() * 1000, {"operations": [{"op": "count"}], "filters": [], "key_fields": []}, PAGES)   # over the record cap


class Guards(unittest.TestCase):
    def test_a_comma_before_three_digits_is_thousands_when_the_currency_groups_with_commas(self):
        for raw, number in (("INR 7,042", "7042"), ("₹1,180", "1180"), ("$1,234", "1234")):
            with self.subTest(raw=raw):
                self.assertEqual(e.parse_amount(raw).number, Decimal(number))
        for raw in ("1,234", "€1,234"):
            with self.subTest(raw=raw):
                self.assertEqual(e.parse_amount(raw).problem, "ambiguous_separator")

    def test_a_bare_number_takes_its_records_stated_currency(self):
        pages = {1: "Currency: INR\nInvoice A-1\nTotal 7,042"}
        rec = {"fields": {"currency": {"raw": "INR", "page": 1}, "invoice_number": {"raw": "A-1", "page": 1}, "total": {"raw": "7,042", "page": 1}}, "pages": [1]}
        result = e.compute([rec], {"operations": [{"op": "sum", "field": "total"}], "filters": [], "key_fields": ["invoice_number"]}, pages)
        self.assertEqual([(c["currency"], c["value"]) for c in result["computations"]], [("INR", "7042")])

    def test_a_number_with_no_known_currency_is_never_added_into_a_conversion(self):
        pages = {1: "Total USD 10.00", 2: "Total 5.00"}
        recs = [{"fields": {"total": {"raw": "USD 10.00", "page": 1}}, "pages": [1]}, {"fields": {"total": {"raw": "5.00", "page": 2}}, "pages": [2]}]
        result = e.compute(recs, {"operations": [{"op": "sum", "field": "total", "convert_to": "INR", "rates": {"USD": "84"}}], "filters": [], "key_fields": []}, pages)
        self.assertNotIn("INR", {c.get("converted_to") for c in result["computations"]})
        self.assertIn("unknown_currency", {w["code"] for w in result["warnings"]})

    def test_a_broken_filter_is_a_plan_error_not_a_crash(self):
        for rule in ({"field": "date", "from": "Nov 5"}, {"pages": ["a", 2]}, {"pages": [1]}, {"field": 5, "equals": "x"}):
            with self.subTest(rule=rule), self.assertRaises(e.PlanError):
                e.compute([], {"operations": [{"op": "count"}], "filters": [rule], "key_fields": []}, {1: "x"})


class Comparing(unittest.TestCase):
    """T4.1.6.5: a comparison totals each group, ranks them and states each difference from the highest, per currency."""

    def records(self):
        return Computing().records()                      # two INR invoices from Lucerne, one USD from Aura

    def compare(self, records, group_by="invoice_number"):
        return e.compute(records, {"operations": [{"op": "compare", "field": "total", "group_by": group_by}], "filters": [], "key_fields": []}, PAGES)

    def test_groups_are_ranked_with_their_difference_from_the_highest(self):
        result = self.compare(self.records()[:2])
        [c] = result["computations"]
        self.assertEqual((c["op"], c["currency"], c["value"], c["group"]), ("compare", "INR", "33982.25", None))     # highest minus lowest
        self.assertEqual([(r["group"], r["value"], r["below_highest"]) for r in c["ranking"]],
                         [("LMT-001", "35162.25", "0.00"), ("LMT-002", "1180.00", "33982.25")])
        self.assertIn("35162.25 - 1180.00 = 33982.25", " ".join(c["steps"]))

    def test_different_currencies_are_never_compared_with_each_other(self):
        result = self.compare(self.records(), group_by="vendor")
        self.assertEqual({c["currency"] for c in result["computations"]}, {"INR", "USD"})
        self.assertIn("mixed_currencies", {w["code"] for w in result["warnings"]})
        for c in result["computations"]:
            self.assertEqual(len(c["ranking"]), 1)
        self.assertIn("nothing_to_compare", {w["code"] for w in result["warnings"]})

    def test_a_comparison_needs_a_grouping(self):
        with self.assertRaises(e.PlanError):
            e.compute(self.records(), {"operations": [{"op": "compare", "field": "total"}], "filters": [], "key_fields": []}, PAGES)


class OneAmountOnce(unittest.TestCase):
    def test_one_printed_amount_is_never_counted_for_two_records(self):
        pages = {1: "Invoice A-1\nInvoice A-2\nTotal INR 5.00"}
        records = [{"fields": {"invoice_number": {"raw": n, "page": 1}, "total": {"raw": "INR 5.00", "page": 1}}, "pages": [1]} for n in ("A-1", "A-2")]
        result = e.compute(records, {"operations": [{"op": "sum", "field": "total"}], "filters": [], "key_fields": ["invoice_number"]}, pages)
        self.assertEqual(result["computations"], [])                       # which record it belongs to cannot be told: neither
        self.assertIn("shared_amount", {w["code"] for w in result["warnings"]})
        self.assertEqual({x["reason"] for x in result["excluded"]}, {"shared"})
        self.assertTrue(result["partial"])


class Coverage(unittest.TestCase):
    def test_a_page_that_yielded_nothing_is_listed_and_unread_pages_make_the_result_partial(self):
        records = [invoice(1, "LMT-001", "Lucerne Office Services", "01 Nov 2026", "INR 35,162.25")]
        result = e.compute(records, {"operations": [{"op": "count"}], "filters": [], "key_fields": ["invoice_number"]}, PAGES, unread={4: "ocr_failed"})
        self.assertEqual(result["coverage"], {"pages_total": 4, "pages_read": 3, "unread": [{"page": 4, "reason": "ocr_failed"}], "pages_without_records": [2, 3]})
        self.assertTrue(result["partial"])


class WhatARealModelSends(unittest.TestCase):
    """Found with the real model on a real scanned invoice (2026-12-01): it copies a value with its label. The value is read only
    where it cannot be mistaken: the one number written against the one currency, or what follows the label's colon."""
    def test_an_amount_copied_with_its_label_is_the_number_written_against_the_currency(self):
        cases = {"TOTAL AMOUNT DUE INR 57,417.62": ("57417.62", "INR"), "Illustrative tax (18%) INR 12,034.25": ("12034.25", "INR"),
                 "Discount INR -1,714.28": ("-1714.28", "INR"), "Amount due: $250.50": ("250.50", "USD"), "Total 1.234,56 EUR payable": ("1234.56", "EUR"),
                 "Total: 500.00": ("500.00", None)}
        for raw, (number, currency) in cases.items():
            with self.subTest(raw=raw):
                got = e.parse_amount(raw)
                self.assertEqual((got.number, got.currency, got.problem), (Decimal(number), currency, None))

    def test_a_labelled_amount_that_could_be_two_things_is_still_not_guessed(self):
        for raw in ("Subtotal INR 5.00 tax INR 7.00", "Paid USD 5.00 of INR 400.00", "Page 2 items 46,708.00", "Terms net 30 days", "Order 12 qty 4"):
            with self.subTest(raw=raw):
                self.assertIsNone(e.parse_amount(raw).number)

    def test_a_date_copied_with_its_label_is_the_date_after_the_colon(self):
        self.assertEqual(e.parse_date("Invoice date: 01 Nov 2026"), date(2026, 11, 1))
        self.assertIsNone(e.parse_date("Invoice date: 05/11/2026"))               # still never guessed

    def test_a_conversion_with_nothing_to_convert_shows_no_total_at_all(self):
        records = [{"fields": {"total": {"raw": "TBD", "page": 1}}, "pages": [1]}]
        result = e.compute(records, {"operations": [{"op": "sum", "field": "total", "convert_to": "INR"}], "filters": [], "key_fields": []}, {1: "TBD"})
        self.assertEqual([c for c in result["computations"] if c.get("converted_to")], [])
        self.assertFalse(any(c["value"] in ("0", "0.00") for c in result["computations"]))


class RepeatedPlainText(unittest.TestCase):
    PAGE = "Currency: INR\nTotal INR 5.00\nPaid in INR"

    def compute(self, currency_value, plan_extra=None):
        records = [{"fields": {"total": {"raw": "INR 5.00", "page": 1}, "currency": {"raw": currency_value, "page": 1}}, "pages": [1]}]
        plan = {"operations": [{"op": "sum", "field": "total"}], "filters": [], "key_fields": []} | (plan_extra or {})
        return e.compute(records, plan, {1: self.PAGE})

    def test_text_that_is_not_summed_or_a_key_only_has_to_be_on_its_page_even_when_repeated(self):
        self.assertTrue(self.compute("INR")["records"][0]["fields"]["currency"]["verified"])

    def test_text_that_is_not_on_its_page_is_still_not_verified(self):
        self.assertFalse(self.compute("EUR")["records"][0]["fields"]["currency"]["verified"])

    def test_a_repeated_amount_that_is_summed_still_needs_its_exact_place(self):
        records = [{"fields": {"total": {"raw": "INR", "page": 1}}, "pages": [1]}]
        result = e.compute(records, {"operations": [{"op": "sum", "field": "total"}], "filters": [], "key_fields": []}, {1: self.PAGE})
        self.assertFalse(result["records"][0]["fields"]["total"]["verified"])


class RealInvoiceParts(unittest.TestCase):
    """From the owner's invoices with the real model (2026-12-01/02)."""
    P1 = "LMT-006\nPage 1 items subtotal - carried to page 2 INR 26,787.75"
    P2 = "LMT-006\nAll line items subtotal\nINR 44,734.50\nDiscount\nINR -1,118.36\nIllustrative tax (18%)\nINR 7,850.91\nTOTAL AMOUNT DUE INR 51,467.05"

    def part(self, page, **raws):
        return {"fields": {k: {"raw": v, "page": page} for k, v in {"invoice_number": "LMT-006", **raws}.items()}, "pages": [page]}

    def compute(self, records, pages):
        return e.compute(records, {"operations": [{"op": "sum", "field": "total"}, {"op": "count"}], "filters": [], "key_fields": ["invoice_number"]}, pages)

    def test_a_part_of_an_invoice_without_its_total_does_not_conflict_with_the_part_that_has_it(self):
        result = self.compute([self.part(1, subtotal="INR 26,787.75"), self.part(2, subtotal="INR 44,734.50", tax="INR 7,850.91", total="INR 51,467.05")],
                              {1: self.P1, 2: self.P2})
        self.assertEqual([c["value"] for c in result["computations"]], ["51467.05", "1"])
        self.assertEqual((result["excluded"], [w["code"] for w in result["warnings"]], result["partial"]), ([], [], False))
        self.assertEqual(result["records"][0]["pages"], [1, 2])

    def test_a_discount_written_on_the_invoice_explains_the_difference(self):
        result = self.compute([self.part(2, subtotal="INR 44,734.50", tax="INR 7,850.91", total="INR 51,467.05")], {2: self.P2})
        self.assertEqual([w["code"] for w in result["warnings"]], [])

    def test_a_difference_nothing_on_the_invoice_explains_is_still_flagged(self):
        page = self.P2.replace("Discount\nINR -1,118.36\n", "Bank reference\nINR -1,118.36\n")      # the same number, not an adjustment
        result = self.compute([self.part(2, subtotal="INR 44,734.50", tax="INR 7,850.91", total="INR 51,467.05")], {2: page})
        self.assertEqual([w["code"] for w in result["warnings"]], ["total_mismatch"])

    def test_two_different_totals_for_one_invoice_are_still_a_conflict(self):
        result = self.compute([self.part(1, total="INR 5.00"), self.part(2, total="INR 7.00")], {1: "LMT-006 INR 5.00", 2: "LMT-006 INR 7.00"})
        self.assertIn("conflicting_records", [w["code"] for w in result["warnings"]])


class CopiesThatDisagree(unittest.TestCase):
    PLAN = {"fields": [{"name": "invoice_number", "type": "text"}, {"name": "vendor", "type": "text"}, {"name": "date", "type": "date"},
                       {"name": "subtotal", "type": "money"}, {"name": "total", "type": "money"}],
            "operations": [{"op": "sum", "field": "total"}], "filters": [], "key_fields": ["invoice_number"]}

    def two(self, **second):
        first = {"invoice_number": "INV-1", "vendor": "Cedar", "date": "03 Nov 2026"}
        records = [{"fields": {k: {"raw": v, "page": n} for k, v in values.items()}, "pages": [n]}
                   for n, values in ((1, first), (2, {**first, "total": "INR 5.00", **second}))]
        pages = {1: "INV-1 Cedar 03 Nov 2026 INR 2.00", 2: "INV-1 Cedar Harbor 03 Nov 2026 04 Nov 2026 INR 5.00 INR 9.00"}
        return e.compute(records, self.PLAN, pages)

    def test_the_same_vendor_and_date_merge_and_a_different_page_subtotal_does_not_stop_it(self):
        records = self.two(subtotal="INR 9.00")
        self.assertEqual([c["value"] for c in records["computations"]], ["5.00"])

    def test_a_different_vendor_or_date_is_a_conflict_even_when_only_one_copy_has_the_amount(self):
        for name, value in (("vendor", "Harbor"), ("date", "04 Nov 2026")):
            with self.subTest(name):
                result = self.two(**{name: value})
                self.assertIn("conflicting_records", [w["code"] for w in result["warnings"]])
                self.assertEqual(result["computations"], [])
                self.assertTrue(result["partial"])
