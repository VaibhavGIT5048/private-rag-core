"""The later slices of the calculation plan (CITELY_ANSWER_AND_CALCULATION_PLAN.txt, section 4), built on the same engine: statistics,
financial, probability, estimation, expressions. Every expected value here is worked out by hand (the working is in the comment), never
copied from what the code returned. No number the model writes enters a calculation: each is a verified page figure, a number
printed in the question, or a constant in the code."""
import unittest
from decimal import Decimal

from APP.analysis import engine, pipeline, router
from tests.test_answer_quality import FIELDS, _ledger, _page_texts, _plan, _record


def _totals(*amounts):
    """One invoice per amount, all one vendor: only the Total differs."""
    return _ledger([("Acme", "INR 1.00", "INR 0.00", f"INR {a}", "05 Oct 2026") for a in amounts])


def _one(result, op):
    return next(c for c in result["computations"] if c["op"] == op)


class Statistics(unittest.TestCase):
    def test_the_median_is_the_middle_figure_and_the_mean_of_the_two_middle_ones_for_an_even_count(self):
        records, pages = _totals("100.00", "200.00", "300.00", "400.00", "1000.00")
        self.assertEqual(_one(engine.compute(records, _plan({"op": "median", "field": "total"}), pages), "median")["value"], "300.00")
        records, pages = _totals("100.00", "200.00", "300.00", "400.00")
        self.assertEqual(_one(engine.compute(records, _plan({"op": "median", "field": "total"}), pages), "median")["value"], "250.00")

    def test_standard_deviation_names_whether_it_is_of_the_population_or_a_sample(self):
        # 2 4 4 4 5 5 7 9: mean 5, squared distances sum to 32. Population: 32 / 8 = 4, root 2. Sample: 32 / 7 = 4.571428…, root 2.138089…
        records, pages = _totals("2.00", "4.00", "4.00", "4.00", "5.00", "5.00", "7.00", "9.00")
        population = _one(engine.compute(records, _plan({"op": "stdev", "field": "total", "basis": "population"}), pages), "stdev")
        self.assertEqual((population["value"], population["basis"]), ("2.00", "population"))
        sample = _one(engine.compute(records, _plan({"op": "stdev", "field": "total", "basis": "sample"}), pages), "stdev")
        self.assertEqual((sample["value"], sample["basis"]), ("2.14", "sample"))
        self.assertIn("sample", " ".join(sample["steps"]))
        variance = _one(engine.compute(records, _plan({"op": "variance", "field": "total", "basis": "sample"}), pages), "variance")
        self.assertEqual(variance["value"], "4.57")

    def test_a_sample_needs_two_figures_and_says_so_instead_of_a_number(self):
        records, pages = _totals("100.00")
        result = engine.compute(records, _plan({"op": "stdev", "field": "total", "basis": "sample"}), pages)
        self.assertIsNone(_one(result, "stdev")["value"])
        self.assertIn("too_few", [w["code"] for w in result["warnings"]])

    def test_a_percentile_interpolates_between_the_closest_ranks(self):
        # 100 200 300 400 1000, position (n - 1) * p: p = 90 -> 3.6 -> 400 + 0.6 * 600 = 760; p = 25 -> 1 -> 200; p = 0 and 100 are the ends.
        records, pages = _totals("100.00", "200.00", "300.00", "400.00", "1000.00")
        for p, expected in ((90, "760.00"), (25, "200.00"), (0, "100.00"), (100, "1000.00")):
            with self.subTest(p=p):
                made = _one(engine.compute(records, _plan({"op": "quantile", "field": "total", "p": p}), pages), "quantile")
                self.assertEqual(made["value"], expected)
                self.assertEqual(made["p"], p)

    def test_a_weighted_average_weights_each_figure_by_its_own_quantity(self):
        # price 10 for 1 unit and price 20 for 3 units: (10 * 1 + 20 * 3) / (1 + 3) = 70 / 4 = 17.50
        texts = ["Line 1\nPrice: INR 10.00\nQty: 1", "Line 2\nPrice: INR 20.00\nQty: 3"]
        records = []
        for n, text in enumerate(texts, 1):
            price, qty = text.split("Price: ")[1].split("\n")[0], text.split("Qty: ")[1]
            r = _record(n, line=(f"Line {n}", n), price=(price, n), qty=(qty, n))
            for name, label in (("price", "Price: "), ("qty", "Qty: ")):
                r["fields"][name]["page_char_start"] = text.index(label + r["fields"][name]["raw"]) + len(label)
                r["fields"][name]["page_char_end"] = r["fields"][name]["page_char_start"] + len(r["fields"][name]["raw"])
            records.append(r)
        plan = {"operations": [{"op": "weighted_average", "field": "price", "weight": "qty"}], "filters": [], "key_fields": ["line"],
                "fields": [{"name": "line", "type": "text"}, {"name": "price", "type": "money"}, {"name": "qty", "type": "number"}]}
        made = _one(engine.compute(records, plan, _page_texts(texts)), "weighted_average")
        self.assertEqual((made["value"], made["currency"]), ("17.50", "INR"))
        self.assertIn("(10.00 × 1 + 20.00 × 3) / (1 + 3) = 17.50", " ".join(made["steps"]))

    def test_the_plan_is_checked_before_anything_is_computed(self):
        records, pages = _totals("100.00", "200.00")
        for op in ({"op": "quantile", "field": "total"}, {"op": "quantile", "field": "total", "p": 101}, {"op": "quantile", "field": "total", "p": -1},
                   {"op": "quantile", "field": "total", "p": "ninety"}, {"op": "stdev", "field": "total", "basis": "whole"},
                   {"op": "weighted_average", "field": "total"}, {"op": "weighted_average", "field": "total", "weight": "total"}):
            with self.subTest(op=op), self.assertRaises(engine.PlanError):
                engine.compute(records, _plan(op), pages)


