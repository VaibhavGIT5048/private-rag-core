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


from APP.analysis import finance


class Interest(unittest.TestCase):
    """Interest, loan payments and present value. Every expected value is worked out by hand (the working is beside it)."""

    def test_simple_interest_is_principal_times_rate_times_years(self):
        # 100000 × 8 / 100 × 5 = 40000.00
        r = finance.simple_interest(Decimal(100000), Decimal(8), Decimal(5), "years")
        self.assertEqual((r["interest"], r["total"]), ("40000.00", "140000.00"))
        self.assertEqual(finance.simple_interest(Decimal(120000), Decimal(6), Decimal(6), "months")["interest"], "3600.00")   # 120000 × 6% × 6/12

    def test_compound_interest_grows_by_the_rate_each_period(self):
        # yearly: 100000 × 1.08^5 = 100000 × 1.4693280768 = 146932.80768 -> 146932.81, interest 46932.81
        r = finance.compound_interest(Decimal(100000), Decimal(8), Decimal(5), "years", "yearly")
        self.assertEqual((r["total"], r["interest"], r["periods"]), ("146932.81", "46932.81", 5))
        # monthly: 1000 × (1 + 12/100/12)^12 = 1000 × 1.01^12 = 1000 × 1.12682503013… = 1126.83, interest 126.83
        r = finance.compound_interest(Decimal(1000), Decimal(12), Decimal(1), "years", "monthly")
        self.assertEqual((r["total"], r["interest"], r["periods"]), ("1126.83", "126.83", 12))

    def test_a_loan_payment_repays_principal_and_interest_in_equal_instalments(self):
        # 100000 at 12% a year paid monthly for 12 months: i = 0.01; payment = 100000 × 0.01 / (1 − 1.01^−12) = 8884.8788…
        r = finance.loan_payment(Decimal(100000), Decimal(12), Decimal(12), "months", "monthly")
        self.assertEqual((r["payment"], r["payments"]), ("8884.88", 12))
        self.assertEqual((r["total_paid"], r["total_interest"]), ("106618.55", "6618.55"))      # 8884.8788… × 12 = 106618.5457…
        # no interest: 12000 over 12 months is 1000 a month
        self.assertEqual(finance.loan_payment(Decimal(12000), Decimal(0), Decimal(12), "months", "monthly")["payment"], "1000.00")

    def test_present_value_discounts_a_future_amount(self):
        # 1000 in 2 years at 10% a year: 1000 / 1.1^2 = 1000 / 1.21 = 826.446… -> 826.45
        r = finance.present_value(Decimal(1000), Decimal(10), Decimal(2), "years", "yearly")
        self.assertEqual((r["value"], r["discount"]), ("826.45", "173.55"))

    def test_out_of_range_inputs_are_refused_before_any_arithmetic(self):
        bad = [(Decimal(-1), Decimal(8), Decimal(5), "years", "yearly"), (Decimal(1000), Decimal(101), Decimal(5), "years", "yearly"),
               (Decimal(1000), Decimal(-1), Decimal(5), "years", "yearly"), (Decimal(1000), Decimal(8), Decimal(0), "years", "yearly"),
               (Decimal(1000), Decimal(8), Decimal(101), "years", "daily"),          # 36,865 periods
               (Decimal(1000), Decimal(8), Decimal("2.5"), "years", "yearly"),       # 2.5 whole periods do not exist
               (Decimal(1000), Decimal(8), Decimal(5), "decades", "yearly"), (Decimal(1000), Decimal(8), Decimal(5), "years", "hourly"),
               (Decimal("NaN"), Decimal(8), Decimal(5), "years", "yearly"), (Decimal(10) ** 30, Decimal(8), Decimal(5), "years", "yearly")]
        for args in bad:
            for fn in (finance.compound_interest, finance.loan_payment, finance.present_value):
                with self.subTest(fn=fn.__name__, args=args), self.assertRaises(finance.OutOfRange):
                    fn(*args)

    def test_the_longest_allowed_term_still_works_and_is_exact(self):
        r = finance.compound_interest(Decimal(1000), Decimal(1), Decimal(100), "years", "yearly")      # 1000 × 1.01^100 = 2704.813829…
        self.assertEqual(r["total"], "2704.81")


