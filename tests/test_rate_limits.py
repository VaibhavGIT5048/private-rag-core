"""Epic 03, story 3.2, T3.2.5 (docs/EPIC3-3.2-DESIGN.md sections 6 and 15.2 items 6 to 8): questions per hour, questions per document
and concurrent questions, counted from the ledger inside the reservation, for all workspaces.

Three layers: the reservation (db.ledger_reserve with the limits from allowance.limits_for, real PostgreSQL, service mode off), the
gateway (the refusal it raises), and the routes (the one refusal body, nothing charged or left reserved)."""
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from APP import db
from APP.accounts import allowance, usage
from APP.ai import gateway
from APP.main import _refusal_parts
from tests import test_query_metering as metering
from tests.test_rls import Rls, needs_server

UTC = timezone.utc
NOW = datetime(2026, 11, 21, 12, 0, 0, tzinfo=UTC)          # 17:30 in Asia/Kolkata; the allowance day began 6.5 hours ago
HOUR = timedelta(hours=1)
TEAM = "ws-caps-team"
DOC_X, DOC_Y = "doc-x", "doc-y"


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def add_team(workspace_id, *users, plan="free"):
    with db.as_service(), db._connect() as conn:
        conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (workspace_id, workspace_id))
        conn.execute("UPDATE workspace_plans SET plan_id = ?, changed_by = 'test' WHERE workspace_id = ?", (plan, workspace_id))
        for user in users:
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'member', 'active')", (workspace_id, user))


class Caps(Rls):
    """Free numbers: 20 questions an hour, 10 a document a day, 1 in flight, 400 points a day (a 10-point reservation never fills it)."""
    def setUp(self):
        super().setUp()
        add_team(TEAM, self.a, self.b)

    def reserve(self, request_id, *, workspace=None, user=None, feature="question", now=NOW, ttl=600, docs=(), rates=True, credits=10):
        ws = workspace or self.a
        return db.ledger_reserve(ws, user or self.a, feature, request_id, 0, 1, credits, ttl, now=now, document_ids=tuple(docs),
                                 limits=allowance.limits_for(ws, feature, now, rates=rates, document_ids=tuple(docs)))

    def finished(self, request_id, **kw):
        """A question asked and answered at kw['now']: reserved, then settled."""
        entry = self.reserve(request_id, **kw)
        db.ledger_settle(entry["id"], 1, 10, 800, 200, 0, True)
        return entry

    def count(self, workspace=None):
        return rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND adjust_reason IS NULL", (workspace or self.a,))[0][0]

    def refused(self, request_id, **kw):
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve(request_id, **kw)
        return caught.exception

    def race(self, jobs):
        """Runs every job (a callable returning True when granted) at the same instant; returns how many were granted."""
        gate, results = threading.Barrier(len(jobs)), []

        def run(job):
            gate.wait()
            try:
                job()
                results.append("granted")
            except db.LedgerLimitReached as full:
                results.append(full.key)

        threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return results


