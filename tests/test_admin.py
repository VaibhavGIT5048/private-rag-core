"""Accounts, the activity log and the admin console API.

Real sign-in tokens (no dependency overrides), so the account-status checks
in get_current_user run exactly as they do in production. Isolated database
and data folder, stubbed email and document service.
"""

import io
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import json
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import APP.rag  # noqa: F401 — import order the app uses
from APP import admin, auth, db
from APP.ops import activity
from APP.accounts import presence
from APP.main import app, limiter
from tests.account_helpers import force_status

STRONG = "Velvet-Harbor-73x"
SECRET = "test-only-secret-key-not-for-production"
ADMIN = "citelyapp.tech@gmail.com"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.sent_links = []        # (kind, url) of every sign-up and sign-in link "emailed"
        for p in (patch.object(db, "DB_PATH", self.tmp / "data" / "rag.db"),
                  patch.object(admin, "SAMPLES_DIR", self.tmp / "data" / "samples"),
                  patch.dict(os.environ, {"JWT_SECRET_KEY": SECRET, "CITELY_APPROVED_EMAILS": "", "CITELY_ADMIN_EMAILS": ADMIN,
                                          "TURNSTILE_SECRET_KEY": "", "QUOTA_ENABLED": "true",
                                          "CITELY_DEMO_RECIPIENT": ADMIN, "ACS_SENDER_ADDRESS": "noreply@citely.test",
                                          "APP_PUBLIC_URL": "https://citelyapp.tech/dev/"}),
                  patch("APP.accounts.access_control._domain_receives_mail", return_value=True),
                  patch("APP.main.otp_email.send_signup_link_email", side_effect=lambda to, url: self.sent_links.append(("signup", url))),
                  patch("APP.accounts.demo_access.mail.send_message"),
                  patch("APP.accounts.demo_access.mail._get_client")):
            p.start()
            self.addCleanup(p.stop)
        db.init_db()
        limiter.reset()
        import APP.main as main_module
        main_module.throttle.reset()
        presence.reset()
        admin.storage_walk.clear()
        self.service = Mock()
        # The real service's shape where the admin pages read it.
        self.service.settings = SimpleNamespace(qdrant_collection="chunks_test")
        self.service.qdrant.get_collection.return_value = SimpleNamespace(status="green", points_count=0, indexed_vectors_count=0, segments_count=1)
        self.service.list_documents.return_value = []
        self.service.remove_document.return_value = True
        p = patch.object(app.state, "rag_service", self.service, create=True)
        p.start()
        self.addCleanup(p.stop)
        self.client = TestClient(app)

    def user(self, email, privacy="current", **kw):
        """An account; by default one that has accepted the current privacy policy, as anyone using the workspace has."""
        user_id = db.create_user(email, email_verified=True, **kw)
        if privacy is not None:
            from APP.main import PRIVACY_POLICY_VERSION
            db.record_privacy_policy_acceptance(user_id, PRIVACY_POLICY_VERSION if privacy == "current" else privacy)
        return db.get_user_by_id(user_id)

    def headers(self, user):
        return {"Authorization": "Bearer " + auth.create_access_token(user["id"], user["token_version"])}

    def events(self, type=None):
        return [dict(e) for e in db.list_events(types=[type] if type else None, limit=500)]


