"""Story 3.3, T3.3.1, T3.3.3, T3.3.4 over HTTP: GET /admin/safety, PUT /admin/safety/switch, PUT /admin/safety/key, the key list, the audit
filter on GET /admin/events, and the audit of every admin action that changes state (actor and reason, in the same transaction).

Real sign-in tokens and the real PostgreSQL schema (tests/test_admin.py Base). The shapes asserted here are the contract the admin
console is built against (docs/EPIC3-3.3-DESIGN.md section 6)."""
import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from APP import admin as admin_module, db
from APP.accounts import allowance
from APP.main import app
from APP.ops import keys
from tests.safety_helpers import SafetyBase, owner_rows

REASON = "drill: suspected leak"
SWITCH_KEYS = {"scope_kind", "scope_id", "label", "reason", "changed_by", "changed_at"}
KEY_KEYS = {"name", "label", "rotated_on", "age_days", "overdue"}
BUDGET_KEYS = {"configured", "state", "since", "warning_percent", "pause_percent", "day_percent", "month_percent"}


def today():
    return datetime.now(timezone.utc).astimezone(allowance.zone()).date()


class AdminSafetyBase(SafetyBase):
    def get(self):
        return self.client.get("/admin/safety", headers=self.admin_headers)

    def switch(self, body, headers=None):
        return self.client.put("/admin/safety/switch", headers=headers or self.admin_headers, json=body)

    def key(self, body, headers=None):
        return self.client.put("/admin/safety/key", headers=headers or self.admin_headers, json=body)

    def on(self, kind="all_free", scope_id=None, **extra):
        body = {"scope_kind": kind, "on": True, "reason": REASON, **extra}
        if scope_id is not None:
            body["scope_id"] = scope_id
        return self.switch(body)

    def events_of(self, type):
        return [json.loads(d) for (d,) in owner_rows("SELECT detail FROM events WHERE type = ? ORDER BY id", (type,))]


class TheSafetyPage(AdminSafetyBase):
    def test_the_shape_is_the_contract(self):
        r = self.get()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(set(body), {"budget", "switches", "keys", "features", "plans"})
        self.assertEqual(set(body["budget"]), BUDGET_KEYS)
        self.assertEqual(body["budget"]["state"], "open")
        self.assertIs(body["budget"]["configured"], True)
        self.assertIsNone(body["budget"]["since"])
        self.assertEqual((body["budget"]["warning_percent"], body["budget"]["pause_percent"]), (80, 95))
        self.assertEqual(body["switches"], [])
        self.assertEqual({k["name"] for k in body["keys"]}, set(keys.NAMES))
        for entry in body["keys"]:
            self.assertEqual(set(entry), KEY_KEYS)
            self.assertEqual((entry["rotated_on"], entry["age_days"], entry["overdue"]), (None, None, True))
            self.assertTrue(entry["label"])
        self.assertEqual([f["id"] for f in body["features"]], ["question", "upload", "ocr", "ocr_image", "embedding", "categorize", "diagram", "rewrite", "repair"])
        self.assertTrue(all(set(f) == {"id", "label"} and f["label"] for f in body["features"]))
        self.assertEqual({p["id"] for p in body["plans"]}, {"free", "plus", "team", "internal"})
        self.assertTrue(all(set(p) == {"id", "label"} for p in body["plans"]))

    def test_percentages_show_the_live_spend(self):
        self.spend(100_000)
        budget = self.get().json()["budget"]
        self.assertEqual(budget["day_percent"], 50.0)
        self.assertGreaterEqual(budget["month_percent"], 2.5)

    def test_no_pilot_configured_says_so(self):
        with patch.dict("os.environ", {"CITELY_AZURE_PILOT_START": "", "CITELY_AZURE_PILOT_INR_PER_USD": "", "CITELY_AZURE_RATE_PROFILE": "",
                                       "CITELY_AZURE_DAILY_BUDGET_INR": "", "CITELY_AZURE_MONTHLY_BUDGET_INR": ""}):
            budget = self.get().json()["budget"]
        self.assertEqual((budget["configured"], budget["state"], budget["day_percent"], budget["month_percent"]), (False, "open", 0, 0))

    def test_a_switch_that_is_on_is_listed_with_a_readable_label(self):
        self.on("all_free")
        self.on("plan", "plus")
        self.on("feature", "upload")
        self.switch({"scope_kind": "user", "email": self.free_user["email"], "on": True, "reason": REASON})
        listed = {(s["scope_kind"], s["scope_id"]): s for s in self.get().json()["switches"]}
        self.assertEqual(set(listed), {("all_free", ""), ("plan", "plus"), ("feature", "upload"), ("user", self.free_user["id"])})
        for entry in listed.values():
            self.assertEqual(set(entry), SWITCH_KEYS)
            self.assertEqual((entry["reason"], entry["changed_by"]), (REASON, self.admin_user["email"]))
            datetime.fromisoformat(entry["changed_at"])
        self.assertEqual(listed[("all_free", "")]["label"], "All free usage")
        self.assertEqual(listed[("plan", "plus")]["label"], "Plus")
        self.assertEqual(listed[("feature", "upload")]["label"], "Uploads")
        self.assertEqual(listed[("user", self.free_user["id"])]["label"], self.free_user["email"])