class InterestInTheEngine(unittest.TestCase):
    def test_interest_on_an_amount_read_from_the_pages(self):
        # the three invoices total 6000.00; compound interest at 10% a year for 2 years: 6000 × 1.1^2 = 7260.00, interest 1260.00
        records, pages = _totals("1000.00", "2000.00", "3000.00")
        op = {"op": "compound_interest", "field": "total", "rate": 10, "term": 2, "unit": "years", "frequency": "yearly"}
        made = _one(engine.compute(records, _plan(op), pages), "compound_interest")
        self.assertEqual((made["value"], made["total"], made["currency"]), ("1260.00", "7260.00", "INR"))
        self.assertEqual(len(made["inputs"]), 3)                          # the page figures it started from, each citable

    def test_an_amount_the_person_wrote_needs_no_page(self):
        op = {"op": "loan_payment", "principal": 100000, "rate": 12, "term": 12, "unit": "months", "frequency": "monthly"}
        made = _one(engine.compute([], _plan(op), {}), "loan_payment")
        self.assertEqual((made["value"], made["total_interest"], made["currency"]), ("8884.88", "6618.55", None))

    def test_the_plan_is_checked(self):
        base = {"op": "present_value", "principal": 1000, "rate": 10, "term": 2, "unit": "years", "frequency": "yearly"}
        for change in ({"rate": 101}, {"rate": -1}, {"rate": "x"}, {"term": 0}, {"term": 2.5}, {"unit": "decades"}, {"frequency": "hourly"},
                       {"principal": -5}, {"principal": None}, {"term": 1300}, {"principal": 10 ** 30}):
            op = {**base, **change}
            with self.subTest(change=change), self.assertRaises(engine.PlanError):
                engine.compute([], _plan(op), {})


class InterestPlans(unittest.TestCase):
    def plan(self, question, **op):
        import json
        return pipeline._clean_plan(json.dumps({"record_type": "loan", "fields": [{"name": "total", "type": "money"}], "key_fields": [],
                                                "operations": [op]}), question)["operations"][0]

    def test_every_input_is_the_persons_own_number_and_the_compounding_is_their_words(self):
        q = "Calculate the compound interest on 1,00,000 at 8% for 5 years compounded monthly"
        got = self.plan(q, op="compound_interest", principal=100000, rate=8, term=5, unit="years", frequency="daily")
        self.assertEqual((got["principal"], got["rate"], got["term"], got["unit"], got["frequency"], got["frequency_stated"]),
                         (Decimal(100000), Decimal(8), Decimal(5), "years", "monthly", True))

    def test_the_amount_may_be_a_figure_in_the_document(self):
        got = self.plan("Calculate the interest on the total at 8% for 18 months", op="simple_interest", field="total", rate=8, term=18, unit="months")
        self.assertEqual((got["field"], got["term"], got["unit"], got["frequency_stated"]), ("total", Decimal(18), "months", False))

    def test_a_number_the_person_did_not_write_is_asked_for_never_used(self):
        q = "Calculate the compound interest on 1,00,000 at 8% for 5 years"
        for change in ({"rate": 9}, {"term": 6}, {"unit": "months"}, {"principal": 99999, "field": None}, {"rate": None}, {"term": None}):
            op = {"op": "compound_interest", "principal": 100000, "rate": 8, "term": 5, "unit": "years", **change}
            with self.subTest(change=change), self.assertRaises(engine.NeedsNumber):
                self.plan(q, **op)
        with self.assertRaises(engine.NeedsNumber):
            self.plan("Calculate the compound interest on the loan for 5 years", op="compound_interest", principal=100000, rate=8, term=5, unit="years")


class InterestWritten(unittest.TestCase):
    def test_the_answer_shows_the_result_the_working_figures_and_the_assumptions(self):
        # 6,000.00 at 10% a year for 2 years, compounded yearly (not stated): 6000 × 1.1^2 = 7,260.00; interest 1,260.00
        op = {"op": "compound_interest", "field": "total", "rate": 10, "term": 2, "unit": "years", "principal": None}
        result = _ask("Calculate the compound interest on the total of all invoices at 10% for 2 years", [op])
        self.assertIn("Compound interest on INR 6,000.00: **INR 1,260.00**", result.answer)
        self.assertIn("amount at the end: INR 7,260.00", result.answer)
        self.assertIn("**Assumptions**", result.answer)
        self.assertIn("yearly (assumed: the question does not say)", result.answer)

    def test_a_loan_payment_from_figures_the_person_wrote(self):
        op = {"op": "loan_payment", "principal": 100000, "rate": 12, "term": 12, "unit": "months"}
        result = _ask("Calculate the monthly payment on a loan of 1,00,000 at 12% for 12 months", [op])
        self.assertIn("**8,884.88** a month, 12 payments", result.answer)
        self.assertIn("interest INR 6,618.55".replace("INR ", ""), result.answer.replace("INR ", ""))


class InterestRouting(unittest.TestCase):
    def test_asking_to_calculate_with_a_rate_and_a_term_reads_the_document(self):
        for q in ("Calculate the compound interest on the loan amount at 8% for 5 years", "What would the monthly payment be at 9% over 20 years?",
                  "Work out the present value of the payment due in 3 years at 6% a year"):
            with self.subTest(q=q):
                self.assertTrue(router.is_calculation(q), q)

    def test_a_lookup_of_the_words_is_not_a_calculation(self):
        for q in ("What is the interest rate in the agreement?", "The interest is 8% for 5 years according to section 2, is that right?",
                  "Explain what compound interest means", "How long is the loan term?", "What is the late payment interest described in section 4?"):
            with self.subTest(q=q):
                self.assertFalse(router.is_calculation(q), q)


