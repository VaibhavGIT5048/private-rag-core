"""Epic 03, story 3.2, T3.2.3 (docs/EPIC3-3.2-PLAN.md sections 4, 5 and 9): reserve before the call, under the plan's limits.

The allowance is credit points (100 = one average question) summed over a day window and a week window, read from the ledger. The
acceptance tests of the story are here: parallel requests cannot both spend the last of an allowance, and a plan change applies
to the very next request. Tests need CITELY_TEST_PG_URL and run with service mode off, so the database really refuses."""
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from APP import db
from APP.accounts import allowance
from tests.test_rls import Rls, needs_server, small_limits

UTC = timezone.utc
# Saturday 21 Nov 2026, 12:00 UTC = 17:30 in Asia/Kolkata (UTC+5:30, no daylight saving)
NOW = datetime(2026, 11, 21, 12, 0, 0, tzinfo=UTC)


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


class TheWindows(unittest.TestCase):
    def test_a_day_starts_at_midnight_in_the_quota_timezone_not_utc(self):
        w = allowance.windows(NOW)
        self.assertEqual(w["day_start"], datetime(2026, 11, 20, 18, 30, tzinfo=UTC))      # 00:00 on 21 Nov in Kolkata
        self.assertEqual(w["day_reset"], datetime(2026, 11, 21, 18, 30, tzinfo=UTC))

    def test_the_calendar_windows_have_no_five_hour_block_it_belongs_to_each_workspace(self):
        self.assertFalse({k for k in allowance.windows(NOW) if k.startswith("five_hour")})

    def test_a_week_starts_on_monday_in_that_timezone(self):
        w = allowance.windows(NOW)                                                          # a Saturday
        self.assertEqual(w["week_start"], datetime(2026, 11, 15, 18, 30, tzinfo=UTC))       # Monday 16 Nov 00:00 Kolkata
        self.assertEqual(w["week_reset"], datetime(2026, 11, 22, 18, 30, tzinfo=UTC))       # Monday 23 Nov 00:00 Kolkata

    def test_the_boundary_instant_belongs_to_the_new_day(self):
        edge = datetime(2026, 11, 21, 18, 30, tzinfo=UTC)
        self.assertEqual(allowance.windows(edge)["day_start"], edge)
        self.assertEqual(allowance.windows(edge - timedelta(microseconds=1))["day_start"], edge - timedelta(days=1))

    def test_monday_morning_starts_a_new_week_and_sunday_night_does_not(self):
        monday = datetime(2026, 11, 22, 18, 30, tzinfo=UTC)
        self.assertEqual(allowance.windows(monday)["week_start"], monday)
        self.assertEqual(allowance.windows(monday - timedelta(seconds=1))["week_start"], datetime(2026, 11, 15, 18, 30, tzinfo=UTC))

    def test_an_unknown_timezone_falls_back_to_utc_like_the_old_counter(self):
        with patch.dict("os.environ", {"QUOTA_TIMEZONE": "Not/AZone"}):
            self.assertEqual(allowance.windows(NOW)["day_start"], datetime(2026, 11, 21, 0, 0, tzinfo=UTC))

    def test_a_naive_time_is_refused(self):
        with self.assertRaises(ValueError):
            allowance.windows(datetime(2026, 11, 21, 12, 0))


class Allowance(Rls):
    def setUp(self):
        super().setUp()
        small_limits(self)

    def reserve(self, request_id, *, credits=100, units=1, workspace=None, feature="question", now=NOW, ttl=600, limits=None,
                min_credits=None):
        ws = workspace or self.a
        return db.ledger_reserve(ws, self.a, feature, request_id, 0, units, credits, ttl, now=now,
                                 limits=allowance.limits_for(ws, feature, now) if limits is None else limits,
                                 **({} if min_credits is None else {"min_credits": min_credits}))

    def finished_question(self, request_id, *, now, credits=100):
        """A question that was asked and answered at `now`: reserved, then settled at what it cost."""
        entry = self.reserve(request_id, credits=credits, now=now)
        db.ledger_settle(entry["id"], 1, credits, 800, 200, 0, True)

    def ledger_rows(self, workspace=None):
        return rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND adjust_reason IS NULL", (workspace or self.a,))[0][0]