class TheSwitchRoute(AdminSafetyBase):
    def test_turning_on_answers_with_the_page_and_off_removes_it(self):
        r = self.on("all_free")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([s["scope_kind"] for s in r.json()["switches"]], ["all_free"])
        off = self.switch({"scope_kind": "all_free", "on": False, "reason": "all clear"})
        self.assertEqual(off.json()["switches"], [])
        self.assertEqual([e["on"] for e in self.events_of("switch.changed")], [True, False])

    def test_the_same_state_again_changes_nothing_and_writes_no_event(self):
        self.on("all_free")
        self.assertEqual(self.on("all_free").status_code, 200)
        self.assertEqual(len(self.events_of("switch.changed")), 1)

    def test_a_retry_with_the_same_operation_id_changes_nothing(self):
        op = str(uuid.uuid4())
        self.on("feature", "ocr", operation_id=op)
        self.switch({"scope_kind": "feature", "scope_id": "ocr", "on": False, "reason": "undo"})
        self.on("feature", "ocr", operation_id=op)
        self.assertEqual(self.get().json()["switches"], [])
        self.assertEqual(len(self.events_of("switch.changed")), 2)

    def test_a_user_can_be_named_by_email_or_id_and_an_unknown_one_is_404(self):
        by_email = self.switch({"scope_kind": "user", "email": self.free_user["email"].upper(), "on": True, "reason": REASON})
        self.assertEqual(by_email.status_code, 200)
        self.assertEqual(self.on("user", self.free_user["id"]).status_code, 200)
        self.assertEqual(len(self.events_of("switch.changed")), 1)
        for body in ({"scope_kind": "user", "email": "nobody@example.org"}, {"scope_kind": "user", "scope_id": "no-such-id"},
                     {"scope_kind": "plan", "scope_id": "gold"}, {"scope_kind": "feature", "scope_id": "teleport"},
                     {"scope_kind": "feature", "scope_id": "../../etc/passwd"}, {"scope_kind": "user", "scope_id": "..%2f..%2fadmin"}):
            with self.subTest(body=body):
                self.assertEqual(self.switch({**body, "on": True, "reason": REASON}).status_code, 404)

    def test_odd_input_is_refused_and_writes_nothing(self):
        good = {"scope_kind": "all_free", "on": True, "reason": REASON}
        bad = [{**good, "scope_kind": "galaxy"}, {**good, "scope_kind": None}, {**good, "scope_kind": ["all_free"]}, {**good, "on": "true"},
               {**good, "on": 1}, {**good, "on": None}, {**good, "reason": "ab"}, {**good, "reason": "x" * 301}, {**good, "reason": 12345},
               {**good, "reason": "nul\u0000byte"}, {**good, "reason": ["a", "b", "c"]}, {**good, "scope_id": 5}, {**good, "scope_id": "x" * 500},
               {**good, "email": 5}, {**good, "operation_id": "not-a-uuid"}, {**good, "operation_id": "1; DROP TABLE events"},
               {**good, "extra": "field"}, {"scope_kind": "all_free"}, {"scope_kind": "all_free", "scope_id": "x", "on": True, "reason": REASON}]
        for body in bad:
            with self.subTest(body=body):
                r = self.switch(body)
                self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])
        self.assertEqual(self.events_of("switch.changed"), [])

    def test_a_huge_reason_is_refused_not_stored(self):
        r = self.switch({"scope_kind": "all_free", "on": True, "reason": "x" * 2_000_000})
        self.assertIn(r.status_code, (413, 422))
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])

    def test_unicode_and_sql_looking_text_is_inert_and_comes_back_as_text(self):
        reason = "'); DROP TABLE platform_switches;-- <img src=x onerror=alert(1)> ‮ é中\U0001f600"
        self.assertEqual(self.on("all_free", reason=reason).status_code, 200)
        self.assertEqual(self.get().json()["switches"][0]["reason"], reason)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(1,)])

    def test_a_switch_really_blocks_the_next_question_over_http(self):
        doc = db.create_document(self.free_user["id"], "a.pdf", pages=1)
        self.on("feature", "question")
        r = self.client.post("/query", headers=self.headers(self.free_user), json={"document_id": doc, "question": "What is this?"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["detail"], "This feature is paused for now.")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ledger_entries WHERE workspace_id = ? AND feature = 'question'", (self.free_user["id"],)), [(0,)])


class TheKeyRoute(AdminSafetyBase):
    NAME = "AZURE_OPENAI_API_KEY"

    def test_recording_a_rotation_updates_the_list_and_writes_one_event(self):
        r = self.key({"name": self.NAME, "rotated_on": today().isoformat(), "reason": REASON})
        self.assertEqual(r.status_code, 200)
        entry = next(k for k in r.json()["keys"] if k["name"] == self.NAME)
        self.assertEqual((entry["rotated_on"], entry["age_days"], entry["overdue"]), (today().isoformat(), 0, False))
        [event] = self.events_of("key.rotated")
        self.assertEqual({k: event[k] for k in ("name", "to", "reason", "by")},
                         {"name": self.NAME, "to": today().isoformat(), "reason": REASON, "by": self.admin_user["email"]})
        self.assertIsNone(event["from"])

    def test_a_key_older_than_ninety_days_is_overdue_and_ninety_is_not(self):
        for age, overdue in ((90, False), (91, True), (400, True), (0, False)):
            with self.subTest(age=age):
                r = self.key({"name": self.NAME, "rotated_on": (today() - timedelta(days=age)).isoformat(), "reason": REASON})
                entry = next(k for k in r.json()["keys"] if k["name"] == self.NAME)
                self.assertEqual((entry["age_days"], entry["overdue"]), (age, overdue))

    def test_the_same_date_again_writes_no_second_event(self):
        body = {"name": self.NAME, "rotated_on": today().isoformat(), "reason": REASON}
        self.key(body)
        self.key(body)
        self.assertEqual(len(self.events_of("key.rotated")), 1)

    def test_a_retry_with_the_same_operation_id_changes_nothing(self):
        op = str(uuid.uuid4())
        first = {"name": self.NAME, "rotated_on": (today() - timedelta(days=5)).isoformat(), "reason": REASON, "operation_id": op}
        self.key(first)
        self.key({"name": self.NAME, "rotated_on": today().isoformat(), "reason": REASON})
        self.key(first)
        self.assertEqual(next(k for k in self.get().json()["keys"] if k["name"] == self.NAME)["rotated_on"], today().isoformat())
        self.assertEqual(len(self.events_of("key.rotated")), 2)

    def test_odd_input_is_refused_and_writes_nothing(self):
        good = {"name": self.NAME, "rotated_on": today().isoformat(), "reason": REASON}
        future = (today() + timedelta(days=1)).isoformat()
        bad = [{**good, "rotated_on": future}, {**good, "rotated_on": "2999-01-01"}, {**good, "rotated_on": "yesterday"},
               {**good, "rotated_on": "2026-13-45"}, {**good, "rotated_on": "2026-11-21T10:00:00"}, {**good, "rotated_on": 20261121},
               {**good, "rotated_on": None}, {**good, "reason": "ab"}, {**good, "reason": "x" * 301}, {**good, "reason": "a\u0000b c"},
               {**good, "name": None}, {**good, "name": 5}, {**good, "extra": 1}, {"name": self.NAME}]
        for body in bad:
            with self.subTest(body=body):
                self.assertEqual(self.key(body).status_code, 422)
        for name in ("NOT_A_KEY", "../../etc/passwd", "azure_openai_api_key", self.NAME + " ", "' OR 1=1 --", ""):
            with self.subTest(name=name):
                self.assertEqual(self.key({**good, "name": name}).status_code, 404 if name else 422)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM key_rotations"), [(0,)])
        self.assertEqual(self.events_of("key.rotated"), [])

    def test_a_failing_event_rolls_the_record_back(self):
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("disk")), self.assertRaises(RuntimeError):
            keys.record(self.NAME, today(), REASON, "admin@citelyapp.tech")
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM key_rotations"), [(0,)])

    def test_the_fixed_list_names_the_provider_keys_actually_used_and_never_a_value(self):
        for name in ("AZURE_OPENAI_API_KEY", "AZURE_DOC_INTEL_KEY", "CLOUDFLARE_API_TOKEN", "ACS_PRIMARY_CONNECTION_STRING",
                     "GOOGLE_CLIENT_SECRET", "JWT_SECRET_KEY"):
            self.assertIn(name, keys.NAMES)
        self.assertEqual(len(keys.NAMES), len(set(keys.NAMES)))
        self.assertEqual(set(keys.NAMES), set(keys.LABELS))