def _rows(*rows):
    """Records of (vendor, date): one page each."""
    return _ledger([(vendor, "INR 1.00", "INR 0.00", "INR 10.00", when) for vendor, when in rows])


class Probability(unittest.TestCase):
    """An observed frequency is a count of the records read, said as such. It is never a prediction, and a probability is never
    outside 0 to 100%."""
    DATA = (("Acme", "05 Oct 2026"), ("Acme", "12 Oct 2026"), ("Bright", "20 Oct 2026"), ("Acme", "03 Nov 2026"), ("Bright", "09 Nov 2026"))

    def test_the_observed_frequency_of_an_event(self):
        # 3 of the 5 records are Acme: 3 / 5 = 60.00%
        records, pages = _rows(*self.DATA)
        made = _one(engine.compute(records, _plan({"op": "probability", "event": {"field": "vendor", "equals": "Acme"}}), pages), "probability")
        self.assertEqual((made["value"], made["successes"], made["population"], made["conditional"]), ("60.00", 3, 5, False))
        self.assertIn("3 / 5 × 100 = 60.00%", " ".join(made["steps"]))

    def test_a_conditional_probability_counts_within_the_given_records_only(self):
        # October has 3 records and 2 are Acme: 2 / 3 = 66.67%
        records, pages = _rows(*self.DATA)
        op = {"op": "probability", "event": {"field": "vendor", "equals": "Acme"}, "given": {"field": "date", "from": "2026-10-01", "to": "2026-10-31"}}
        made = _one(engine.compute(records, _plan(op), pages), "probability")
        self.assertEqual((made["value"], made["successes"], made["population"], made["conditional"]), ("66.67", 2, 3, True))

    def test_no_records_to_count_in_gives_a_warning_not_a_number(self):
        records, pages = _rows(*self.DATA)
        op = {"op": "probability", "event": {"field": "vendor", "equals": "Acme"}, "given": {"field": "vendor", "equals": "Nobody"}}
        result = engine.compute(records, _plan(op), pages)
        self.assertEqual([c for c in result["computations"] if c["op"] == "probability"], [])
        self.assertIn("empty_population", [w["code"] for w in result["warnings"]])

    def test_an_event_that_never_happens_is_zero_and_one_that_always_does_is_a_hundred(self):
        records, pages = _rows(*self.DATA)
        for name, expected in (("Nobody", "0.00"), ):
            made = _one(engine.compute(records, _plan({"op": "probability", "event": {"field": "vendor", "equals": name}}), pages), "probability")
            self.assertEqual(made["value"], expected)
        only, pages = _rows(("Acme", "05 Oct 2026"), ("Acme", "06 Oct 2026"))
        made = _one(engine.compute(only, _plan({"op": "probability", "event": {"field": "vendor", "equals": "Acme"}}), pages), "probability")
        self.assertEqual(made["value"], "100.00")

    def test_the_plan_is_checked(self):
        records, pages = _rows(*self.DATA)
        for op in ({"op": "probability"}, {"op": "probability", "event": "Acme"}, {"op": "probability", "event": {"field": "vendor"}},
                   {"op": "probability", "event": {"field": "vendor", "equals": "Acme"}, "given": 5}):
            with self.subTest(op=op), self.assertRaises(engine.PlanError):
                engine.compute(records, _plan(op), pages)


def _outcomes(*pairs):
    """Records of (value, probability) as 'Outcome: 100' / 'Chance: 0.5'."""
    texts = [f"Outcome {n}\nValue: INR {v}\nChance: {p}" for n, (v, p) in enumerate(pairs, 1)]
    records = []
    for n, text in enumerate(texts, 1):
        value, chance = pairs[n - 1]
        r = _record(n, outcome=(f"Outcome {n}", n), value=(f"INR {value}", n), chance=(str(chance), n))
        for name, label in (("value", "Value: "), ("chance", "Chance: ")):
            raw = r["fields"][name]["raw"]
            r["fields"][name]["page_char_start"] = text.index(label + raw) + len(label)
            r["fields"][name]["page_char_end"] = r["fields"][name]["page_char_start"] + len(raw)
        records.append(r)
    plan = {"operations": [{"op": "expected_value", "field": "value", "weight": "chance"}], "filters": [], "key_fields": ["outcome"],
            "fields": [{"name": "outcome", "type": "text"}, {"name": "value", "type": "money"}, {"name": "chance", "type": "number"}]}
    return records, plan, _page_texts(texts)