class AdminOnlyTest(Base):
    ROUTES = [("get", "/admin/overview"), ("get", "/admin/users"), ("get", "/admin/events"), ("get", "/admin/database"),
              ("get", "/admin/server"), ("get", "/admin/demo-requests"), ("get", "/admin/samples"), ("get", "/admin/categorization")]

    def test_only_the_citely_address_gets_in(self):
        member = self.user("judge@example.org")
        same_domain = self.user("someone@citelyapp.tech")
        admin_user = self.user(ADMIN)
        for method, path in self.ROUTES:
            with self.subTest(path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 401)
                self.assertEqual(getattr(self.client, method)(path, headers=self.headers(member)).status_code, 403)
                self.assertEqual(getattr(self.client, method)(path, headers=self.headers(same_domain)).status_code, 403)
                self.assertEqual(getattr(self.client, method)(path, headers=self.headers(admin_user)).status_code, 200)

    def test_an_unverified_admin_address_is_not_an_admin(self):
        row = db.get_user_by_id(db.create_user(ADMIN, email_verified=False))
        with db._connect() as conn:   # pretend a legacy row survived
            conn.execute("UPDATE users SET email_verified = 0 WHERE id = ?", (row["id"],))
        self.assertEqual(self.client.get("/admin/overview", headers=self.headers(row)).status_code, 403)


class CategorizationRetryTest(Base):
    def setUp(self):
        super().setUp()
        self.admin_headers = self.headers(self.user(ADMIN))
        self.owner = self.user("owner@example.org")
        self.stuck = []
        for state, attempts in (("failed", 5), ("uncategorized", 1), ("tagged", 1)):
            doc = db.create_document(self.owner["id"], f"{state}.pdf", pages=1)
            self.stuck.append((state, doc))
        with db._connect() as conn:
            for state, doc in self.stuck:
                conn.execute("UPDATE documents SET category_state = ?, category_attempts = 1 WHERE id = ?", (state, doc))

    def test_the_list_shows_counts_and_the_stuck_documents_without_file_names(self):
        r = self.client.get("/admin/categorization", headers=self.admin_headers).json()
        self.assertEqual({k: v for k, v in r["counts"].items() if v}, {"failed": 1, "uncategorized": 1, "tagged": 1})
        self.assertEqual({i["category_state"] for i in r["items"]}, {"failed", "uncategorized"})
        self.assertTrue(all(i["owner_email"] == "owner@example.org" for i in r["items"]))
        self.assertNotIn("pdf", json.dumps(r))                                  # file names are the owner's, not the admin's

    def test_a_retry_queues_once_is_audited_and_starts_one_worker(self):
        with patch("APP.categorize.backlog.ensure_running", return_value=True) as start:
            first = self.client.post("/admin/categorization/retry", headers=self.admin_headers, json={}).json()
            second = self.client.post("/admin/categorization/retry", headers=self.admin_headers, json={}).json()
        self.assertEqual((first["queued"], second["queued"]), (2, 0))          # a second click finds nothing to queue
        self.assertEqual(start.call_count, 1)                                   # and starts nothing
        event = self.events("admin.categorize_retry")
        self.assertEqual(len(event), 1)
        self.assertEqual(json.loads(event[0]["detail"])["documents"], 2)
        states = {state: db.get_document(doc, self.owner["id"])["category_state"] for state, doc in self.stuck}
        self.assertEqual(states, {"failed": "todo", "uncategorized": "todo", "tagged": "tagged"})

    def test_a_retry_can_name_documents(self):
        failed = next(doc for state, doc in self.stuck if state == "failed")
        with patch("APP.categorize.backlog.ensure_running", return_value=True):
            r = self.client.post("/admin/categorization/retry", headers=self.admin_headers, json={"document_ids": [failed]}).json()
        self.assertEqual(r["queued"], 1)
        other = next(doc for state, doc in self.stuck if state == "uncategorized")
        self.assertEqual(db.get_document(other, self.owner["id"])["category_state"], "uncategorized")

    def test_nobody_but_the_admin_can_retry(self):
        r = self.client.post("/admin/categorization/retry", headers=self.headers(self.owner), json={})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.post("/admin/categorization/retry", json={}).status_code, 401)
        self.assertEqual(self.client.post("/admin/categorization/retry", headers=self.admin_headers, json={"document_ids": ["x"] * 101}).status_code, 422)


