"""The owner's answer-quality and calculation plan (2026-12-11), first slices: the benchmark, plain-language routing, follow-ups that
keep the earlier calculation's scope, percentages, and answers that give the result first. The model is scripted here (see
tests/answer_quality_cases.py); how a real model plans and reads is measured by scripts/answer_quality_scorecard.py --real."""
import json
import unittest
from decimal import Decimal, InvalidOperation
from unittest.mock import patch

import answer_quality_cases as aq
from APP.analysis import engine, pipeline, router


def _page_texts(texts):
    return {n: t for n, t in enumerate(texts, 1)}


class Scorecard(unittest.TestCase):
    """Release gate for the scripted benchmark: every case passes every axis that applies to it, and no figure is ever wrong while
    the answer claims to cover everything."""

    def test_every_case_passes_every_axis(self):
        import importlib.util, pathlib
        spec = importlib.util.spec_from_file_location("aq_scorecard", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "answer_quality_scorecard.py")
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        rows = []
        for case in aq.CASES:
            strategy, result, pages = script.run_case(case, aq.ScriptedChat(case.plan or {}, case.extractor), router, pipeline)
            scores = aq.score_case(case, strategy, result, pages)
            rows.append({"id": case.id, "family": case.family, "scores": scores,
                         "claimed_complete": bool(result and result.data and not result.data.get("partial"))})
            with self.subTest(case=case.id, question=case.question):
                self.assertEqual([a for a, ok in scores.items() if ok is False], [])
        self.assertEqual(aq.summarize(rows)["wrong_and_complete"], [])

    def test_the_benchmarks_own_answers_are_worked_out_without_the_engine(self):
        self.assertEqual(aq.indian(12345678.9), "1,23,45,678.90")
        self.assertEqual(aq.indian(0), "0.00")
        self.assertEqual(aq.western(1234567), "1,234,567.00")
        self.assertTrue(aq._close(aq.Fraction(1, 3) * 100, aq.Fraction(3333, 100)))
        self.assertFalse(aq._close(aq.Fraction(1, 3) * 100, aq.Fraction(3334, 100)))


class PlainLanguageRouting(unittest.TestCase):
    def test_how_people_really_ask_for_a_calculation_takes_the_calculation_path(self):
        for q in ("How much did we pay across all the invoices?", "How much do all the invoices come to?", "Sum up every invoice",
                  "avg invoice amount across all invoices", "What is the average invoice value?", "How much was spent with each vendor?",
                  "Which vendor did we spend the most with?", "What percentage of total spend went to Acme across all invoices?",
                  "What is the tax as a percentage of the subtotal across all invoices?", "What's the overall amount owed across these invoices?",
                  "By what percent did spending on the invoices change from October to November?", "totl of all invoices",
                  "What is the avrage of all the invoices?", "Total of all invoces"):
            with self.subTest(q=q):
                self.assertEqual(router.strategy(q), "whole_document")

    def test_a_printed_figure_a_fact_or_a_report_question_keeps_the_passage_path(self):
        for q in ("What is the total on invoice INV-2026-002?", "Who issued invoice INV-2026-002?", "What's the payment due date?",
                  "How much does the report say about risk?", "What percentage of employees answered the survey?",
                  "What is the average temperature rise the author predicts?", "How much is this invoice?", "What share of the market does it hold?",
                  "How many pages is this?", "What is the ratio described in section 2?", "Is the total correct on invoice INV-7?"):
            with self.subTest(q=q):
                self.assertNotEqual(router.strategy(q), "whole_document")

    def test_a_misspelt_word_is_read_as_the_one_word_it_can_be_and_nothing_else(self):
        self.assertEqual(router.normal("totl of all invoces"), "total of all invoices")
        self.assertEqual(router.normal("What is the avrage?"), "What is the average?")
        self.assertEqual(router.normal("A total pivot of the motel"), "A total pivot of the motel")    # short and real words stay
        self.assertEqual(router.normal("Totla"), "Total")