class ExpectedValue(unittest.TestCase):
    def test_each_outcome_times_its_probability_added_up(self):
        # 100 × 0.5 + 200 × 0.3 + 500 × 0.2 = 50 + 60 + 100 = 210.00
        records, plan, pages = _outcomes((100, "0.5"), (200, "0.3"), (500, "0.2"))
        made = _one(engine.compute(records, plan, pages), "expected_value")
        self.assertEqual((made["value"], made["currency"]), ("210.00", "INR"))
        self.assertIn("100 × 0.5 + 200 × 0.3 + 500 × 0.2 = 210.00", " ".join(made["steps"]))

    def test_probabilities_given_in_percent_that_add_to_100_are_read_as_percent(self):
        records, plan, pages = _outcomes((100, "50"), (200, "30"), (500, "20"))
        self.assertEqual(_one(engine.compute(records, plan, pages), "expected_value")["value"], "210.00")

    def test_probabilities_that_do_not_add_up_give_a_warning_not_a_value(self):
        for chances in (("0.5", "0.3", "0.1"), ("0.5", "0.3", "0.3")):
            records, plan, pages = _outcomes((100, chances[0]), (200, chances[1]), (500, chances[2]))
            result = engine.compute(records, plan, pages)
            self.assertEqual([c for c in result["computations"] if c["op"] == "expected_value"], [])
            self.assertIn("probabilities_do_not_add_up", [w["code"] for w in result["warnings"]])

    def test_a_probability_below_zero_or_above_one_is_left_out_and_the_result_says_so(self):
        records, plan, pages = _outcomes((100, "1.5"), (200, "-0.5"), (500, "0.0"))
        result = engine.compute(records, plan, pages)
        self.assertEqual([c for c in result["computations"] if c["op"] == "expected_value"], [])
        self.assertTrue(result["partial"])
        self.assertEqual({e["reason"] for e in result["excluded"]}, {"not_a_probability"})


class ProbabilityPlansAndWords(unittest.TestCase):
    def plan(self, question, **op):
        import json
        return pipeline._clean_plan(json.dumps({"record_type": "invoice", "fields": [{"name": "vendor", "type": "text"}, {"name": "date", "type": "date"},
                                                {"name": "total", "type": "money"}], "key_fields": [], "operations": [op]}), question)["operations"][0]

    def test_an_event_and_a_condition_are_filters_on_known_fields(self):
        got = self.plan("Probability that an invoice is from Acme given it is from October", op="probability", event={"field": "vendor", "equals": "Acme"},
                        given={"field": "date", "from": "2026-10-01", "to": "2026-10-31"})
        self.assertEqual((got["event"], got["given"]["field"]), ({"field": "vendor", "equals": "Acme"}, "date"))
        for bad in ({"event": None}, {"event": {"field": "nope", "equals": "x"}}, {"event": {"field": "vendor", "equals": "A"}, "given": "x"},
                    {"event": {"field": ["vendor"], "equals": "A"}}):
            with self.subTest(bad=bad), self.assertRaises(engine.PlanError):
                self.plan("Probability that an invoice is from Acme", op="probability", **bad)

    def test_the_words_with_records_to_count_read_every_page_and_a_lookup_does_not(self):
        for q in ("What is the probability that an invoice is from Acme?", "What are the chances that a payment is late across all the invoices?",
                  "What is the expected value of the outcomes in the table?"):
            with self.subTest(q=q):
                self.assertTrue(router.is_calculation(q), q)
        for q in ("What is the probability of rain according to the report?", "What chance of default does the contract describe in section 3?",
                  "Explain the odds ratio in this paper", "What is the probability that invoice INV-7 was paid?"):
            with self.subTest(q=q):
                self.assertFalse(router.is_calculation(q), q)

    def test_the_answer_says_it_is_an_observed_frequency_not_a_prediction(self):
        op = {"op": "probability", "event": {"field": "vendor", "equals": "Lucerne Office Services"}}
        result = _ask("What is the probability that an invoice is from Lucerne Office Services?", [op])
        self.assertIn("**100.00%** (3 of 3 records)", result.answer)
        self.assertIn("not a prediction", result.answer)
        self.assertIn("only 3 records: a small sample", result.answer)


def _months(*pairs):
    """One invoice per (amount, date)."""
    return _ledger([("Acme", "INR 1.00", "INR 0.00", f"INR {amount}", when) for amount, when in pairs])


