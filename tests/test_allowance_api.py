"""Epic 03, story 3.2, T3.2.5 task 2: GET /workspace/allowance, exactly as docs/EPIC3-3.2-API.md fixes it.

Two layers: allowance.snapshot (the numbers: percentages floored and clamped, nulls at the registry maximum, the windows) with a fixed
clock on a real PostgreSQL, and the route (the workspace the request acts in, the 404 for a stranger, personal and team)."""
import unittest
from datetime import datetime, timedelta, timezone

from APP import db
from APP.accounts import allowance, entitlements
from tests.test_org_routes import RouteBase
from tests.test_query_metering import Metering
from tests.test_rate_limits import add_team
from tests.test_rls import Rls, needs_server, small_limits

UTC = timezone.utc
NOW = datetime(2026, 11, 21, 12, 0, 0, tzinfo=UTC)          # Saturday; the day began 2026-11-20T18:30Z, the week 2026-11-15T18:30Z
TEAM = "ws-allowance-team"
SHAPE = {"workspace", "plan", "questions", "documents", "pages", "storage", "questions_per_document", "members", "upgrade"}


def spend(workspace, points, *, now, key):
    db.ledger_adjust(workspace, feature="question", units=1, credits=points, reason="test spend", key=key, now=now)


@needs_server
class TheNumbers(Rls):
    def setUp(self):
        super().setUp()
        small_limits(self)

    def snap(self, workspace=None, now=NOW):
        with db.as_personal(self.a):
            return allowance.snapshot(workspace or self.a, now)

    def test_the_shape_is_the_contract(self):
        s = self.snap()
        self.assertEqual(set(s), SHAPE)
        self.assertEqual(s["workspace"], {"id": self.a, "name": "Personal", "kind": "personal"})
        self.assertEqual(s["plan"], {"id": "free", "name": "Free"})
        short = {"used_percent": 0, "resets_at": None}                        # nothing asked yet: the five hours start with the first question
        self.assertEqual(s["questions"], {"day": short, "five_hour": short,
                                          "week": {"used_percent": 0, "resets_at": "2026-11-22T18:30:00Z"}})
        self.assertEqual(s["documents"], {"used": 1, "limit": 10})
        self.assertEqual(s["pages"], {"used": 1, "limit": 300})
        self.assertEqual(s["storage"], {"used_mb": 0, "limit_mb": 100})
        self.assertEqual(s["questions_per_document"], {"limit": 10})
        self.assertEqual(s["members"], {"limit": 1})
        self.assertEqual(s["upgrade"], {"payments": False, "interest_form": True})

    def test_the_percent_is_rounded_down(self):
        spend(self.a, 133, now=NOW, key="s1")                # 133 / 400 a day = 33.25 percent; 133 / 800 a week = 16.6 percent
        q = self.snap()["questions"]
        self.assertEqual((q["day"]["used_percent"], q["week"]["used_percent"]), (33, 16))

    def test_one_point_short_of_full_is_99_and_full_is_100(self):
        spend(self.a, 399, now=NOW, key="s1")
        self.assertEqual(self.snap()["questions"]["day"]["used_percent"], 99)
        spend(self.a, 1, now=NOW, key="s2")
        self.assertEqual(self.snap()["questions"]["day"]["used_percent"], 100)

    def test_never_above_100_and_never_below_0(self):
        spend(self.a, 5000, now=NOW, key="over")
        q = self.snap()["questions"]
        self.assertEqual((q["day"]["used_percent"], q["week"]["used_percent"]), (100, 100))
        spend(self.b, -50, now=NOW, key="refund-only")       # a refund with nothing before it (a negative total)
        with db.as_personal(self.b):
            self.assertEqual(allowance.snapshot(self.b, NOW)["questions"]["day"]["used_percent"], 0)

    def test_yesterdays_use_is_in_the_week_but_not_in_the_day(self):
        spend(self.a, 200, now=allowance.windows(NOW)["day_start"] - timedelta(hours=1), key="yesterday")
        q = self.snap()["questions"]
        self.assertEqual((q["day"]["used_percent"], q["week"]["used_percent"]), (0, 25))

    def test_previous_block_spend_is_weekly_usage_even_on_the_same_day(self):
        spend(self.a, 200, now=NOW - timedelta(hours=5, seconds=1), key="previous-block")
        meters = self.snap()["questions"]
        self.assertEqual(meters["five_hour"], {"used_percent": 0, "resets_at": None})
        self.assertEqual(meters["week"]["used_percent"], 25)

    def test_the_five_hour_meter_resets_five_hours_after_the_first_question(self):
        spend(self.a, 100, now=NOW - timedelta(hours=1), key="first")
        spend(self.a, 100, now=NOW, key="second")
        self.assertEqual(self.snap()["questions"]["five_hour"], {"used_percent": 50, "resets_at": "2026-11-21T16:00:00Z"})

    def test_a_reserved_question_in_flight_counts_at_its_reserved_points(self):
        db.ledger_reserve(self.a, self.a, "question", "in-flight", 0, 1, 100, 600, now=NOW)
        self.assertEqual(self.snap()["questions"]["day"]["used_percent"], 25)

    def test_the_week_boundary_belongs_to_the_new_week(self):
        monday = datetime(2026, 11, 22, 18, 30, tzinfo=UTC)
        spend(self.a, 400, now=monday - timedelta(seconds=1), key="sunday")
        self.assertEqual(self.snap(now=monday)["questions"]["week"], {"used_percent": 0, "resets_at": "2026-11-29T18:30:00Z"})

    def test_pages_are_page_equivalents_from_billed_tokens_and_documents_count_the_ready_ones(self):
        with db.as_personal(self.a):
            second = db.create_document(self.a, "sheet.xlsx", pages=1)
            db.update_document_counts(second, chunks=3, indexed_chunks=3, embedded_tokens=15_001)   # 16 page-equivalents
        s = self.snap()
        self.assertEqual((s["documents"]["used"], s["pages"]["used"]), (2, 17))

    def test_storage_is_whole_megabytes_rounded_up_and_counts_what_is_reserved(self):
        with db.as_service(), db._connect() as conn:
            conn.execute("INSERT INTO storage_ledger (owner_id, tenant_id, committed, reserved) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT (tenant_id) DO UPDATE SET committed = EXCLUDED.committed, reserved = EXCLUDED.reserved",
                         (self.a, self.a, 18 * 1024 * 1024, 1))
        self.assertEqual(self.snap()["storage"], {"used_mb": 19, "limit_mb": 100})

    def test_a_limit_at_the_registry_maximum_is_null(self):
        db.assign_plan(self.a, "internal", "test", "unlimited")
        s = self.snap()
        self.assertEqual(s["plan"], {"id": "internal", "name": "Internal"})
        self.assertEqual(s["documents"], {"used": 1, "limit": None})
        self.assertEqual(s["pages"], {"used": 1, "limit": None})
        self.assertEqual(s["storage"]["limit_mb"], None)
        self.assertEqual(s["questions_per_document"], {"limit": None})
        self.assertEqual(s["members"], {"limit": None})
        self.assertEqual([s["questions"]["day"]["used_percent"], s["questions"]["week"]["used_percent"]], [None, None],
                         "no limit, no meter: the windows still say when they reset")
        self.assertEqual(s["questions"]["five_hour"]["resets_at"], None)

    def test_an_override_shows_at_once(self):
        db.set_override(self.a, "uploads", 4, "test", "tight")
        self.assertEqual(self.snap()["documents"]["limit"], 4)

    def test_a_team_is_its_own_workspace_with_its_own_plan_and_numbers(self):
        add_team(TEAM, self.a, plan="team")
        spend(TEAM, 1000, now=NOW, key="team-spend")
        with db.as_tenant(TEAM, self.a):
            s = allowance.snapshot(TEAM, NOW)
        self.assertEqual(s["workspace"], {"id": TEAM, "name": TEAM, "kind": "team"})
        self.assertEqual(s["plan"], {"id": "team", "name": "Team"})
        self.assertEqual(s["questions"]["day"]["used_percent"], 50)                # 1000 of 2000
        self.assertEqual((s["documents"], s["members"]), ({"used": 0, "limit": 100}, {"limit": 5}))