@needs_server
class QuestionsPerHour(Caps):
    def test_the_twenty_first_question_in_the_hour_is_refused_with_the_window_named(self):
        for i in range(20):
            self.finished(f"h{i}", now=NOW - timedelta(minutes=10))
        full = self.refused("h20")
        self.assertEqual((full.key, full.used, full.limit), ("questions_per_hour", 20, 20))
        self.assertEqual(self.count(), 20, "a refused request leaves nothing reserved")

    def test_retry_after_is_the_time_until_the_oldest_counted_question_leaves_the_hour(self):
        self.finished("oldest", now=NOW - timedelta(minutes=45))
        for i in range(19):
            self.finished(f"h{i}", now=NOW - timedelta(minutes=5))
        self.assertEqual(self.refused("late").retry_after_seconds, 15 * 60)

    def test_a_question_exactly_one_hour_old_has_left_the_window_and_one_a_second_younger_has_not(self):
        for i in range(20):
            self.finished(f"edge{i}", now=NOW - HOUR)
        self.assertEqual(self.finished("fits")["state"], "reserved")
        for i in range(20):
            self.finished(f"in{i}", workspace=TEAM, now=NOW - HOUR + timedelta(seconds=1))
        full = self.refused("blocked", workspace=TEAM)
        self.assertEqual((full.key, full.retry_after_seconds), ("questions_per_hour", 1))

    def test_a_released_question_does_not_count(self):
        for i in range(20):
            entry = self.reserve(f"r{i}", now=NOW - timedelta(minutes=1))
            db.ledger_release(entry["id"], "failed before the call")
        self.assertEqual(self.reserve("again")["state"], "reserved")

    def test_a_reserved_question_in_flight_counts(self):
        for i in range(20):
            self.reserve(f"flight{i}", now=NOW - timedelta(minutes=1), ttl=3600)
            # (in flight entries would also trip the concurrency cap; raise it so only the hour is under test)
            if i == 0:
                db.set_override(self.a, "max_concurrent_ai", 100, "test", "hour test")
        self.assertEqual(self.refused("one-more").key, "questions_per_hour")

    def test_the_count_is_the_workspaces_not_one_members(self):
        db.set_override(TEAM, "questions_per_hour", 3, "test", "small team")
        self.finished("by-a", workspace=TEAM, user=self.a, now=NOW - timedelta(minutes=3))
        self.finished("by-b", workspace=TEAM, user=self.b, now=NOW - timedelta(minutes=2))
        self.finished("by-a2", workspace=TEAM, user=self.a, now=NOW - timedelta(minutes=1))
        self.assertEqual(self.refused("by-b2", workspace=TEAM, user=self.b).key, "questions_per_hour")

    def test_the_limit_comes_from_the_workspaces_entitlements_every_time(self):
        db.set_override(self.a, "questions_per_hour", 2, "test", "tight")
        self.finished("one", now=NOW - timedelta(minutes=2))
        self.finished("two", now=NOW - timedelta(minutes=1))
        self.assertEqual(self.refused("three").limit, 2)
        db.set_override(self.a, "questions_per_hour", 3, "test", "looser")
        self.assertEqual(self.reserve("three")["state"], "reserved")

    def test_twenty_parallel_questions_with_room_for_eighteen_grant_eighteen(self):
        for i in range(2):
            self.finished(f"before{i}", now=NOW - timedelta(minutes=10))
        db.set_override(self.a, "max_concurrent_ai", 100, "test", "only the hour is under test")
        results = self.race([lambda i=i: self.reserve(f"par{i}") for i in range(20)])
        self.assertEqual((results.count("granted"), results.count("questions_per_hour")), (18, 2))

    def test_a_personal_workspace_has_the_same_hour_cap_as_a_team(self):
        # The cut-over makes the same entitlements apply to every workspace.
        for i in range(20):
            self.finished(f"free{i}", now=NOW - timedelta(minutes=1))
        self.assertEqual(self.refused("next").key, "questions_per_hour")
        self.assertEqual(self.count(), 20)