class WhatIfAndScenarios(unittest.TestCase):
    def test_a_stated_rise_or_fall_applied_to_the_total(self):
        # 100.00 + 200.00 = 300.00. Up 10%: 300 × 1.10 = 330.00 (+30.00). Down 20%: 300 × 0.80 = 240.00 (−60.00).
        records, pages = _totals("100.00", "200.00")
        up = _one(engine.compute(records, _plan({"op": "what_if", "field": "total", "change": 10}), pages), "what_if")
        self.assertEqual((up["value"], up["base_value"], up["difference"], up["change"]), ("330.00", "300.00", "30.00", 10))
        down = _one(engine.compute(records, _plan({"op": "what_if", "field": "total", "change": -20}), pages), "what_if")
        self.assertEqual((down["value"], down["difference"]), ("240.00", "-60.00"))

    def test_low_base_and_high_scenarios_from_stated_rates(self):
        # base total 1000.00 grown by 2%, 5% and 8%: 1020.00, 1050.00, 1080.00, named low, base, high by their rates
        records, pages = _totals("400.00", "600.00")
        made = _one(engine.compute(records, _plan({"op": "scenarios", "field": "total", "growth": [8, 2, 5]}), pages), "scenarios")
        self.assertEqual([(s["name"], s["rate"], s["value"]) for s in made["scenarios"]], [("low", 2, "1020.00"), ("base", 5, "1050.00"), ("high", 8, "1080.00")])
        self.assertEqual(made["base_value"], "1000.00")
        two = _one(engine.compute(records, _plan({"op": "scenarios", "field": "total", "growth": [-10, 10]}), pages), "scenarios")
        self.assertEqual([(s["name"], s["value"]) for s in two["scenarios"]], [("low", "900.00"), ("high", "1100.00")])

    def test_the_plan_is_checked(self):
        records, pages = _totals("100.00")
        for op in ({"op": "what_if", "field": "total"}, {"op": "what_if", "field": "total", "change": 1001}, {"op": "what_if", "field": "total", "change": -101},
                   {"op": "what_if", "field": "total", "change": "up"}, {"op": "scenarios", "field": "total", "growth": []},
                   {"op": "scenarios", "field": "total", "growth": [1, 2, 3, 4, 5, 6]}, {"op": "scenarios", "field": "total", "growth": ["x"]},
                   {"op": "scenarios", "field": "total", "growth": [1001]}):
            with self.subTest(op=op), self.assertRaises(engine.PlanError):
                engine.compute(records, _plan(op), pages)


class Trend(unittest.TestCase):
    def forecast(self, pairs, ahead=1):
        records, pages = _months(*pairs)
        result = engine.compute(records, _plan({"op": "trend", "field": "total", "by": "date", "ahead": ahead}), pages)
        return result, next((c for c in result["computations"] if c["op"] == "trend"), None)

    def test_a_straight_line_through_the_monthly_totals_carried_one_month_on(self):
        # 100, 200, 300 in Jan, Feb, Mar: slope 100 a month, so April is 400.00
        result, made = self.forecast([("100.00", "05 Jan 2026"), ("200.00", "05 Feb 2026"), ("300.00", "05 Mar 2026")])
        self.assertEqual((made["value"], made["next_period"], made["points"]), ("400.00", "2026-04", 3))
        self.assertEqual((made["first_period"], made["last_period"]), ("2026-01", "2026-03"))

    def test_least_squares_over_uneven_months(self):
        # 100, 150, 250, 300 at x = 0..3: slope (4 × 1550 − 6 × 800) / (4 × 14 − 36) = 70, intercept (800 − 420) / 4 = 95; May (x = 4) = 375.00
        _, made = self.forecast([("100.00", "05 Jan 2026"), ("150.00", "05 Feb 2026"), ("250.00", "05 Mar 2026"), ("300.00", "05 Apr 2026")])
        self.assertEqual(made["value"], "375.00")

    def test_a_missing_month_is_a_gap_in_the_line_not_a_zero(self):
        # Jan 100, Mar 300, Apr 400 at x = 0, 2, 3: slope 100, intercept 100; May (x = 4) = 500.00
        _, made = self.forecast([("100.00", "05 Jan 2026"), ("300.00", "05 Mar 2026"), ("400.00", "05 Apr 2026")])
        self.assertEqual(made["value"], "500.00")

    def test_several_months_ahead_and_several_invoices_in_one_month(self):
        # Jan 60 + 40 = 100, Feb 200, Mar 300 at x = 0, 1, 2: intercept 100, slope 100. Three months after March is June, x = 5: 100 + 100 × 5 = 600.00
        _, made = self.forecast([("60.00", "05 Jan 2026"), ("40.00", "20 Jan 2026"), ("200.00", "05 Feb 2026"), ("300.00", "05 Mar 2026")], ahead=3)
        self.assertEqual((made["value"], made["next_period"]), ("600.00", "2026-06"))     # intercept 100, slope 100, x = 2 + 3 = 5

    def test_fewer_than_three_months_is_a_warning_not_a_forecast(self):
        result, made = self.forecast([("100.00", "05 Jan 2026"), ("200.00", "05 Feb 2026")])
        self.assertIsNone(made)
        self.assertIn("too_few_periods", [w["code"] for w in result["warnings"]])

    def test_a_record_with_no_readable_date_is_left_out(self):
        records, pages = _months(("100.00", "05 Jan 2026"), ("200.00", "05 Feb 2026"), ("300.00", "05 Mar 2026"), ("900.00", "sometime"))
        result = engine.compute(records, _plan({"op": "trend", "field": "total", "by": "date", "ahead": 1}), pages)
        self.assertEqual(_one(result, "trend")["value"], "400.00")
        self.assertTrue(result["partial"])

    def test_the_plan_is_checked(self):
        records, pages = _months(("100.00", "05 Jan 2026"), ("200.00", "05 Feb 2026"), ("300.00", "05 Mar 2026"))
        for op in ({"op": "trend", "field": "total", "ahead": 1}, {"op": "trend", "field": "total", "by": "total", "ahead": 1},
                   {"op": "trend", "field": "total", "by": "date", "ahead": 0}, {"op": "trend", "field": "total", "by": "date", "ahead": 25},
                   {"op": "trend", "field": "total", "by": "date", "ahead": 1.5}, {"op": "trend", "field": "total", "by": "date", "ahead": "next"}):
            with self.subTest(op=op), self.assertRaises(engine.PlanError):
                engine.compute(records, _plan(op), pages)