class KeyLeakDrill(AdminSafetyBase):
    """A key is leaked: the owner rotates it on the provider, records the rotation here. Nothing secret appears anywhere."""
    CANARY = "canary-secret-7f3a9c1e-DO-NOT-LEAK"

    def test_the_drill(self):
        names = ("AZURE_OPENAI_API_KEY", "CLOUDFLARE_API_TOKEN", "GOOGLE_CLIENT_SECRET", "ACS_PRIMARY_CONNECTION_STRING")      # not the session secret: it would sign this test out
        env = {n: self.CANARY for n in names}
        with patch.dict("os.environ", env), self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger().debug("capture on")
            before = self.get().json()
            leaked = next(k for k in before["keys"] if k["name"] == "AZURE_OPENAI_API_KEY")
            self.assertTrue(leaked["overdue"])                                       # never recorded: flagged
            answers = [self.get().text]
            r = self.key({"name": "AZURE_OPENAI_API_KEY", "rotated_on": today().isoformat(), "reason": "leaked in a screenshot, rotated"})
            answers.append(r.text)
            answers.append(self.client.get("/admin/events?group=audit", headers=self.admin_headers).text)
            answers.append(self.key({"name": "NOT_A_KEY", "rotated_on": today().isoformat(), "reason": REASON}).text)
            answers.append(self.key({"name": "AZURE_OPENAI_API_KEY", "rotated_on": "2999-01-01", "reason": REASON}).text)
            answers.append(self.switch({"scope_kind": "feature", "scope_id": self.CANARY, "on": True, "reason": REASON}).text)
        after = next(k for k in r.json()["keys"] if k["name"] == "AZURE_OPENAI_API_KEY")
        self.assertEqual((after["overdue"], after["age_days"]), (False, 0))
        self.assertEqual(len(self.events_of("key.rotated")), 1)
        evidence = "".join(answers) + "".join(rec.getMessage() for rec in logs.records)
        evidence += json.dumps(owner_rows("SELECT * FROM events")) + json.dumps(owner_rows("SELECT * FROM key_rotations"), default=str)
        self.assertNotIn(self.CANARY, evidence.replace('"scope_id": "' + self.CANARY, ""), "a secret value reached a response, a log or a row")

    def test_the_page_never_reads_a_key_value(self):
        source = open(keys.__file__).read()
        for forbidden in ("os.getenv", "os.environ", "environ["):
            self.assertNotIn(forbidden, source)


