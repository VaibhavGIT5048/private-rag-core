"""Story 3.3, T3.3.3: the kill switches in `platform_switches`, set only by switches.set, read by gateway.policy_check.

State design: docs/STATE-REGISTER-3.3.md section 2. Real PostgreSQL schema."""
import json
import threading
import uuid
from unittest.mock import patch

from APP import db
from APP.ai import gateway, switches
from tests.safety_helpers import SafetyBase, owner_rows

PAUSED = "This feature is paused for now."
USER_PAUSED = "Paid features are paused for your account. Contact support."
REASON = "abuse report 4411"


class SwitchBase(SafetyBase):
    def setUp(self):
        super().setUp()
        self.plus_user = self.user("plus.person@example.org")
        self.plan_of(self.plus_user, "plus")
        self.internal_user = self.user("inside.person@example.org")
        self.plan_of(self.internal_user, "internal")

    def turn(self, kind, scope_id="", on=True, reason=REASON, **kw):
        return switches.set(kind, scope_id, on, reason, "admin@citelyapp.tech", **kw)

    def call(self, user, feature="question", request=None):
        """True when the paid call was admitted (and finished), False when a switch refused it. Anything else is a failure."""
        try:
            with gateway.call(self.ctx(user, request or uuid.uuid4().hex), feature, units=1, points=10) as handle:
                handle.paid()
                handle.settle(charged_points=10)
            return True
        except gateway.Refused as refused:
            self.assertEqual(refused.key, "policy", f"refused for another reason: {refused}")
            self.refusal = refused
            return False

    def events(self, type="switch.changed"):
        return [json.loads(d) for (d,) in owner_rows("SELECT detail FROM events WHERE type = ? ORDER BY id", (type,))]

    def ledger_count(self):
        return owner_rows("SELECT COUNT(*) FROM ledger_entries")[0][0]


class EachScopeBlocksExactlyWhatItNames(SwitchBase):
    def test_nothing_is_blocked_by_default(self):
        for user in (self.free_user, self.plus_user, self.internal_user):
            self.assertTrue(self.call(user))

    def test_all_free_blocks_free_workspaces_only_and_never_internal(self):
        self.turn("all_free")
        self.assertFalse(self.call(self.free_user))
        self.assertTrue(self.call(self.plus_user))
        self.assertTrue(self.call(self.internal_user))

    def test_a_plan_switch_blocks_that_plan_only(self):
        self.turn("plan", "plus")
        self.assertFalse(self.call(self.plus_user))
        self.assertTrue(self.call(self.free_user))
        self.assertTrue(self.call(self.internal_user))

    def test_a_feature_switch_blocks_that_feature_for_everyone_and_nothing_else(self):
        self.turn("feature", "upload")
        for user in (self.free_user, self.plus_user, self.internal_user):
            self.assertFalse(self.call(user, "upload"))
            self.assertTrue(self.call(user, "question"))
        self.turn("feature", "embedding")
        self.assertFalse(self.call(self.free_user, "embedding"))
        self.assertTrue(self.call(self.free_user, "ocr"))

    def test_a_user_switch_blocks_that_person_only(self):
        self.turn("user", self.free_user["id"])
        self.assertFalse(self.call(self.free_user))
        self.assertFalse(self.call(self.free_user, "upload"))
        self.assertTrue(self.call(self.plus_user))
        other = self.user("other.free@example.org")
        self.assertTrue(self.call(other))

    def test_the_refusal_says_what_is_paused_and_never_which_switch(self):
        from APP.main import _refusal_parts
        for kind, scope, message in (("all_free", "", PAUSED), ("plan", "free", PAUSED), ("feature", "question", PAUSED),
                                     ("user", self.free_user["id"], USER_PAUSED)):
            with self.subTest(kind=kind):
                self.turn(kind, scope)
                self.assertFalse(self.call(self.free_user))
                status, body, _ = _refusal_parts(self.refusal, self.free_user["id"])
                self.assertEqual((status, body["detail"]), (429, message))      # the status the existing "policy" refusal maps to
                self.assertEqual(body["limit_key"], "policy")
                shown = json.dumps({k: v for k, v in body.items() if k != "plan"})        # what the person's browser gets
                for secret in (REASON, scope, "switch", "all_free"):
                    if secret:
                        self.assertNotIn(secret, shown)
                self.turn(kind, scope, on=False)

    def test_turning_it_back_off_restores_the_next_request(self):
        self.turn("all_free")
        self.assertFalse(self.call(self.free_user))
        self.turn("all_free", on=False)
        self.assertTrue(self.call(self.free_user))
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])      # the row is the state: gone when off

    def test_a_blocked_call_reserves_and_charges_nothing(self):
        self.turn("all_free")
        before = self.ledger_count()
        for feature in ("question", "upload", "embedding", "ocr"):
            self.assertFalse(self.call(self.free_user, feature))
        self.assertEqual(self.ledger_count(), before)