@needs_server
class TheFiveHourBlock(Allowance):
    """Owner's decision, 2026-12-01: a workspace's five hours start at its first question and end exactly five hours later; the
    next five hours start at the next question. Worked out from the ledger inside the reservation's lock: nothing else stores it."""

    def full(self, request_id, now):
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve(request_id, now=now)
        return caught.exception

    def test_the_five_hours_start_at_the_first_question_not_on_a_shared_clock(self):
        first = datetime(2026, 11, 21, 12, 50, tzinfo=UTC)                        # ten minutes before the old shared boundary (13:00)
        self.finished_question("q1", now=first, credits=400)
        refused = self.full("q2", first + timedelta(minutes=15))                  # past 13:00: still the same five hours
        self.assertEqual(refused.key, "credits_per_5_hours")
        self.assertEqual(refused.resets_at, first + timedelta(hours=5))
        self.assertEqual(self.full("q3", first + timedelta(hours=5) - timedelta(microseconds=1)).key, "credits_per_5_hours")
        self.assertEqual(self.reserve("q4", now=first + timedelta(hours=5))["state"], "reserved")

    def test_the_next_five_hours_start_at_the_next_question_not_where_the_last_ended(self):
        first = NOW
        self.finished_question("q1", now=first, credits=100)
        later = first + timedelta(hours=6)                                        # an hour after the first block ended
        self.finished_question("q2", now=later, credits=400)
        refused = self.full("q3", first + timedelta(hours=10, minutes=30))        # a block from first + 5h would have ended at first + 10h
        self.assertEqual(refused.resets_at, later + timedelta(hours=5))
        self.assertEqual(db.credit_block(self.a, later + timedelta(hours=1)), later)

    def test_a_question_inside_the_block_does_not_move_its_start(self):
        self.finished_question("q1", now=NOW, credits=100)
        self.finished_question("q2", now=NOW + timedelta(hours=4, minutes=59), credits=100)
        self.assertEqual(db.credit_block(self.a, NOW + timedelta(hours=4, minutes=59, seconds=30)), NOW)
        self.assertIsNone(db.credit_block(self.a, NOW + timedelta(hours=5)), "the block ends; the next question starts the next one")

    def test_a_question_that_failed_and_was_given_back_starts_nothing(self):
        failed = self.reserve("failed", now=NOW)
        db.ledger_release(failed["id"], "failed before the call")
        self.assertIsNone(db.credit_block(self.a, NOW + timedelta(minutes=1)))

    def test_a_long_run_of_blocks_is_followed_exactly(self):
        # Questions every 4 hours for three days: each block takes in the next question, so blocks start every 8 hours.
        for i in range(19):
            self.finished_question(f"q{i}", now=NOW + timedelta(hours=4 * i), credits=10)
        self.assertEqual(db.credit_block(self.a, NOW + timedelta(hours=72, minutes=1)), NOW + timedelta(hours=72))
        self.assertEqual(db.credit_block(self.a, NOW + timedelta(hours=76, minutes=1)), NOW + timedelta(hours=72))

    def test_when_the_five_hours_and_the_week_are_both_full_the_later_reset_is_the_one_named(self):
        for day in (2, 1):
            for i in range(4):
                self.finished_question(f"d{day}-{i}", now=NOW - timedelta(days=day))       # the week's 800 spent
        db.ledger_adjust(self.a, feature="question", units=1, credits=400, reason="test spend", key="today", now=NOW)   # and today's 400
        refused = self.full("more", NOW + timedelta(minutes=1))
        self.assertEqual((refused.key, refused.resets_at), ("credits_per_week", allowance.windows(NOW)["week_reset"]))

    def test_two_first_questions_at_once_cannot_both_take_the_whole_block(self):
        results = []

        def ask(i):
            try:
                results.append(self.reserve(f"p{i}", credits=250, min_credits=250, now=NOW + timedelta(microseconds=i)))
            except db.LedgerLimitReached as full:
                results.append(full)
        threads = [threading.Thread(target=ask, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(isinstance(r, dict) for r in results), 1, results)


@needs_server
class TheCheckedReserve(Allowance):
    def test_free_allows_four_average_questions_a_day_and_refuses_the_fifth_with_the_window_named(self):
        for i in range(4):
            self.reserve(f"q{i}")                                                 # Free: 400 points a day
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve("q4")
        self.assertEqual(caught.exception.key, "credits_per_5_hours")
        self.assertEqual((caught.exception.used, caught.exception.limit), (400, 400))
        self.assertEqual(self.ledger_rows(), 4, "a refused request leaves nothing reserved")

    def test_five_hour_credits_reset_without_resetting_weekly_credits(self):
        reset = NOW + timedelta(hours=5)                                          # five hours after the first question
        self.finished_question("spent", now=NOW, credits=400)
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve("before", now=reset - timedelta(microseconds=1))
        self.assertEqual(caught.exception.key, "credits_per_5_hours")
        self.assertEqual(self.reserve("after", now=reset)["reserved_credits"], 100)
        self.assertEqual(db.ledger_balance(self.a, allowance.windows(reset)["week_start"])["credits"], 500)

    def test_admin_reset_does_not_carry_previous_block_credit_into_the_current_block(self):
        now = datetime.now(UTC)
        block = now - timedelta(hours=1)                                          # the running five hours start at the current question
        day = now - timedelta(hours=7)
        week = now - timedelta(days=1)
        self.finished_question("previous-block", now=block - timedelta(hours=5), credits=300)
        self.finished_question("current-block", now=block, credits=100)

        with patch.object(allowance, "windows", return_value={"day_start": day, "week_start": week}):
            balances = db.ledger_reset_allowance(self.a, actor=self.a, reason="approved reset", key="reset")

        self.assertEqual(balances["today"]["question"], 2)
        self.assertEqual(db.ledger_balance(self.a, block)["credits"], 0)
        self.assertEqual(db.ledger_balance(self.a, week)["credits"], 0)

    def test_the_weekly_window_blocks_when_the_day_is_not_full(self):
        for day in (2, 1):                                                        # 800 a week on Free: spend 800 on two earlier days, oldest first
            for i in range(4):
                self.finished_question(f"d{day}-{i}", now=NOW - timedelta(days=day))
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve("today-1")                                               # today is empty, the week is full
        self.assertEqual(caught.exception.key, "credits_per_week")

    def test_yesterdays_use_does_not_count_against_todays_day_window(self):
        for i in range(4):
            self.finished_question(f"y{i}", now=NOW - timedelta(days=1))
        self.assertEqual(self.reserve("today-1")["state"], "reserved")

    def test_a_small_question_leaves_room_a_big_one_does_not(self):
        self.reserve("a", credits=350)
        self.assertEqual(self.reserve("small", credits=50)["state"], "reserved")
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("one-more-point", credits=1)

    def test_a_request_bigger_than_the_whole_window_is_refused_on_its_own(self):
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("huge", credits=401)
        self.assertEqual(self.ledger_rows(), 0)

    def test_replaying_a_request_returns_its_entry_even_when_the_allowance_is_now_full(self):
        first = self.reserve("q0", credits=400)
        again = self.reserve("q0", credits=400)
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(self.ledger_rows(), 1)

    def test_a_released_entry_gives_its_points_back_and_a_settled_one_counts_what_it_was_charged(self):
        a, b = self.reserve("a", credits=200), self.reserve("b", credits=200)
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("c", credits=1)
        db.ledger_release(a["id"], "failed before the call")
        self.assertEqual(self.reserve("c", credits=200)["state"], "reserved")
        db.ledger_settle(b["id"], 1, 120, 900, 300, 0, True)                      # the question really cost 120 of the 200 reserved
        self.assertEqual(self.reserve("d", credits=80)["state"], "reserved")      # 200 (c) + 120 (b) + 80 = 400
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("e", credits=1)

    def test_another_workspace_has_its_own_allowance(self):
        for i in range(4):
            self.reserve(f"q{i}")
        self.assertEqual(self.reserve("q0", workspace=self.b)["state"], "reserved")

    def test_an_expired_unpaid_reservation_is_released_by_the_next_reserve_and_frees_its_points(self):
        stale = self.reserve("stale", credits=400, ttl=60)
        later = NOW + timedelta(seconds=61)
        self.assertEqual(self.reserve("fresh", credits=400, now=later)["state"], "reserved")
        self.assertEqual(rows("SELECT state, release_reason FROM ledger_entries WHERE id = ?", (stale["id"],)), [("released", "expired")])

    def test_an_expired_reservation_that_was_marked_paid_is_settled_and_keeps_counting(self):
        paid = self.reserve("paid", credits=400, ttl=60)
        self.assertTrue(db.ledger_mark_paid(paid["id"], now=NOW))
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("next", credits=100, now=NOW + timedelta(seconds=61))
        self.assertEqual(rows("SELECT state FROM ledger_entries WHERE id = ?", (paid["id"],)), [("settled",)])

    def test_the_internal_plan_has_no_limit_to_hit(self):
        db.assign_plan(self.a, "internal", by="admin-1", reason="staff")
        for i in range(30):
            self.reserve(f"i{i}", credits=1_000)

    def test_a_bad_limit_definition_is_refused_before_anything_is_written(self):
        with self.assertRaises(ValueError):
            self.reserve("x", limits=[db.LedgerLimit("k", "dollars", 5, NOW)])
        self.assertEqual(self.ledger_rows(), 0)


@needs_server
class TheAcceptanceTests(Allowance):
    def test_twenty_parallel_questions_against_an_allowance_of_four_grant_exactly_four(self):
        results, gate = [], threading.Barrier(20)

        def ask(i):
            gate.wait()
            try:
                self.reserve(f"p{i}")
                results.append("granted")
            except db.LedgerLimitReached:
                results.append("refused")

        threads = [threading.Thread(target=ask, args=(i,)) for i in range(20)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((results.count("granted"), results.count("refused")), (4, 16))
        self.assertEqual(db.ledger_balance(self.a, NOW - timedelta(days=1))["credits"], 400)

    def test_parallel_questions_in_two_workspaces_each_get_their_own_four(self):
        results, gate = [], threading.Barrier(16)

        def ask(i):
            gate.wait()
            try:
                self.reserve(f"p{i}", workspace=self.a if i % 2 else self.b)
                results.append("granted")
            except db.LedgerLimitReached:
                results.append("refused")

        threads = [threading.Thread(target=ask, args=(i,)) for i in range(16)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("granted"), 8)

    def test_the_same_request_sent_twice_at_once_is_one_reservation(self):
        gate, got = threading.Barrier(2), []

        def ask():
            gate.wait()
            got.append(self.reserve("same", credits=400)["id"])

        threads = [threading.Thread(target=ask) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(set(got)), 1)
        self.assertEqual(self.ledger_rows(), 1)

    def test_a_plan_change_applies_to_the_very_next_request(self):
        for i in range(4):
            self.reserve(f"q{i}")                                                 # Free is full for the day
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("q4")
        db.assign_plan(self.a, "plus", by="admin-1", reason="upgrade")             # Plus: 1,000 a day
        self.assertEqual(self.reserve("q4")["state"], "reserved")
        db.assign_plan(self.a, "free", by="admin-1", reason="downgrade")
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("q5")                                                    # 500 used, Free allows 400: refused at once

    def test_an_override_applies_to_the_very_next_request_and_clearing_it_ends_it(self):
        for i in range(4):
            self.reserve(f"q{i}")
        db.set_override(self.a, "credits_per_day", 600, by="admin-1", reason="pilot")
        db.set_override(self.a, "credits_per_week", 1_200, by="admin-1", reason="pilot")
        self.assertEqual(self.reserve("q4", credits=200)["state"], "reserved")
        db.clear_override(self.a, "credits_per_day", by="admin-1", reason="done")
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("q5", credits=1)


@needs_server
class TheShrinkToFit(Allowance):
    def test_the_last_question_of_the_day_shrinks_to_the_room_that_is_left(self):
        self.reserve("used", credits=350)
        entry = self.reserve("last", credits=250, min_credits=40)
        self.assertEqual((entry["state"], entry["reserved_credits"]), ("reserved", 50))
        self.assertEqual(rows("SELECT reserved_credits FROM ledger_entries WHERE id = ?", (entry["id"],)), [(50,)])

    def test_less_room_than_the_minimum_is_refused_naming_the_day_and_writes_nothing(self):
        self.reserve("used", credits=370)
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve("last", credits=250, min_credits=40)
        self.assertEqual((caught.exception.key, caught.exception.used, caught.exception.limit), ("credits_per_5_hours", 370, 400))
        self.assertEqual(self.ledger_rows(), 1)

    def test_a_request_that_fits_is_not_shrunk(self):
        self.assertEqual(self.reserve("fits", credits=250, min_credits=40)["reserved_credits"], 250)

    def test_the_week_having_less_room_than_the_day_sets_the_size(self):
        self.finished_question("thu", now=NOW - timedelta(days=2), credits=400)
        self.finished_question("fri", now=NOW - timedelta(days=1), credits=380)   # the week has 20 left, today is empty
        entry = self.reserve("today", credits=250, min_credits=10)
        self.assertEqual(entry["reserved_credits"], 20)

    def test_a_week_with_less_room_than_the_minimum_is_refused_naming_the_week(self):
        self.finished_question("thu", now=NOW - timedelta(days=2), credits=400)
        self.finished_question("fri", now=NOW - timedelta(days=1), credits=380)
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve("today", credits=250, min_credits=40)
        self.assertEqual(caught.exception.key, "credits_per_week")

    def test_a_full_window_is_refused_whatever_the_minimum(self):
        self.reserve("full", credits=400)
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("more", credits=250, min_credits=1)

    def test_units_limits_are_never_shrunk(self):
        limits = [db.LedgerLimit("uploads_per_day", "units", 1, NOW - timedelta(hours=1))]
        self.reserve("u1", feature="upload", credits=0, limits=limits)
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve("u2", feature="upload", credits=0, limits=limits, min_credits=0)
        self.assertEqual(caught.exception.key, "uploads_per_day")

    def test_a_replayed_request_returns_its_entry_unchanged(self):
        self.reserve("used", credits=350)
        first = self.reserve("last", credits=250, min_credits=40)
        again = self.reserve("last", credits=250, min_credits=40)
        self.assertEqual((first["id"], again["reserved_credits"], again["created"]), (again["id"], 50, False))

    def test_a_minimum_that_is_not_a_whole_number_or_is_above_the_request_is_refused_before_anything_is_written(self):
        for bad in (-1, 251, 1.5, True, "40"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                db.ledger_reserve(self.a, self.a, "question", "bad", 0, 1, 250, 600, now=NOW,
                                  limits=allowance.limits_for(self.a, "question", NOW), min_credits=bad)
        self.assertEqual(self.ledger_rows(), 0)

    def test_without_a_minimum_the_same_request_is_refused_as_before(self):
        self.reserve("used", credits=350)
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve("last", credits=250)

    def test_twenty_parallel_shrinking_reserves_never_pass_the_day_and_each_grant_is_at_least_the_minimum(self):
        granted, gate = [], threading.Barrier(20)

        def ask(i):
            gate.wait()
            try:
                granted.append(self.reserve(f"p{i}", credits=250, min_credits=40)["reserved_credits"])
            except db.LedgerLimitReached:
                pass

        threads = [threading.Thread(target=ask, args=(i,)) for i in range(20)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertLessEqual(sum(granted), 400)
        self.assertTrue(granted and all(g >= 40 for g in granted), granted)
        self.assertEqual(db.ledger_balance(self.a, NOW - timedelta(days=1))["credits"], sum(granted))


@needs_server
class TheUploadDayLimit(Allowance):
    def test_plus_stops_at_ten_uploads_a_day_and_free_has_no_per_day_upload_limit(self):
        for i in range(12):
            self.reserve(f"f{i}", feature="upload", credits=0)                    # Free: no per-day upload limit
        db.assign_plan(self.b, "plus", by="admin-1", reason="paid")
        for i in range(10):
            self.reserve(f"u{i}", feature="upload", credits=0, workspace=self.b)
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve("u10", feature="upload", credits=0, workspace=self.b)
        self.assertEqual(caught.exception.key, "uploads_per_day")


@needs_server
class TheRefund(Allowance):
    def settled(self, request_id, credits=100, workspace=None):
        entry = self.reserve(request_id, credits=credits, workspace=workspace)
        db.ledger_settle(entry["id"], 1, credits, 500, 100, 0, True)
        return entry

    def test_a_refund_gives_back_what_the_request_was_charged_and_only_once(self):
        for i in range(4):
            self.settled(f"q{i}")
        self.assertTrue(db.ledger_refund(self.a, "q0", reason="unanswered", day_start=allowance.windows(NOW)["day_start"], cap=5, now=NOW))
        self.assertFalse(db.ledger_refund(self.a, "q0", reason="unanswered", day_start=allowance.windows(NOW)["day_start"], cap=5, now=NOW))
        self.assertEqual(self.reserve("q4")["state"], "reserved", "the refunded 100 points are available again")
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries WHERE request_id = 'refund:q0'"), [(1,)])

    def test_the_refund_cap_per_day_holds(self):
        start = allowance.windows(NOW)["day_start"]
        for i in range(3):
            self.settled(f"q{i}", credits=10)
        self.assertTrue(db.ledger_refund(self.a, "q0", reason="unanswered", day_start=start, cap=2, now=NOW))
        self.assertTrue(db.ledger_refund(self.a, "q1", reason="unanswered", day_start=start, cap=2, now=NOW))
        self.assertFalse(db.ledger_refund(self.a, "q2", reason="unanswered", day_start=start, cap=2, now=NOW))

    def test_a_request_with_nothing_charged_refunds_nothing(self):
        start = allowance.windows(NOW)["day_start"]
        self.assertFalse(db.ledger_refund(self.a, "never-asked", reason="unanswered", day_start=start, cap=5, now=NOW))
        pending = self.reserve("still-reserved")
        self.assertFalse(db.ledger_refund(self.a, "still-reserved", reason="unanswered", day_start=start, cap=5, now=NOW))
        self.assertEqual(rows("SELECT state FROM ledger_entries WHERE id = ?", (pending["id"],)), [("reserved",)])

    def test_a_refund_never_reaches_into_another_workspace(self):
        start = allowance.windows(NOW)["day_start"]
        self.settled("shared-id", workspace=self.b)
        self.assertFalse(db.ledger_refund(self.a, "shared-id", reason="unanswered", day_start=start, cap=5, now=NOW))
        self.assertEqual(db.ledger_balance(self.b, NOW - timedelta(days=1))["credits"], 100)


if __name__ == "__main__":
    unittest.main()