class OnlyTheAdminAndOnlyFromTheConsole(AdminSafetyBase):
    def routes(self):
        return [("get", "/admin/safety", None),
                ("put", "/admin/safety/switch", {"scope_kind": "all_free", "on": True, "reason": REASON}),
                ("put", "/admin/safety/key", {"name": "JWT_SECRET_KEY", "rotated_on": today().isoformat(), "reason": REASON})]

    def send(self, headers, method, path, body):
        return getattr(self.client, method)(path, headers=headers, **({"json": body} if body is not None else {}))

    def test_anonymous_is_401_and_a_member_or_a_same_domain_address_is_403_and_nothing_changes(self):
        member = self.user("member@example.org")
        lookalike = self.user("someone@citelyapp.tech")
        for method, path, body in self.routes():
            with self.subTest(path=path):
                self.assertEqual(self.send({}, method, path, body).status_code, 401)
                self.assertEqual(self.send(self.headers(member), method, path, body).status_code, 403)
                self.assertEqual(self.send(self.headers(lookalike), method, path, body).status_code, 403)
                self.assertEqual(self.send({"Authorization": "Bearer not-a-token"}, method, path, body).status_code, 401)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM key_rotations"), [(0,)])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM events WHERE type IN ('switch.changed', 'key.rotated')"), [(0,)])

    def test_the_workspace_cookie_does_not_open_the_console(self):
        from APP import auth
        token = auth.create_access_token(self.admin_user["id"], self.admin_user["token_version"])
        r = self.client.put("/admin/safety/switch", headers={"Cookie": f"citely_session={token}", "Origin": "http://localhost:3000"},
                            json=self.routes()[1][2])
        self.assertEqual(r.status_code, 401)

    def test_a_cross_site_change_by_the_consoles_own_cookie_is_refused(self):
        from APP import auth
        token = auth.create_access_token(self.admin_user["id"], self.admin_user["token_version"])
        for origin in ("https://hack.citelyapp.tech", "https://evil.example", "null"):
            for method, path, body in self.routes()[1:]:
                with self.subTest(origin=origin, path=path):
                    r = self.client.put(path, headers={"Cookie": f"citely_admin_session={token}", "Origin": origin}, json=body)
                    self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM platform_switches"), [(0,)])
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM key_rotations"), [(0,)])

    def test_a_change_from_the_allowed_origin_by_the_consoles_cookie_works(self):
        from APP import auth
        token = auth.create_access_token(self.admin_user["id"], self.admin_user["token_version"])
        r = self.client.put("/admin/safety/switch", headers={"Cookie": f"citely_admin_session={token}", "Origin": "http://localhost:3000"},
                            json=self.routes()[1][2])
        self.assertEqual(r.status_code, 200)


