"""Epic 03, story 3.2, T3.2.4 core: credit points (APP/ai/credits.py) and the gateway every paid call goes through (APP/ai/gateway.py).

The gateway tests run against a real PostgreSQL with service mode off, like tests/test_allowance.py, so the database really refuses."""
import threading
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from APP import db
from APP.accounts import allowance
from APP.ai import credits, gateway
from tests.test_rls import Rls, needs_server, small_limits

UTC = timezone.utc
# Saturday 21 Nov 2026, 12:00 UTC = 17:30 in Asia/Kolkata
NOW = datetime(2026, 11, 21, 12, 0, 0, tzinfo=UTC)
COLUMNS = "state, reserved_credits, charged_credits, charged_units, input_tokens, output_tokens, measured, release_reason"


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


class TheCreditPoints(unittest.TestCase):
    def test_an_empty_question_is_the_floor(self):
        self.assertEqual(credits.question_points(0, 0), 40)

    def test_a_question_is_its_weighted_size_on_the_scale(self):
        # 3100 input + 8 * 350 output = 5900 weighted; 100 * 5900 / 6800 = 86.8, rounds to 87, above the floor
        self.assertEqual(credits.question_points(3100, 350), 87)

    def test_the_reference_size_is_exactly_one_hundred_points(self):
        self.assertEqual(credits.W_REF, 6800)
        self.assertEqual(credits.question_points(6800, 0), 100)

    def test_output_weighs_eight_times_input(self):
        self.assertEqual(credits.question_points(0, 850), 100)                  # 8 * 850 = 6800, exactly the reference size

    def test_a_huge_question_stops_at_the_ceiling(self):
        self.assertEqual(credits.question_points(10**6, 10**6), 250)

    def test_the_estimate_assumes_a_typical_completion(self):
        self.assertEqual(credits.estimate_question_points(3100), credits.question_points(3100, credits.TYPICAL_COMPLETION))
        self.assertEqual(credits.estimate_question_points(3100), 87)

    def test_embedding_points_are_one_point_one_per_thousand_tokens_rounded(self):
        self.assertEqual(credits.embedding_points(0), 0)
        self.assertEqual(credits.embedding_points(1000), 1)
        self.assertEqual(credits.embedding_points(10_000), 11)

    def test_ocr_is_a_fixed_price_per_page(self):
        self.assertEqual(credits.ocr_points(0), 0)
        self.assertEqual(credits.ocr_points(3), 3 * credits.OCR_PAGE_POINTS)

    def test_repair_categorize_and_system_are_charged_nothing(self):
        self.assertEqual(credits.CHARGED_ZERO, {"repair", "categorize", "system"})
        for feature in ("repair", "categorize", "system"):
            self.assertEqual(credits.charge_points(feature, 120), 0)

    def test_a_question_is_charged_what_it_costs(self):
        self.assertEqual(credits.charge_points("question", 69), 69)
        self.assertEqual(credits.charge_points("ocr_image", 150), 150)

    def test_wrong_input_is_refused(self):
        bad = [lambda: credits.question_points(-1, 0), lambda: credits.question_points(0, -1),
               lambda: credits.question_points(1.5, 0), lambda: credits.question_points(0, "3"),
               lambda: credits.question_points(True, 0), lambda: credits.estimate_question_points(-1),
               lambda: credits.embedding_points(-5), lambda: credits.embedding_points(True),
               lambda: credits.ocr_points(-1), lambda: credits.ocr_points(True),
               lambda: credits.charge_points("question", -1), lambda: credits.charge_points("question", 1.0)]
        for call in bad:
            with self.subTest(call=call), self.assertRaises(ValueError):
                call()


@needs_server
class TheWorkspaceStateRead(Rls):
    def test_a_new_users_workspace_is_active_and_an_unknown_id_is_none(self):
        self.assertEqual(db.workspace_state(self.a), "active")
        self.assertIsNone(db.workspace_state("nope"))


