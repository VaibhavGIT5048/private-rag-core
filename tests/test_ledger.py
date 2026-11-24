"""Epic 03, story 3.2, T3.2.2 (docs/EPIC3-3.2-PLAN.md, sections 4 and 5): one ledger for every paid call.

`ledger_entries` holds one row per reservation. Its state moves only through APP/db.py's `_ledger_move`: reserved to settled or
released, both final. Nothing enforces a limit yet (that is T3.2.3), so nothing a user sees changes. The tests need
CITELY_TEST_PG_URL and run with service mode off, like the plans tests, so a request really is refused by the database."""
import re
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from APP import db, rls
from APP.providers import embedding as emb
from tests.test_rls import Rls, needs_server

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def entry(entry_id):
    with db._connect(owner=True) as conn:
        found = conn.execute("SELECT * FROM ledger_entries WHERE id = ?", (entry_id,)).fetchone()
    return dict(found) if found else None


class Ledger(Rls):
    def reserve(self, workspace=None, request_id="r1", *, seq=0, units=1, credits=2, ttl=60, feature="question", now=None, user=None):
        return db.ledger_reserve(workspace or self.a, user or self.a, feature, request_id, seq, units, credits, ttl, now=now)


@needs_server
class TheTable(Ledger):
    def test_it_exists_is_forced_and_gated_with_a_read_rule_of_false(self):
        self.assertIn("ledger_entries", rls.GATED)
        self.assertEqual(rls.GATED["ledger_entries"], "false")
        forced = rows("SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity AND relnamespace = current_schema()::regnamespace")
        self.assertIn("ledger_entries", {r[0] for r in forced})

    def test_a_normal_request_can_neither_read_nor_write_it(self):
        mine = self.reserve(self.a)
        with db.as_personal(self.a):
            with db._connect() as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM ledger_entries").fetchone()[0], 0)
                self.assertEqual(conn.execute("UPDATE ledger_entries SET state = 'released' WHERE id = ?", (mine["id"],)).rowcount, 0)
                self.assertEqual(conn.execute("DELETE FROM ledger_entries WHERE id = ?", (mine["id"],)).rowcount, 0)
            with self.assertRaises(Exception):
                with db._connect() as conn:
                    conn.execute("INSERT INTO ledger_entries (id, workspace_id, feature, state, request_id, call_seq, created_at) "
                                 "VALUES ('x', ?, 'question', 'settled', 'q', 0, now())", (self.a,))
        self.assertEqual(entry(mine["id"])["state"], "reserved")

    def test_the_table_refuses_nonsense_by_itself(self):
        good = dict(id="n1", workspace_id=self.a, feature="question", state="reserved", request_id="n1", call_seq=0,
                    reserved_units=1, reserved_credits=1, charged_units=0, charged_credits=0)
        columns = ", ".join(good)

        def insert(**change):
            values = {**good, **change}
            with db.as_service(), db._connect() as conn:
                conn.execute(f"INSERT INTO ledger_entries ({columns}, created_at, expires_at) VALUES ({', '.join('?' * len(values))}, now(), now())",
                             tuple(values.values()))
        for change in ({"state": "galaxy"}, {"feature": "magic"}, {"charged_units": 2}, {"charged_credits": 2}, {"reserved_units": -1},
                       {"call_seq": None}):
            with self.subTest(change=change), self.assertRaises(Exception):
                insert(**change)
        insert()                                                                         # the good row is accepted
        with self.assertRaises(Exception):
            insert(id="n2")                                                              # the same (workspace, request, call) twice
        insert(id="n3", call_seq=1)

    def test_the_features_the_database_accepts_are_exactly_the_ones_in_code(self):
        for feature in db.LEDGER_FEATURES:
            with self.subTest(feature=feature), db.as_service(), db._connect() as conn:
                conn.execute("INSERT INTO ledger_entries (id, workspace_id, feature, state, request_id, call_seq, created_at, expires_at) "
                             "VALUES (?, ?, ?, 'reserved', ?, 0, now(), now())", ("f-" + feature, self.a, feature, "f-" + feature))
        self.assertEqual(set(db.LEDGER_FEATURES), {"question", "rewrite", "repair", "embedding", "upload", "ocr", "ocr_image",
                                                   "categorize", "diagram", "system", "adjustment"})

    def test_a_reserved_entry_must_have_an_expiry_so_every_one_has_an_exit(self):
        with self.assertRaises(Exception), db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO ledger_entries (id, workspace_id, feature, state, request_id, call_seq, created_at) "
                         "VALUES ('noexp', ?, 'question', 'reserved', 'noexp', 0, now())", (self.a,))

    def test_user_id_has_no_foreign_key_so_deleting_an_account_can_null_it(self):
        self.assertEqual(rows("SELECT COUNT(*) FROM information_schema.table_constraints WHERE constraint_type = 'FOREIGN KEY' "
                              "AND table_name = 'ledger_entries' AND table_schema = current_schema()"), [(0,)])