class EstimationPlansAndWords(unittest.TestCase):
    def plan(self, question, **op):
        import json
        return pipeline._clean_plan(json.dumps({"record_type": "invoice", "fields": [{"name": "date", "type": "date"}, {"name": "total", "type": "money"}],
                                                "key_fields": [], "operations": [{"field": "total", **op}]}), question)["operations"][0]

    def test_a_what_if_change_is_the_persons_number_and_the_direction_is_their_words(self):
        self.assertEqual(self.plan("What would all the invoices total if costs rise by 10%?", op="what_if", change=10)["change"], Decimal(10))
        self.assertEqual(self.plan("What would all the invoices total if costs fall by 10%?", op="what_if", change=10)["change"], Decimal(-10))
        self.assertEqual(self.plan("What would all the invoices total at -5%?", op="what_if", change=5)["change"], Decimal(-5))
        for question, change, kind in (("What would all the invoices total if costs rise?", 10, "number"), ("What would all the invoices total if costs rise by 10%?", 12, "number"),
                                       ("What would all the invoices total with a 10% change?", 10, "direction")):
            with self.subTest(question=question), self.assertRaises(engine.NeedsNumber):
                self.plan(question, op="what_if", change=change)

    def test_scenario_percentages_must_all_be_written(self):
        got = self.plan("Low, base and high estimate of all the invoices if they grow 2%, 5% or 8%", op="scenarios", growth=[2, 5, 8])
        self.assertEqual(got["growth"], [Decimal(2), Decimal(5), Decimal(8)])
        with self.assertRaises(engine.NeedsNumber):
            self.plan("Low, base and high estimate of all the invoices if they grow 2%, 5% or 8%", op="scenarios", growth=[2, 5, 9])

    def test_how_far_ahead_comes_from_the_question(self):
        self.assertEqual(self.plan("Forecast next month's invoice total", op="trend", by="date", ahead=1)["ahead"], 1)
        self.assertEqual(self.plan("Forecast the invoice totals for the next 3 months", op="trend", by="date", ahead=3)["ahead"], 3)
        for question, ahead in (("Forecast the invoice totals", 1), ("Forecast the invoice totals for the next 3 months", 6), ("Forecast next month", "1")):
            with self.subTest(question=question, ahead=ahead), self.assertRaises(engine.NeedsNumber):
                self.plan(question, op="trend", by="date", ahead=ahead)
        with self.assertRaises(engine.PlanError):
            self.plan("Forecast next month", op="trend", by="total", ahead=1)

    def test_estimation_words_with_records_read_every_page_and_a_lookup_does_not(self):
        for q in ("Forecast next month's total from all the invoices", "What would all the invoices total if costs rise by 10%?",
                  "Give low, base and high scenarios for the invoices if they grow 2%, 5% or 8%", "Extrapolate the monthly invoice totals to the next 3 months"):
            with self.subTest(q=q):
                self.assertTrue(router.is_calculation(q), q)
        for q in ("What is the forecast in the report?", "What does the contract say about the projected costs?", "Explain what a trend line is",
                  "Which scenarios are described in section 4?", "What is the estimate on invoice INV-9?"):
            with self.subTest(q=q):
                self.assertFalse(router.is_calculation(q), q)

    def test_the_answer_marks_an_estimate_as_one(self):
        # the three invoices total 6,000.00; 10% more is 6,600.00
        result = _ask("What would all the invoices total if costs rise by 10%?", [{"op": "what_if", "field": "total", "change": 10}])
        self.assertIn("Estimate if Total were 10% higher: **INR 6,600.00**", result.answer)
        self.assertIn("INR 6,000.00 read from the file", result.answer)


from APP.analysis import expression as ex