@needs_server
class QuestionsPerDocument(Caps):
    def test_the_eleventh_question_on_one_document_in_a_day_is_refused(self):
        for i in range(10):
            self.finished(f"d{i}", docs=[DOC_X], now=NOW - timedelta(hours=2 + i * 0.1))
        db.set_override(self.a, "questions_per_hour", 1000, "test", "only the document is under test")
        full = self.refused("d10", docs=[DOC_X])
        self.assertEqual((full.key, full.used, full.limit), ("questions_per_document", 10, 10))
        self.assertEqual(self.count(), 10)

    def test_another_document_is_not_affected(self):
        db.set_override(self.a, "questions_per_hour", 1000, "test", "only the document is under test")
        for i in range(10):
            self.finished(f"d{i}", docs=[DOC_X], now=NOW - timedelta(minutes=30))
        self.assertEqual(self.reserve("other", docs=[DOC_Y])["state"], "reserved")

    def test_a_question_naming_two_documents_is_refused_if_either_is_full_and_counts_for_both(self):
        db.set_override(self.a, "questions_per_hour", 1000, "test", "only the document is under test")
        for i in range(10):
            self.finished(f"x{i}", docs=[DOC_X], now=NOW - timedelta(minutes=30))
        self.assertEqual(self.refused("both", docs=[DOC_Y, DOC_X]).key, "questions_per_document")
        self.assertEqual(self.count(), 10)
        self.finished("both-ok", docs=[DOC_Y, "doc-z"], now=NOW - timedelta(minutes=30))
        self.assertEqual(rows("SELECT COUNT(*) FROM ledger_entries WHERE ? = ANY(document_ids)", ("doc-z",)), [(1,)])

    def test_yesterdays_questions_do_not_count_and_the_day_boundary_belongs_to_the_new_day(self):
        db.set_override(self.a, "questions_per_hour", 1000, "test", "only the document is under test")
        start = allowance.windows(NOW)["day_start"]
        for i in range(10):
            self.finished(f"old{i}", docs=[DOC_X], now=start - timedelta(microseconds=1))
        self.assertEqual(self.finished("today", docs=[DOC_X])["state"], "reserved")
        for i in range(10):
            self.finished(f"edge{i}", docs=[DOC_Y], now=start)
        self.assertEqual(self.refused("edge-full", docs=[DOC_Y]).key, "questions_per_document")

    def test_a_released_question_does_not_count_for_its_document(self):
        db.set_override(self.a, "questions_per_hour", 1000, "test", "only the document is under test")
        for i in range(10):
            entry = self.reserve(f"r{i}", docs=[DOC_X], now=NOW - timedelta(minutes=1))
            db.ledger_release(entry["id"], "failed before the call")
        self.assertEqual(self.reserve("again", docs=[DOC_X])["state"], "reserved")

    def test_a_question_without_documents_is_not_a_document_question(self):
        self.assertEqual(self.reserve("none")["state"], "reserved")

    def test_a_retry_of_the_same_request_is_not_counted_again(self):
        db.set_override(self.a, "questions_per_hour", 1000, "test", "only the document is under test")
        for i in range(9):
            self.finished(f"d{i}", docs=[DOC_X], now=NOW - timedelta(minutes=30))
        first = self.reserve("last", docs=[DOC_X])
        self.assertEqual(self.reserve("last", docs=[DOC_X])["id"], first["id"])