@needs_server
class TheMoves(Ledger):
    def test_the_moves_table_is_exactly_reserved_to_settled_or_released(self):
        self.assertEqual(db.LEDGER_MOVES, {("reserved", "settled"), ("reserved", "released")})

    def test_a_new_entry_is_reserved_with_what_was_asked_for(self):
        e = self.reserve(units=3, credits=7, ttl=90, now=T0)
        self.assertEqual((e["state"], e["workspace_id"], e["user_id"], e["feature"], e["request_id"], e["call_seq"]),
                         ("reserved", self.a, self.a, "question", "r1", 0))
        self.assertEqual((e["reserved_units"], e["reserved_credits"], e["charged_units"], e["charged_credits"]), (3, 7, 0, 0))
        self.assertEqual((e["measured"], e["paid_started_at"], e["settled_at"], e["release_reason"]), (False, None, None, None))
        self.assertEqual(e["expires_at"], T0 + timedelta(seconds=90))
        self.assertEqual(e["created_at"], T0)

    def test_reserved_to_settled(self):
        e = self.reserve()
        self.assertTrue(db.ledger_settle(e["id"], 1, 2, 120, 30, 450, True))
        after = entry(e["id"])
        self.assertEqual((after["state"], after["charged_units"], after["charged_credits"], after["input_tokens"], after["output_tokens"],
                          after["estimated_micro_usd"], after["measured"]), ("settled", 1, 2, 120, 30, 450, True))
        self.assertIsNotNone(after["settled_at"])

    def test_reserved_to_released(self):
        e = self.reserve()
        self.assertTrue(db.ledger_release(e["id"], "provider refused"))
        after = entry(e["id"])
        self.assertEqual((after["state"], after["release_reason"], after["charged_units"], after["charged_credits"]), ("released", "provider refused", 0, 0))
        self.assertIsNotNone(after["settled_at"])

    def test_a_paid_entry_is_never_released_and_stays_reserved_for_its_settle(self):
        e = self.reserve(now=T0)
        self.assertTrue(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=5)))
        self.assertFalse(db.ledger_release(e["id"], "failed before the call"))
        after = entry(e["id"])
        self.assertEqual((after["state"], after["release_reason"], after["settled_at"]), ("reserved", None, None))
        self.assertTrue(db.ledger_settle(e["id"], 1, 2, 10, 5, 7, True))
        self.assertEqual(entry(e["id"])["state"], "settled")

    def test_an_unpaid_reserved_entry_is_still_released(self):
        e = self.reserve(now=T0)
        self.assertTrue(db.ledger_release(e["id"], "failed before the call"))
        self.assertEqual(entry(e["id"])["state"], "released")

    def test_marking_paid_is_a_fact_on_a_reserved_entry_and_not_a_move(self):
        e = self.reserve(now=T0)
        self.assertTrue(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=5)))
        after = entry(e["id"])
        self.assertEqual(after["state"], "reserved")
        self.assertEqual(after["paid_started_at"], T0 + timedelta(seconds=5))

    def test_marking_paid_succeeds_once_and_the_first_time_stays(self):
        e = self.reserve(now=T0)
        self.assertTrue(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=5)))
        self.assertFalse(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=9)))
        self.assertEqual(entry(e["id"])["paid_started_at"], T0 + timedelta(seconds=5))

    def test_two_threads_marking_the_same_entry_at_once_get_exactly_one_true(self):
        e = self.reserve(now=T0)
        gate, got = threading.Barrier(2), []

        def mark():
            gate.wait(10)
            got.append(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=5)))
        threads = [threading.Thread(target=mark) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(got), [False, True])

    def test_one_entry_is_read_by_id_and_an_unknown_id_is_none(self):
        e = self.reserve(now=T0)
        response_only = {"created", "pool_warning"}
        self.assertEqual(db.ledger_entry(e["id"]), {k: v for k, v in e.items() if k not in response_only})
        self.assertIsNone(db.ledger_entry("nope"))

    def test_a_settled_entry_cannot_be_settled_again_or_released(self):
        e = self.reserve()
        self.assertTrue(db.ledger_settle(e["id"], 1, 1, 5, 5, 5, True))
        before = entry(e["id"])
        self.assertFalse(db.ledger_settle(e["id"], 0, 0, 99, 99, 99, False))
        self.assertFalse(db.ledger_release(e["id"], "late"))
        self.assertEqual(entry(e["id"]), before)

    def test_a_released_entry_cannot_be_settled_released_again_or_marked_paid(self):
        e = self.reserve()
        self.assertTrue(db.ledger_release(e["id"], "first"))
        before = entry(e["id"])
        self.assertFalse(db.ledger_settle(e["id"], 1, 1, 5, 5, 5, True))
        self.assertFalse(db.ledger_release(e["id"], "second"))
        self.assertFalse(db.ledger_mark_paid(e["id"]))
        self.assertEqual(entry(e["id"]), before)

    def test_marking_paid_after_the_expiry_is_refused_so_the_call_does_not_go_out(self):
        e = self.reserve(ttl=60, now=T0)
        self.assertFalse(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=60)))        # the boundary is expired
        self.assertFalse(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=61)))
        self.assertIsNone(entry(e["id"])["paid_started_at"])
        self.assertTrue(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=59)))

    def test_an_unknown_entry_moves_nowhere(self):
        self.assertFalse(db.ledger_settle("nope", 1, 1, 0, 0, 0, False))
        self.assertFalse(db.ledger_release("nope", "x"))
        self.assertFalse(db.ledger_mark_paid("nope"))

    def test_the_one_mover_refuses_every_move_that_is_not_in_the_table(self):
        e = self.reserve()
        db.ledger_release(e["id"], "x")
        with db.as_service(), db._connect() as conn:
            for frm, to in (("settled", "released"), ("released", "settled"), ("settled", "reserved"), ("released", "reserved"),
                            ("reserved", "reserved"), ("reserved", "galaxy"), ("settled", "settled")):
                with self.subTest(move=(frm, to)), self.assertRaises(ValueError):
                    db._ledger_move(conn, e["id"], frm, to, "release_reason = 'sneaky'")
        self.assertEqual(entry(e["id"])["release_reason"], "x")

    def test_state_is_changed_in_one_place_only(self):
        source = (ROOT / "APP" / "db.py").read_text()
        self.assertEqual(len(re.findall(r"UPDATE ledger_entries SET state = \?", source)), 1)
        before = source[:source.index("UPDATE ledger_entries SET state = ?")]
        self.assertEqual(re.findall(r"^def (\w+)\(", before, re.M)[-1], "_ledger_move")
        for path in (ROOT / "APP").rglob("*.py"):
            if path.name != "db.py":
                self.assertNotRegex(path.read_text(), r"(INSERT INTO|UPDATE|DELETE FROM)\s+ledger_entries\b", str(path))