class TheRoute(Metering):
    def setUp(self):
        super().setUp()
        self.frank = self.user("frank@example.org")
        add_team(TEAM, self.frank["id"], plan="team")
        with db.as_tenant(TEAM, self.frank["id"]):
            db.create_document(self.frank["id"], "t1.docx", pages=1, tenant_id=TEAM)
            db.create_document(self.frank["id"], "t2.docx", pages=1, tenant_id=TEAM)

    def get(self, user=None, workspace=None):
        headers = {**self.headers(user or self.member), **({"X-Citely-Workspace": workspace} if workspace else {})}
        return self.client.get("/workspace/allowance", headers=headers)

    def test_a_personal_workspace_without_a_header(self):
        r = self.get()
        self.assertEqual(r.status_code, 200, r.text)
        s = r.json()
        self.assertEqual(set(s), SHAPE)
        self.assertEqual((s["workspace"]["kind"], s["workspace"]["id"], s["plan"]["id"]), ("personal", self.member["id"], "free"))
        self.assertEqual(s["documents"], {"used": 1, "limit": 10}, "personal numbers come from entitlements too: the Free plan")
        self.assertEqual(s["questions"]["day"]["used_percent"], 0)

    def test_the_header_selects_the_workspace(self):
        mine = self.get(user=self.frank).json()
        team = self.get(user=self.frank, workspace=TEAM).json()
        self.assertEqual((mine["workspace"]["kind"], mine["plan"]["id"], mine["documents"]["used"]), ("personal", "free", 0))
        self.assertEqual((team["workspace"]["id"], team["workspace"]["kind"], team["plan"]["id"], team["documents"]),
                         (TEAM, "team", "team", {"used": 2, "limit": 100}))

    def test_a_team_shows_what_its_members_spent(self):
        spend(TEAM, 500, now=datetime.now(UTC), key="spent")
        self.assertEqual(self.get(user=self.frank, workspace=TEAM).json()["questions"]["day"]["used_percent"], 25)

    def test_a_question_asked_moves_the_meter_by_its_points(self):
        self.assertEqual(self.ask().status_code, 200)                              # 87 points of 400
        self.assertEqual(self.get().json()["questions"]["day"]["used_percent"], 21)

    def test_a_workspace_the_caller_is_not_in_is_a_404_like_every_workspace_route(self):
        r = self.get(user=self.member, workspace=TEAM)
        self.assertEqual((r.status_code, r.json()["detail"]), (404, "Workspace not available."))
        self.assertEqual(self.get(user=self.member, workspace="no-such-workspace").status_code, 404)

    def test_it_needs_a_signed_in_user(self):
        self.assertEqual(self.client.get("/workspace/allowance").status_code, 401)

    def test_the_answer_carries_no_points_and_no_internal_names(self):
        spend(self.member["id"], 123, now=datetime.now(UTC), key="spent")
        text = self.get().text
        for word in ("credits", "points", "reserved_credits", "entitlement"):
            self.assertNotIn(word, text)

    def test_it_is_read_only(self):
        self.assertEqual(self.client.post("/workspace/allowance", headers=self.headers(self.member)).status_code, 405)
        self.assertEqual(self.client.put("/workspace/allowance", headers=self.headers(self.member)).status_code, 405)