class StorageLimitsTest(Base):
    def test_storage_limit_can_be_saved_and_old_clients_preserve_it(self):
        headers = self.headers(self.user(ADMIN))
        before = self.client.get("/admin/limits", headers=headers).json()
        self.assertIn("storage_default_mb", before)
        values = {**before["limits"], "storage_mb": 25}
        response = self.client.put("/admin/limits", headers=headers, json=values)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["limits"]["storage_mb"], 25)
        values.pop("storage_mb")
        values["uploads"] = 7
        self.assertEqual(self.client.put("/admin/limits", headers=headers, json=values).json()["limits"]["storage_mb"], 25)
        for invalid in [-1, 1048577]:
            self.assertEqual(self.client.put("/admin/limits", headers=headers, json={**values, "storage_mb": invalid}).status_code, 422)
        self.assertEqual(self.client.get("/admin/limits", headers=headers).json()["limits"]["storage_mb"], 25)
        member = self.user("storage-member@example.org")
        self.assertEqual(self.client.put("/admin/limits", headers=self.headers(member), json={**values, "storage_mb": 0}).status_code, 403)


class SignupLinkTest(Base):
    def setUp(self):
        super().setUp()
        db.approve_access("judge@example.org")

    def signup(self):
        return self.client.post("/auth/signup", json={"email": "judge@example.org"})

    def complete(self, password=STRONG):
        token = self.sent_links[-1][1].split("#token=", 1)[1]
        return self.client.post("/auth/signup/complete", json={"token": token, "password": password})

    def test_no_account_exists_until_the_link_is_used_with_a_password(self):
        self.assertEqual(self.signup().status_code, 201)
        self.assertIsNone(db.get_user_by_email("judge@example.org"))
        self.assertEqual(self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG}).status_code, 401)
        r = self.complete()
        self.assertEqual(r.status_code, 200)
        user = db.get_user_by_email("judge@example.org")
        self.assertTrue(user["email_verified"])
        self.assertEqual(user["status"], "approved")
        self.assertEqual(self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG}).status_code, 200)
        self.assertEqual([e["type"] for e in self.events("auth.signup")], ["auth.signup"])

    def test_an_expired_link_is_refused_and_creates_nothing(self):
        self.signup()
        with db._connect() as conn:
            conn.execute("UPDATE email_links SET expires_at = ?", ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
        self.assertEqual(self.complete().status_code, 400)
        self.assertIsNone(db.get_user_by_email("judge@example.org"))

    def test_legacy_unverified_accounts_are_removed(self):
        legacy = db.create_user("old@example.org", email_verified=False)
        with db._connect() as conn:          # a code row left from before sign-ups were held
            conn.execute("INSERT INTO otp_codes (id, user_id, code_hash, purpose, expires_at, consumed_at) "
                         "VALUES ('legacy-code', ?, 'x', 'signup', '2030-01-01T00:00:00+00:00', NULL)", (legacy,))
        kept = db.create_user("kept@example.org", email_verified=True)
        db.init_db()
        self.assertIsNone(db.get_user_by_id(legacy))
        self.assertIsNotNone(db.get_user_by_id(kept))


class AccountStatusTest(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.user(ADMIN)
        self.member = self.user("judge@example.org", password_hash=auth.hash_password(STRONG))

    def act(self, action, target=None, reason=None):
        return self.client.post(f"/admin/users/{(target or self.member)['id']}/status", headers=self.headers(self.admin),
                                json={"action": action, **({"reason": reason} if reason else {})})

    def test_existing_and_new_accounts_start_approved(self):
        self.assertEqual(self.member["status"], "approved")

    def test_suspending_ends_every_session_and_blocks_sign_in_until_undone(self):
        h = self.headers(self.member)
        self.assertEqual(self.client.get("/me/usage", headers=h).status_code, 200)
        self.assertEqual(self.act("suspend", reason="abuse").json()["status"], "suspended")
        for path in ("/me/usage", "/documents"):
            self.assertEqual(self.client.get(path, headers=h).status_code, 401)
        r = self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG})
        self.assertEqual((r.status_code, r.headers.get("X-Citely-Account")), (403, "suspended"))
        self.assertEqual(db.get_user_by_id(self.member["id"])["status_reason"], "abuse")
        blocked = self.events("auth.login_blocked")
        self.assertEqual((len(blocked), blocked[0]["email"]), (1, "judge@example.org"))
        self.assertEqual(self.act("unsuspend").json()["status"], "approved")
        self.assertEqual(self.client.get("/me/usage", headers=h).status_code, 401)   # the old session stays ended
        r = self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([e["type"] for e in self.events("admin.")], ["admin.unsuspend", "admin.suspend"])

    def test_pending_and_declined_accounts_reach_only_their_own_account(self):
        h = self.headers(self.member)
        for state in ("pending", "declined"):
            force_status(self.member["id"], state)
            self.assertEqual(self.client.get("/me/usage", headers=h).status_code, 200)
            r = self.client.get("/documents", headers=h)
            self.assertEqual((r.status_code, r.headers.get("X-Citely-Account")), (403, state))

    def test_the_admin_account_cannot_be_changed_or_deleted_here(self):
        self.assertEqual(self.act("suspend", target=self.admin).status_code, 400)
        r = self.client.post(f"/admin/users/{self.admin['id']}/delete", headers=self.headers(self.admin), json={"confirm": ADMIN})
        self.assertEqual(r.status_code, 400)

    def test_unsuspend_needs_a_suspended_account(self):
        self.assertEqual(self.act("unsuspend").status_code, 409)