@needs_server
class Reserving(Ledger):
    def test_the_same_key_returns_the_same_entry_and_never_a_second_reservation(self):
        first = self.reserve(units=1)
        again = self.reserve(units=5, credits=9)                                           # a retry: even with other numbers
        self.assertEqual(again["id"], first["id"])
        self.assertEqual((again["reserved_units"], again["reserved_credits"]), (1, 2))
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ?", (self.a,)), [(1,)])

    def test_the_reserve_says_exactly_whether_this_call_made_the_entry(self):
        self.assertIs(self.reserve(now=T0)["created"], True)
        self.assertIs(self.reserve(now=T0)["created"], False)                              # the same key again
        self.assertIs(self.reserve(now=T0 + timedelta(seconds=5))["created"], False)       # whatever the clock says
        self.assertIs(self.reserve(seq=1, now=T0)["created"], True)

    def test_simultaneous_reserves_of_one_key_have_exactly_one_creator(self):
        gate, got = threading.Barrier(6), []

        def go():
            gate.wait(10)
            got.append(self.reserve(self.a, "race", now=T0)["created"])
        threads = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(got), [False] * 5 + [True])

    def test_a_retry_after_the_entry_is_final_sees_it_as_it_is(self):
        first = self.reserve()
        db.ledger_settle(first["id"], 1, 2, 0, 0, 0, False)
        self.assertEqual(self.reserve()["state"], "settled")
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(1,)])

    def test_another_call_sequence_request_or_workspace_is_another_entry(self):
        ids = {self.reserve(self.a, "r1", seq=0)["id"], self.reserve(self.a, "r1", seq=1)["id"], self.reserve(self.a, "r2", seq=0)["id"],
               self.reserve(self.b, "r1", seq=0, user=self.b)["id"]}
        self.assertEqual(len(ids), 4)

    def test_simultaneous_reserves_with_the_same_key_return_one_entry(self):
        gate, results, errors = threading.Barrier(8), [], []

        def go():
            try:
                gate.wait(10)
                results.append(self.reserve(self.a, "same")["id"])
            except Exception as exc:                                                        # pragma: no cover
                errors.append(exc)
        threads = [threading.Thread(target=go) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(len(results), 8)
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries WHERE request_id = 'same'"), [(1,)])

    def test_bad_input_is_refused_and_nothing_is_written(self):
        for kwargs in ({"feature": "magic"}, {"units": -1}, {"credits": -1}, {"ttl": 0}, {"ttl": -5}, {"request_id": ""},
                       {"feature": "adjustment"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.reserve(**kwargs)
        with self.assertRaises(ValueError):
            self.reserve("no-such-workspace")
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(0,)])

    def test_a_reserve_takes_the_workspace_lock_in_the_two_argument_form_and_other_workspaces_do_not_wait(self):
        self.assertNotIn(db.LEDGER_LOCK_NS, (1,))
        done, other_done = threading.Event(), threading.Event()
        with db._connect(owner=True) as holder:
            holder.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (db.LEDGER_LOCK_NS, self.a))
            threading.Thread(target=lambda: (self.reserve(self.a, "blocked"), done.set())).start()
            threading.Thread(target=lambda: (self.reserve(self.b, "free", user=self.b), other_done.set())).start()
            self.assertTrue(other_done.wait(10), "another workspace must not wait")
            self.assertFalse(done.wait(1.0), "the locked workspace must wait for its lock")
        self.assertTrue(done.wait(10))

    def test_the_two_argument_locks_are_the_ledger_ones_and_the_organization_ones_and_no_namespace_is_shared_or_the_writer_lock(self):
        source = (ROOT / "APP" / "db.py").read_text()
        # three ledger locks, and the organizations' per-person lock (create, join, accept) and the per-inviter unlock-count lock
        self.assertEqual(len(re.findall(r"pg_advisory_xact_lock\(\?, ", source)), 5)
        self.assertEqual(len({1, db.LEDGER_LOCK_NS, db.LEDGER_USER_LOCK_NS, db.LEDGER_POOL_LOCK_NS, db.ORG_USER_LOCK_NS, db.ORG_PURGE_LOCK_NS}), 6)