class FollowUps(unittest.TestCase):
    def test_the_planner_is_given_the_follow_up_as_well_as_what_it_follows(self):
        earlier = [{"question": "What is the total of all invoices from Acme Supplies Pvt Ltd?", "strategy": "whole_document"}]
        resolved = router.resolve("And what's the average for those?", earlier)
        case = next(c for c in aq.CASES if c.id == "fol-1")
        seen = []

        class Recording(aq.ScriptedChat):
            def complete_messages(self, messages, **kwargs):
                seen.append(messages[-1]["content"])
                return super().complete_messages(messages, **kwargs)

        pipeline.run(resolved, [pipeline.Doc("d", "invoices.pdf", aq.document_pages("invoices"))], Recording(case.plan))
        planned = next(text for text in seen if text.startswith("PLAN REQUEST"))
        self.assertIn("Acme Supplies Pvt Ltd", planned)
        self.assertIn("average for those", planned)
        self.assertEqual(router.split_for_calculation(resolved), (resolved, ""))

    def test_a_follow_up_of_a_follow_up_keeps_the_first_scope(self):
        earlier = [{"question": "What is the total of all invoices from Acme?", "strategy": "whole_document"},
                   {"question": "And the average of those?", "strategy": "whole_document"}]
        resolved = router.resolve("What about the highest of them?", earlier)
        self.assertIn("from Acme", resolved)
        self.assertIn("average of those", resolved)
        self.assertIn("highest of them", resolved)

    def test_a_follow_up_to_a_calculation_keeps_the_earlier_questions_scope(self):
        earlier = [{"question": "What is the total of all invoices from Acme?", "strategy": "whole_document"}]
        resolved = router.resolve("And what's the average for those?", earlier)
        self.assertIn("What is the total of all invoices from Acme?", resolved)
        self.assertIn("And what's the average for those?", resolved)
        self.assertEqual(router.strategy(resolved), "whole_document")

    def test_only_the_latest_turn_is_followed_and_only_when_it_was_a_calculation(self):
        calc = {"question": "What is the total of all invoices?", "strategy": "whole_document"}
        lookup = {"question": "Who issued invoice INV-2?", "strategy": "passages"}
        self.assertEqual(router.resolve("What about the highest one?", [calc, lookup]), "What about the highest one?")
        self.assertIn(calc["question"], router.resolve("What about the highest one?", [lookup, calc]))
        self.assertIn(calc["question"], router.resolve("and the average?", [{**calc, "strategy": "combined"}]))

    def test_a_question_that_stands_on_its_own_is_left_as_it_is(self):
        calc = {"question": "What is the total of all invoices?", "strategy": "whole_document"}
        for q in ("Who signed the contract?", "What is the total of all receipts?", "Summarise this document"):
            with self.subTest(q=q):
                self.assertEqual(router.resolve(q, [calc]), q)
        self.assertEqual(router.resolve("And the average for those?", []), "And the average for those?")

    def test_the_earlier_question_cannot_grow_without_limit(self):
        calc = {"question": "Total of all invoices " + "x" * 5000, "strategy": "whole_document"}
        self.assertLessEqual(len(router.resolve("and the average?", [calc])), router.MAX_RESOLVED_CHARS)


# ---- percentages in the engine ----
def _record(index, **values):
    """values: name -> (raw, page)."""
    return {"fields": {name: {"raw": raw, "page": page} for name, (raw, page) in values.items()}, "pages": sorted({p for _, p in values.values()})}


def _ledger(rows):
    """One page per row: 'Invoice N / Vendor: V / Subtotal: INR x / Tax: INR y / Total: INR z / Date: d'."""
    texts, records = [], []
    for n, (vendor, sub, tax, total, when) in enumerate(rows, 1):
        lines = [f"Invoice I-{n}", f"Vendor: {vendor}", f"Subtotal: {sub}", f"Tax: {tax}", f"Total: {total}", f"Date: {when}"]
        texts.append("\n".join(lines))
        record = _record(n, invoice=(f"I-{n}", n), vendor=(vendor, n), subtotal=(sub, n), tax=(tax, n), total=(total, n), date=(when, n))
        page = texts[-1]
        for name, label in (("subtotal", "Subtotal: "), ("tax", "Tax: "), ("total", "Total: ")):     # an amount can repeat on a page
            value = record["fields"][name]
            value["page_char_start"] = page.index(label + value["raw"]) + len(label)
            value["page_char_end"] = value["page_char_start"] + len(value["raw"])
        records.append(record)
    return records, _page_texts(texts)


