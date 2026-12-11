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


class Financial(unittest.TestCase):
    """Tax, discounts, margins and markups over the figures a document states. The rate is a number the person wrote; the base of each
    percentage is named (a margin is over the price, a markup over the cost)."""

    def test_adding_a_tax_rate_to_amounts_that_exclude_it(self):
        # 100.00 + 200.00 = 300.00; 300.00 × (1 + 18/100) = 354.00
        records, pages = _totals("100.00", "200.00")
        made = _one(engine.compute(records, _plan({"op": "add_tax", "field": "total", "rate": 18}), pages), "add_tax")
        self.assertEqual((made["value"], made["rate"], made["base_value"]), ("354.00", 18, "300.00"))
        self.assertIn("300.00 × (1 + 18 / 100) = 354.00", " ".join(made["steps"]))

    def test_taking_a_tax_rate_out_of_amounts_that_include_it(self):
        # 118.00 + 236.00 = 354.00; 354.00 / (1 + 18/100) = 354.00 / 1.18 = 300.00
        records, pages = _totals("118.00", "236.00")
        made = _one(engine.compute(records, _plan({"op": "remove_tax", "field": "total", "rate": 18}), pages), "remove_tax")
        self.assertEqual((made["value"], made["base_value"]), ("300.00", "354.00"))
        self.assertEqual(made["tax_value"], "54.00")                                    # 354.00 - 300.00

    def test_a_discount_is_taken_off_the_price(self):
        # 200.00 + 100.00 = 300.00; 15% of it is 45.00; 300.00 - 45.00 = 255.00
        records, pages = _totals("200.00", "100.00")
        made = _one(engine.compute(records, _plan({"op": "discount", "field": "total", "rate": 15}), pages), "discount")
        self.assertEqual((made["value"], made["discount_value"]), ("255.00", "45.00"))

    def test_margin_is_over_the_price_and_markup_is_over_the_cost(self):
        # price 200.00 and cost 150.00: profit 50.00. Margin 50 / 200 = 25.00%. Markup 50 / 150 = 33.33%.
        records, pages = _ledger([("Acme", "INR 150.00", "INR 0.00", "INR 200.00", "05 Oct 2026")])
        margin = _one(engine.compute(records, _plan({"op": "margin", "field": "total", "cost": "subtotal"}), pages), "margin")
        markup = _one(engine.compute(records, _plan({"op": "markup", "field": "total", "cost": "subtotal"}), pages), "markup")
        self.assertEqual((margin["value"], margin["unit"], margin["profit"]), ("25.00", "percent", "50.00"))
        self.assertEqual((markup["value"], markup["unit"]), ("33.33", "percent"))
        self.assertIn("50.00 / 200.00 × 100 = 25.00%", " ".join(margin["steps"]))
        self.assertIn("50.00 / 150.00 × 100 = 33.33%", " ".join(markup["steps"]))

    def test_a_zero_price_or_cost_gives_a_warning_not_a_number(self):
        records, pages = _ledger([("Acme", "INR 0.00", "INR 0.00", "INR 0.00", "05 Oct 2026")])
        for op, code in (("margin", "zero_whole"), ("markup", "zero_whole")):
            result = engine.compute(records, _plan({"op": op, "field": "total", "cost": "subtotal"}), pages)
            self.assertEqual([c for c in result["computations"] if c["op"] == op], [])
            self.assertIn(code, [w["code"] for w in result["warnings"]])

    def test_a_loss_is_a_negative_margin_not_hidden(self):
        records, pages = _ledger([("Acme", "INR 200.00", "INR 0.00", "INR 150.00", "05 Oct 2026")])
        made = _one(engine.compute(records, _plan({"op": "margin", "field": "total", "cost": "subtotal"}), pages), "margin")
        self.assertEqual(made["value"], "-33.33")                                        # (150 - 200) / 150 × 100

    def test_the_plan_is_checked(self):
        records, pages = _totals("100.00")
        for op in ({"op": "add_tax", "field": "total"}, {"op": "add_tax", "field": "total", "rate": -1}, {"op": "add_tax", "field": "total", "rate": 1001},
                   {"op": "discount", "field": "total", "rate": 101}, {"op": "discount", "field": "total", "rate": "a lot"},
                   {"op": "remove_tax", "field": "total", "rate": True}, {"op": "margin", "field": "total"},
                   {"op": "margin", "field": "total", "cost": "total"}):
            with self.subTest(op=op), self.assertRaises(engine.PlanError):
                engine.compute(records, _plan(op), pages)