@needs_server
class Settling(Ledger):
    def test_a_charge_above_the_reservation_is_clamped_and_the_actuals_are_kept(self):
        e = self.reserve(units=2, credits=5)
        self.assertTrue(db.ledger_settle(e["id"], 9, 99, 4000, 800, 12345, True))
        after = entry(e["id"])
        self.assertEqual((after["charged_units"], after["charged_credits"]), (2, 5))
        self.assertEqual((after["input_tokens"], after["output_tokens"], after["estimated_micro_usd"], after["measured"]), (4000, 800, 12345, True))

    def test_a_charge_below_the_reservation_is_taken_as_given(self):
        e = self.reserve(units=2, credits=5)
        db.ledger_settle(e["id"], 1, 3, 0, 0, 0, False)
        after = entry(e["id"])
        self.assertEqual((after["charged_units"], after["charged_credits"], after["measured"]), (1, 3, False))

    def test_a_negative_charge_is_refused_and_the_entry_stays_reserved(self):
        e = self.reserve()
        for args in ((-1, 0, 0, 0, 0, False), (0, -1, 0, 0, 0, False), (0, 0, -1, 0, 0, False), (0, 0, 0, -1, 0, False), (0, 0, 0, 0, -1, False)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                db.ledger_settle(e["id"], *args)
        self.assertEqual(entry(e["id"])["state"], "reserved")

    def test_two_simultaneous_settles_have_one_winner(self):
        e = self.reserve(units=1, credits=1)
        gate, wins = threading.Barrier(6), []

        def go(n):
            gate.wait(10)
            wins.append(db.ledger_settle(e["id"], 1, 1, n, n, n, True))
        threads = [threading.Thread(target=go, args=(n,)) for n in range(1, 7)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(wins.count(True), 1)
        self.assertEqual(entry(e["id"])["input_tokens"], entry(e["id"])["output_tokens"])


@needs_server
class Expiring(Ledger):
    LATE = T0 + timedelta(seconds=3600)

    def test_an_expired_entry_without_the_paid_flag_is_released_as_expired(self):
        e = self.reserve(ttl=60, now=T0)
        self.assertEqual(db.ledger_expire(now=self.LATE), {"settled": 0, "released": 1})
        after = entry(e["id"])
        self.assertEqual((after["state"], after["release_reason"], after["charged_units"], after["charged_credits"]), ("released", "expired", 0, 0))

    def test_an_expired_entry_with_the_paid_flag_is_settled_at_the_reserved_amount_and_not_measured(self):
        e = self.reserve(units=3, credits=8, ttl=60, now=T0)
        db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=1))
        self.assertEqual(db.ledger_expire(now=self.LATE), {"settled": 1, "released": 0})
        after = entry(e["id"])
        self.assertEqual((after["state"], after["charged_units"], after["charged_credits"], after["measured"]), ("settled", 3, 8, False))
        self.assertIsNotNone(after["settled_at"])

    def test_an_entry_that_has_not_expired_is_left_alone_and_the_boundary_counts_as_expired(self):
        e = self.reserve(ttl=60, now=T0)
        self.assertEqual(db.ledger_expire(now=T0 + timedelta(seconds=59)), {"settled": 0, "released": 0})
        self.assertEqual(entry(e["id"])["state"], "reserved")
        self.assertEqual(db.ledger_expire(now=T0 + timedelta(seconds=60)), {"settled": 0, "released": 1})

    def test_final_entries_are_never_touched(self):
        done = self.reserve(request_id="a", ttl=60, now=T0)
        db.ledger_settle(done["id"], 1, 1, 7, 7, 7, True)
        gone = self.reserve(request_id="b", ttl=60, now=T0)
        db.ledger_release(gone["id"], "own reason")
        before = (entry(done["id"]), entry(gone["id"]))
        self.assertEqual(db.ledger_expire(now=self.LATE), {"settled": 0, "released": 0})
        self.assertEqual((entry(done["id"]), entry(gone["id"])), before)

    def test_it_can_be_limited_to_one_workspace(self):
        mine = self.reserve(self.a, ttl=60, now=T0)
        theirs = self.reserve(self.b, ttl=60, now=T0, user=self.b)
        self.assertEqual(db.ledger_expire(self.a, now=self.LATE), {"settled": 0, "released": 1})
        self.assertEqual((entry(mine["id"])["state"], entry(theirs["id"])["state"]), ("released", "reserved"))

    def test_a_second_run_changes_nothing(self):
        self.reserve(request_id="x", ttl=60, now=T0)
        self.assertEqual(db.ledger_expire(now=self.LATE), {"settled": 0, "released": 1})
        self.assertEqual(db.ledger_expire(now=self.LATE), {"settled": 0, "released": 0})

    def test_two_simultaneous_callers_move_every_entry_exactly_once(self):
        paid = []
        for n in range(30):
            e = self.reserve(request_id=f"e{n}", units=2, credits=3, ttl=60, now=T0)
            if n % 2:
                db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=1))
                paid.append(e["id"])
        gate, counts = threading.Barrier(2), []

        def go():
            gate.wait(10)
            counts.append(db.ledger_expire(now=self.LATE))
        threads = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sum(c["settled"] for c in counts), 15)
        self.assertEqual(sum(c["released"] for c in counts), 15)
        self.assertEqual(rows("SELECT state, COUNT(*), SUM(charged_units) FROM ledger_entries GROUP BY state ORDER BY state"),
                         [("released", 15, 0), ("settled", 15, 30)])
        self.assertEqual({r[0] for r in rows("SELECT id FROM ledger_entries WHERE state = 'settled'")}, set(paid))

    def test_marking_paid_and_expiring_at_once_never_leave_a_paid_entry_released(self):
        # The guard is in the statement: whichever commits first, an entry released as expired was never marked paid.
        for n in range(20):
            e = self.reserve(request_id=f"race{n}", ttl=60, now=T0)
            gate = threading.Barrier(2)
            paid = []

            def pay():
                gate.wait(10)
                paid.append(db.ledger_mark_paid(e["id"], now=T0 + timedelta(seconds=59)))

            def reap():
                gate.wait(10)
                db.ledger_expire(self.a, now=self.LATE)
            threads = [threading.Thread(target=pay), threading.Thread(target=reap)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            after = entry(e["id"])
            if after["state"] == "released":
                self.assertIsNone(after["paid_started_at"])
            else:
                self.assertEqual((after["state"], after["charged_units"]), ("settled", 1))
                self.assertIsNotNone(after["paid_started_at"])


@needs_server
class Adjusting(Ledger):
    def test_an_adjustment_is_written_directly_as_settled_with_its_reason(self):
        e = db.ledger_adjust(self.a, feature="question", units=-2, credits=-4, reason="refund: no answer", key="refund:q1", user_id=self.a)
        self.assertEqual((e["state"], e["feature"], e["reserved_units"], e["charged_units"], e["reserved_credits"], e["charged_credits"]),
                         ("settled", "question", -2, -2, -4, -4))
        self.assertEqual((e["adjust_reason"], e["request_id"], e["call_seq"], e["measured"]), ("refund: no answer", "refund:q1", 0, False))
        self.assertIsNotNone(e["settled_at"])

    def test_the_default_feature_is_adjustment(self):
        self.assertEqual(db.ledger_adjust(self.a, units=1, credits=0, reason="admin reset")["feature"], "adjustment")

    def test_the_same_key_adds_nothing_the_second_time_and_returns_the_first(self):
        first = db.ledger_adjust(self.a, units=5, credits=1, reason="backfill", key="k1")
        again = db.ledger_adjust(self.a, units=99, credits=99, reason="other", key="k1")
        self.assertEqual(again["id"], first["id"])
        self.assertEqual((again["charged_units"], again["adjust_reason"]), (5, "backfill"))
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(1,)])

    def test_the_same_key_in_another_workspace_is_another_entry(self):
        db.ledger_adjust(self.a, units=1, credits=0, reason="r", key="k")
        db.ledger_adjust(self.b, units=1, credits=0, reason="r", key="k")
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(2,)])

    def test_without_a_key_every_call_is_a_new_entry(self):
        db.ledger_adjust(self.a, units=1, credits=0, reason="r")
        db.ledger_adjust(self.a, units=1, credits=0, reason="r")
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(2,)])

    def test_a_reason_is_required_and_an_unknown_feature_or_workspace_is_refused(self):
        for kwargs in ({"reason": ""}, {"reason": "  "}, {"reason": None}, {"feature": "magic"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                db.ledger_adjust(**{"workspace_id": self.a, "units": 1, "credits": 0, "reason": "ok", **kwargs})
        with self.assertRaises(ValueError):
            db.ledger_adjust("no-such-workspace", units=1, credits=0, reason="r")
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(0,)])

    def test_an_adjustment_cannot_be_moved_afterwards(self):
        e = db.ledger_adjust(self.a, units=1, credits=0, reason="r")
        self.assertFalse(db.ledger_settle(e["id"], 0, 0, 0, 0, 0, False))
        self.assertFalse(db.ledger_release(e["id"], "x"))
        self.assertEqual(entry(e["id"])["charged_units"], 1)