FIELDS = [{"name": "invoice", "type": "text"}, {"name": "vendor", "type": "text"}, {"name": "date", "type": "date"},
          {"name": "subtotal", "type": "money"}, {"name": "tax", "type": "money"}, {"name": "total", "type": "money"}]


def _plan(*operations, filters=()):
    return {"operations": list(operations), "filters": list(filters), "key_fields": ["invoice"], "fields": FIELDS}


class Percentages(unittest.TestCase):
    def setUp(self):
        self.records, self.pages = _ledger([
            ("Acme", "INR 100.00", "INR 18.00", "INR 118.00", "05 Oct 2026"),
            ("Bright", "INR 200.00", "INR 36.00", "INR 236.00", "12 Oct 2026"),
            ("Acme", "INR 50.00", "INR 9.00", "INR 59.00", "03 Nov 2026"),
            ("Cedar", "INR 25.00", "INR 4.50", "INR 29.50", "20 Nov 2026"),
        ])

    def test_each_groups_share_of_the_whole(self):
        result = engine.compute(self.records, _plan({"op": "share", "field": "total", "group_by": "vendor"}), self.pages)
        share = next(c for c in result["computations"] if c["op"] == "share")
        self.assertEqual(share["unit"], "percent")
        rows = {r["group"]: r for r in share["ranking"]}
        self.assertEqual(rows["Acme"]["value"], "177.00")
        self.assertEqual(rows["Acme"]["share"], "40.00")                 # 177 / 442.5 = 40%
        self.assertEqual(rows["Bright"]["share"], "53.33")               # 236 / 442.5 = 53.3333…
        self.assertEqual(rows["Cedar"]["share"], "6.67")
        self.assertEqual(share["value"], "442.50")                       # the whole the shares are of
        self.assertIn("177.00 / 442.50 × 100 = 40.00%", " ".join(share["steps"]))
        self.assertFalse(result["partial"])

    def test_a_share_of_records_counts_them_when_no_figure_is_named(self):
        result = engine.compute(self.records, _plan({"op": "share", "group_by": "vendor"}), self.pages)
        share = next(c for c in result["computations"] if c["op"] == "share")
        rows = {r["group"]: (r["value"], r["share"]) for r in share["ranking"]}
        self.assertEqual(rows, {"Acme": ("2", "50.00"), "Bright": ("1", "25.00"), "Cedar": ("1", "25.00")})
        self.assertEqual((share["value"], share["currency"], share["field"]), ("4", None, None))
        self.assertIn("2 / 4 × 100 = 50.00%", " ".join(share["steps"]))

    def test_a_rate_between_two_fields_is_their_totals_divided(self):
        result = engine.compute(self.records, _plan({"op": "ratio", "field": "tax", "of": "subtotal"}), self.pages)
        ratio = next(c for c in result["computations"] if c["op"] == "ratio")
        self.assertEqual((ratio["value"], ratio["unit"], ratio["currency"]), ("18.00", "percent", "INR"))   # 67.5 / 375
        self.assertEqual(len(ratio["inputs"]), 8)
        self.assertIn("67.50 / 375.00 × 100 = 18.00%", " ".join(ratio["steps"]))

    def test_a_record_missing_either_field_is_left_out_of_both_sides_and_the_result_says_partial(self):
        self.records[1]["fields"].pop("tax")
        result = engine.compute(self.records, _plan({"op": "ratio", "field": "tax", "of": "subtotal"}), self.pages)
        ratio = next(c for c in result["computations"] if c["op"] == "ratio")
        self.assertEqual(ratio["value"], "18.00")                       # 31.5 / 175: Bright left out of both sides
        self.assertTrue(result["partial"])
        self.assertIn({"record": 1, "field": "tax", "reason": "missing"}, result["excluded"])

    def test_change_from_a_baseline_window_to_another(self):
        plan = _plan({"op": "change", "field": "total", "base": {"field": "date", "from": "2026-10-01", "to": "2026-10-31"},
                      "compare": {"field": "date", "from": "2026-11-01", "to": "2026-11-30"}})
        result = engine.compute(self.records, plan, self.pages)
        change = next(c for c in result["computations"] if c["op"] == "change")
        self.assertEqual((change["base_value"], change["compare_value"], change["difference"]), ("354.00", "88.50", "-265.50"))
        self.assertEqual((change["value"], change["unit"]), ("-75.00", "percent"))       # (88.5 - 354) / 354
        self.assertIn("(88.50 - 354.00) / 354.00 × 100 = -75.00%", " ".join(change["steps"]))

    def test_change_from_zero_gives_the_difference_and_says_why_there_is_no_percentage(self):
        plan = _plan({"op": "change", "field": "total", "base": {"field": "date", "from": "2025-01-01", "to": "2025-01-31"},
                      "compare": {"field": "date", "from": "2026-11-01", "to": "2026-11-30"}})
        result = engine.compute(self.records, plan, self.pages)
        change = next(c for c in result["computations"] if c["op"] == "change")
        self.assertIsNone(change["value"])
        self.assertEqual(change["difference"], "88.50")
        self.assertIn("no_baseline", [w["code"] for w in result["warnings"]])

    def test_change_from_a_negative_baseline_gives_the_difference_only(self):
        records, pages = _ledger([("A", "INR -10.00", "INR 0.00", "INR -10.00", "05 Oct 2026"), ("A", "INR 5.00", "INR 0.00", "INR 5.00", "05 Nov 2026")])
        plan = _plan({"op": "change", "field": "total", "base": {"field": "date", "from": "2026-10-01", "to": "2026-10-31"},
                      "compare": {"field": "date", "from": "2026-11-01", "to": "2026-11-30"}})
        result = engine.compute(records, plan, pages)
        change = next(c for c in result["computations"] if c["op"] == "change")
        self.assertIsNone(change["value"])
        self.assertEqual(change["difference"], "15.00")
        self.assertIn("negative_baseline", [w["code"] for w in result["warnings"]])

    def test_a_share_of_nothing_is_not_a_number(self):
        records, pages = _ledger([("A", "INR 0.00", "INR 0.00", "INR 0.00", "05 Oct 2026"), ("B", "INR 0.00", "INR 0.00", "INR 0.00", "06 Oct 2026")])
        result = engine.compute(records, _plan({"op": "share", "field": "total", "group_by": "vendor"}), pages)
        self.assertFalse([c for c in result["computations"] if c["op"] == "share"])
        self.assertIn("zero_whole", [w["code"] for w in result["warnings"]])
        result = engine.compute(records, _plan({"op": "ratio", "field": "tax", "of": "subtotal"}), pages)
        self.assertFalse([c for c in result["computations"] if c["op"] == "ratio"])
        self.assertIn("zero_whole", [w["code"] for w in result["warnings"]])

    def test_percentages_never_mix_currencies(self):
        records, pages = _ledger([("A", "INR 100.00", "INR 18.00", "INR 118.00", "05 Oct 2026"), ("B", "USD 10.00", "USD 1.00", "USD 11.00", "06 Oct 2026")])
        result = engine.compute(records, _plan({"op": "share", "field": "total", "group_by": "vendor"}), pages)
        shares = [c for c in result["computations"] if c["op"] == "share"]
        self.assertEqual(sorted((c["currency"], c["ranking"][0]["share"]) for c in shares), [("INR", "100.00"), ("USD", "100.00")])
        self.assertIn("mixed_currencies", [w["code"] for w in result["warnings"]])
        mixed, pages = _ledger([("A", "INR 100.00", "USD 18.00", "INR 118.00", "05 Oct 2026")])
        result = engine.compute(mixed, _plan({"op": "ratio", "field": "tax", "of": "subtotal"}), pages)
        self.assertFalse([c for c in result["computations"] if c["op"] == "ratio"])
        self.assertTrue(result["partial"])

    def test_a_percentage_plan_is_checked_before_anything_is_computed(self):
        for bad in ({"op": "share", "field": "total"}, {"op": "ratio", "field": "tax"}, {"op": "ratio", "field": "tax", "of": "tax"},
                    {"op": "change", "field": "total", "base": {"field": "date", "from": "2026-10-01"}},
                    {"op": "change", "field": "total", "base": {"pages": [1, 2]}, "compare": {"field": "date", "from": "bad"}}):
            with self.subTest(op=bad):
                with self.assertRaises(engine.PlanError):
                    engine.compute(self.records, _plan(bad), self.pages)


