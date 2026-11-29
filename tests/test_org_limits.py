"""Story A, separate organization limits (docs/EPIC3-ORG-STORY-A-DESIGN.md, section 12).

Two rules, both in the ledger:
1. Inside an organization the daily and hourly limits are counted per member, so one member cannot use up the group's day.
2. The per-person share of the free platform budget has two buckets, personal and organization, so the two never shrink each other;
   the site-wide cap stays one number for everyone, taken under the same lock, so the two buckets together cannot exceed it.
Questions cannot be asked in an organization in Story A, so the ledger is exercised directly with feature="question"."""
import threading
import unittest
from datetime import datetime, timedelta, timezone

from APP import db
from APP.accounts import allowance
from tests.test_rls import Rls, needs_server

NOW = datetime.now(timezone.utc)


class OrgLedger(Rls):
    def setUp(self):
        super().setUp()
        with db.as_service():
            self.owner = self.a
            self.org = db.create_org(self.owner, "Study Group")
            db.membership_join(self.org, self.b, "editor", actor=self.owner)

    def reserve(self, workspace, user, request_id, credits=100, *, limits=None, pool=None, feature="question"):
        return db.ledger_reserve(workspace, user, feature, request_id, 0, 1, credits, 60, limits=limits, pool_limits=pool)

    def day_limit(self, workspace, limit, per_member):
        return db.LedgerLimit("credits_per_day", "credits", limit, NOW - timedelta(hours=1), per_member=per_member)


@needs_server
class PerMemberWindows(OrgLedger):
    def test_limits_for_an_organization_are_per_member_and_for_a_personal_workspace_are_not(self):
        org_limits = allowance.limits_for(self.org, "upload")
        self.assertTrue(org_limits and all(item.per_member for item in org_limits))
        personal = allowance.limits_for(self.a, "upload")
        self.assertTrue(personal and not any(item.per_member for item in personal))

    def test_one_member_reaching_the_limit_does_not_stop_the_other(self):
        limit = [self.day_limit(self.org, 300, per_member=True)]
        for n in range(3):
            self.reserve(self.org, self.a, f"a{n}", 100, limits=limit)
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve(self.org, self.a, "a-over", 100, limits=limit)               # the owner is at their own 300
        self.reserve(self.org, self.b, "b1", 100, limits=limit)                        # the editor still has their whole day

    def test_a_shared_limit_still_adds_everyone_up(self):
        limit = [self.day_limit(self.org, 300, per_member=False)]
        for n in range(2):
            self.reserve(self.org, self.a, f"a{n}", 100, limits=limit)
        self.reserve(self.org, self.b, "b0", 100, limits=limit)
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve(self.org, self.b, "b1", 100, limits=limit)                    # unchanged behaviour for a workspace-wide limit

    def test_a_retry_of_the_same_request_is_still_one_reservation(self):
        limit = [self.day_limit(self.org, 100, per_member=True)]
        first = self.reserve(self.org, self.a, "same", 100, limits=limit)
        again = self.reserve(self.org, self.a, "same", 100, limits=limit)
        self.assertEqual((first["id"], again["created"]), (again["id"], False))


    def test_leaving_and_rejoining_does_not_reset_a_members_window(self):
        limit = [self.day_limit(self.org, 200, per_member=True)]
        self.reserve(self.org, self.b, "b1", 100, limits=limit)
        self.reserve(self.org, self.b, "b2", 100, limits=limit)
        db.membership_leave(self.org, self.b)
        db.membership_join(self.org, self.b, "editor", actor=self.owner)
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve(self.org, self.b, "b3", 100, limits=limit)