class DeleteAccountTest(Base):
    def test_delete_removes_everything_and_needs_the_email_typed(self):
        admin_user = self.user(ADMIN)
        member = self.user("judge@example.org")
        doc = db.create_document(member["id"], "a.pdf", pages=1)
        db.create_chat_turn(doc, member["id"], "q", "a", "[]")
        db.write_state(member["id"], "catalog", "{}", 0)
        db.approve_access("judge@example.org")
        self.service.remove_document.side_effect = lambda d, o: db.delete_document(d, o)
        url, h = f"/admin/users/{member['id']}/delete", self.headers(admin_user)
        self.assertEqual(self.client.post(url, headers=h, json={"confirm": "someone@else.org"}).status_code, 400)
        r = self.client.post(url, headers=h, json={"confirm": "Judge@Example.org"})
        self.assertEqual(r.json(), {"id": member["id"], "deleted": True, "documents": 1})
        self.assertIsNone(db.get_user_by_id(member["id"]))
        counts = db.table_counts()
        for table in ("documents", "chat_turns", "user_state", "access_approvals"):
            self.assertEqual(counts[table], 0, table)
        self.assertEqual(self.client.get("/me/usage", headers=self.headers(member)).status_code, 401)
        self.assertEqual(self.events("admin.delete")[0]["detail"], '{"target": "judge@example.org", "documents": 1}')


