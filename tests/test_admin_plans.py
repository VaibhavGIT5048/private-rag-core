"""Epic 03, story 3.2, T3.2.7 (7.3): the admin routes for plans, per-workspace overrides, plan assignment and the ledger viewer
(docs/EPIC3-3.2-API.md, section "Admin"). Real sign-in tokens, the real PostgreSQL schema (see tests/test_admin.py Base).

Every route needs the admin session (anonymous 401, an ordinary user 403). Values are checked by the registry in
APP/accounts/entitlements.py (422 naming the key), a reason is required for every change, an unknown workspace or plan is 404, and
each change and its activity event are one transaction. The ledger viewer returns only sums and counts, never document text."""
import json
import threading
import unittest
from datetime import datetime, timedelta, timezone

from tests.test_rls import small_limits
from APP import db
from APP.accounts import allowance, entitlements
from tests.test_admin import ADMIN, Base

REASON = "support request 4411"


def owner_rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def put_ledger(workspace_id, feature, credits, *, input_tokens=0, output_tokens=0, micro_usd=0, state="settled", when=None, request_id=None):
    """A ledger line written straight to the table, so the viewer is tested on known numbers."""
    when = when or datetime.now(timezone.utc)
    request_id = request_id or f"t-{feature}-{when.timestamp()}-{credits}-{state}"
    with db._connect(owner=True) as conn:
        conn.execute(
            "INSERT INTO ledger_entries (id, workspace_id, feature, state, request_id, call_seq, reserved_credits, charged_credits, "
            "input_tokens, output_tokens, estimated_micro_usd, expires_at, created_at, settled_at) "
            "VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)",
            (request_id, workspace_id, feature, state, request_id, credits, credits if state == "settled" else 0,
             input_tokens, output_tokens, micro_usd, when + timedelta(hours=1) if state == "reserved" else None, when,
             when if state == "settled" else None))


class AdminPlansBase(Base):
    def setUp(self):
        super().setUp()
        small_limits(self)                                # the edits below start from 400 / 800
        self.admin = self.user(ADMIN)
        self.member = self.user("member@example.org")
        self.h = self.headers(self.admin)
        self.ws = self.member["id"]                       # a personal workspace's id is its owner's id

    def plan_events(self):
        return [(t, json.loads(d)) for t, d in owner_rows("SELECT type, detail FROM events WHERE type LIKE 'plan.%' OR type LIKE 'entitlement.%' ORDER BY id")]


class EveryRouteNeedsTheAdmin(AdminPlansBase):
    def routes(self):
        ws = self.ws
        return [("get", "/admin/plans", None),
                ("put", "/admin/plans/free", {"values": {"max_upload_mb": 11}, "reason": REASON}),
                ("get", f"/admin/workspaces/{ws}/entitlements", None),
                ("put", f"/admin/workspaces/{ws}/overrides/max_upload_mb", {"value": 12, "reason": REASON}),
                ("delete", f"/admin/workspaces/{ws}/overrides/max_upload_mb?reason=x", None),
                ("put", f"/admin/workspaces/{ws}/plan", {"plan_id": "plus", "reason": REASON}),
                ("get", "/admin/ledger", None)]

    def call(self, headers, method, path, body):
        return getattr(self.client, method)(path, headers=headers, **({"json": body} if body is not None else {}))

    def test_anonymous_is_401_and_a_normal_user_is_403_and_nothing_changes(self):
        for method, path, body in self.routes():
            self.assertEqual(self.call({}, method, path, body).status_code, 401, (method, path))
            self.assertEqual(self.call(self.headers(self.member), method, path, body).status_code, 403, (method, path))
        self.assertEqual(self.plan_events(), [])
        self.assertEqual(entitlements.effective(self.ws)["max_upload_mb"], 10)

    def test_the_admin_gets_in_on_every_route(self):
        self.client.put(f"/admin/workspaces/{self.ws}/overrides/max_upload_mb", headers=self.h, json={"value": 12, "reason": REASON})
        for method, path, body in self.routes():
            self.assertLess(self.call(self.h, method, path, body).status_code, 300, (method, path))