class TheAuditFilter(AdminSafetyBase):
    def test_the_audit_group_lists_exactly_the_audit_types_and_nothing_else(self):
        member = self.user("member@example.org")
        self.on("all_free")
        self.key({"name": "JWT_SECRET_KEY", "rotated_on": today().isoformat(), "reason": REASON})
        db.assign_plan(member["id"], "plus", "admin@citelyapp.tech", REASON)
        db.set_override(member["id"], "max_upload_mb", 12, "admin@citelyapp.tech", REASON)
        db.ledger_reset_allowance(member["id"], actor=self.admin_user["id"], reason=REASON, key="k1")
        self.client.post(f"/admin/users/{member['id']}/status", headers=self.admin_headers, json={"action": "suspend", "reason": REASON})
        db.budget_move("open", "warning", "2026-11-22/day", "test", alert_kind=None)
        db.record_event("auth.login", user_id=member["id"])
        db.record_event("admin.notified", detail={"kind": "x", "outcome": "sent"})
        db.record_event("plan.upgrade_feedback", user_id=member["id"], detail={"feedback": "hello"})
        db.record_event("server.start")
        items = self.client.get("/admin/events?group=audit&limit=500", headers=self.admin_headers).json()["items"]
        types = [i["type"] for i in items]
        for expected in ("switch.changed", "key.rotated", "plan.changed", "entitlement.override_set", "allowance.adjusted", "admin.suspend",
                         "budget.moved"):
            self.assertIn(expected, types)
        for excluded in ("auth.login", "admin.notified", "plan.upgrade_feedback", "server.start"):
            self.assertNotIn(excluded, types)

    def test_the_group_combines_with_the_other_filters_and_an_unknown_group_is_refused(self):
        self.on("all_free")
        self.key({"name": "JWT_SECRET_KEY", "rotated_on": today().isoformat(), "reason": REASON})
        only_keys = self.client.get("/admin/events?group=audit&type=key.", headers=self.admin_headers).json()["items"]
        self.assertEqual({i["type"] for i in only_keys}, {"key.rotated"})
        self.assertEqual(self.client.get("/admin/events?group=everything", headers=self.admin_headers).status_code, 422)
        self.assertEqual(self.client.get("/admin/events?group=audit", headers={}).status_code, 401)
        db.record_event("server.start")
        plain = self.client.get("/admin/events", headers=self.admin_headers).json()["items"]
        self.assertIn("server.start", [i["type"] for i in plain])             # without the group nothing is hidden