@needs_server
class TheGateway(Rls):
    def setUp(self):
        super().setUp()
        small_limits(self)

    def ctx(self, request_id="r1", *, seq=0, workspace=None):
        return gateway.Context(workspace_id=workspace or self.a, user_id=self.a, request_id=request_id, call_seq=seq)

    def entries(self, request_id, workspace=None):
        return rows("SELECT id FROM ledger_entries WHERE workspace_id = ? AND request_id = ?", (workspace or self.a, request_id))

    def entry(self, request_id, workspace=None):
        found = rows(f"SELECT {COLUMNS} FROM ledger_entries WHERE workspace_id = ? AND request_id = ?", (workspace or self.a, request_id))
        self.assertEqual(len(found), 1, f"expected one entry for {request_id}")
        return dict(zip(COLUMNS.split(", "), found[0]))

    def spend(self, request_id, points, *, now=NOW, paid=True):
        with gateway.call(self.ctx(request_id), "question", points=points, now=now) as c:
            if paid:
                c.paid(now=now)

    def set_state(self, workspace_id, state):
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE workspaces SET state = ? WHERE id = ?", (state, workspace_id))

    def test_a_normal_exit_settles_at_the_reserved_points_with_the_measured_figures(self):
        with gateway.call(self.ctx("q1"), "question", points=69, now=NOW) as c:
            c.paid(now=NOW)
            c.settle(input_tokens=800, output_tokens=200, measured=True, micro_usd=5)
        self.assertEqual(self.entry("q1"), {"state": "settled", "reserved_credits": 69, "charged_credits": 69, "charged_units": 1,
                                            "input_tokens": 800, "output_tokens": 200, "measured": True, "release_reason": None})

    def test_settling_with_a_lower_charge_charges_less(self):
        with gateway.call(self.ctx("q1"), "question", points=200, now=NOW) as c:
            c.paid(now=NOW)
            c.settle(charged_points=40)
        self.assertEqual(self.entry("q1")["charged_credits"], 40)

    def test_a_charge_above_the_reservation_is_clamped_to_it(self):
        with gateway.call(self.ctx("q1"), "question", points=100, now=NOW) as c:
            c.paid(now=NOW)
            c.settle(charged_points=500)
        self.assertEqual(self.entry("q1")["charged_credits"], 100)

    def test_min_points_refuses_when_the_room_left_is_below_the_minimum(self):
        self.spend("used", 380)
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("last"), "question", points=250, min_points=40, now=NOW):
                pass
        self.assertEqual((caught.exception.key, caught.exception.used, caught.exception.limit), ("credits_per_5_hours", 380, 400))
        self.assertEqual(self.entries("last"), [])

    def test_min_points_shrinks_the_reservation_to_the_room_and_a_bigger_settle_is_clamped_to_it(self):
        self.spend("used", 300)
        with gateway.call(self.ctx("last"), "question", points=250, min_points=40, now=NOW) as c:
            self.assertEqual(c.entry["reserved_credits"], 100)
            c.paid(now=NOW)
            c.settle(charged_points=150)
        self.assertEqual(self.entry("last")["charged_credits"], 100)

    def test_a_feature_charged_zero_has_a_minimum_of_zero(self):
        self.spend("used", 400)                                                # the day is full
        with gateway.call(self.ctx("fix"), "repair", points=250, min_points=40, now=NOW) as c:
            self.assertEqual(c.entry["reserved_credits"], 0)

    def test_an_exception_before_paid_releases_the_entry_and_frees_its_points(self):
        with self.assertRaises(ValueError):
            with gateway.call(self.ctx("f1"), "question", points=300, now=NOW):
                raise ValueError("boom before the provider")
        self.assertEqual(self.entry("f1")["state"], "released")
        self.assertEqual(self.entry("f1")["release_reason"], "failed before the call")
        self.spend("f2", 400)                                                  # the released 300 are free: a full 400 fits

    def test_an_exception_after_paid_settles_at_the_reserved_amount_and_propagates(self):
        with self.assertRaises(RuntimeError):
            with gateway.call(self.ctx("e1"), "question", points=100, now=NOW) as c:
                c.paid(now=NOW)
                raise RuntimeError("the provider broke")
        self.assertEqual(self.entry("e1"), {"state": "settled", "reserved_credits": 100, "charged_credits": 100, "charged_units": 1,
                                            "input_tokens": 0, "output_tokens": 0, "measured": False, "release_reason": None})

    def test_an_exception_after_settle_settles_at_the_figures_the_caller_recorded_not_the_reservation(self):
        with self.assertRaises(RuntimeError):
            with gateway.call(self.ctx("e2"), "question", points=200, now=NOW) as c:
                c.paid(now=NOW)
                c.settle(input_tokens=700, output_tokens=90, charged_points=55, measured=True, micro_usd=3)
                raise RuntimeError("the answer failed after the provider was called")
        self.assertEqual(self.entry("e2"), {"state": "settled", "reserved_credits": 200, "charged_credits": 55, "charged_units": 1,
                                            "input_tokens": 700, "output_tokens": 90, "measured": True, "release_reason": None})

    def test_an_exception_after_settle_with_zero_points_charges_zero(self):
        with self.assertRaises(RuntimeError):
            with gateway.call(self.ctx("e3"), "question", points=200, now=NOW) as c:
                c.paid(now=NOW)
                c.settle(input_tokens=5, output_tokens=0, charged_points=0, measured=True)
                raise RuntimeError("boom")
        self.assertEqual(self.entry("e3")["charged_credits"], 0)

    def test_paid_after_the_entry_expired_refuses_and_the_provider_call_does_not_go_out(self):
        provider_calls = []
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("x1"), "question", points=100, ttl_seconds=60, now=NOW) as c:
                c.paid(now=NOW + timedelta(seconds=61))
                provider_calls.append("sent")
        self.assertEqual(caught.exception.key, "expired")
        self.assertEqual(provider_calls, [])
        self.assertEqual(self.entry("x1")["state"], "released")

    def test_two_attempts_of_one_request_cannot_both_make_the_paid_call(self):
        sent = []
        with gateway.call(self.ctx("dup"), "question", points=100, now=NOW) as first:
            with gateway.call(self.ctx("dup"), "question", points=100, now=NOW + timedelta(seconds=1)) as second:
                self.assertEqual(second.entry["id"], first.entry["id"])
                first.paid(now=NOW)
                sent.append("first")
                with self.assertRaises(gateway.Refused) as caught:
                    second.paid(now=NOW + timedelta(seconds=1))
                self.assertEqual(caught.exception.key, "in_progress")
        self.assertEqual(sent, ["first"])

    def test_a_second_paid_on_the_same_call_does_nothing(self):
        with gateway.call(self.ctx("twice"), "question", points=100, now=NOW) as c:
            c.paid(now=NOW)
            c.paid(now=NOW + timedelta(seconds=5))
        self.assertEqual(self.entry("twice")["state"], "settled")

    def test_the_second_attempt_exiting_does_not_touch_the_first_attempts_entry(self):
        with gateway.call(self.ctx("join"), "question", points=100, now=NOW) as first:
            first.paid(now=NOW)
            with self.assertRaises(RuntimeError):
                with gateway.call(self.ctx("join"), "question", points=100, now=NOW + timedelta(seconds=1)) as second:
                    with self.assertRaises(gateway.Refused):
                        second.paid(now=NOW + timedelta(seconds=1))
                    raise RuntimeError("the second attempt failed")
            self.assertEqual(self.entry("join")["state"], "reserved")
            first.settle(charged_points=70)
        self.assertEqual(self.entry("join")["charged_credits"], 70)

    def test_a_joined_attempt_leaving_normally_without_paying_leaves_the_entry_reserved(self):
        with gateway.call(self.ctx("join2"), "question", points=100, now=NOW):
            with gateway.call(self.ctx("join2"), "question", points=100, now=NOW + timedelta(seconds=1)):
                pass
            self.assertEqual(self.entry("join2")["state"], "reserved")
        self.assertEqual(self.entry("join2")["state"], "settled")

    def test_a_creator_whose_paid_is_refused_in_progress_leaves_the_paying_attempts_entry_alone(self):
        with self.assertNoLogs("citely.gateway", "WARNING"), ExitStack() as outer:
            with self.assertRaises(gateway.Refused) as caught:
                with gateway.call(self.ctx("race"), "question", points=100, now=NOW) as creator:
                    second = outer.enter_context(gateway.call(self.ctx("race"), "question", points=100, now=NOW + timedelta(seconds=1)))
                    self.assertTrue(second.joined)
                    second.paid(now=NOW + timedelta(seconds=1))
                    second.settle(charged_points=70, input_tokens=9, output_tokens=3, measured=True)
                    creator.paid(now=NOW)                                     # refused: the second attempt got there first
            self.assertEqual(caught.exception.key, "in_progress")
            held = db.ledger_entry(creator.entry["id"])
            self.assertEqual((held["state"], held["paid_started_at"]), ("reserved", NOW + timedelta(seconds=1)))
        self.assertEqual(self.entry("race"), {"state": "settled", "reserved_credits": 100, "charged_credits": 70, "charged_units": 1,
                                              "input_tokens": 9, "output_tokens": 3, "measured": True, "release_reason": None})

    def test_a_creator_leaving_normally_while_another_attempt_paid_leaves_the_entry_to_that_attempt(self):
        with self.assertNoLogs("citely.gateway", "WARNING"), ExitStack() as outer:
            with gateway.call(self.ctx("race2"), "question", points=100, now=NOW) as creator:
                second = outer.enter_context(gateway.call(self.ctx("race2"), "question", points=100, now=NOW + timedelta(seconds=1)))
                second.paid(now=NOW + timedelta(seconds=1))
                second.settle(charged_points=55)
            held = db.ledger_entry(creator.entry["id"])
            self.assertEqual((held["state"], held["paid_started_at"]), ("reserved", NOW + timedelta(seconds=1)))
        self.assertEqual((self.entry("race2")["state"], self.entry("race2")["charged_credits"]), ("settled", 55))

    def test_a_creator_failing_while_another_attempt_paid_does_not_release_it_and_logs_no_warning(self):
        with self.assertNoLogs("citely.gateway", "WARNING"), ExitStack() as outer:
            with self.assertRaises(ValueError):
                with gateway.call(self.ctx("race3"), "question", points=100, now=NOW) as creator:
                    second = outer.enter_context(gateway.call(self.ctx("race3"), "question", points=100, now=NOW + timedelta(seconds=1)))
                    second.paid(now=NOW + timedelta(seconds=1))
                    raise ValueError("the creator failed")
            self.assertEqual(db.ledger_entry(creator.entry["id"])["state"], "reserved")
        self.assertEqual(self.entry("race3")["state"], "settled")

    def test_the_attempt_that_inserts_the_row_is_the_creator_whatever_the_clock_says(self):
        with gateway.call(self.ctx("clock"), "question", points=100, now=NOW) as first:
            with gateway.call(self.ctx("clock"), "question", points=100, now=NOW) as same_second:
                self.assertFalse(first.joined)
                self.assertTrue(same_second.joined)

    def test_a_settle_after_the_entry_was_already_moved_is_logged_and_does_not_raise(self):
        with self.assertLogs("citely.gateway", "WARNING") as logged:
            with gateway.call(self.ctx("late"), "question", points=100, ttl_seconds=60, now=NOW) as c:
                c.paid(now=NOW)
                db.ledger_expire(self.a, now=NOW + timedelta(seconds=61))
        text = "\n".join(logged.output)
        self.assertIn(c.entry["id"], text)
        self.assertIn("question", text)
        self.assertIn("settle after the entry was already moved", text)

    def test_a_release_after_the_entry_was_already_moved_is_logged_and_the_error_still_propagates(self):
        with self.assertLogs("citely.gateway", "WARNING") as logged:
            with self.assertRaises(ValueError):
                with gateway.call(self.ctx("late2"), "question", points=100, ttl_seconds=60, now=NOW) as c:
                    db.ledger_expire(self.a, now=NOW + timedelta(seconds=61))
                    raise ValueError("boom")
        self.assertIn("release after the entry was already moved", "\n".join(logged.output))

    def test_a_refusal_over_the_day_limit_names_the_limit_and_writes_nothing(self):
        for i in range(4):
            self.spend(f"q{i}", 100)                                           # Free: 400 points a day
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("q4"), "question", points=100, now=NOW):
                self.fail("the body must not run when the call is refused")
        e = caught.exception
        self.assertEqual((e.key, e.used, e.limit), ("credits_per_5_hours", 400, 400))
        self.assertEqual(e.retry_after_seconds, 5 * 3600)                     # the five hours began with the first question, at NOW
        self.assertEqual(e.resets_at, NOW + allowance.FIVE_HOUR_PERIOD)
        self.assertEqual(self.entries("q4"), [])

    def test_a_refusal_over_the_week_limit_names_the_week_and_its_reset(self):
        for day in (2, 1):                                                     # Free: 800 points a week, spent on two earlier days
            for i in range(4):
                with gateway.call(self.ctx(f"d{day}-{i}"), "question", points=100, now=NOW - timedelta(days=day)):
                    pass
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("today"), "question", points=100, now=NOW):
                self.fail("the body must not run when the call is refused")
        e = caught.exception
        self.assertEqual((e.key, e.used, e.limit), ("credits_per_week", 800, 800))
        self.assertEqual(e.retry_after_seconds, int((allowance.windows(NOW)["week_reset"] - NOW).total_seconds()))
        self.assertEqual(self.entries("today"), [])

    def test_a_closed_workspace_is_refused_with_no_entry(self):
        self.set_state(self.a, "closed")
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("c1"), "question", points=100, now=NOW):
                self.fail("the body must not run")
        self.assertEqual((caught.exception.key, caught.exception.retry_after_seconds), ("workspace_closed", 0))
        self.assertEqual(self.entries("c1"), [])

    def test_a_suspended_workspace_is_refused_with_no_entry(self):
        self.set_state(self.a, "suspended")
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("s1"), "question", points=100, now=NOW):
                self.fail("the body must not run")
        self.assertEqual((caught.exception.key, caught.exception.retry_after_seconds), ("workspace_suspended", 0))
        self.assertEqual(self.entries("s1"), [])

    def test_a_provisioning_workspace_is_refused_with_its_own_key_and_no_entry(self):
        self.set_state(self.a, "provisioning")
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("pv1"), "question", points=100, now=NOW):
                self.fail("the body must not run")
        self.assertEqual((caught.exception.key, caught.exception.retry_after_seconds), ("workspace_provisioning", 0))
        self.assertEqual(self.entries("pv1"), [])

    def test_an_unknown_workspace_is_refused_with_no_entry(self):
        with self.assertRaises(gateway.Refused) as caught:
            with gateway.call(self.ctx("u1", workspace="nope"), "question", points=100, now=NOW):
                self.fail("the body must not run")
        self.assertEqual(caught.exception.key, "workspace_unknown")
        self.assertEqual(self.entries("u1", workspace="nope"), [])

    def test_a_replay_of_a_settled_request_does_not_settle_again(self):
        with gateway.call(self.ctx("same"), "question", points=100, now=NOW) as c:
            c.paid(now=NOW)
            c.settle(charged_points=60)
        with gateway.call(self.ctx("same"), "question", points=100, now=NOW) as again:
            self.assertTrue(again.replay)
            with self.assertRaises(gateway.Refused) as caught:
                again.paid(now=NOW)                                            # a replay must never send the paid call again
            self.assertEqual(caught.exception.key, "replay")
            again.settle(charged_points=100)
        self.assertEqual(self.entry("same")["charged_credits"], 60)
        self.assertEqual(len(self.entries("same")), 1)

    def test_a_repair_reserves_no_credits(self):
        with gateway.call(self.ctx("rep"), "repair", points=250, now=NOW) as c:
            self.assertEqual(c.entry["reserved_credits"], 0)

    def test_a_policy_denial_raises_before_anything_is_written(self):
        with patch.object(gateway, "policy_check", side_effect=gateway.Refused("policy", "denied by test")):
            with self.assertRaises(gateway.Refused) as caught:
                with gateway.call(self.ctx("p1"), "question", points=100, now=NOW):
                    self.fail("the body must not run")
        self.assertEqual(caught.exception.key, "policy")
        self.assertEqual(self.entries("p1"), [])

    def test_a_plan_change_applies_to_the_very_next_call(self):
        for i in range(4):
            self.spend(f"q{i}", 100)
        with self.assertRaises(gateway.Refused):
            with gateway.call(self.ctx("q4"), "question", points=100, now=NOW):
                pass
        db.assign_plan(self.a, "plus", by="admin-1", reason="upgrade")          # Plus: 1,000 a day
        with gateway.call(self.ctx("q4"), "question", points=100, now=NOW):
            pass
        self.assertEqual(self.entry("q4")["state"], "settled")                  # the call completed on the new plan's allowance

    def test_two_parallel_calls_for_the_last_points_grant_exactly_one(self):
        for i in range(3):
            self.spend(f"q{i}", 100)                                           # 300 of 400 used: 100 left
        results, gate = [], threading.Barrier(2)

        def ask(i):
            gate.wait()
            try:
                with gateway.call(self.ctx(f"p{i}"), "question", points=100, now=NOW):
                    pass
                results.append("granted")
            except gateway.Refused as refused:
                results.append(refused.key)

        threads = [threading.Thread(target=ask, args=(i,)) for i in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(results), ["credits_per_5_hours", "granted"])


if __name__ == "__main__":
    unittest.main()