@needs_server
class TheBalance(Ledger):
    def test_it_adds_reserved_amounts_and_settled_charges_and_nothing_for_released(self):
        db.ledger_reserve(self.a, self.a, "question", "held", 0, 3, 6, 600, now=T0)
        done = db.ledger_reserve(self.a, self.a, "question", "done", 0, 4, 8, 600, now=T0)
        db.ledger_settle(done["id"], 2, 5, 0, 0, 0, True)
        gone = db.ledger_reserve(self.a, self.a, "question", "gone", 0, 9, 9, 600, now=T0)
        db.ledger_release(gone["id"], "x")
        self.assertEqual(db.ledger_balance(self.a, T0 - timedelta(days=1)), {"units": 3 + 2, "credits": 6 + 5})

    def test_a_settled_charge_above_the_reservation_counts_only_the_clamped_amount(self):
        e = db.ledger_reserve(self.a, self.a, "question", "c", 0, 2, 3, 600, now=T0)
        db.ledger_settle(e["id"], 50, 50, 0, 0, 0, True)
        self.assertEqual(db.ledger_balance(self.a, T0 - timedelta(days=1)), {"units": 2, "credits": 3})

    def test_only_entries_inside_the_window_count(self):
        old = T0 - timedelta(days=40)
        db.ledger_reserve(self.a, self.a, "question", "old", 0, 7, 7, 60, now=old)
        db.ledger_reserve(self.a, self.a, "question", "new", 0, 1, 1, 60, now=T0)
        self.assertEqual(db.ledger_balance(self.a, T0 - timedelta(days=30)), {"units": 1, "credits": 1})
        self.assertEqual(db.ledger_balance(self.a, T0 - timedelta(days=41)), {"units": 8, "credits": 8})
        self.assertEqual(db.ledger_balance(self.a, T0 - timedelta(days=41), until=T0 - timedelta(days=39)), {"units": 7, "credits": 7})
        self.assertEqual(db.ledger_balance(self.a, T0 + timedelta(days=1)), {"units": 0, "credits": 0})

    def test_it_is_per_workspace_and_can_be_limited_to_a_feature(self):
        db.ledger_reserve(self.a, self.a, "question", "q", 0, 1, 1, 60, now=T0)
        db.ledger_reserve(self.a, self.a, "upload", "u", 0, 5, 10, 60, now=T0)
        db.ledger_reserve(self.b, self.b, "question", "q", 0, 9, 9, 60, now=T0)
        since = T0 - timedelta(days=1)
        self.assertEqual(db.ledger_balance(self.a, since), {"units": 6, "credits": 11})
        self.assertEqual(db.ledger_balance(self.a, since, feature="upload"), {"units": 5, "credits": 10})
        self.assertEqual(db.ledger_balance(self.b, since), {"units": 9, "credits": 9})

    def test_an_adjustment_moves_it_either_way_and_an_empty_ledger_is_zero(self):
        since = T0 - timedelta(days=1)
        self.assertEqual(db.ledger_balance(self.a, since), {"units": 0, "credits": 0})
        db.ledger_adjust(self.a, feature="question", units=10, credits=20, reason="r", key="up", now=T0)
        db.ledger_adjust(self.a, feature="question", units=-4, credits=-5, reason="r", key="down", now=T0)
        self.assertEqual(db.ledger_balance(self.a, since), {"units": 6, "credits": 15})

    def test_there_is_no_balance_table(self):
        self.assertEqual(rows("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() AND table_name LIKE '%balance%'"), [])