class TheOneMove(SwitchBase):
    def test_turning_on_writes_one_row_and_one_event_with_actor_and_reason(self):
        self.assertTrue(self.turn("feature", "question"))
        self.assertEqual(owner_rows("SELECT scope_kind, scope_id, reason, changed_by FROM platform_switches"),
                         [("feature", "question", REASON, "admin@citelyapp.tech")])
        [event] = self.events()
        self.assertEqual({k: event[k] for k in ("scope_kind", "scope_id", "on", "reason", "by")},
                         {"scope_kind": "feature", "scope_id": "question", "on": True, "reason": REASON, "by": "admin@citelyapp.tech"})

    def test_the_same_state_again_changes_nothing_and_writes_no_event(self):
        self.assertTrue(self.turn("all_free"))
        self.assertFalse(self.turn("all_free"))
        self.assertTrue(self.turn("all_free", on=False))
        self.assertFalse(self.turn("all_free", on=False))
        self.assertEqual(len(self.events()), 2)

    def test_an_event_that_cannot_be_written_rolls_the_switch_back(self):
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("disk")), self.assertRaises(RuntimeError):
            self.turn("all_free")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])
        self.turn("all_free")
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("disk")), self.assertRaises(RuntimeError):
            self.turn("all_free", on=False)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(1,)])

    def test_the_same_operation_id_applied_twice_changes_nothing_the_second_time(self):
        op = str(uuid.uuid4())
        self.assertTrue(self.turn("all_free", operation_id=op))
        self.assertTrue(self.turn("all_free", on=False, operation_id=str(uuid.uuid4())))
        self.assertFalse(self.turn("all_free", operation_id=op))           # a late retry of the first request: ignored
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])
        self.assertEqual(len(self.events()), 2)
        self.assertEqual(self.events()[0]["operation_id"], op)

    def test_two_admins_flipping_at_once_end_in_one_row_and_one_event_per_real_change(self):
        for on in (True, False):                 # the first round starts OFF, the second round starts ON (the first left it on)
            before = len(self.events())
            gate = threading.Barrier(8)
            results = []

            def flip():
                gate.wait(timeout=10)
                results.append(self.turn("all_free", on=on))

            threads = [threading.Thread(target=flip) for _ in range(8)]
            [t.start() for t in threads]
            [t.join(timeout=30) for t in threads]
            self.assertEqual(results.count(True), 1)
            self.assertEqual(len(self.events()) - before, 1)
            self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(1 if on else 0,)])

    def test_unknown_targets_are_not_found(self):
        for kind, scope in (("plan", "gold"), ("feature", "teleport"), ("feature", "system"), ("user", "no-such-user"), ("plan", "")):
            with self.subTest(kind=kind, scope=scope), self.assertRaises(switches.NotFound):
                self.turn(kind, scope)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])
        self.assertEqual(self.events(), [])

    def test_wrong_input_is_refused_before_anything_is_written(self):
        bad = [("galaxy", ""), ("all_free", "x"), ("user", ""), (None, ""), ("plan", None)]
        for kind, scope in bad:
            with self.subTest(kind=kind, scope=scope), self.assertRaises((switches.Invalid, switches.NotFound)):
                self.turn(kind, scope)
        for reason in ("", "  ", "ab", "x" * 301, "bad\x00reason", None, 5, "line\x07bell"):
            with self.subTest(reason=reason), self.assertRaises(switches.Invalid):
                self.turn("all_free", reason=reason)
        for on in ("yes", 1, None):
            with self.subTest(on=on), self.assertRaises(switches.Invalid):
                switches.set("all_free", "", on, REASON, "admin@citelyapp.tech")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])

    def test_unicode_and_sql_looking_text_is_stored_as_inert_text(self):
        reason = "'; DROP TABLE platform_switches; -- ‮<script>alert(1)</script> é中\U0001f600"
        self.turn("all_free", reason=reason)
        self.assertEqual(owner_rows("SELECT reason FROM platform_switches"), [(reason,)])
        self.assertEqual(self.events()[0]["reason"], reason)

    def test_a_switch_is_read_with_one_query_per_paid_call(self):
        self.turn("feature", "ocr")
        opened = []
        real = db._connect

        def counting(*a, **k):
            opened.append(1)
            return real(*a, **k)

        with patch.object(db, "_connect", counting):
            gateway.policy_check(self.ctx(), "question", None)
        self.assertEqual(len(opened), 1)

    def test_deleting_a_user_removes_that_users_switches(self):
        victim = self.user("leaving@example.org")
        self.turn("user", victim["id"])
        self.turn("user", self.free_user["id"])
        db.delete_user_rows(victim["id"])
        self.assertEqual(owner_rows("SELECT scope_id FROM platform_switches"), [(self.free_user["id"],)])