class Expressions(unittest.TestCase):
    """Brackets, powers and roots, in exact decimals, by a small parser that never runs the text as code. Expected values by hand."""

    def test_arithmetic_with_the_usual_order(self):
        for text, expected in (("(120 * 1.18) / 4", "35.4"),         # 141.6 / 4
                               ("2 + 3 * 4 ^ 2", "50"),              # 2 + 3 × 16
                               ("2 ^ 3 ^ 2", "512"),                 # a power groups to the right: 2 ^ 9
                               ("(3 + 4) ^ 2", "49"), ("-(2 + 3) * 4", "-20"), ("10 / 4", "2.5"), ("7 - 2 - 1", "4"),
                               ("1 / 3", "0.3333333333"),            # at most ten decimal places
                               ("sqrt(144)", "12"), ("sqrt(2)", "1.4142135624"), ("root(27, 3)", "3"), ("2 ^ -2", "0.25"), ("0.1 + 0.2", "0.3")):
            with self.subTest(text=text):
                self.assertEqual(ex.evaluate(text)["value"], expected)

    def test_the_numbers_and_names_in_it_are_listed_so_each_can_be_checked(self):
        parsed = ex.evaluate("(subtotal + 18.5) ^ 2", {"subtotal": Decimal(100)})
        self.assertEqual(parsed["value"], "14042.25")                 # 118.5 × 118.5
        self.assertEqual((parsed["numbers"], parsed["names"]), (["18.5"], ["subtotal"]))        # the exponent 2 is part of the shape, not a figure

    def test_what_is_not_arithmetic_is_refused_before_anything_runs(self):
        for text in ("1 / 0", "sqrt(-1)", "root(-8, 3)", "root(8, 0)", "root(8, 11)", "2 ^ 0.5", "10 ^ 1000", "9 ^ 99999", "2 ^ 101", "99999999999999999999 ^ 10",
                     "", "   ", "(" * 40 + "1" + ")" * 40, "1 + " * 100 + "1", "1e5", "٣ + ٤", "os.system('x')", "__import__('os')", "a.b", "1 +", "(1", "1)", "2 3",
                     "sin(1)", "x + 1", "1 + 1; 2", "1 // 2", "1 ** 2", "x" * 300):
            with self.subTest(text=text[:40]), self.assertRaises(ex.BadExpression):
                ex.evaluate(text)


class Units(unittest.TestCase):
    """Conversions use exact factors from a table in the code. A unit the table does not have, or two of different kinds, is refused."""

    def test_conversions_by_exact_factors(self):
        for value, source, target, expected in (("12", "km", "mi", "7.456454"),            # 12 × 1000 / 1609.344
                                                ("5", "lb", "kg", "2.267962"),             # 5 × 0.45359237 = 2.26796185, shown to six places
                                                ("1", "gal", "l", "3.785412"), ("2", "h", "min", "120"), ("100", "c", "f", "212"),
                                                ("0", "f", "c", "-17.777778"), ("300", "k", "c", "26.85"), ("1", "ft", "in", "12"),
                                                ("1", "mi", "km", "1.609344")):
            with self.subTest(value=value, source=source, target=target):
                self.assertEqual(ex.convert(Decimal(value), source, target)["value"], expected)

    def test_kinds_must_match_and_units_must_be_known(self):
        for source, target in (("km", "kg"), ("h", "m"), ("c", "kg"), ("parsec", "km"), ("km", "furlong"), ("", "km"), ("km", "km; drop")):
            with self.subTest(source=source, target=target), self.assertRaises(ex.BadExpression):
                ex.convert(Decimal(1), source, target)

    def test_a_temperature_below_absolute_zero_is_refused(self):
        with self.assertRaises(ex.BadExpression):
            ex.convert(Decimal(-300), "c", "k")


class ExpressionsInTheEngine(unittest.TestCase):
    def test_an_expression_over_a_figure_from_the_pages(self):
        # the invoices total 1000 + 2000 + 3000 = 6000; 6000 × 0.9 + 100 = 5500
        records, pages = _totals("1000.00", "2000.00", "3000.00")
        made = _one(engine.compute(records, _plan({"op": "expression", "expression": "total * 0.9 + 100"}), pages), "expression")
        self.assertEqual((made["value"], made["currency"]), ("5500", "INR"))
        self.assertEqual(len(made["inputs"]), 3)

    def test_an_expression_of_numbers_alone_needs_no_pages(self):
        made = _one(engine.compute([], _plan({"op": "expression", "expression": "(120 * 1.18) / 4"}), {}), "expression")
        self.assertEqual((made["value"], made["currency"]), ("35.4", None))

    def test_a_conversion_of_a_number_the_person_wrote(self):
        made = _one(engine.compute([], _plan({"op": "convert_units", "value": 12, "from": "km", "to": "mi"}), {}), "convert_units")
        self.assertEqual((made["value"], made["unit"]), ("7.456454", "mi"))

    def test_the_plan_is_checked(self):
        for op in ({"op": "expression"}, {"op": "expression", "expression": "1 / 0"}, {"op": "expression", "expression": "x" * 300},
                   {"op": "expression", "expression": "nope + 1"}, {"op": "expression", "expression": 5},
                   {"op": "convert_units", "from": "km", "to": "mi"}, {"op": "convert_units", "value": 1, "from": "km", "to": "kg"},
                   {"op": "convert_units", "value": 1, "from": "km"}, {"op": "convert_units", "value": "a", "from": "km", "to": "mi"}):
            with self.subTest(op=op), self.assertRaises(engine.PlanError):
                engine.compute([], _plan(op), {})


