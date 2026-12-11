"""Epic 03, story 3.2, T3.2.4 (chat family, part 2): every question asked through /query and /query/stream is reserved, paid, measured
and settled through the gateway, and a refusal is the contract's body (docs/EPIC3-3.2-API.md).

The chat call itself is a fake that records real-looking usage into the request's meter, as the provider does; the ledger rows are
read back from PostgreSQL. A question reserves up to 250 points before it runs, is charged the measured answer and rewrite tokens
(repair is recorded, not charged; the user's own key and a cache hit cost nothing), and is billed to the workspace the request was
authorized in."""
import json
import threading
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from tests.test_rls import small_limits
from APP import db
from APP.accounts import allowance, usage
from APP.ai import credits, gateway, meter
from APP.main import _refusal_parts
from APP.rag.evidence import LIMITED_CONTEXT, UNVERIFIED_ANSWER
from APP.schemas import QueryResponse
from tests.test_admin import Base

LIMITS = {"enabled": True, "uploads": 3, "questions": 100, "period": "total", "daily_uploads": 100,
          "daily_questions": 100, "max_upload_mb": 10, "max_pages": 200}
COLUMNS = "state, feature, request_id, reserved_credits, charged_credits, input_tokens, output_tokens, measured, adjust_reason, paid_started_at"
TEAM = "ws-metering-team"


def answer(text="The price is 10 [1]"):
    return QueryResponse(request_id="r", answer=text, sources=[], model="m", collection_name="c")


class Metering(Base):
    def setUp(self):
        super().setUp()
        small_limits(self)
        usage.save_settings(LIMITS)                     # the old per-account counter stays on until the cut-over, but is not what these test
        self.member = self.user("member@example.org")
        self.doc = db.create_document(self.member["id"], "a.pdf")
        self.records = [("answer", 3100, 350, True)]    # what the fake chat provider reports for the next question
        self.text = "The price is 10 [1]"
        self.seen = []                                  # the ledger entry as the answer runs
        self.keys = []                                  # the BYO key service.answer was given
        self.service.answer.side_effect = self.fake_answer
        self.counter = 0

    # ---- the fake chat provider ----
    def fake_answer(self, owner_id, payload, key=None, on_event=None):
        if self.records:
            usage.paid()
        self.keys.append(key)
        self.seen.append([e for e in self.entries(self.workspace(owner_id), feature="question") if e["adjust_reason"] is None])
        current = meter.current()
        self.assertIsNotNone(current, "the route starts a meter in the thread that answers")
        if key:
            self.assertTrue(current.byo)
        for purpose, prompt, completion, measured in self.records:
            current.add(purpose, prompt, completion, measured)
        return answer(self.text)

    # ---- helpers ----
    def workspace(self, user_id):
        return user_id

    def entries(self, workspace, feature=None):
        sql = f"SELECT {COLUMNS} FROM ledger_entries WHERE workspace_id = ? ORDER BY created_at, request_id"
        with db._connect(owner=True) as conn:
            found = [dict(zip(COLUMNS.split(", "), r)) for r in conn.execute(sql, (workspace,)).fetchall()]
        return [r for r in found if feature is None or r["feature"] == feature]

    def questions(self, workspace=None):
        return [r for r in self.entries(workspace or self.member["id"], "question") if r["adjust_reason"] is None]

    def charged(self, workspace=None):
        with db._connect(owner=True) as conn:
            return int(conn.execute("SELECT CAST(COALESCE(SUM(charged_credits), 0) AS bigint) FROM ledger_entries WHERE workspace_id = ?",
                                    (workspace or self.member["id"],)).fetchone()[0])

    def body(self, **extra):
        self.counter += 1
        return {"document_id": self.doc, "question": "what is the price", "client_question_id": f"q-metering-{self.counter:08d}", **extra}

    def ask(self, path="/query", user=None, headers=None, body=None, **extra):
        return self.client.post(path, headers={**self.headers(user or self.member), **(headers or {})}, json=body or self.body(**extra))

    def spend(self, points, workspace=None, key="spent"):
        db.ledger_adjust(workspace or self.member["id"], feature="question", units=1, credits=points, reason="test spend", key=f"{key}:{points}:{self.counter}")
        self.counter += 1

    def reserved(self, workspace=None):
        return [r for r in self.entries(workspace or self.member["id"]) if r["state"] == "reserved"]