class ActivityTest(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.user(ADMIN)
        self.member = self.user("judge@example.org", password_hash=auth.hash_password(STRONG))

    def test_presence_marks_online_and_the_first_signal_records_the_visit(self):
        h = self.headers(self.member)
        tab = {"browser": "browser-1", "tab": "tab-00001"}
        with patch("APP.ops.activity.country_of", return_value="IN"):
            self.client.post("/me/presence", headers=h, json={**tab, "state": "active", "seq": 1, "first": True, "timezone": "Asia/Kolkata", "path": "/studio.html"})
            self.client.post("/me/presence", headers=h, json={**tab, "state": "active", "seq": 2, "timezone": "Asia/Kolkata"})
        visits = self.events("session.start")
        self.assertEqual(len(visits), 1)
        self.assertEqual((visits[0]["country"], visits[0]["timezone"], visits[0]["email"]), ("IN", "Asia/Kolkata", "judge@example.org"))
        body = self.client.get("/admin/overview", headers=self.headers(self.admin)).json()
        self.assertGreaterEqual(body["users"]["online_now"], 1)
        users = self.client.get("/admin/users", headers=self.headers(self.admin)).json()["items"]
        self.assertTrue(next(u for u in users if u["email"] == "judge@example.org")["online"])

    def test_pending_review_lists_waiting_and_invited_accounts_only(self):
        """The console's Pending review asks for status=review: pending and invited (member_only) accounts, nobody else."""
        h = self.headers(self.admin)
        pending = self.user("waiting@example.org")
        invited = self.user("invited@example.org")
        force_status(pending["id"], "pending")
        force_status(invited["id"], "member_only")
        r = self.client.get("/admin/users?status=review", headers=h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual({u["email"] for u in r.json()["items"]}, {"waiting@example.org", "invited@example.org"})
        by_status = self.client.get("/admin/overview", headers=h).json()["users"]["by_status"]
        self.assertEqual(by_status["member_only"], 1)

    def test_sign_ins_are_recorded_without_passwords_or_addresses(self):
        self.client.post("/auth/login", json={"email": "judge@example.org", "password": "Wrong-Password-99"})
        self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG})
        types = [e["type"] for e in self.events("auth.")]
        self.assertEqual(types, ["auth.login", "auth.login_failed"])
        with db._connect() as conn:
            dump = " ".join(str(tuple(r)) for r in conn.execute("SELECT * FROM events"))
        self.assertNotIn(STRONG, dump)
        self.assertNotIn("testclient", dump)        # no client address stored

    def test_a_question_is_recorded_but_not_its_text(self):
        from APP.schemas import QueryResponse
        self.service.answer.return_value = QueryResponse(request_id="r", answer="secret answer", sources=[], model="m", collection_name="c")
        first, second = (db.create_document(self.member["id"], name) for name in ("a.pdf", "b.pdf"))
        r = self.client.post("/query", headers=self.headers(self.member), json={"document_id": first, "document_ids": [second], "question": "private question"})
        self.assertEqual(r.status_code, 200)
        q = self.events("question")[0]
        self.assertEqual(q["detail"], '{"documents": 2}')
        self.assertNotIn("private question", str(q))

    def test_overview_counts_uploads_questions_and_traffic_per_day(self):
        doc = db.create_document(self.member["id"], "a.pdf", pages=1)
        db.create_chat_turn(doc, self.member["id"], "q", "a", "[]")
        self.client.get("/health")
        body = self.client.get("/admin/overview", headers=self.headers(self.admin)).json()
        today = body["per_day"][-1]
        self.assertEqual((today["uploads"], today["questions"]), (1, 1))
        self.assertGreaterEqual(today["requests"], 1)
        self.assertEqual(body["environment"]["name"], "dev")
        self.assertEqual(body["limits"]["max_upload_mb"], 10)

    def test_request_counts_flush_to_the_database_and_keep_failures(self):
        counter = activity.RequestCounter()
        counter.add("/query", 200)
        counter.add("/query", 500)
        counter.add("/auth/login", 200)
        counter.flush()
        rows = {r["bucket"]: (r["requests"], r["errors"]) for r in db.api_requests_since("2000-01-01")}
        self.assertEqual(rows, {"questions": (2, 1), "auth": (2 - 1, 0)})
        counter.add("/documents", 200)
        with patch("APP.db.add_api_requests", side_effect=RuntimeError("busy")):
            counter.flush()
        self.assertEqual(sum(n for n, _ in counter.unflushed().values()), 1)   # kept for the next flush

    def test_events_never_fail_the_request_that_caused_them(self):
        with patch("APP.db.record_event", side_effect=RuntimeError("disk full")):
            r = self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG})
        self.assertEqual(r.status_code, 200)