@needs_server
class ConcurrentQuestions(Caps):
    def test_a_second_question_while_one_is_in_flight_is_refused_when_the_cap_is_one(self):
        self.reserve("first")
        full = self.refused("second")
        self.assertEqual((full.key, full.used, full.limit), ("concurrent", 1, 1))
        self.assertEqual(self.count(), 1)

    def test_it_counts_only_while_the_entry_is_reserved_and_unexpired(self):
        entry = self.reserve("first", ttl=60)
        self.assertEqual(self.refused("second", now=NOW + timedelta(seconds=59)).key, "concurrent")
        self.assertEqual(self.reserve("after-expiry", now=NOW + timedelta(seconds=60))["state"], "reserved",
                         "the entry's time is up: it no longer counts")
        db.ledger_settle(entry["id"], 1, 10, 0, 0, 0, False)

    def test_a_settled_or_released_entry_does_not_count(self):
        first = self.reserve("first")
        db.ledger_settle(first["id"], 1, 10, 800, 200, 0, True)
        second = self.reserve("second")
        db.ledger_release(second["id"], "failed before the call")
        self.assertEqual(self.reserve("third")["state"], "reserved")

    def test_an_upload_in_flight_is_not_a_question(self):
        self.reserve("job-1", feature="upload", ttl=3600)
        self.assertEqual(self.reserve("q1")["state"], "reserved")

    def test_a_cap_of_two_lets_two_through_and_refuses_the_third(self):
        db.set_override(self.a, "max_concurrent_ai", 2, "test", "plus-like")
        self.reserve("a1")
        self.reserve("a2")
        self.assertEqual(self.refused("a3").key, "concurrent")

    def test_two_members_of_one_workspace_share_its_cap(self):
        self.reserve("by-a", workspace=TEAM, user=self.a)
        self.assertEqual(self.refused("by-b", workspace=TEAM, user=self.b).key, "concurrent")

    def test_two_threads_at_once_with_a_cap_of_one_only_one_wins(self):
        for round_ in range(5):
            results = self.race([lambda r=round_, i=i: self.reserve(f"race{r}-{i}", workspace=TEAM, user=self.a if i % 2 else self.b)
                                 for i in range(2)])
            self.assertEqual(sorted(results), ["concurrent", "granted"], f"round {round_}")
            for (entry_id,) in rows("SELECT id FROM ledger_entries WHERE workspace_id = ? AND state = 'reserved'", (TEAM,)):
                db.ledger_settle(entry_id, 1, 10, 0, 0, 0, False)

    def test_one_user_in_two_workspaces_at_once_cannot_pass_a_cap_of_one_twice(self):
        for round_ in range(10):
            results = self.race([lambda r=round_: self.reserve(f"mine{r}", workspace=self.a, user=self.a),
                                 lambda r=round_: self.reserve(f"team{r}", workspace=TEAM, user=self.a)])
            self.assertEqual(sorted(results), ["concurrent", "granted"], f"round {round_}")
            for (entry_id,) in rows("SELECT id FROM ledger_entries WHERE state = 'reserved' AND user_id = ?", (self.a,)):
                db.ledger_settle(entry_id, 1, 10, 0, 0, 0, False)

    def test_a_question_in_flight_in_another_workspace_counts_against_the_user(self):
        self.reserve("in-my-personal-workspace", workspace=self.a, user=self.a)
        self.assertEqual(self.refused("in-the-team", workspace=TEAM, user=self.a).key, "concurrent")
        self.assertEqual(self.reserve("someone-else", workspace=TEAM, user=self.b)["state"], "reserved")

    def test_a_personal_workspace_enforces_its_concurrency_cap(self):
        self.reserve("first")
        self.assertEqual(self.refused("second").key, "concurrent")

    def test_the_two_locks_are_in_their_own_namespaces_and_the_user_lock_comes_first(self):
        self.assertNotIn(db.LEDGER_USER_LOCK_NS, (1, db.LEDGER_LOCK_NS))
        source = open(db.__file__).read()
        body = source[source.index("def ledger_reserve"):source.index("def ledger_refund")]
        self.assertLess(body.index("LEDGER_USER_LOCK_NS"), body.index("_ledger_lock(conn"), "user lock, then workspace lock, everywhere")


@needs_server
class TheGatewayRefusal(Caps):
    def ctx(self, request_id, *, workspace=None, user=None, docs=()):
        return gateway.Context(workspace or self.a, user or self.a, request_id, 0, document_ids=tuple(docs))

    def open(self, request_id, **kw):
        with gateway.call(self.ctx(request_id, **kw), "question", points=10, ttl_seconds=600, now=NOW) as call:
            call.settle(charged_points=10)

    def test_the_hour_refusal_carries_the_wait_until_the_oldest_leaves(self):
        for i in range(20):
            self.finished(f"h{i}", now=NOW - timedelta(minutes=40))
        with self.assertRaises(gateway.Refused) as caught:
            self.open("late")
        self.assertEqual((caught.exception.key, caught.exception.retry_after_seconds), ("questions_per_hour", 20 * 60))

    def test_the_document_refusal_waits_until_the_day_resets(self):
        db.set_override(self.a, "questions_per_hour", 1000, "test", "only the document is under test")
        for i in range(10):
            self.finished(f"d{i}", docs=[DOC_X], now=NOW - timedelta(minutes=30))
        with self.assertRaises(gateway.Refused) as caught:
            self.open("d10", docs=[DOC_X])
        self.assertEqual(caught.exception.key, "questions_per_document")
        self.assertEqual(caught.exception.retry_after_seconds, int((allowance.windows(NOW)["day_reset"] - NOW).total_seconds()))

    def test_the_concurrency_refusal_asks_for_a_short_wait(self):
        self.reserve("busy")
        with self.assertRaises(gateway.Refused) as caught:
            self.open("next")
        self.assertEqual((caught.exception.key, caught.exception.retry_after_seconds), ("concurrent", 5))
        self.assertEqual(self.count(), 1, "the refused request was never charged and reserved nothing")

    def test_a_personal_gateway_call_enforces_the_caps_without_a_toggle(self):
        self.reserve("busy")
        with self.assertRaises(gateway.Refused) as caught:
            self.open("next")
        self.assertEqual(caught.exception.key, "concurrent")
        self.assertEqual(self.count(), 1)

    def test_the_document_ids_are_recorded_on_the_entry(self):
        self.open("noted", docs=[DOC_X, DOC_Y])
        self.assertEqual(rows("SELECT document_ids FROM ledger_entries WHERE request_id = 'noted'"), [([DOC_X, DOC_Y],)])


