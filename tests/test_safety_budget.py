"""Story 3.3, T3.3.2: the one budget state (open, warning, paused_free) in `platform_budget`, moved only by budget.move.

State design: docs/STATE-REGISTER-3.3.md section 1. Real PostgreSQL schema; the email service is a stub."""
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from APP import db
from APP.accounts import allowance
from APP.ai import azure_cost, budget, gateway
from tests.safety_helpers import DAY_CAP, MONTH_CAP, PAUSE, WARNING, SafetyBase, owner_rows


FIXED = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)          # mid-month, so "three days earlier" is the same month


class EvaluateMovesTheState(SafetyBase):
    def test_a_new_environment_is_open_and_nothing_is_written_by_looking(self):
        self.assertEqual(budget.current()["state"], "open")
        self.assertEqual(budget.evaluate(), "open")
        self.assertEqual((self.budget_events(), self.marks(), self.mail.call_count), ([], [], 0))

    def test_below_the_warning_line_stays_open(self):
        self.spend(WARNING - 1)
        self.assertEqual(budget.evaluate(), "open")
        self.assertEqual(self.budget_events(), [])

    def test_the_warning_line_moves_to_warning_with_one_event_one_mark_and_one_email(self):
        self.spend(WARNING)
        self.assertEqual(budget.evaluate(), "warning")
        [event] = self.budget_events()
        self.assertEqual((event["from"], event["to"]), ("open", "warning"))
        self.assertRegex(event["window"], r"^\d{4}-\d{2}-\d{2}/day$")
        self.assertTrue(event["reason"] and event["by"] == "system:budget")
        self.assertEqual([k for k, _ in self.marks()], ["budget_warning"])
        self.assertEqual(self.subjects(), ["Citely alert: budget warning"])

    def test_the_free_pause_line_moves_to_paused_free(self):
        self.spend(WARNING)
        budget.evaluate()
        self.spend(PAUSE - WARNING)
        self.assertEqual(budget.evaluate(), "paused_free")
        self.assertEqual([(e["from"], e["to"]) for e in self.budget_events()], [("open", "warning"), ("warning", "paused_free")])
        self.assertEqual(self.subjects(), ["Citely alert: budget warning", "Citely alert: budget paused for free users"])

    def test_one_call_that_crosses_both_lines_goes_open_to_paused_free_in_one_move_and_one_email(self):
        self.spend(PAUSE)
        self.assertEqual(budget.evaluate(), "paused_free")
        self.assertEqual([(e["from"], e["to"]) for e in self.budget_events()], [("open", "paused_free")])
        self.assertEqual(self.subjects(), ["Citely alert: budget paused for free users"])

    def test_evaluating_again_changes_nothing(self):
        self.spend(PAUSE)
        for _ in range(3):
            budget.evaluate()
        self.assertEqual(len(self.budget_events()), 1)
        self.assertEqual(self.mail.call_count, 1)

    def test_the_monthly_cap_drives_the_state_when_it_is_the_larger_percent(self):
        self.spend(int(MONTH_CAP * 0.96), when=FIXED - timedelta(days=3))
        self.assertEqual(budget.evaluate(FIXED), "paused_free")
        self.assertRegex(self.budget_events()[0]["window"], r"^\d{4}-\d{2}/month$")

    def test_the_percent_is_the_larger_of_day_and_month_and_a_reserved_hold_counts(self):
        self.spend(WARNING, state="reserved")
        status = budget.status()
        self.assertEqual(status["day_percent"], 80.0)
        self.assertEqual(status["configured"], True)
        self.assertEqual((status["warning_percent"], status["pause_percent"]), (80, 95))

    def test_no_pilot_configured_means_the_state_stays_open(self):
        self.spend(DAY_CAP * 5)
        with patch.dict(os.environ, {k: "" for k in ("CITELY_AZURE_PILOT_START", "CITELY_AZURE_PILOT_INR_PER_USD", "CITELY_AZURE_RATE_PROFILE",
                                                     "CITELY_AZURE_DAILY_BUDGET_INR", "CITELY_AZURE_MONTHLY_BUDGET_INR")}):
            self.assertEqual(budget.evaluate(), "open")
            self.assertEqual(budget.status()["configured"], False)
        self.assertEqual(self.budget_events(), [])

    def test_the_lines_come_from_settings(self):
        self.spend(DAY_CAP // 2)
        with patch.dict(os.environ, {"CITELY_BUDGET_WARNING_PERCENT": "40", "CITELY_BUDGET_FREE_PAUSE_PERCENT": "60"}):
            self.assertEqual(budget.evaluate(), "warning")
            self.assertEqual(budget.status()["warning_percent"], 40)

    def test_nonsense_lines_are_refused_not_guessed(self):
        for warning, pause in (("0", "95"), ("80", "80"), ("96", "95"), ("abc", "95"), ("80", "101"), ("-1", "95"), ("80.5", "95")):
            with self.subTest(warning=warning, pause=pause), patch.dict(os.environ, {"CITELY_BUDGET_WARNING_PERCENT": warning,
                                                                                    "CITELY_BUDGET_FREE_PAUSE_PERCENT": pause}):
                with self.assertRaises(ValueError):
                    budget.evaluate()


class Rollover(SafetyBase):
    def test_a_new_day_moves_paused_free_back_to_open(self):
        self.spend(PAUSE)
        budget.evaluate()
        tomorrow = datetime.now(timezone.utc) + timedelta(days=1, hours=1)
        self.assertEqual(budget.evaluate(tomorrow), "open")
        self.assertEqual([(e["from"], e["to"]) for e in self.budget_events()], [("open", "paused_free"), ("paused_free", "open")])
        self.assertEqual(self.mail.call_count, 1)                    # a move back to open sends nothing

    def test_a_new_month_moves_a_monthly_pause_back_to_open(self):
        self.spend(int(MONTH_CAP * 0.97), when=FIXED - timedelta(days=3))
        self.assertEqual(budget.evaluate(FIXED), "paused_free")
        _, next_month = azure_cost.month_window(FIXED)
        self.assertEqual(budget.evaluate(next_month + timedelta(hours=2)), "open")

    def test_the_same_window_after_a_cap_change_does_not_send_a_second_email(self):
        self.spend(WARNING)
        budget.evaluate()
        with patch.dict(os.environ, {"CITELY_AZURE_DAILY_BUDGET_INR": "40"}):
            self.assertEqual(budget.evaluate(), "open")          # the owner raised the cap
        self.assertEqual(budget.evaluate(), "warning")             # and it is crossed again, in the same window
        self.assertEqual(len(self.budget_events()), 3)
        self.assertEqual(self.mail.call_count, 1)                  # one email for the window, not one per crossing


class TheOneMove(SafetyBase):
    def move(self, frm, to, window="2026-11-22/day"):
        return db.budget_move(frm, to, window, "test", alert_kind=None)

    def test_every_allowed_move(self):
        states = ("open", "warning", "paused_free")
        for frm in states:
            for to in states:
                if frm == to:
                    continue
                with self.subTest(frm=frm, to=to):
                    self.set_budget_state(frm)
                    self.assertEqual(self.move(frm, to), (True, False))
                    self.assertEqual(db.budget_row()["state"], to)

    def test_a_move_from_a_state_the_row_no_longer_has_changes_nothing_and_writes_nothing(self):
        before = len(self.budget_events())
        self.assertEqual(self.move("warning", "paused_free"), (False, False))
        self.assertEqual((db.budget_row()["state"], len(self.budget_events())), ("open", before))

    def test_a_move_to_the_state_it_is_already_in_and_an_unknown_state_are_refused(self):
        for frm, to in (("open", "open"), ("open", "closed"), ("bogus", "open"), ("open", ""), ("open", None)):
            with self.subTest(frm=frm, to=to), self.assertRaises(ValueError):
                db.budget_move(frm, to, "w", "r", alert_kind=None)

    def test_a_failure_writing_the_event_rolls_the_move_back(self):
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("disk")):
            with self.assertRaises(RuntimeError):
                db.budget_move("open", "warning", "2026-11-22/day", "r", alert_kind="budget_warning")
        self.assertEqual(db.budget_row()["state"], "open")
        self.assertEqual(self.marks(), [])

    def test_two_evaluators_crossing_the_line_at_once_make_one_move_one_event_one_alert(self):
        self.spend(PAUSE)
        gate = threading.Barrier(6)
        outcomes = []

        def run():
            gate.wait(timeout=10)
            outcomes.append(budget.evaluate())

        threads = [threading.Thread(target=run) for _ in range(6)]
        [t.start() for t in threads]
        [t.join(timeout=30) for t in threads]
        self.assertEqual(outcomes, ["paused_free"] * 6)
        self.assertEqual(len(self.budget_events()), 1)
        self.assertEqual(self.marks("budget_paused").__len__(), 1)
        self.assertEqual(self.mail.call_count, 1)