class DemoRequestsTest(Base):
    def test_requests_are_kept_and_approving_one_approves_the_email(self):
        admin_user = self.user(ADMIN)
        with patch("APP.main.deliver_demo_request"):
            r = self.client.post("/demo-requests", json={"name": "Asha", "email": "Asha@Example.org", "phone": "+91 98765 43210", "comment": "Judging"})
        self.assertEqual(r.status_code, 202)
        items = self.client.get("/admin/demo-requests", headers=self.headers(admin_user)).json()["items"]
        self.assertEqual((len(items), items[0]["status"], items[0]["email"]), (1, "pending", "asha@example.org"))
        r = self.client.post(f"/admin/demo-requests/{items[0]['id']}/approve", headers=self.headers(admin_user))
        self.assertEqual(r.json()["approved"], True)
        self.assertTrue(db.is_access_approved("asha@example.org"))
        self.assertEqual(db.get_demo_request(items[0]["id"])["status"], "approved")


class DatabaseAndServerTest(Base):
    def test_database_and_server_details(self):
        admin_user = self.user(ADMIN)
        self.service.qdrant.get_collection.return_value = SimpleNamespace(status="green", points_count=42, indexed_vectors_count=40, segments_count=2)
        response = self.client.get("/admin/database", headers=self.headers(admin_user))
        body = response.json()
        url = os.getenv("DATABASE_URL", "")
        self.assertEqual(body["database"]["engine"], "PostgreSQL")
        if url:
            self.assertNotIn(url, response.text)          # the URL holds the database password
        self.assertEqual(body["database"]["tables"]["users"], 1)
        self.assertIn("events", body["database"]["tables"])
        self.assertEqual(body["vectors"]["points"], 42)
        server = self.client.get("/admin/server", headers=self.headers(admin_user)).json()
        self.assertEqual(server["status"], "up")
        self.assertGreaterEqual(server["uptime_seconds"], 0)
        self.assertIn("errors_24h", server)

    def test_each_environment_names_itself_from_its_public_address(self):
        for url, name in (("https://citelyapp.tech/", "prod"), ("https://dev.citelyapp.tech/", "dev"),
                          ("https://citelyapp.tech/dev/", "dev"), ("https://citelyapp.tech/hack/", "hack"), ("https://hack.citelyapp.tech/", "hack"), ("", "local")):
            with patch.dict(os.environ, {"APP_PUBLIC_URL": url}):
                self.assertEqual(admin._environment()["name"], name, url)

    def test_account_detail_says_how_they_sign_in_without_the_password_hash(self):
        admin_user = self.user(ADMIN)
        member = db.get_user_by_id(db.create_user("member@example.org", password_hash=auth.hash_password(STRONG), email_verified=True))
        body = self.client.get(f"/admin/users/{member['id']}", headers=self.headers(admin_user)).json()
        self.assertTrue(body["user"]["has_password"])
        self.assertNotIn("password_hash", body["user"])

    def test_a_missing_country_database_is_reported_on_the_server_page(self):
        admin_user = self.user(ADMIN)
        activity._geo_reader.cache_clear()
        self.addCleanup(activity._geo_reader.cache_clear)
        with patch.object(activity, "GEO_DB", str(self.tmp / "missing.mmdb")):
            lookup = self.client.get("/admin/server", headers=self.headers(admin_user)).json()["country_lookup"]
        self.assertFalse(lookup["loaded"])
        self.assertIn("not found", lookup["error"])

    def test_an_unreachable_vector_store_is_reported_not_hidden(self):
        admin_user = self.user(ADMIN)
        self.service.qdrant.get_collection.side_effect = ConnectionError("qdrant timed out")
        body = self.client.get("/admin/database", headers=self.headers(admin_user)).json()
        self.assertEqual(body["vectors"]["status"], "error")
        self.assertEqual(body["vectors"]["error"], "ConnectionError: qdrant timed out")
        self.assertEqual(body["database"]["tables"]["users"], 1)       # the rest of the page still answers

    def test_an_unreachable_vector_store_is_reported_even_before_asking_for_the_collection(self):
        admin_user = self.user(ADMIN)
        self.service.qdrant.collection_exists.side_effect = ConnectionError("qdrant timed out")
        body = self.client.get("/admin/database", headers=self.headers(admin_user)).json()
        self.assertEqual(body["vectors"]["status"], "error")
        self.assertEqual(body["vectors"]["error"], "ConnectionError: qdrant timed out")

    def test_a_new_environment_without_a_collection_yet_is_empty_not_an_error(self):
        admin_user = self.user(ADMIN)
        self.service.qdrant.collection_exists.return_value = False
        body = self.client.get("/admin/database", headers=self.headers(admin_user)).json()
        self.assertEqual(body["vectors"]["status"], "empty")
        self.assertEqual(body["vectors"]["points"], 0)
        self.assertNotIn("error", body["vectors"])
        self.service.qdrant.get_collection.assert_not_called()


