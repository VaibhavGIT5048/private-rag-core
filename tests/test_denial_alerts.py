"""Epic 03, T3.1.6: a burst of refused requests by one person raises one alert.

The alert is an `events` row of type `security.denial_burst` (so it shows in the admin console's activity feed) plus one structured
warning in the server log. Its existence is its own state: a person with such a row from the last hour is not alerted again, so
there is no flag to drift. Two refusals of one person arriving together must not both alert. The alert names the person and a
count, never a workspace, a resource or any content."""
import json
import threading
import unittest
from datetime import datetime, timedelta, timezone

import structlog

from APP import db
from tests.test_rls import Rls, needs_server


def rows(sql, params=()):
    with db._connect(owner=True) as conn:
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def refuse(actor, times=1):
    for _ in range(times):
        db.record_denial(actor, "document", "read_document", "not_a_member")


def alerts(actor=None):
    where, args = ("AND user_id = ?", (actor,)) if actor else ("", ())
    return rows(f"SELECT user_id, email, detail FROM events WHERE type = 'security.denial_burst' {where} ORDER BY id", args)


def minutes_ago(n):
    return (datetime.now(timezone.utc) - timedelta(minutes=n)).isoformat()


@needs_server
class DenialBursts(Rls):
    def test_one_below_the_threshold_raises_nothing_and_the_threshold_raises_one_alert(self):
        refuse(self.b, db.DENIAL_BURST_REFUSALS - 1)
        self.assertEqual(alerts(), [])
        refuse(self.b)
        [(user, email, detail)] = alerts()
        self.assertEqual((user, email), (self.b, "b@example.invalid"))
        self.assertEqual(json.loads(detail), {"refusals": db.DENIAL_BURST_REFUSALS, "minutes": db.DENIAL_BURST_MINUTES})

    def test_a_burst_alerts_once_not_on_every_further_refusal(self):
        refuse(self.b, db.DENIAL_BURST_REFUSALS + 8)
        self.assertEqual(len(alerts(self.b)), 1)

    def test_refusals_older_than_the_window_do_not_count(self):
        refuse(self.b, db.DENIAL_BURST_REFUSALS - 2)
        rows_before = rows("SELECT COUNT(*) FROM denials")
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE denials SET at = ?", (minutes_ago(db.DENIAL_BURST_MINUTES + 5),))
        refuse(self.b, 5)                                      # 18 old + 5 new: only the 5 are in the window
        self.assertEqual((alerts(), rows_before), ([], [(db.DENIAL_BURST_REFUSALS - 2,)]))

    def test_each_person_is_counted_on_their_own(self):
        refuse(self.a, db.DENIAL_BURST_REFUSALS - 1)
        refuse(self.b, db.DENIAL_BURST_REFUSALS - 1)
        self.assertEqual(alerts(), [])
        refuse(self.a)
        self.assertEqual([r[0] for r in alerts()], [self.a])

    def test_a_person_alerts_again_once_the_quiet_period_has_passed(self):
        refuse(self.b, db.DENIAL_BURST_REFUSALS)
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE events SET at = ? WHERE type = 'security.denial_burst'", (minutes_ago(db.DENIAL_ALERT_QUIET_MINUTES + 1),))
        refuse(self.b)
        self.assertEqual(len(alerts(self.b)), 2)

    def test_the_alert_is_one_structured_warning_that_holds_no_content(self):
        with structlog.testing.capture_logs() as logged:
            refuse(self.b, db.DENIAL_BURST_REFUSALS + 3)
        warnings = [entry for entry in logged if entry["event"] == "denial_burst"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["log_level"], "warning")
        self.assertEqual(set(warnings[0]) - {"event", "log_level"}, {"actor_id", "refusals", "minutes"})
        self.assertEqual(warnings[0]["actor_id"], self.b)

    def test_the_alert_shows_in_the_admin_activity_feed(self):
        refuse(self.b, db.DENIAL_BURST_REFUSALS)
        with db.as_service():
            [event] = db.list_events(types=["security."])
        self.assertEqual((event["type"], event["user_id"]), ("security.denial_burst", self.b))

    def test_two_refusals_of_one_person_arriving_together_alert_once(self):
        refuse(self.b, db.DENIAL_BURST_REFUSALS - 2)
        gate = threading.Barrier(2)
        def late_refusal():
            gate.wait()
            refuse(self.b)
        threads = [threading.Thread(target=late_refusal) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(alerts(self.b)), 1)


if __name__ == "__main__":
    unittest.main()