class TheRaceForTheLastAllowance(SwitchBase):
    def test_a_switch_flipping_during_a_race_never_lets_more_than_the_allowance_through(self):
        db.update_plan("free", {"credits_per_day": 100}, "admin", "tighten for the race")
        stop = threading.Event()
        outcomes, errors = [], []

        def flipper():
            while not stop.is_set():
                self.turn("all_free")
                self.turn("all_free", on=False)

        def asker(i):
            try:
                outcomes.append(self.call_with_points(f"race-{i}"))
            except Exception as exc:  # noqa: BLE001 — anything but a refusal is a finding
                errors.append(repr(exc))

        flip = threading.Thread(target=flipper)
        flip.start()
        gate = threading.Barrier(8)

        def go(i):
            gate.wait(timeout=10)
            asker(i)

        askers = [threading.Thread(target=go, args=(i,)) for i in range(8)]
        [t.start() for t in askers]
        [t.join(timeout=60) for t in askers]
        stop.set()
        flip.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertLessEqual(outcomes.count(True), 1)
        spent = owner_rows("SELECT COALESCE(SUM(CASE state WHEN 'reserved' THEN reserved_credits WHEN 'settled' THEN charged_credits ELSE 0 END), 0) "
                           "FROM ledger_entries WHERE workspace_id = ? AND feature = 'question'", (self.free_user["id"],))[0][0]
        self.assertLessEqual(int(spent), 100)

    def call_with_points(self, request):
        try:
            with gateway.call(self.ctx(self.free_user, request), "question", points=100) as handle:
                handle.paid()
                handle.settle(charged_points=100)
            return True
        except gateway.Refused:
            return False


class TheQuestionEmbeddingIsStoppedByItsSwitchOnBothRoutes(__import__("tests.test_query_metering", fromlist=["Metering"]).Metering):
    """Pen-test finding F1, question path: the question's own embedding goes out inside answer(), so the check has to run there. The
    refusal raised inside answer() must reach the caller as the contract's body, not a 500, and the question must not be charged."""

    def setUp(self):
        super().setUp()
        from APP.ai import embedding_meter
        self.reached = []

        def answer_that_embeds(owner_id, payload, key=None, on_event=None):
            embedding_meter.starting()                  # what the embedding provider does just before its paid request
            self.reached.append("provider call made")
            embedding_meter.report(50, True)
            return self.fake_answer(owner_id, payload, key, on_event)

        self.service.answer.side_effect = answer_that_embeds
        db.switch_set("feature", "embedding", True, "drill", "admin@citelyapp.tech")

    def check(self, r, status_line=None):
        body = r.json() if status_line is None else status_line
        self.assertEqual(body["limit_key"], "policy")
        self.assertEqual(body["detail"], "This feature is paused for now.")
        self.assertEqual(self.reached, [], "the embedding request went out while its switch was on")
        self.assertEqual((self.reserved(), self.charged()), ([], 0))
        self.assertEqual({q["state"] for q in self.questions()}, {"released"})

    def test_query(self):
        r = self.ask()
        self.assertEqual(r.status_code, 429, r.text)
        self.check(r)

    def test_query_stream(self):
        r = self.ask("/query/stream")
        lines = [json.loads(x) for x in r.text.splitlines() if x]
        self.assertTrue(r.status_code == 429 or lines[-1]["type"] == "error", r.text)
        self.check(r, None if r.status_code == 429 else lines[-1])

    def test_switched_back_on_the_same_question_goes_through(self):
        db.switch_set("feature", "embedding", False, "drill over", "admin@citelyapp.tech")
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.reached, ["provider call made"])