class SamplesTest(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.user(ADMIN)
        self.member = self.user("judge@example.org")

    def add(self, name, data=b"PK\x03\x04 sample bytes", who=None):
        return self.client.post("/admin/samples", headers=self.headers(who or self.admin), files={"file": (name, io.BytesIO(data))})

    def test_admin_adds_samples_sorted_by_type_and_members_see_them(self):
        self.assertEqual(self.add("Board update.pptx").json()["kind"], "PPTX")
        self.assertEqual(self.add("Annual report.docx").json()["kind"], "DOCX")
        self.assertEqual(self.add("Q3.pdf", b"%PDF-1.7 x").json()["kind"], "PDF")
        self.assertEqual(self.add("notes.exe").status_code, 400)
        self.assertEqual(self.add("x.pdf", who=self.member).status_code, 403)
        groups = self.client.get("/samples", headers=self.headers(self.member)).json()["groups"]
        self.assertEqual([g["kind"] for g in groups], ["DOCX", "PDF", "PPTX"])
        self.assertNotIn("path", groups[0]["items"][0])

    def test_using_a_sample_is_a_normal_upload_and_counts(self):
        sample = self.add("Q3.pdf", b"%PDF-1.7 x").json()
        seen = {}

        def ingest(**kw):
            document = db.create_document(kw["owner_id"], kw["filename"], pages=1, tenant_id=kw["workspace_id"])
            seen.update(kw)
            return SimpleNamespace(model_dump=lambda: {"document_id": document, "pages": 1}, file_type="pdf", pages=1)
        self.service.ingest.side_effect = ingest
        with patch("APP.accounts.usage.page_count", return_value=1):
            r = self.client.post(f"/samples/{sample['id']}/use", headers=self.headers(self.member))
        self.assertEqual(r.status_code, 202)
        for _ in range(100):
            if self.client.get("/me/usage", headers=self.headers(self.member)).json()["uploads"]["used"] == 1 and seen:
                break
            time.sleep(0.02)
        self.assertEqual(seen["filename"], "Q3.pdf")
        self.assertEqual(seen["raw_bytes"], b"%PDF-1.7 x")
        self.assertEqual(self.client.get("/me/usage", headers=self.headers(self.member)).json()["uploads"]["used"], 1)
        for _ in range(50):
            if self.events("upload"):
                break
            time.sleep(0.02)
        self.assertIn('"source": "sample"', self.events("upload")[0]["detail"])

    def test_rename_and_delete(self):
        sample = self.add("Q3.pdf", b"%PDF-1.7 x").json()
        h = self.headers(self.admin)
        self.assertEqual(self.client.post(f"/admin/samples/{sample['id']}/rename", headers=h, json={"name": "Quarterly"}).json()["name"], "Quarterly")
        folder = admin.SAMPLES_DIR / sample["id"]
        self.assertTrue(folder.exists())
        self.assertEqual(self.client.post(f"/admin/samples/{sample['id']}/delete", headers=h).status_code, 200)
        self.assertFalse(folder.exists())
        self.assertEqual(self.client.post(f"/samples/{sample['id']}/use", headers=self.headers(self.member)).status_code, 404)


if __name__ == "__main__":
    unittest.main()