class WhatThePauseRefuses(SafetyBase):
    def setUp(self):
        super().setUp()
        self.spend(PAUSE, user=self.admin_user)         # paid for by someone else: the free person has spent nothing
        budget.evaluate()
        self.assertEqual(db.budget_row()["state"], "paused_free")

    def ledger_rows(self):
        return owner_rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ?", (self.free_user["id"],))[0][0]

    def test_a_free_workspace_is_refused_with_the_budget_message_and_is_not_charged(self):
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx(), "question", points=100):
                self.fail("a paused budget must not admit a free call")
        refused = caught.exception
        self.assertEqual(refused.key, "azure_daily_budget")
        self.assertEqual(str(refused), "Free answers are paused to protect the budget.")     # when, from resets_at: no zone in the words
        self.assertEqual(self.ledger_rows(), 0)                  # nothing reserved, nothing charged

    def test_the_refusal_answers_like_the_azure_daily_budget_refusal(self):
        from APP.main import _refusal_parts
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx(), "upload", units=1, points=0):
                pass
        status, body, headers = _refusal_parts(caught.exception, self.free_user["id"])
        self.assertEqual(status, 429)
        self.assertRegex(body["detail"], r"^Free answers are paused to protect the budget\. It resets in( \d+ days?)?( \d+ h)?( \d+ min)?\.$")
        self.assertEqual(body["resets_at"], allowance.windows()["day_reset"].strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(body["limit_key"], "azure_daily_budget")
        self.assertGreater(body["retry_after_seconds"], 0)

    def test_a_monthly_pause_says_when_the_monthly_budget_resets(self):
        self.set_budget_state("paused_free", window=f"{datetime.now(timezone.utc):%Y-%m}/month")
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx(), "question", points=100):
                pass
        self.assertEqual(caught.exception.key, "azure_monthly_budget")
        self.assertEqual(str(caught.exception), "Free answers are paused to protect the budget. They resume when the monthly budget resets.")

    def test_a_paid_plan_is_not_touched_by_the_free_pause(self):
        for plan in ("plus", "team", "internal"):
            with self.subTest(plan=plan):
                self.plan_of(self.free_user, plan)
                with gateway.call(self.ctx(request=f"r-{plan}"), "question", points=100) as call:
                    call.paid()
                    call.settle(charged_points=10)

    def test_the_provider_cap_in_azure_cost_still_refuses_everyone(self):
        self.plan_of(self.free_user, "plus")
        self.spend(DAY_CAP, user=self.admin_user)
        with patch.dict(os.environ, {"CITELY_AZURE_DAILY_BUDGET_INR": "20"}), self.assertRaises(gateway.Refused) as caught:
            with azure_cost.scope(self.free_user["id"], self.free_user["id"], "question"), azure_cost.reserve(
                    "gpt-5-mini", {"max_completion_tokens": 100, "messages": []}):
                pass
        self.assertEqual(caught.exception.key, "azure_daily_budget")

    def test_a_free_call_heals_the_state_when_the_day_has_rolled_over(self):
        self.clear_spend()                      # the spend was yesterday's: today it is zero, but the stored state still says paused
        with gateway.call(self.ctx(), "question", points=100) as call:
            call.paid()
            call.settle(charged_points=10)
        self.assertEqual(db.budget_row()["state"], "open")