class OrganizationMeters(RouteBase):
    def setUp(self):
        super().setUp()
        small_limits(self)

    def test_member_windows_and_shared_total_follow_active_member_count(self):
        org = self.make_org()
        members = [self.person(i) for i in range(1, 5)]
        for member in members:
            self.join(org, member)
        db.issue_invitation(org, "invited@example.org", "editor", actor=self.owner["id"])
        personal_before = self.get("/workspace/allowance", self.owner).content

        def reserve(actor, key, credits):
            return db.ledger_reserve(org, actor["id"], "question", key, 0, 1, credits, 600)

        used = reserve(self.owner, "owner-question", 400)
        db.ledger_settle(used["id"], 1, 400, 0, 0, 0, False)
        held = reserve(members[1], "member-question", 19)
        released = reserve(members[2], "released-question", 240)
        db.ledger_release(released["id"], "test")

        def read(actor):
            response = self.get("/workspace/allowance", actor, org=org)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        owner, other = read(self.owner), read(members[0])
        self.assertEqual(owner["scope"], "member")
        self.assertEqual([owner["questions"][k]["used_percent"] for k in ("five_hour", "week")], [100, 50])
        self.assertEqual([other["questions"][k]["used_percent"] for k in ("five_hour", "week")], [0, 0])
        self.assertEqual(owner["organization"], other["organization"])
        self.assertEqual(owner["organization"]["members"], 5)
        self.assertEqual([owner["organization"]["questions"][k]["used_percent"] for k in ("five_hour", "week")], [20, 10])

        db.ledger_settle(held["id"], 1, 19, 0, 0, 0, False)
        db.membership_leave(org, members[1]["id"])
        after_leave = read(self.owner)["organization"]
        self.assertEqual(after_leave["members"], 4)
        self.assertEqual(after_leave["questions"]["five_hour"]["used_percent"], 26)  # 419 / 1600, including the leaver
        self.join(org, self.person(5))
        self.assertEqual(read(self.owner)["organization"]["members"], 5)
        self.assertEqual(self.get("/workspace/allowance", self.owner).content, personal_before)


if __name__ == "__main__":
    unittest.main()