class PercentagePlans(unittest.TestCase):
    """The planner's reply is untrusted: the new calculations are checked whole, like the old ones."""
    def plan(self, op):
        return json.dumps({"record_type": "invoice", "fields": [{"name": "vendor", "type": "text"}, {"name": "date", "type": "date"},
                           {"name": "tax", "type": "money"}, {"name": "subtotal", "type": "money"}], "key_fields": [], "operations": [op]})

    def test_good_percentage_plans_are_kept(self):
        cleaned = pipeline._clean_plan(self.plan({"op": "share", "field": "tax", "group_by": "vendor"}), "share")
        self.assertEqual(cleaned["operations"], [{"op": "share", "field": "tax", "group_by": "vendor"}])
        cleaned = pipeline._clean_plan(self.plan({"op": "share", "group_by": "vendor"}), "share of invoices")
        self.assertEqual(cleaned["operations"], [{"op": "share", "group_by": "vendor"}])
        cleaned = pipeline._clean_plan(self.plan({"op": "ratio", "field": "tax", "of": "subtotal"}), "rate")
        self.assertEqual(cleaned["operations"], [{"op": "ratio", "field": "tax", "of": "subtotal"}])
        op = {"op": "change", "field": "tax", "base": {"field": "date", "from": "2026-10-01", "to": "2026-10-31"},
              "compare": {"field": "vendor", "equals": "Acme"}}
        self.assertEqual(pipeline._clean_plan(self.plan(op), "change")["operations"], [op])

    def test_bad_percentage_plans_are_refused(self):
        for op in ({"op": "share", "field": "tax"}, {"op": "share", "field": "tax", "group_by": "nope"},
                   {"op": "ratio", "field": "tax", "of": "vendor"}, {"op": "ratio", "field": "tax", "of": ["subtotal"]},
                   {"op": "change", "field": "tax", "base": {"field": "date", "from": "2026-10-01"}},
                   {"op": "change", "field": "tax", "base": {"field": "nope", "equals": "x"}, "compare": {"field": "vendor", "equals": "y"}},
                   {"op": "change", "field": "tax", "base": "October", "compare": {"field": "vendor", "equals": "y"}},
                   {"op": "change", "field": "tax", "base": {"field": "date", "from": "2026-10-01", "to": "2026-10-31", "equals": "x" * 300},
                    "compare": {"field": "vendor", "equals": "y"}}):
            with self.subTest(op=op):
                with self.assertRaises(engine.PlanError):
                    pipeline._clean_plan(self.plan(op), "q")

    def test_the_planner_is_told_about_the_new_calculations(self):
        system = pipeline._plan_messages("q")[0]["content"]
        for word in ('"share"', '"ratio"', '"change"', '"of"', '"base"', '"compare"'):
            self.assertIn(word, system)