class FinancialPlans(unittest.TestCase):
    def plan(self, question, **op):
        import json
        return pipeline._clean_plan(json.dumps({"record_type": "invoice", "fields": [{"name": "total", "type": "money"}, {"name": "cost", "type": "money"}],
                                                "key_fields": [], "operations": [{"field": "total", **op}]}), question)["operations"][0]

    def test_a_rate_must_be_written_in_the_question(self):
        self.assertEqual(self.plan("Total of all invoices with 18% tax added", op="add_tax", rate=18)["rate"], Decimal(18))
        self.assertEqual(self.plan("Total of all invoices with 12.5 percent GST added", op="add_tax", rate=12.5)["rate"], Decimal("12.5"))
        for question, rate in (("Total of all invoices with tax added", 18), ("Total of all invoices with 18% tax added", 28),
                               ("Total of all invoices with 18% tax added", None), ("Total of all invoices with 18% tax added", "18; DROP")):
            with self.subTest(question=question, rate=rate), self.assertRaises(engine.PlanError):
                self.plan(question, op="add_tax", rate=rate)

    def test_a_discount_rate_is_also_the_persons(self):
        self.assertEqual(self.plan("Total of all invoices after a 10% discount", op="discount", rate=10)["rate"], Decimal(10))
        with self.assertRaises(engine.PlanError):
            self.plan("Total of all invoices after a discount", op="discount", rate=10)

    def test_a_margin_names_the_cost_field(self):
        self.assertEqual(self.plan("Margin across all invoices", op="margin", cost="cost")["cost"], "cost")
        for cost in ("total", "nope", None):
            with self.subTest(cost=cost), self.assertRaises(engine.PlanError):
                self.plan("Margin across all invoices", op="margin", cost=cost)


class FinancialRouting(unittest.TestCase):
    def test_these_read_every_page(self):
        for q in ("What is the total of all invoices with 18% GST added?", "Total across all invoices after a 10% discount",
                  "What is the margin on every invoice?", "Average markup across all the invoices",
                  "What would all the invoice totals be excluding tax at 18%?"):
            with self.subTest(q=q):
                self.assertTrue(router.is_calculation(q))

    def test_a_lookup_that_uses_the_words_is_not_a_calculation(self):
        for q in ("What discount does the contract allow?", "What is the tax rate in this agreement?", "What is the margin of error described in section 3?",
                  "What is the discount on invoice INV-7?", "Does the price include tax?"):
            with self.subTest(q=q):
                self.assertFalse(router.is_calculation(q))


from tests.test_analysis_pipeline import FakeChat, doc, invoices


def _ask(question, operations, pages=None):
    """The whole path with the fake model: planned from `operations`, read from `pages`, calculated in code, written."""
    plan = {"record_type": "invoice", "key_fields": ["invoice_number"],
            "fields": [{"name": "invoice_number", "label": "Invoice", "type": "text"}, {"name": "vendor", "label": "Vendor", "type": "text"},
                       {"name": "total", "label": "Total", "type": "money"}],
            "operations": operations, "filters": []}
    return pipeline.run(question, [doc(pages or invoices(3))], FakeChat(plan))


class Written(unittest.TestCase):
    def test_a_tax_rate_added_to_every_invoice_total(self):
        # the three invoices total 1,000 + 2,000 + 3,000 = 6,000.00; × 1.18 = 7,080.00
        result = _ask("What is the total of all invoices with 18% tax added?", [{"op": "add_tax", "field": "total", "rate": 18}])
        self.assertIn("7,080.00", result.answer)
        self.assertIn("18% tax added", result.answer)
        self.assertIn("6,000.00", result.answer)

    def test_a_rate_the_model_made_up_is_refused_in_words(self):
        result = _ask("What is the total of all invoices with tax added?", [{"op": "add_tax", "field": "total", "rate": 18}])
        self.assertIn("I need a number from you", result.answer)
        self.assertIn("written in your question", result.answer)
        self.assertNotIn("7,080", result.answer)