@needs_server
class OrganizationConcurrency(OrgLedger):
    def reserve_question(self, user, request, workspace=None):
        workspace = workspace or self.org
        return self.reserve(workspace, user, request, limits=allowance.limits_for(workspace, "question", rates=True))

    def test_distinct_members_can_run_concurrently_but_a_member_can_only_run_one(self):
        first = self.reserve_question(self.a, "owner")
        self.reserve_question(self.b, "editor")
        replay = self.reserve_question(self.a, "owner")
        self.assertEqual(replay["id"], first["id"])
        self.assertFalse(replay["created"])
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve_question(self.a, "second-owner")
        self.assertEqual((caught.exception.key, caught.exception.limit), ("concurrent", 1))
        with self.assertRaises(db.LedgerLimitReached):
            self.reserve_question(self.a, "cross-workspace", workspace=self.a)

    def test_the_effective_member_cap_bounds_the_organization(self):
        with db.as_service():
            third = db.create_user("third@example.invalid", email_verified=True)
            db.membership_join(self.org, third, "editor", actor=self.owner)
            db.set_override(self.org, "members", 2, "test", "exercise a reduced member cap")
        self.reserve_question(self.a, "owner")
        self.reserve_question(self.b, "editor")
        with self.assertRaises(db.LedgerLimitReached) as caught:
            self.reserve_question(third, "third")
        self.assertEqual((caught.exception.key, caught.exception.limit), ("concurrent", 2))


@needs_server
class TwoShares(OrgLedger):
    """pool_limits=(site cap, per-person share). Credits are what a question reserves."""
    POOL = (1000, 500)

    def test_a_person_at_their_personal_share_can_still_use_the_organization_and_the_other_way_round(self):
        roomy = (5000, 500)                                                            # the site has room: only the shares are tested
        self.reserve(self.a, self.a, "p1", 500, pool=roomy)                        # the whole personal share
        with self.assertRaises(db.LedgerLimitReached) as personal:
            self.reserve(self.a, self.a, "p2", 100, pool=roomy)
        self.assertEqual(personal.exception.pool_scope, "share")
        self.reserve(self.org, self.a, "o1", 400, pool=roomy)                      # the organization share is its own
        self.reserve(self.org, self.a, "o2", 100, pool=roomy)
        with self.assertRaises(db.LedgerLimitReached) as org:
            self.reserve(self.org, self.a, "o3", 100, pool=roomy)
        self.assertEqual(org.exception.pool_scope, "share")

    def test_the_site_cap_still_bounds_both_shares_together(self):
        self.reserve(self.a, self.a, "p1", 500, pool=self.POOL)
        self.reserve(self.org, self.a, "o1", 500, pool=self.POOL)                      # the site is now at 1000 of 1000
        with self.assertRaises(db.LedgerLimitReached) as site:
            self.reserve(self.b, self.b, "b1", 100, pool=self.POOL)
        self.assertEqual(site.exception.pool_scope, "daily")

    def test_pool_usage_reports_each_bucket_and_the_site_total(self):
        self.reserve(self.a, self.a, "p1", 200, pool=self.POOL)
        self.reserve(self.org, self.a, "o1", 300, pool=self.POOL)
        since = allowance.windows()["day_start"]
        personal = db.ledger_pool_usage(since, user_id=self.a, scope="personal")
        org = db.ledger_pool_usage(since, user_id=self.a, scope="org")
        self.assertEqual((personal["account"]["question"], org["account"]["question"], personal["site"]["question"]), (200, 300, 500))

    def test_several_organizations_share_one_organization_bucket_so_more_of_them_add_no_budget(self):
        with db.as_service():
            second = db.create_org(self.b, "Second Group")
            db.membership_join(second, self.a, "editor", actor=self.b)
        roomy = (5000, 500)
        self.reserve(self.org, self.a, "o1", 300, pool=roomy)
        self.reserve(second, self.a, "s1", 200, pool=roomy)                              # the same person, another organization
        with self.assertRaises(db.LedgerLimitReached) as refused:
            self.reserve(second, self.a, "s2", 100, pool=roomy)
        self.assertEqual(refused.exception.pool_scope, "share")

    def test_a_personal_and_an_organization_reservation_racing_for_the_last_room_give_exactly_one_winner(self):
        pool = (600, 500)                                                               # room for one 400, not two
        gate, results = threading.Barrier(2), []

        def go(workspace, name):
            gate.wait()
            try:
                self.reserve(workspace, self.a, name, 400, pool=pool)
                results.append("ok")
            except db.LedgerLimitReached as error:
                results.append(error.pool_scope)
        threads = [threading.Thread(target=go, args=(self.a, "race-p")), threading.Thread(target=go, args=(self.org, "race-o"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["daily", "ok"])


if __name__ == "__main__":
    unittest.main()