class ErrorsCarryTheKey(unittest.TestCase):
    def test_a_refused_value_names_its_key_and_an_unknown_target_is_its_own_error(self):
        for key, value in (("max_upload_mb", 0), ("uploads", "ten"), ("features", "x"), ("members", True)):
            with self.assertRaises(entitlements.EntitlementError) as caught:
                entitlements.validate(key, value)
            self.assertEqual(caught.exception.key, key)
        with self.assertRaises(entitlements.EntitlementError) as unknown:
            entitlements.validate("bogus", 1)
        self.assertEqual(unknown.exception.key, "bogus")
        with self.assertRaises(entitlements.EntitlementError) as reason:
            entitlements.check_audit("admin", "  ")
        self.assertEqual(reason.exception.key, "reason")
        self.assertTrue(issubclass(entitlements.NotFound, entitlements.EntitlementError))


class ListingPlans(AdminPlansBase):
    def test_every_plan_with_its_values_in_display_order(self):
        body = self.client.get("/admin/plans", headers=self.h).json()
        self.assertEqual([p["id"] for p in body], ["free", "plus", "organization", "team", "internal"])
        free = body[0]
        self.assertEqual({k: free[k] for k in ("id", "name", "visible", "sort_order")}, {"id": "free", "name": "Free", "visible": True, "sort_order": 10})
        self.assertEqual(free["values"]["credits_per_day"], 400)
        self.assertEqual(free["values"]["max_upload_mb"], 10)
        internal = next(p for p in body if p["id"] == "internal")
        self.assertFalse(internal["visible"])
        self.assertEqual(internal["values"]["uploads"], entitlements.KEYS["uploads"].max)
        self.assertFalse(next(p for p in body if p["id"] == "organization")["visible"])


class EditingAPlan(AdminPlansBase):
    def put(self, plan, values, reason=REASON, headers=None):
        return self.client.put(f"/admin/plans/{plan}", headers=headers or self.h, json={"values": values, "reason": reason})

    def test_an_edit_returns_the_plan_applies_at_once_and_writes_one_event(self):
        r = self.put("free", {"credits_per_day": 500, "max_upload_mb": 15})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["id"], r.json()["values"]["credits_per_day"], r.json()["values"]["max_upload_mb"]), ("free", 500, 15))
        self.assertEqual(r.json()["values"]["credits_per_week"], 800)                   # a key not sent is left alone
        self.assertEqual(entitlements.effective(self.ws)["credits_per_day"], 500)       # the very next request sees it
        (kind, detail), = self.plan_events()
        self.assertEqual(kind, "plan.changed")
        self.assertEqual(detail["plan_id"], "free")
        self.assertEqual(detail["changed"], {"credits_per_day": [400, 500], "max_upload_mb": [10, 15]})
        self.assertEqual((detail["by"], detail["reason"]), (ADMIN, REASON))

    def test_values_equal_to_what_is_stored_write_nothing_and_no_event(self):
        r = self.put("free", {"credits_per_day": 400})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.plan_events(), [])

    def test_a_refused_value_is_422_naming_its_key_and_nothing_is_written(self):
        r = self.put("free", {"credits_per_day": 999, "max_upload_mb": 0})            # one good value next to a bad one
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["key"], "max_upload_mb")
        self.assertIn("max_upload_mb", r.json()["detail"])
        self.assertEqual(r.json()["errors"].keys(), {"max_upload_mb"})
        self.assertEqual(entitlements.effective(self.ws)["credits_per_day"], 400)     # the good one was not applied either
        self.assertEqual(self.plan_events(), [])

    def test_every_bad_key_is_reported_together(self):
        r = self.put("free", {"max_upload_mb": 0, "members": "many", "nope": 1})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(set(r.json()["errors"]), {"max_upload_mb", "members", "nope"})

    def test_a_reason_is_required_and_bounded(self):
        for reason in ("", "   ", "x" * 501):
            r = self.put("free", {"max_upload_mb": 11}, reason=reason)
            self.assertEqual((r.status_code, r.json().get("key")), (422, "reason"), reason[:5])
        r = self.client.put("/admin/plans/free", headers=self.h, json={"values": {"max_upload_mb": 11}})
        self.assertEqual((r.status_code, r.json().get("key")), (422, "reason"))
        self.assertEqual(self.plan_events(), [])

    def test_no_values_is_422_and_an_unknown_plan_is_404(self):
        self.assertEqual(self.put("free", {}).status_code, 422)
        self.assertEqual(self.put("platinum", {"max_upload_mb": 11}).status_code, 404)
        self.assertEqual(self.plan_events(), [])

    def test_a_values_body_that_is_not_an_object_is_422(self):
        for bad in ([1], "x", None, 5):
            r = self.client.put("/admin/plans/free", headers=self.h, json={"values": bad, "reason": REASON})
            self.assertEqual(r.status_code, 422, bad)

    def test_two_edits_at_once_both_land_and_the_events_chain(self):
        results = []
        def go(value):
            results.append(db.update_plan("free", {"credits_per_day": value}, ADMIN, REASON))
        threads = [threading.Thread(target=go, args=(v,)) for v in (500, 600)]
        for t in threads: t.start()
        for t in threads: t.join()
        events = [d for _, d in self.plan_events()]
        self.assertEqual(len(events), 2)
        first, second = events
        self.assertEqual(first["changed"]["credits_per_day"][0], 400)
        self.assertEqual(second["changed"]["credits_per_day"][0], first["changed"]["credits_per_day"][1])   # "from" is what the row held
        self.assertEqual(entitlements.effective(self.ws)["credits_per_day"], second["changed"]["credits_per_day"][1])