class StatisticsPlans(unittest.TestCase):
    """The planner's reply is untrusted: a percentile must be a number the person wrote, and the basis of a deviation comes from their
    words, never from the model."""
    def plan(self, question, **op):
        import json
        return pipeline._clean_plan(json.dumps({"record_type": "invoice", "fields": [{"name": "total", "type": "money"}, {"name": "qty", "type": "number"}],
                                                "key_fields": [], "operations": [{"field": "total", **op}]}), question)["operations"][0]

    def test_a_percentile_must_be_written_in_the_question(self):
        self.assertEqual(self.plan("What is the 90th percentile of the invoice totals?", op="quantile", p=90)["p"], Decimal(90))
        with self.assertRaises(engine.PlanError):
            self.plan("What is the percentile of the invoice totals?", op="quantile", p=90)
        with self.assertRaises(engine.PlanError):
            self.plan("What is the 75th percentile of the invoice totals?", op="quantile", p=90)

    def test_the_basis_of_a_deviation_comes_from_the_persons_words(self):
        self.assertEqual(self.plan("Standard deviation of the invoice totals", op="stdev", basis="population")["basis"], "sample")
        self.assertEqual(self.plan("Population standard deviation of the invoice totals", op="stdev", basis="sample")["basis"], "population")

    def test_a_weighted_average_names_a_second_number_field(self):
        self.assertEqual(self.plan("Weighted average of the totals by qty", op="weighted_average", weight="qty")["weight"], "qty")
        for weight in ("total", "nope", None, 7):
            with self.subTest(weight=weight), self.assertRaises(engine.PlanError):
                self.plan("Weighted average of the totals by qty", op="weighted_average", weight=weight)


class StatisticsRouting(unittest.TestCase):
    def test_these_words_with_the_records_read_every_page(self):
        for q in ("What is the median of all invoice totals?", "Standard deviation of every invoice amount", "What is the 90th percentile of the invoices?",
                  "Weighted average price across all the invoices by quantity", "Variance of the payments across all statements"):
            with self.subTest(q=q):
                self.assertTrue(router.is_calculation(q))

    def test_a_lookup_that_only_uses_the_word_is_not_a_calculation(self):
        for q in ("What does the contract say about the median strip?", "Who is the deviation report addressed to?",
                  "What is the weighted average cost of capital described in section 2?", "Define percentile in this guide"):
            with self.subTest(q=q):
                self.assertFalse(router.is_calculation(q))