class TheRefusalBody(unittest.TestCase):
    """_refusal_parts: one body for every limit (docs/EPIC3-3.2-API.md)."""
    def parts(self, key, **kw):
        with patch("APP.main.db.workspace_plan_id", return_value="free"):
            return _refusal_parts(gateway.Refused(key, "x", **kw), "ws", NOW)

    def test_each_new_key_is_a_429_with_its_own_message_and_the_one_body_shape(self):
        for key, wait, words in (("questions_per_hour", 900, "per hour"), ("questions_per_document", 3600, "this document"),
                                 ("concurrent", 5, "still being answered")):
            with self.subTest(key=key):
                status, body, headers = self.parts(key, retry_after_seconds=wait, used=3, limit=3)
                self.assertEqual(status, 429)
                self.assertEqual(set(body), {"detail", "limit_key", "retry_after_seconds", "resets_at", "plan"})
                self.assertEqual((body["limit_key"], body["retry_after_seconds"], body["plan"]), (key, wait, "free"))
                self.assertIn(words, body["detail"])
                self.assertNotIn("Try again later", body["detail"], "a specific message, not the fallback")
                self.assertEqual(headers, {"X-Citely-Limit": key, "Retry-After": str(wait)})
                self.assertTrue(body["resets_at"].endswith("Z"))

    def test_the_document_limit_resets_with_the_day(self):
        _, body, _ = self.parts("questions_per_document", retry_after_seconds=3600)
        self.assertEqual(body["resets_at"], allowance.windows(NOW)["day_reset"].strftime("%Y-%m-%dT%H:%M:%SZ"))


class RouteBase(metering.Metering):
    def setUp(self):
        super().setUp()
        self.frank = self.user("frank@example.org")
        add_team(TEAM, self.frank["id"], self.member["id"], plan="free")
        with db.as_tenant(TEAM, self.frank["id"]):
            self.team_doc = db.create_document(self.frank["id"], "team.docx", pages=1, tenant_id=TEAM)
            self.team_doc2 = db.create_document(self.frank["id"], "team2.docx", pages=1, tenant_id=TEAM)

    def ask_team(self, path="/query", doc=None, user=None, **extra):
        return self.ask(path, user=user or self.frank, headers={"X-Citely-Workspace": TEAM}, document_id=doc or self.team_doc, **extra)

    def filler(self, n, *, doc=None, workspace=TEAM, user=None, state="settled", minutes=1, ttl=3600, at=None):
        """Seed questions at `at` or `minutes` ago, each naming `doc` when given."""
        now = at if at is not None else datetime.now(UTC) - timedelta(minutes=minutes)
        for i in range(n):
            self.counter += 1
            entry = db.ledger_reserve(workspace, user or self.frank["id"], "question", f"filler-{self.counter}", 0, 1, 1, ttl, now=now,
                                      document_ids=(doc,) if doc else ())
            if state == "settled":
                db.ledger_settle(entry["id"], 1, 1, 0, 0, 0, False)

    def team_entries(self):
        return self.entries(TEAM)