class CapReachedInTheMiddleOfARequest(SafetyBase):
    def pay(self, micro_usd):
        with azure_cost.scope(self.free_user["id"], self.free_user["id"], "question"), azure_cost.reserve(
                "gpt-5-mini", {"max_completion_tokens": 100, "messages": []}) as charge:
            charge.actual = micro_usd

    def test_the_request_in_flight_finishes_inside_its_hold_and_the_next_one_is_refused(self):
        self.spend(PAUSE - 1_000)
        with gateway.call(self.ctx(request="in-flight"), "question", points=100) as call:      # admitted while the state is open
            call.paid()
            self.pay(5_000)                                         # its answer's cost takes the day over the free-pause line
            self.assertEqual(db.budget_row()["state"], "paused_free")
            call.settle(charged_points=100)                         # ... and it still finishes
        self.assertEqual(owner_rows("SELECT state, charged_credits FROM ledger_entries WHERE request_id = 'in-flight'"), [("settled", 100)])
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx(request="next"), "question", points=100):
                pass
        self.assertEqual(caught.exception.key, "azure_daily_budget")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ledger_entries WHERE request_id = 'next'"), [(0,)])


class AFailingEvaluationNeverFailsTheAnswer(SafetyBase):
    def test_a_broken_evaluate_after_a_settle_is_logged_at_error_level_counted_and_the_next_call_heals(self):
        with patch.object(budget, "evaluate", side_effect=RuntimeError("db down")), patch("APP.ops.metrics.incr") as counter, \
                self.assertLogs(level=logging.ERROR) as logs:
            with azure_cost.scope(self.free_user["id"], self.free_user["id"], "question"), azure_cost.reserve(
                    "gpt-5-mini", {"max_completion_tokens": 100, "messages": []}) as charge:
                charge.actual = PAUSE                               # the answer itself succeeds
        self.assertTrue(any("evaluate" in r.getMessage() for r in logs.records))
        counter.assert_any_call("safety.evaluate_failed", where="settle")
        self.assertEqual(db.budget_row()["state"], "open")          # not moved yet ...
        with azure_cost.scope(self.free_user["id"], self.free_user["id"], "question"), azure_cost.reserve(
                "gpt-5-mini", {"max_completion_tokens": 100, "messages": []}) as charge:       # ... the next paid call's settle evaluates again
            charge.actual = 1
        self.assertEqual(db.budget_row()["state"], "paused_free")

    def test_a_broken_evaluate_inside_policy_check_uses_the_stored_state(self):
        self.set_budget_state("paused_free")
        with patch.object(budget, "evaluate", side_effect=RuntimeError("db down")), patch("APP.ops.metrics.incr") as counter, \
                self.assertLogs(level=logging.ERROR):
            with self.assertRaises(gateway.Refused):                 # the stored state is real: still refuses, never fails open
                with gateway.call(self.ctx(), "question", points=100):
                    pass
        counter.assert_any_call("safety.evaluate_failed", where="policy")