class EveryAdminActionThatChangesStateIsAudited(AdminSafetyBase):
    """One event, with the actor and the reason, in the SAME transaction as the change: when the event cannot be written the change
    does not happen (the request fails visibly), and a change that happened always has its event."""

    def setUp(self):
        super().setUp()
        self.member = self.user("member@acme-corp.example")
        with db._connect() as conn:
            conn.execute("UPDATE users SET password_hash = 'x' WHERE id = ?", (self.member["id"],))
        db.add_trusted_browser(self.member["id"], "hash1", "laptop", 30)
        self.doc = db.create_document(self.member["id"], "a.pdf", pages=1)
        with db._connect() as conn:
            conn.execute("UPDATE documents SET category_state = 'failed', category_attempts = 3 WHERE id = ?", (self.doc,))
        self.request = db.create_demo_request("Judge", "judge@example.org", None, None)
        self.sample = db.create_sample("Sample", "s.pdf", "PDF", 10, "abc", "/tmp/none/s.pdf")
        self.target = self.user("target@acme-corp.example")
        self.quiet = TestClient(app, raise_server_exceptions=False)       # a crash is a status here, so a swallowed failure is visible

    def actions(self):
        member = self.member["id"]
        return [
            ("admin.suspend", "post", f"/admin/users/{member}/status", {"action": "suspend", "reason": REASON}),
            ("admin.revoke_browsers", "post", f"/admin/users/{member}/revoke-browsers?reason=drill", None),
            ("admin.password_reset", "post", f"/admin/users/{member}/password-reset?reason=drill", None),
            ("allowance.adjusted", "post", f"/admin/users/{member}/reset-usage", {"reason": REASON}),
            ("allowance.adjusted", "post", "/admin/limits/reset-today", {"reason": REASON}),
            ("admin.categorize_retry", "post", "/admin/categorization/retry", {"document_ids": [self.doc]}),
            ("admin.approve_request", "post", f"/admin/demo-requests/{self.request}/approve", None),
            ("admin.sample_renamed", "post", f"/admin/samples/{self.sample}/rename", {"name": "Renamed"}),
            ("admin.sample_deleted", "post", f"/admin/samples/{self.sample}/delete", None),
            ("plan.changed", "put", "/admin/plans/free", {"values": {"max_upload_mb": 11}, "reason": REASON}),
            ("plan.changed", "put", f"/admin/workspaces/{member}/plan", {"plan_id": "plus", "reason": REASON}),
            ("entitlement.override_set", "put", f"/admin/workspaces/{member}/overrides/max_upload_mb", {"value": 12, "reason": REASON}),
            ("entitlement.override_cleared", "delete", f"/admin/workspaces/{member}/overrides/max_upload_mb?reason=back+to+plan", None),
            ("admin.limits_changed", "put", "/admin/limits", {"enabled": True, "uploads": 3, "questions": 5, "period": "total", "daily_uploads": 1,
                                                              "daily_questions": 1, "max_upload_mb": 5, "max_pages": 10}),
            ("switch.changed", "put", "/admin/safety/switch", {"scope_kind": "all_free", "on": True, "reason": REASON}),
            ("key.rotated", "put", "/admin/safety/key", {"name": "JWT_SECRET_KEY", "rotated_on": today().isoformat(), "reason": REASON}),
            ("admin.delete", "post", f"/admin/users/{self.target['id']}/delete", {"confirm": "target@acme-corp.example"}),
        ]

    # Routes that write an event through activity.record and change nothing an owner decides: a probe, not a change.
    PROBES = {("POST", "/admin/notifications/test"): "admin.notification_test", ("POST", "/admin/notifications/test-alert"): "admin.alert_test",
              ("POST", "/admin/uptime/check"): "admin.uptime_check"}

    def test_the_sweep_covers_every_route_that_changes_state_so_a_new_route_must_be_added_here(self):
        """A route added to the admin router without an audit check (here, or in PROBES with its event named in its code) fails this."""
        import inspect
        covered = set()
        for _event, method, path, _body in self.actions() + [("admin.sample_added", "post", "/admin/samples", None)]:
            scope = {"type": "http", "path": path.split("?")[0], "method": method.upper()}
            hits = [r for r in admin_module.router.routes if r.matches(scope)[0].name == "FULL"]
            self.assertEqual(len(hits), 1, f"{method} {path} matches {len(hits)} admin routes")
            covered.add((method.upper(), hits[0].path))
        for route in admin_module.router.routes:
            for method in route.methods - {"GET", "HEAD", "OPTIONS"}:
                key = (method, route.path)
                if key in self.PROBES:
                    self.assertIn(self.PROBES[key], inspect.getsource(route.endpoint), f"{key} no longer records its event")
                else:
                    self.assertIn(key, covered, f"{key} changes state but is not in the audit sweep")

    def test_adding_a_sample_writes_one_event_naming_the_admin(self):
        before = len(owner_rows("SELECT id FROM events WHERE type = 'admin.sample_added'"))
        r = self.client.post("/admin/samples?reason=drill+five", headers=self.admin_headers, files={"file": ("s.pdf", b"%PDF-1.7 x")})
        self.assertEqual(r.status_code, 201, r.text)
        rows = owner_rows("SELECT user_id, detail FROM events WHERE type = 'admin.sample_added' ORDER BY id")
        self.assertEqual(len(rows) - before, 1)
        self.assertEqual((rows[-1][0], json.loads(rows[-1][1]).get("reason")), (self.admin_user["id"], "drill five"))

    def call(self, method, path, body):
        return getattr(self.client, method)(path, headers=self.admin_headers, **({"json": body} if body is not None else {}))

    def test_each_action_writes_one_event_naming_the_admin(self):
        with patch("APP.auth.email.send_password_reset_email"), patch("APP.categorize.backlog.ensure_running", return_value=True):
            for event_type, method, path, body in self.actions():
                with self.subTest(event=event_type, path=path):
                    before = owner_rows("SELECT COUNT(*) FROM events WHERE type = ?", (event_type,))[0][0]
                    r = self.call(method, path, body)
                    self.assertLess(r.status_code, 300, r.text)
                    rows = owner_rows("SELECT user_id, email, detail FROM events WHERE type = ? ORDER BY id", (event_type,))
                    self.assertEqual(len(rows) - before, 1, "exactly one event per action")
                    actor_id, actor_email, detail = rows[-1]
                    detail = json.loads(detail) if detail else {}
                    named = actor_id == self.admin_user["id"] or detail.get("by") == self.admin_user["email"]
                    self.assertTrue(named, f"the event does not name the admin: {rows[-1]}")
                    if isinstance(body, dict) and body.get("reason"):
                        self.assertEqual(detail.get("reason"), REASON, "the reason is not on the event")

    def test_a_reason_given_is_kept_on_the_event(self):
        with patch("APP.auth.email.send_password_reset_email"):
            self.call("post", f"/admin/users/{self.member['id']}/revoke-browsers?reason=drill+one", None)
            self.call("post", f"/admin/users/{self.member['id']}/password-reset?reason=drill+two", None)
        with patch("APP.categorize.backlog.ensure_running", return_value=True):
            self.call("post", "/admin/categorization/retry?reason=drill+three", {"document_ids": [self.doc]})
        self.call("post", f"/admin/users/{self.target['id']}/delete?reason=drill+four", {"confirm": "target@acme-corp.example"})
        for type_, reason in (("admin.revoke_browsers", "drill one"), ("admin.password_reset", "drill two"),
                              ("admin.categorize_retry", "drill three"), ("admin.delete", "drill four")):
            self.assertEqual(self.events_of(type_)[0].get("reason"), reason, type_)

    def test_when_the_event_cannot_be_written_the_change_does_not_happen(self):
        """Same transaction: patch the one event writer to fail, call each action, and assert the state is exactly as before."""
        def snapshot():
            return {name: owner_rows(sql) for name, sql in {
                "trusted": "SELECT COUNT(*) FROM trusted_browsers", "reset_tokens": "SELECT COUNT(*) FROM password_reset_tokens",
                "docs": "SELECT category_state FROM documents", "demo": "SELECT status FROM demo_requests ORDER BY id",
                "samples": "SELECT name FROM sample_documents ORDER BY id", "users": "SELECT COUNT(*) FROM users",
                "settings": "SELECT COUNT(*) FROM app_settings", "approvals": "SELECT COUNT(*) FROM access_approvals"}.items()}
        failing = [a for a in self.actions() if a[0] in ("admin.revoke_browsers", "admin.password_reset", "admin.categorize_retry",
                                                         "admin.approve_request", "admin.sample_renamed", "admin.sample_deleted",
                                                         "admin.limits_changed", "admin.delete")]
        for event_type, method, path, body in failing:
            with self.subTest(event=event_type):
                before = snapshot()
                with patch.object(db, "_record_event_in", side_effect=RuntimeError("disk full")), \
                        patch("APP.auth.email.send_password_reset_email"), patch("APP.categorize.backlog.ensure_running", return_value=True):
                    r = getattr(self.quiet, method)(path, headers=self.admin_headers, **({"json": body} if body is not None else {}))
                self.assertGreaterEqual(r.status_code, 500, f"{event_type}: the failure was swallowed ({r.status_code})")
                self.assertEqual(snapshot(), before, f"{event_type}: the change happened without its event")