@needs_server
class Backfill(Ledger):
    def counters(self):
        from APP.accounts import usage

        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO usage_account_daily (owner_id, day, kind, used) VALUES "
                         "(?, ?, 'upload', 3), (?, ?, 'question', 7), (?, ?, 'question', 2)",
                         (self.a, usage.today(), self.a, usage.today(), self.b, usage.today()))

    def backfilled(self):
        return rows("SELECT workspace_id, feature, charged_units, charged_credits, state, user_id, request_id, adjust_reason "
                    "FROM ledger_entries WHERE request_id LIKE 'backfill-3.2:%' ORDER BY workspace_id, feature")

    def test_each_accounts_current_day_imports_one_adjustment_per_kind(self):
        from APP.accounts import allowance

        self.counters()
        db.init_db()
        found = self.backfilled()
        self.assertEqual(sorted(found), sorted([
            (self.a, "upload", 3, 0, "settled", self.a, f"backfill-3.2:{self.a}:upload", "backfill 3.2 cut-over"),
            (self.a, "question", 7, 700, "settled", self.a, f"backfill-3.2:{self.a}:question", "backfill 3.2 cut-over"),
            (self.b, "question", 2, 200, "settled", self.b, f"backfill-3.2:{self.b}:question", "backfill 3.2 cut-over")]))
        since = allowance.windows()["day_start"]
        self.assertEqual(db.ledger_balance(self.a, since, feature="question"), {"units": 7, "credits": 700})
        self.assertEqual(db.ledger_balance(self.a, since, feature="upload"), {"units": 3, "credits": 0})

    def test_a_second_run_adds_nothing_and_does_not_follow_a_counter_that_moved(self):
        self.counters()
        db.init_db()
        first = self.backfilled()
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE usage_account_daily SET used = 99 WHERE owner_id = ? AND kind = 'question'", (self.a,))
        db.init_db()
        db.init_db()
        self.assertEqual(self.backfilled(), first)
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(3,)])

    def test_an_account_with_no_counters_gets_nothing_and_the_workspace_is_the_personal_one(self):
        db.init_db()
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(0,)])

    def test_a_counter_of_a_deleted_account_with_no_workspace_is_not_carried(self):
        from APP.accounts import usage

        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO usage_account_daily (owner_id, day, kind, used) VALUES "
                         "('ghost-without-workspace', ?, 'upload', 4)", (usage.today(),))
        db.init_db()
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries"), [(0,)])