class TheQuestionIsMetered(Metering):
    def test_a_question_reserves_the_ceiling_before_it_runs_then_settles_at_the_measured_points(self):
        r = self.ask()
        self.assertEqual(r.status_code, 200)
        before = self.seen[0]
        self.assertEqual([(e["state"], e["reserved_credits"]) for e in before], [("reserved", credits.CEILING)])
        self.assertIsNotNone(before[0]["paid_started_at"], "paid() is called just before the answer")
        (done,) = self.questions()
        self.assertEqual(done["state"], "settled")
        self.assertEqual((done["input_tokens"], done["output_tokens"], done["measured"]), (3100, 350, True))
        self.assertEqual(done["charged_credits"], credits.question_points(3100, 350))
        self.assertEqual(done["charged_credits"], 87)

    def test_a_rewrite_is_charged_with_the_answer_under_the_billing_identity(self):
        self.records = [("rewrite", 1200, 40, True), ("answer", 3000, 300, True)]
        body = self.body()
        self.assertEqual(self.ask(body=body).status_code, 200)
        (done,) = self.questions()
        self.assertTrue(done["request_id"].startswith("question:"))
        self.assertNotEqual(done["request_id"], body["client_question_id"])
        self.assertEqual((done["input_tokens"], done["output_tokens"]), (4200, 340))
        self.assertEqual(done["charged_credits"], credits.question_points(4200, 340))

    def test_without_a_client_id_the_question_is_billed_under_a_server_made_id(self):
        body = {k: v for k, v in self.body().items() if k != "client_question_id"}
        self.assertEqual(self.ask(body=body).status_code, 200)
        self.assertEqual(self.ask(body=body).status_code, 200)
        self.assertEqual(len(self.questions()), 2)

    def test_the_stream_route_meters_the_same_way(self):
        r = self.ask("/query/stream")
        lines = [json.loads(line) for line in r.text.splitlines() if line]
        self.assertEqual([e["type"] for e in lines], ["started", "done"])     # the stream opens with its keep-alive line
        (done,) = self.questions()
        self.assertEqual((done["state"], done["charged_credits"], done["measured"]), ("settled", 87, True))
        self.assertEqual(self.reserved(), [])

    def test_a_cache_hit_costs_nothing(self):
        self.records = []                                # nothing asked the model: the answer came from the cache
        self.assertEqual(self.ask().status_code, 200)
        (done,) = self.questions()
        self.assertEqual((done["state"], done["charged_credits"], done["input_tokens"], done["output_tokens"], done["measured"]),
                         ("settled", 0, 0, 0, False))

    def test_a_question_with_the_users_own_key_costs_no_points_but_its_tokens_are_recorded(self):
        r = self.ask(headers={"X-OpenAI-Api-Key": "sk-test-not-a-real-key"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.keys, ["sk-test-not-a-real-key"])
        (done,) = self.questions()
        self.assertEqual((done["charged_credits"], done["input_tokens"], done["output_tokens"], done["measured"]), (0, 3100, 350, True))

    def test_a_repair_is_recorded_in_the_tokens_but_not_charged(self):
        self.records = [("answer", 3100, 350, True), ("repair", 2000, 300, True)]
        self.assertEqual(self.ask().status_code, 200)
        (done,) = self.questions()
        self.assertEqual((done["input_tokens"], done["output_tokens"], done["measured"]), (5100, 650, True))
        self.assertEqual(done["charged_credits"], credits.question_points(3100, 350))

    def test_a_call_whose_usage_was_estimated_makes_the_entry_unmeasured_but_still_charged(self):
        self.records = [("answer", 3100, 350, False)]
        self.assertEqual(self.ask().status_code, 200)
        (done,) = self.questions()
        self.assertEqual((done["measured"], done["charged_credits"]), (False, 87))

    def test_a_failed_answer_after_the_provider_was_called_is_charged_only_what_was_measured(self):
        def fail(owner_id, payload, key=None, on_event=None):
            usage.paid()
            meter.current().add("answer", 3100, 350, True)
            raise RuntimeError("the answer broke after the provider answered")
        self.service.answer.side_effect = fail
        self.assertEqual(self.ask().status_code, 422)
        (done,) = self.questions()
        self.assertEqual((done["state"], done["charged_credits"], done["input_tokens"], done["output_tokens"]), ("settled", 87, 3100, 350))
        self.assertEqual(self.reserved(), [])

    def test_a_failure_before_any_model_call_costs_nothing(self):
        self.service.answer.side_effect = RuntimeError("no model was reached")
        self.assertEqual(self.ask().status_code, 422)
        (done,) = self.questions()
        self.assertEqual((done["state"], done["charged_credits"], done["measured"]), ("released", 0, False))

    def test_a_failed_answer_can_be_asked_again_with_the_same_id_and_the_retry_is_billed_as_its_own_attempt(self):
        body = self.body()
        self.service.answer.side_effect = RuntimeError("model unavailable")
        self.assertEqual(self.ask(body=body).status_code, 422)
        self.service.answer.side_effect = self.fake_answer
        self.assertEqual(self.ask(body=body).status_code, 200)
        self.assertEqual([(e["state"], e["charged_credits"]) for e in self.questions()], [("released", 0), ("settled", 87)])


class TheReplayIsNotBilledAgain(Metering):
    def test_a_replayed_client_question_id_returns_the_kept_answer_and_adds_no_ledger_entry(self):
        body = self.body()
        first = self.ask(body=body)
        second = self.ask(body=body)
        third = self.ask("/query/stream", body=body)
        self.assertEqual((first.status_code, second.status_code, third.status_code), (200, 200, 200))
        self.assertEqual(second.json()["answer"], first.json()["answer"])
        self.assertEqual(len(self.questions()), 1)
        self.assertEqual(self.service.answer.call_count, 1)
        self.assertEqual(self.charged(), 87)

    def test_two_parallel_questions_with_one_id_give_one_ledger_entry(self):
        started, release = threading.Event(), threading.Event()
        body = self.body()

        def slow(owner_id, payload, key=None, on_event=None):
            meter.current().add("answer", 3100, 350, True)
            started.set()
            self.assertTrue(release.wait(10))
            return answer()
        self.service.answer.side_effect = slow
        first = []
        t = threading.Thread(target=lambda: first.append(self.ask(body=body)))
        t.start()
        self.assertTrue(started.wait(10))
        second = self.ask(body=body)                     # the first is still being answered
        release.set()
        t.join(10)
        self.assertEqual((first[0].status_code, second.status_code), (200, 409))
        self.assertEqual(len(self.questions()), 1)
        self.assertEqual(self.service.answer.call_count, 1)
        self.assertEqual(self.charged(), 87)


class TheAllowanceRefuses(Metering):
    def test_frees_fifth_average_question_of_the_day_is_refused_with_the_contract_body_and_nothing_stays_reserved(self):
        self.records = [("answer", credits.W_REF, 0, True)]                 # an average question: exactly 100 points
        for _ in range(4):
            self.assertEqual(self.ask().status_code, 200)
        body = self.body()
        r = self.ask(body=body)
        self.assertEqual(r.status_code, 429)
        reset = db.credit_block(self.member["id"], datetime.now(timezone.utc)) + allowance.FIVE_HOUR_PERIOD    # five hours after the first
        self.assertEqual(r.headers["X-Citely-Limit"], "credits_per_5_hours")
        self.assertEqual(int(r.headers["Retry-After"]), r.json()["retry_after_seconds"])
        self.assertGreater(int(r.headers["Retry-After"]), 0)
        self.assertEqual(set(r.json()), {"detail", "limit_key", "retry_after_seconds", "resets_at", "plan"})
        self.assertEqual((r.json()["limit_key"], r.json()["plan"]), ("credits_per_5_hours", "free"))
        self.assertEqual(r.json()["resets_at"], reset.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertIn("your 5-hour question limit", r.json()["detail"])
        self.assertEqual(self.reserved(), [])
        self.assertEqual((len(self.questions()), self.service.answer.call_count, self.charged()), (4, 4, 400))
        again = self.ask(body=body)                                          # the claim was freed: the same refusal, not "busy"
        self.assertEqual((again.status_code, again.json()["limit_key"]), (429, "credits_per_5_hours"))
        self.assertEqual(usage.snapshot(self.member)["questions"]["used"], 4, "the old counter's use was given back too")

    def test_the_week_window_refuses_with_its_own_key_and_reset(self):
        earlier = datetime.fromtimestamp(allowance.windows()["day_start"].timestamp() - 86400, tz=timezone.utc)
        if earlier < allowance.windows()["week_start"]:
            self.skipTest("today is the first day of the week: no earlier day to spend on")
        db.ledger_adjust(self.member["id"], feature="question", units=1, credits=800, reason="test spend", key="week-spend", now=earlier)
        r = self.ask()
        self.assertEqual(r.status_code, 429)
        self.assertEqual((r.json()["limit_key"], r.headers["X-Citely-Limit"]), ("credits_per_week", "credits_per_week"))
        self.assertEqual(r.json()["resets_at"], allowance.windows()["week_reset"].strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_the_shrink_rule_lets_a_question_through_with_sixty_points_left_and_charges_at_most_sixty(self):
        self.spend(340)
        self.records = [("answer", 10**6, 10**6, True)]                      # would cost the ceiling, 250
        r = self.ask()
        self.assertEqual(r.status_code, 200)
        self.assertEqual([e["reserved_credits"] for e in self.seen[0]], [60])
        done = [q for q in self.questions() if q["state"] == "settled" and q["input_tokens"]]
        self.assertEqual(len(done), 1)
        self.assertEqual((done[0]["reserved_credits"], done[0]["charged_credits"]), (60, 60))
        self.assertEqual(self.charged(), 400)

    def test_a_final_answer_cannot_charge_more_than_the_remaining_points(self):
        self.spend(380)
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(self.questions()[0]["charged_credits"], 20)
        self.assertEqual(self.ask().status_code, 429)
        self.assertEqual(self.service.answer.call_count, 1)

    def test_the_stream_route_refuses_with_an_http_429_before_streaming(self):
        self.spend(400)
        r = self.ask("/query/stream")
        self.assertEqual(r.status_code, 429)
        self.assertTrue(r.headers["content-type"].startswith("application/json"))
        self.assertEqual(r.headers["X-Citely-Limit"], "credits_per_5_hours")
        self.assertEqual(set(r.json()), {"detail", "limit_key", "retry_after_seconds", "resets_at", "plan"})
        self.assertEqual((self.service.answer.call_count, self.reserved()), (0, []))

    def test_a_refused_paid_call_is_a_409_on_query_and_one_error_line_on_the_stream_and_the_reservation_is_released(self):
        with patch.object(gateway.Call, "paid", side_effect=gateway.Refused("in_progress", "another attempt is paying")):
            r = self.ask()
            s = self.ask("/query/stream")
        self.assertEqual((r.status_code, r.json()["limit_key"], r.headers["X-Citely-Limit"]), (409, "in_progress", "in_progress"))
        started, line = [json.loads(x) for x in s.text.splitlines() if x]
        self.assertEqual(started, {"type": "started", "stoppable": False})     # the keep-alive line, then the one error line
        self.assertEqual((line["type"], line["status"], line["limit_key"]), ("error", 409, "in_progress"))
        self.assertEqual(set(line), {"type", "status", "detail", "limit_key", "retry_after_seconds", "resets_at"})
        self.assertEqual((len(self.seen), self.reserved(), self.charged()), (0, [], 0))
        self.assertEqual({q["state"] for q in self.questions()}, {"released"})


class TheRefusalMapping(Metering):
    def parts(self, key, wait=0):
        return _refusal_parts(gateway.Refused(key, "x", retry_after_seconds=wait), self.member["id"])

    def test_each_key_has_its_status(self):
        for key, status in (("credits_per_day", 429), ("credits_per_week", 429), ("questions_per_hour", 429), ("in_progress", 409),
                            ("workspace_suspended", 403), ("workspace_closed", 403)):
            with self.subTest(key=key):
                self.assertEqual(self.parts(key, 5)[0], status)

    def test_retry_after_is_sent_only_when_a_wait_helps_and_the_limit_header_always(self):
        _, body, headers = self.parts("workspace_closed", 0)
        self.assertEqual(headers, {"X-Citely-Limit": "workspace_closed"})
        self.assertEqual((body["retry_after_seconds"], body["resets_at"], body["limit_key"]), (0, None, "workspace_closed"))
        _, body, headers = self.parts("credits_per_day", 90)
        self.assertEqual(headers, {"X-Citely-Limit": "credits_per_day", "Retry-After": "90"})
        self.assertIsNotNone(body["resets_at"])


class TheLedgerIsGivenBack(Metering):
    def test_an_unanswered_question_is_refunded_once_in_the_ledger(self):
        self.text = LIMITED_CONTEXT
        body = self.body()
        self.assertEqual(self.ask(body=body).status_code, 200)
        self.assertEqual(self.charged(), 0, "charged 87, given back -87")
        [question] = self.questions()
        refunds = [e for e in self.entries(self.member["id"]) if e["request_id"] == "refund:" + question["request_id"]]
        self.assertEqual([(e["charged_credits"], e["adjust_reason"]) for e in refunds], [(-87, "unanswered")])
        self.assertEqual(self.ask(body=body).status_code, 200)               # the kept answer: no second refund
        self.assertEqual(len([e for e in self.entries(self.member["id"]) if e["adjust_reason"] == "unanswered"]), 1)
        self.assertEqual(self.charged(), 0)

    def test_an_unverified_answer_is_refunded_with_its_own_reason(self):
        self.text = UNVERIFIED_ANSWER
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual([e["adjust_reason"] for e in self.entries(self.member["id"]) if e["adjust_reason"]], ["unverified"])
        self.assertEqual(self.charged(), 0)

    def test_the_refund_is_capped_per_day_like_the_old_counter(self):
        self.text = LIMITED_CONTEXT
        self.records = [("answer", 1000, 100, True)]                          # 40 points each: the day never fills
        for _ in range(allowance.MAX_UNANSWERED_REFUNDS + 1):
            self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(len([e for e in self.entries(self.member["id"]) if e["adjust_reason"] == "unanswered"]), allowance.MAX_UNANSWERED_REFUNDS)
        self.assertEqual(self.charged(), 40, "the sixth unanswered question stays charged")

    def test_an_answered_question_is_not_refunded(self):
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual([e for e in self.entries(self.member["id"]) if e["adjust_reason"]], [])


class TheBilledWorkspaceIsTheAuthorizedOne(Metering):
    def setUp(self):
        super().setUp()
        self.frank = self.user("frank@example.org")
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO workspaces (id, kind, name, state, created_at) VALUES (?, 'team', ?, 'active', 'now')", (TEAM, TEAM))
            # The workspace trigger already gave it a Free row (T3.2.1): move it to Team.
            conn.execute("UPDATE workspace_plans SET plan_id = 'team', changed_by = 'test' WHERE workspace_id = ?", (TEAM,))
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'member', 'active')", (TEAM, self.frank["id"]))
        with db.as_tenant(TEAM, self.frank["id"]):
            self.team_doc = db.create_document(self.frank["id"], "team.docx", pages=1, tenant_id=TEAM)

    def test_a_team_workspaces_question_is_billed_to_the_team_not_the_askers_personal_workspace(self):
        r = self.ask(user=self.frank, headers={"X-Citely-Workspace": TEAM}, document_id=self.team_doc)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([(q["state"], q["charged_credits"]) for q in self.questions(TEAM)], [("settled", 87)])
        self.assertEqual(self.entries(self.frank["id"]), [])
        stream = self.ask("/query/stream", user=self.frank, headers={"X-Citely-Workspace": TEAM}, document_id=self.team_doc)
        self.assertEqual(json.loads(stream.text.splitlines()[-1])["type"], "done")
        self.assertEqual(len(self.questions(TEAM)), 2)
        self.assertEqual(self.entries(self.frank["id"]), [])

    def test_the_refusal_names_the_team_plan(self):
        self.spend(2000, workspace=TEAM)
        r = self.ask(user=self.frank, headers={"X-Citely-Workspace": TEAM}, document_id=self.team_doc)
        self.assertEqual((r.status_code, r.json()["plan"], r.json()["limit_key"]), (429, "team", "credits_per_5_hours"))

    def test_a_workspace_the_user_is_not_in_is_refused_before_anything_is_billed(self):
        r = self.ask(user=self.member, headers={"X-Citely-Workspace": TEAM})
        self.assertEqual(r.status_code, 404)
        self.assertEqual((self.entries(TEAM), self.entries(self.member["id"]), self.service.answer.call_count), ([], [], 0))

    def test_a_personal_question_is_billed_to_the_personal_workspace_even_when_the_user_is_also_in_a_team(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO memberships (workspace_id, user_id, role, state) VALUES (?, ?, 'member', 'active')", (TEAM, self.member["id"]))
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual((len(self.questions()), self.entries(TEAM)), (1, []))


class TheWaitInWords(unittest.TestCase):
    """2026-12-01: a refusal's words carry the exact wait, never a clock time in the server's zone (the app shows the reader's own)."""
    def test_minutes_round_up_and_units_are_named(self):
        from datetime import timedelta
        from APP.main import _wait_words
        for left, words in ((timedelta(seconds=1), "in 1 min"), (timedelta(minutes=59, seconds=1), "in 1 h"),
                            (timedelta(hours=2, minutes=14), "in 2 h 14 min"), (timedelta(days=1, minutes=5), "in 1 day 5 min"),
                            (timedelta(days=2, hours=6, minutes=30), "in 2 days 6 h 30 min")):
            with self.subTest(left=left):
                self.assertEqual(_wait_words(left), words)