class ResultFirst(unittest.TestCase):
    def run_case(self, case_id):
        case = next(c for c in aq.CASES if c.id == case_id)
        name, _ = aq.DOCUMENTS[case.document]
        return pipeline.run(case.question, [pipeline.Doc("d", name, aq.document_pages(case.document))], aq.ScriptedChat(case.plan, case.extractor))

    def test_the_answer_opens_with_the_result_and_its_unit(self):
        lines = [l for l in self.run_case("tot-1").answer.splitlines() if l.strip()]
        self.assertEqual(lines[0], "**Results**")
        self.assertEqual(lines[1], "- Total: **INR 4,37,780.00**")

    def test_a_partial_result_says_so_before_the_figure(self):
        lines = [l for l in self.run_case("cov-1").answer.splitlines() if l.strip()]
        self.assertTrue(lines[0].startswith("**Partial result.**"))
        self.assertEqual(lines[1], "**Results**")

    def test_amounts_are_written_with_their_currencys_grouping(self):
        self.assertEqual(pipeline._amount("437780.00", "INR"), "4,37,780.00")
        self.assertEqual(pipeline._amount("-1234567.5", "USD"), "-1,234,567.5")
        self.assertEqual(pipeline._amount("1234.5", None), "1,234.5")
        self.assertEqual(pipeline._amount("999", "INR"), "999")
        self.assertEqual(pipeline._amount("6", None), "6")

    def test_a_percentage_is_written_as_a_percentage_not_as_money(self):
        answer = self.run_case("pct-1").answer
        self.assertIn("Acme Supplies Pvt Ltd: **41.24%** of INR 4,37,780.00", answer)
        self.assertNotIn("INR 41.24", answer)
        self.assertIn("**18.00%**", self.run_case("pct-2").answer)