@needs_server
class Deletion(Ledger):
    def seed(self, user):
        e = db.ledger_reserve(user, user, "question", "q", 0, 1, 1, 60)
        db.ledger_settle(e["id"], 1, 1, 10, 5, 100, True)
        db.ledger_adjust(user, feature="upload", units=3, credits=0, reason="backfill", key=f"k-{user}", user_id=user)
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO usage_account_daily (owner_id, day, kind, used) VALUES (?, '2026-11-21', 'question', 2)", (user,))
            conn.execute("INSERT INTO extraction_charges (id, owner_id, tenant_id, document_id, cache_key, day, reserved, actual, state, created) "
                         "VALUES (?, ?, ?, 'doc', 'ck', '2026-11-21', 5, NULL, 'reserved', 1.0)", (f"c-{user}", user, user))
            conn.execute("INSERT INTO question_requests (owner_id, client_key, fingerprint, state, updated_at) VALUES (?, 'k', 'f', 'asked', 1.0)", (user,))

    def left(self, user):
        return (rows("SELECT COUNT(*) FROM usage_account_daily WHERE owner_id = ?", (user,))[0][0],
                rows("SELECT COUNT(*) FROM extraction_charges WHERE owner_id = ?", (user,))[0][0],
                rows("SELECT COUNT(*) FROM question_requests WHERE owner_id = ?", (user,))[0][0])

    def test_deleting_an_account_keeps_the_spend_rows_with_no_user_and_removes_the_other_rows_and_only_that_persons(self):
        self.seed(self.a)
        self.seed(self.b)
        self.assertEqual(self.left(self.b), (1, 1, 1))
        with db.as_service():
            db.delete_user_rows(self.b)
        self.assertEqual(self.left(self.b), (0, 0, 0))
        self.assertEqual(self.left(self.a), (1, 1, 1))
        kept = rows("SELECT feature, user_id, charged_units, input_tokens FROM ledger_entries WHERE workspace_id = ? ORDER BY feature", (self.b,))
        self.assertEqual(kept, [("question", None, 1, 10), ("upload", None, 3, 0)])
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries WHERE user_id = ?", (self.b,)), [(0,)])
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries WHERE user_id = ?", (self.a,)), [(2,)])

    def test_deletion_removes_the_daily_counts_and_ocr_charges_that_it_used_to_miss(self):
        for user in (self.a, self.b):
            with db._connect(owner=True) as conn:
                conn.execute("INSERT INTO usage_account_daily (owner_id, day, kind, used) VALUES (?, '2026-11-21', 'question', 2)", (user,))
                conn.execute("INSERT INTO extraction_charges (id, owner_id, tenant_id, document_id, cache_key, day, reserved, actual, state, created) "
                             "VALUES (?, ?, ?, 'doc', 'ck', '2026-11-21', 5, NULL, 'reserved', 1.0)", (f"c-{user}", user, user))
        with db.as_service():
            db.delete_user_rows(self.b)
        self.assertEqual(self.left(self.b)[:2], (0, 0))
        self.assertEqual(self.left(self.a)[:2], (1, 1))

    def test_the_kept_rows_hold_no_email_or_name(self):
        self.seed(self.b)
        with db.as_service():
            db.delete_user_rows(self.b)
        text = " ".join(str(v) for r in rows("SELECT * FROM ledger_entries WHERE workspace_id = ?", (self.b,)) for v in r)
        self.assertNotIn("example.invalid", text)

    def test_the_legacy_unverified_delete_and_the_startup_delete_also_detach_the_ledger(self):
        with db.as_service():
            ghost = db.create_user("ledger-ghost@example.invalid")
            ghost2 = db.create_user("ledger-ghost2@example.invalid")
        for g in (ghost, ghost2):
            db.ledger_adjust(g, units=1, credits=0, reason="r", key="k", user_id=g)
        with db.as_service():
            db.delete_unverified_user(ghost)
        db.init_db()
        for g in (ghost, ghost2):
            self.assertEqual(rows("SELECT user_id FROM ledger_entries WHERE workspace_id = ?", (g,)), [(None,)])

    def test_the_previous_image_can_still_delete_a_workspace_the_ledger_rows_stay(self):
        self.seed(self.b)
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM workspaces WHERE id = ?", (self.b,))
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ?", (self.b,)), [(2,)])