class TheWorkspaceEntitlementsPanel(AdminPlansBase):
    def url(self, suffix="entitlements", ws=None):
        return f"/admin/workspaces/{ws or self.ws}/{suffix}"

    def test_plan_effective_values_and_no_overrides_to_begin_with(self):
        body = self.client.get(self.url(), headers=self.h).json()
        self.assertEqual(body["plan"], "free")
        self.assertEqual(body["overrides"], {})
        self.assertEqual(body["effective"], entitlements.effective(self.ws))
        self.assertEqual(body["effective"]["credits_per_day"], 400)

    def test_unknown_workspace_is_404_on_every_workspace_route(self):
        gone = "no-such-workspace"
        for method, suffix, body in (("get", "entitlements", None), ("put", "overrides/max_upload_mb", {"value": 12, "reason": REASON}),
                                     ("delete", f"overrides/max_upload_mb?reason={REASON}", None), ("put", "plan", {"plan_id": "plus", "reason": REASON})):
            r = getattr(self.client, method)(self.url(suffix, gone), headers=self.h, **({"json": body} if body else {}))
            self.assertEqual(r.status_code, 404, suffix)

    def test_setting_an_override_beats_the_plan_and_shows_who_and_why(self):
        r = self.client.put(self.url("overrides/max_upload_mb"), headers=self.h, json={"value": 25, "reason": REASON})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["effective"]["max_upload_mb"], 25)
        self.assertEqual(body["plan"], "free")
        o = body["overrides"]["max_upload_mb"]
        self.assertEqual((o["value"], o["reason"], o["set_by"]), (25, REASON, ADMIN))
        self.assertTrue(o["set_at"])
        self.assertEqual(entitlements.effective(self.ws)["max_upload_mb"], 25)
        (kind, detail), = self.plan_events()
        self.assertEqual((kind, detail["key"], detail["from"], detail["to"], detail["by"], detail["reason"]),
                         ("entitlement.override_set", "max_upload_mb", None, 25, ADMIN, REASON))

    def test_a_refused_override_is_422_naming_the_key_and_writes_nothing(self):
        for key, value in (("max_upload_mb", 0), ("max_upload_mb", "big"), ("bogus", 1), ("credits_per_day", -5)):
            r = self.client.put(self.url(f"overrides/{key}"), headers=self.h, json={"value": value, "reason": REASON})
            self.assertEqual(r.status_code, 422, (key, value))
            self.assertEqual(r.json()["key"], key)
            self.assertIn(key, r.json()["detail"])
        r = self.client.put(self.url("overrides/max_upload_mb"), headers=self.h, json={"value": 12, "reason": ""})
        self.assertEqual((r.status_code, r.json()["key"]), (422, "reason"))
        r = self.client.put(self.url("overrides/max_upload_mb"), headers=self.h, json={"reason": REASON})     # no value at all
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.plan_events(), [])
        self.assertEqual(self.client.get(self.url(), headers=self.h).json()["overrides"], {})

    def test_clearing_returns_the_plans_value_and_writes_the_event(self):
        self.client.put(self.url("overrides/max_upload_mb"), headers=self.h, json={"value": 25, "reason": REASON})
        r = self.client.delete(self.url("overrides/max_upload_mb") + "?reason=back+to+plan", headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["effective"]["max_upload_mb"], r.json()["overrides"]), (10, {}))
        kind, detail = self.plan_events()[-1]
        self.assertEqual((kind, detail["from"], detail["to"], detail["reason"]), ("entitlement.override_cleared", 25, None, "back to plan"))

    def test_clearing_needs_a_reason_and_a_real_override_and_a_known_key(self):
        self.client.put(self.url("overrides/max_upload_mb"), headers=self.h, json={"value": 25, "reason": REASON})
        n = len(self.plan_events())
        r = self.client.delete(self.url("overrides/max_upload_mb"), headers=self.h)
        self.assertEqual((r.status_code, r.json()["key"]), (422, "reason"))
        self.assertEqual(self.client.delete(self.url("overrides/uploads") + "?reason=x", headers=self.h).status_code, 404)    # none set
        r = self.client.delete(self.url("overrides/bogus") + "?reason=x", headers=self.h)
        self.assertEqual((r.status_code, r.json()["key"]), (422, "bogus"))
        self.assertEqual(len(self.plan_events()), n)
        self.assertEqual(entitlements.effective(self.ws)["max_upload_mb"], 25)

    def test_changing_the_plan_applies_at_once_and_writes_the_event(self):
        r = self.client.put(self.url("plan"), headers=self.h, json={"plan_id": "plus", "reason": REASON})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["plan"], r.json()["effective"]["credits_per_day"]), ("plus", 1000))
        (kind, detail), = self.plan_events()
        self.assertEqual((kind, detail["from"], detail["to"], detail["by"], detail["reason"]), ("plan.changed", "free", "plus", ADMIN, REASON))
        self.assertEqual(entitlements.effective(self.ws)["credits_per_day"], 1000)

    def test_an_unknown_plan_is_404_and_a_missing_reason_is_422(self):
        self.assertEqual(self.client.put(self.url("plan"), headers=self.h, json={"plan_id": "gold", "reason": REASON}).status_code, 404)
        r = self.client.put(self.url("plan"), headers=self.h, json={"plan_id": "plus", "reason": " "})
        self.assertEqual((r.status_code, r.json()["key"]), (422, "reason"))
        self.assertEqual(self.client.put(self.url("plan"), headers=self.h, json={"reason": REASON}).status_code, 422)
        self.assertEqual(self.plan_events(), [])
        self.assertEqual(self.client.get(self.url(), headers=self.h).json()["plan"], "free")