class TheRoutesRefuseInOneBody(RouteBase):
    def assert_refusal(self, r, key, status=429):
        self.assertEqual(r.status_code, status, r.text)
        body = r.json()
        self.assertEqual(set(body), {"detail", "limit_key", "retry_after_seconds", "resets_at", "plan"})
        self.assertEqual((body["limit_key"], body["plan"]), (key, "free"))
        self.assertEqual(r.headers["X-Citely-Limit"], key)
        self.assertEqual(r.headers["Retry-After"], str(body["retry_after_seconds"]))
        self.assertGreater(body["retry_after_seconds"], 0)
        return body

    def test_questions_per_hour_on_a_team_workspace(self):
        self.filler(20, minutes=30)
        before = len(self.team_entries())
        body = self.assert_refusal(self.ask_team(), "questions_per_hour")
        self.assertAlmostEqual(body["retry_after_seconds"], 30 * 60, delta=5)
        self.assertEqual((len(self.team_entries()), self.service.answer.call_count), (before, 0), "nothing charged, nothing reserved, nothing answered")

    def test_the_stream_route_refuses_before_it_starts_in_the_same_body(self):
        self.filler(20, minutes=30)
        self.assert_refusal(self.ask_team("/query/stream"), "questions_per_hour")

    def test_questions_per_document_on_a_team_workspace(self):
        day = allowance.windows(NOW)
        now = day["day_start"] + timedelta(minutes=30)
        with patch.object(gateway, "datetime", wraps=datetime) as gateway_clock, patch("APP.main.datetime", wraps=datetime) as route_clock:
            gateway_clock.now.return_value = route_clock.now.return_value = now
            self.filler(10, doc=self.team_doc, at=day["day_start"] - timedelta(hours=1))
            self.assertEqual(self.ask_team().status_code, 200, "yesterday's questions have reset")
            self.filler(9, doc=self.team_doc, at=day["day_start"])
            body = self.assert_refusal(self.ask_team(), "questions_per_document")
            self.assertEqual(body["resets_at"], day["day_reset"].strftime("%Y-%m-%dT%H:%M:%SZ"))
            self.assertEqual(self.ask_team(doc=self.team_doc2).status_code, 200, "another document is still open")

    def test_concurrent_questions_on_a_team_workspace(self):
        self.filler(1, state="reserved")
        body = self.assert_refusal(self.ask_team(), "concurrent")
        self.assertEqual(body["retry_after_seconds"], 5)
        self.assertEqual(self.service.answer.call_count, 0)

    def test_a_question_in_flight_in_my_personal_workspace_blocks_my_team_question(self):
        self.filler(1, state="reserved", workspace=self.frank["id"], user=self.frank["id"])
        self.assert_refusal(self.ask_team(), "concurrent")

    def test_a_refused_question_does_not_take_the_old_counter_either(self):
        self.filler(20, minutes=30)
        self.ask_team()
        self.assertEqual(usage.snapshot(self.frank)["questions"]["used"], 0, "the old counter's use was given back")

    def test_a_refused_request_can_be_asked_again_under_the_same_question_id(self):
        self.filler(20, minutes=30)
        body = self.body(document_id=self.team_doc)
        before = self.team_entries()
        self.assert_refusal(self.client.post("/query", headers={**self.headers(self.frank), "X-Citely-Workspace": TEAM}, json=body), "questions_per_hour")
        self.assertEqual(self.team_entries(), before)
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM ledger_entries WHERE request_id LIKE 'filler-%'")        # make room, then the same id is not stuck as busy
        r = self.client.post("/query", headers={**self.headers(self.frank), "X-Citely-Workspace": TEAM}, json=body)
        self.assertEqual(r.status_code, 200, r.text)

    def test_personal_routes_enforce_the_same_caps_as_team_routes(self):
        self.filler(25, workspace=self.member["id"], user=self.member["id"], minutes=1)
        self.filler(1, state="reserved", workspace=self.member["id"], user=self.member["id"])
        self.assert_refusal(self.ask(), "concurrent")
        self.service.answer.assert_not_called()

    def test_a_question_that_fits_is_recorded_with_its_documents(self):
        self.assertEqual(self.ask_team().status_code, 200)
        self.assertEqual(rows("SELECT document_ids FROM ledger_entries WHERE workspace_id = ? AND feature = 'question'", (TEAM,)),
                         [([self.team_doc],)])


if __name__ == "__main__":
    unittest.main()