if __name__ == "__main__":
    unittest.main()


class ExtremeFigures(unittest.TestCase):
    """A figure the page really prints can be enormous or microscopic. Dividing or averaging such figures must give an answer or a plain
    refusal, never an uncaught decimal error that fails the whole request (pen test of PR 213, finding 1)."""
    BIG, TINY = "9" * 24, "0." + "0" * 22 + "1"            # the largest and smallest figures the engine reads (24 digits)

    def _ledger(self, subtotal, tax):
        return _ledger([("Acme", f"INR {subtotal}", f"INR {tax}", "INR 1.00", "05 Oct 2026")])

    def test_a_rate_between_figures_of_wildly_different_size_is_calculated_or_refused_never_a_crash(self):
        records, pages = self._ledger(self.TINY, self.BIG)
        result = engine.compute(records, _plan({"op": "ratio", "field": "tax", "of": "subtotal"}), pages)
        ratio = next(c for c in result["computations"] if c["op"] == "ratio")
        self.assertTrue(ratio["value"] is None or Decimal(ratio["value"]) > 0)

    def test_an_average_over_figures_of_wildly_different_size_does_not_crash(self):
        records, pages = _ledger([("Acme", f"INR {self.BIG}", "INR 1.00", "INR 1.00", "05 Oct 2026"),
                                  ("Bright", f"INR {self.TINY}", "INR 1.00", "INR 1.00", "06 Oct 2026")])
        result = engine.compute(records, _plan({"op": "average", "field": "subtotal"}), pages)
        self.assertIn("computations", result)

    def test_when_a_figure_still_cannot_be_handled_the_engine_reports_a_plan_it_cannot_work_out_not_a_crash(self):
        records, pages = self._ledger(self.TINY, self.BIG)
        with patch.object(engine, "_q", side_effect=InvalidOperation):
            with self.assertRaises(engine.PlanError):
                engine.compute(records, _plan({"op": "ratio", "field": "tax", "of": "subtotal"}), pages)


class WeakWordsAlone(unittest.TestCase):
    """"How much" and "come to" ask for a figure but do not by themselves ask for every page to be read. With a record word and no
    word for all of them, the question is an ordinary one about the document (pen test of PR 213, finding 2)."""

    def test_a_question_that_only_sounds_like_a_calculation_is_answered_from_passages(self):
        for question in ("How much did the company earn according to the statements?", "How much is owed according to the invoices?",
                         "What do the payments come to in the contract?"):
            with self.subTest(question=question):
                self.assertFalse(router.is_calculation(question))
                self.assertEqual(router.strategy(question), "passages")

    def test_the_same_words_with_a_word_for_all_of_them_still_read_every_page(self):
        for question in ("How much did we pay across all the invoices?", "How much did the statements come to in total?",
                         "What is owed on every invoice?", "How much did the company earn across all the statements?"):
            with self.subTest(question=question):
                self.assertTrue(router.is_calculation(question))


class MultiPartFollowUps(unittest.TestCase):
    EARLIER = [{"question": "What is the total of all invoices from Acme?", "strategy": "whole_document"}]

    def test_the_calculation_part_of_a_follow_up_is_planned_and_the_rest_is_answered_from_passages(self):
        resolved = router.resolve("And the average of those? Also who signed the contract?", self.EARLIER)
        calculation, other = router.split_for_calculation(resolved)
        self.assertIn("from Acme", calculation)
        self.assertIn("average of those", calculation)
        self.assertNotIn("signed", calculation)
        self.assertEqual(other, "who signed the contract?")             # the parser drops a leading "also"

    def test_a_follow_up_alone_is_one_calculation_with_nothing_left_over(self):
        resolved = router.resolve("And what's the average for those?", self.EARLIER)
        self.assertEqual(router.split_for_calculation(resolved), (resolved, ""))

    def test_the_other_part_may_come_first(self):
        resolved = router.resolve("Who signed the contract? And the average of those?", self.EARLIER)
        calculation, other = router.split_for_calculation(resolved)
        self.assertIn("average of those", calculation)
        self.assertEqual(other, "Who signed the contract?")