@needs_server
class TheEmbeddingBudget(Rls):
    DAY = "2026-11-21"

    def test_reset_today_leaves_the_embedding_budget_alone_and_still_clears_the_shared_counts(self):
        budget = emb._DailyTokenLedger()
        self.assertTrue(budget.reserve(self.DAY, 100, 1000))
        from APP.accounts import allowance, usage

        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO usage_daily (day, kind, used) VALUES (?, 'question', 4)", (usage.today(),))
        entry = db.ledger_reserve(self.a, self.a, "question", "pool-spend", 0, 1, 400, 60, pool_limits=(1000, 500))
        db.ledger_settle(entry["id"], 1, 400, 0, 0, 0, False)
        before = db.ledger_reset_allowance(self.a, actor=self.a, reason="test reset", key="once", site=True)
        self.assertEqual(before, {"question": 400, "upload": 0})
        self.assertEqual(budget.used(self.DAY), 100)
        self.assertEqual(db.ledger_pool_usage(allowance.windows()["day_start"])["site"]["question"], 0)
        self.assertEqual(rows("SELECT used FROM usage_daily WHERE kind = 'question'"), [(4,)])
        self.assertFalse(budget.reserve(self.DAY, 901, 1000))                       # the guard still sees the 100 already spent
        self.assertTrue(budget.reserve(self.DAY, 900, 1000))

    def test_it_lives_in_its_own_table_keyed_by_day(self):
        emb._DailyTokenLedger().reserve(self.DAY, 40, 1000)
        self.assertEqual(rows("SELECT day, used FROM embedding_budget_daily"), [(self.DAY, 40)])
        self.assertEqual(rows("SELECT COUNT(*) FROM usage_daily WHERE kind = 'cloudflare_embedding_tokens'"), [(0,)])

    def test_the_old_row_is_left_in_place_and_ignored(self):
        with db._connect(owner=True) as conn:
            conn.execute("INSERT INTO usage_daily (day, kind, used) VALUES (?, 'cloudflare_embedding_tokens', 777)", (self.DAY,))
        self.assertEqual(emb._DailyTokenLedger().used(self.DAY), 0)
        self.assertEqual(rows("SELECT used FROM usage_daily WHERE kind = 'cloudflare_embedding_tokens'"), [(777,)])

    def test_the_table_is_a_plain_app_table_without_a_person_in_it(self):
        self.assertEqual(rows("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                              "AND table_name = 'embedding_budget_daily' ORDER BY column_name"), [("day",), ("used",)])
        self.assertNotIn("embedding_budget_daily", rls.TABLES)

    def test_a_correction_never_takes_it_below_zero_and_a_reservation_over_the_cap_is_refused(self):
        budget = emb._DailyTokenLedger()
        self.assertTrue(budget.reserve(self.DAY, 60, 100))
        self.assertFalse(budget.reserve(self.DAY, 60, 100))
        budget.adjust(self.DAY, -500)
        self.assertEqual(budget.used(self.DAY), 0)


if __name__ == "__main__":
    unittest.main()