class ExpressionPlans(unittest.TestCase):
    def plan(self, question, **op):
        import json
        return pipeline._clean_plan(json.dumps({"record_type": "invoice", "fields": [{"name": "total", "type": "money"}], "key_fields": [],
                                                "operations": [op]}), question)["operations"][0]

    def test_every_number_in_an_expression_must_be_one_the_person_wrote(self):
        got = self.plan("What is (120 * 1.18) / 4?", op="expression", expression="(120 * 1.18) / 4")
        self.assertEqual(got["expression"], "(120 * 1.18) / 4")
        self.assertEqual(self.plan("What is 12 squared?", op="expression", expression="12 ^ 2")["expression"], "12 ^ 2")
        for question, expression in (("What is (120 * 1.18) / 4?", "(120 * 1.2) / 4"), ("What is 12 squared?", "12 ^ 3 + 99"), ("What is the total times 0.9?", "total * 0.95")):
            with self.subTest(expression=expression), self.assertRaises(engine.NeedsNumber):
                self.plan(question, op="expression", expression=expression)

    def test_a_name_must_be_a_number_field_and_the_text_must_be_arithmetic(self):
        self.assertEqual(self.plan("What is the total times 0.9?", op="expression", expression="total * 0.9")["expression"], "total * 0.9")
        for expression in ("vendor * 2", "os.system('x')", "1 +", "x" * 300, 7, None):
            with self.subTest(expression=expression), self.assertRaises(engine.PlanError):
                self.plan("What is the total times 2?", op="expression", expression=expression)

    def test_units_and_the_value_come_from_the_question(self):
        got = self.plan("Convert 12 km to miles", op="convert_units", value=12, **{"from": "km", "to": "mi"})
        self.assertEqual((got["value"], got["from"], got["to"]), (Decimal(12), "km", "mi"))
        for change in ({"value": 13}, {"from": "kg"}, {"to": "kg"}, {"to": "furlong"}):
            with self.subTest(change=change), self.assertRaises(engine.PlanError):
                self.plan("Convert 12 km to miles", **{"op": "convert_units", "value": 12, "from": "km", "to": "mi", **change})


class WithoutPages(unittest.TestCase):
    def test_a_calculation_of_numbers_alone_reads_no_page_and_asks_the_model_only_to_plan(self):
        plan = {"record_type": "none", "fields": [{"name": "total", "label": "Total", "type": "money"}], "key_fields": [], "filters": [],
                "operations": [{"op": "expression", "expression": "(120 * 1.18) / 4"}]}
        chat = FakeChat(plan)
        result = pipeline.run("What is (120 * 1.18) / 4?", [doc(invoices(3))], chat)
        self.assertEqual(len(chat.calls), 1)                                            # the plan only: no page was sent to the model
        self.assertIn("**35.4**", result.answer)
        self.assertIn("No pages were read", result.answer)
        self.assertEqual(result.sources, [])

    def test_a_conversion_is_written_with_its_working(self):
        plan = {"record_type": "none", "fields": [{"name": "total", "label": "Total", "type": "money"}], "key_fields": [], "filters": [],
                "operations": [{"op": "convert_units", "value": 12, "from": "km", "to": "mi"}]}
        result = pipeline.run("Convert 12 km to miles", [doc(invoices(3))], FakeChat(plan))
        self.assertIn("12 km = **7.456454 mi**", result.answer)


class ExpressionRouting(unittest.TestCase):
    def test_arithmetic_and_conversions_are_calculations(self):
        for q in ("What is (120 * 1.18) / 4?", "Calculate 15 + 27 * 3", "What is the square root of 144?", "What is 12 squared?",
                  "Convert 12 km to miles", "How many pounds is 5 kg?", "Convert 100 C to F"):
            with self.subTest(q=q):
                self.assertTrue(router.is_calculation(q), q)

    def test_dates_ranges_and_lookups_are_not(self):
        for q in ("What is the date 12/05/2026?", "Summarise pages 3-5", "What is the ISBN 978-3-16-148410-0?", "Convert the document to PDF",
                  "How do I convert units, according to this guide?", "What is 3 + 4 in section 2?", "What does the root of the problem mean?",
                  "Who is the contact at 555-1234?"):
            with self.subTest(q=q):
                self.assertFalse(router.is_calculation(q), q)