class TheLedgerViewer(AdminPlansBase):
    def setUp(self):
        super().setUp()
        self.other = self.user("other@example.org")["id"]
        now = datetime.now(timezone.utc)
        self.yesterday = now - timedelta(days=1, hours=1)          # an earlier local day, whatever the hour
        put_ledger(self.ws, "question", 100, input_tokens=2000, output_tokens=300, micro_usd=4000, when=now, request_id="a1")
        put_ledger(self.ws, "question", 50, input_tokens=1000, output_tokens=100, micro_usd=1500, when=now, request_id="a2")
        put_ledger(self.ws, "embedding", 10, input_tokens=5000, micro_usd=200, when=now, request_id="a3")
        put_ledger(self.ws, "question", 70, input_tokens=900, output_tokens=90, micro_usd=900, when=self.yesterday, request_id="a4")
        put_ledger(self.other, "question", 999, input_tokens=1, output_tokens=1, micro_usd=1, when=now, request_id="b1")
        put_ledger(self.ws, "question", 500, state="reserved", when=now, request_id="r1")      # in flight: not spend yet
        put_ledger(self.ws, "question", 500, state="released", when=now, request_id="r2")      # cost nothing
        self.today = now.astimezone(allowance.zone()).date().isoformat()

    def get(self, **query):
        return self.client.get("/admin/ledger", headers=self.h, params=query)

    def test_a_workspaces_rows_are_sums_per_day_and_feature_with_the_contract_keys(self):
        body = self.get(workspace_id=self.ws).json()
        keys = {"day", "feature", "entries", "credits", "input_tokens", "output_tokens", "estimated_micro_usd"}
        self.assertTrue(all(set(r) == keys for r in body["rows"]))
        today = {r["feature"]: r for r in body["rows"] if r["day"] == self.today}
        self.assertEqual((today["question"]["entries"], today["question"]["credits"], today["question"]["input_tokens"],
                          today["question"]["output_tokens"], today["question"]["estimated_micro_usd"]), (2, 150, 3000, 400, 5500))
        self.assertEqual((today["embedding"]["credits"], today["embedding"]["input_tokens"]), (10, 5000))
        self.assertEqual(sum(r["credits"] for r in body["rows"] if r["feature"] == "question"), 220)       # reserved and released are left out
        self.assertEqual(body["rows"][0]["day"], max(r["day"] for r in body["rows"]))                       # newest first

    def test_today_and_month_totals(self):
        body = self.get(workspace_id=self.ws).json()
        self.assertEqual(body["today"], {"credits": 160, "estimated_micro_usd": 5700})
        month = sum(r["credits"] for r in body["rows"] if r["day"][:7] == self.today[:7])
        self.assertEqual(body["month"]["credits"], month)
        self.assertGreaterEqual(body["month"]["credits"], body["today"]["credits"])

    def test_the_workspace_feature_and_day_filters(self):
        every = self.get().json()
        self.assertEqual(sum(r["credits"] for r in every["rows"] if r["day"] == self.today), 160 + 999)    # no filter: every workspace
        by_feature = self.get(workspace_id=self.ws, feature="embedding").json()
        self.assertEqual({r["feature"] for r in by_feature["rows"]}, {"embedding"})
        self.assertEqual(by_feature["today"]["credits"], 10)
        one_day = self.get(workspace_id=self.ws, day=self.yesterday.astimezone(allowance.zone()).date().isoformat()).json()
        self.assertEqual([(r["feature"], r["credits"]) for r in one_day["rows"]], [("question", 70)])
        self.assertEqual(one_day["today"]["credits"], 160)                                                  # the totals ignore the day filter

    def test_a_bad_filter_is_422_and_an_unknown_workspace_is_404(self):
        for bad in ({"day": "yesterday"}, {"day": "2026-13-45"}, {"day": "2026-11-2'; DROP TABLE ledger_entries;--"}, {"feature": "free-money"}):
            self.assertEqual(self.get(**bad).status_code, 422, bad)
        self.assertEqual(self.get(workspace_id="nope").status_code, 404)
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM ledger_entries")[0][0], 7)

    def test_no_document_text_or_name_is_ever_in_the_answer(self):
        with db.as_personal(self.ws):
            db.create_document(self.ws, "Secret merger plan.pdf", pages=1)
        text = self.get().text + self.get(workspace_id=self.ws).text
        self.assertNotIn("Secret merger", text)
        self.assertNotIn("filename", text)
        self.assertNotIn("request_id", text)


if __name__ == "__main__":
    unittest.main()
