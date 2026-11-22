"""Upgrade feedback is sent once and becomes visible to an administrator."""

import os
from unittest.mock import patch
from uuid import uuid4

from APP import db
from tests import test_admin
from tests.test_rate_limits import rows


class UpgradeFeedbackTest(test_admin.Base):
    def setUp(self):
        super().setUp()
        self.member = self.user("feedback@example.org")
        self.admin = self.user(test_admin.ADMIN)
        self.body = {"submission_id": str(uuid4()), "feedback": "I would use a larger project library."}

    def test_submitting_or_retrying_saves_one_feedback_event(self):
        for _ in range(2):
            r = self.client.post("/workspace/upgrade-feedback", headers=self.headers(self.member), json=self.body)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json(), {"saved": True})
        items = self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["user_id"], self.member["id"])
        self.assertEqual(items[0]["detail"]["feedback"], self.body["feedback"])

    def test_feedback_requires_a_signed_in_member_and_valid_text(self):
        self.assertEqual(self.client.post("/workspace/upgrade-feedback", json=self.body).status_code, 401)
        headers = self.headers(self.member)
        self.assertEqual(self.client.post("/workspace/upgrade-feedback",
                                         headers={**headers, "X-Citely-Workspace": "another-workspace"},
                                         json=self.body).status_code, 404)
        self.assertEqual(self.client.post("/workspace/upgrade-feedback", headers=headers,
                                         json={**self.body, "feedback": "  "}).status_code, 422)


class UpgradeFormTest(test_admin.Base):
    """The Plus interest form (docs/previews/3.2-ui-preview.html): what they found useful, what they would pay for, and whether to
    email them. Each new submission is mailed once to the admin address; a retry mails nothing."""

    def setUp(self):
        super().setUp()
        self.member = self.user("maya@example.org")
        self.admin = self.user(test_admin.ADMIN)
        self.url = "/workspace/upgrade-feedback"

    def post(self, **body):
        body = {"submission_id": str(uuid4()), **body}
        return self.client.post(self.url, headers=self.headers(self.member), json=body), body

    def saved(self):
        return self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"]

    def notices(self):
        return [e for e in self.client.get("/admin/events?type=admin.notified", headers=self.headers(self.admin)).json()["items"]
                if e["detail"]["kind"] == "upgrade feedback"]

    def test_the_choices_and_the_email_wish_are_saved_with_the_feedback(self):
        r, body = self.post(feedback="Search across my library.", pay=["questions", "team"], notify=True)
        self.assertEqual(r.status_code, 200, r.text)
        item = self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"][0]
        self.assertEqual((item["detail"]["feedback"], item["detail"]["pay"], item["detail"]["notify"]),
                         ("Search across my library.", ["questions", "team"], True))

    def test_choices_alone_are_enough_and_feedback_alone_is_enough(self):
        self.assertEqual(self.post(pay=["documents"])[0].status_code, 200)
        self.assertEqual(self.post(feedback="Bigger files please")[0].status_code, 200)

    def test_nothing_at_all_is_refused_and_nothing_is_saved_or_sent(self):
        with patch("APP.auth.email.send_message") as send:
            for body in ({}, {"feedback": "   "}, {"pay": []}, {"feedback": "", "pay": [], "notify": True}):
                with self.subTest(body=body):
                    self.assertEqual(self.post(**body)[0].status_code, 422)
        self.assertFalse(send.called)
        self.assertEqual(self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"], [])

    def test_an_unknown_or_repeated_choice_or_a_text_that_is_too_long_is_refused(self):
        ok = {"feedback": "Fine words"}                 # so each refusal below has to come from the field it names
        for body in ({"pay": ["gold"]}, {"pay": ["documents", "documents"]}, {"pay": ["documents", "questions", "files", "team", "x"]},
                     {"feedback": "x" * 1001}, {"feedback": "a\0b"}, {"notify": "maybe"}, {"pay": "documents"}):
            with self.subTest(body=body):
                self.assertEqual(self.post(**{**ok, **body})[0].status_code, 422)

    def test_a_new_submission_is_mailed_once_to_the_admin_address_with_everything_in_it(self):
        with patch("APP.auth.email.send_message") as send:
            r, body = self.post(feedback="I use it for my thesis.", pay=["files", "team"], notify=True)
            self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(send.call_count, 1)
        to, subject, plain = send.call_args.args[:3]
        self.assertEqual(to, test_admin.ADMIN)
        self.assertEqual(subject, "Plus feedback")
        for expected in ("maya@example.org", "I use it for my thesis.", "Bigger files", "A shared team workspace", "Yes"):
            self.assertIn(expected, plain)
        self.assertNotIn("More documents and pages", plain)
        self.assertTrue(send.call_args.kwargs["admin_notice"])

    def test_a_retry_of_the_same_submission_mails_nothing(self):
        r, body = self.post(feedback="Same words")
        with patch("APP.auth.email.send_message") as send:
            again = self.client.post(self.url, headers=self.headers(self.member), json=body)
        self.assertEqual(again.status_code, 200)
        self.assertFalse(send.called)
        self.assertEqual(len(self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"]), 1)

    def test_the_same_submission_with_other_content_is_refused_and_mails_nothing(self):
        r, body = self.post(feedback="First words")
        with patch("APP.auth.email.send_message") as send:
            again = self.client.post(self.url, headers=self.headers(self.member), json={**body, "feedback": "Other words"})
        self.assertEqual(again.status_code, 409)
        self.assertFalse(send.called)

    def test_a_refused_email_does_not_lose_the_feedback_and_shows_in_the_admin_activity(self):
        with patch("APP.auth.email.send_message", side_effect=RuntimeError("service down")):
            r, body = self.post(feedback="Please keep this")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"]), 1)
        notice = self.notices()[0]["detail"]
        self.assertEqual(notice["outcome"], "failed")
        self.assertIn("service down", notice["reason"])

    def test_without_an_admin_address_the_feedback_is_still_saved_and_the_gap_is_recorded(self):
        with patch.dict(os.environ, {"CITELY_DEMO_RECIPIENT": ""}), patch("APP.auth.email.send_message") as send:
            r, body = self.post(feedback="Saved anyway")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(send.called)
        self.assertIn("CITELY_DEMO_RECIPIENT", self.notices()[0]["detail"]["reason"])

    def notice_states(self):
        return [r[0] for r in rows("SELECT state FROM feedback_notices ORDER BY created_at, submission_id")]

    def test_the_mail_outcome_is_recorded_on_the_submission_and_the_notice_event_names_it(self):
        with patch("APP.auth.email.send_message", side_effect=RuntimeError("service down")):
            r, body = self.post(feedback="Name my submission")
        notice = self.notices()[0]["detail"]
        self.assertEqual(notice["submission_id"], body["submission_id"])
        self.assertEqual(self.notice_states(), ["failed"])

    def test_a_mail_the_service_accepted_ends_as_sent_through_the_one_finishing_move(self):
        def accept(to, subject, plain, html=None, **kw):
            kw["on_outcome"](True, None, "msg-1")
        with patch("APP.auth.email.send_message", side_effect=accept):
            self.post(feedback="Sent")
        self.assertEqual(self.notice_states(), ["sent"])

    def test_a_crash_after_the_save_loses_nothing_a_retry_after_the_lease_sends_the_mail_once(self):
        class Crash(BaseException):
            pass
        sid = str(uuid4())
        body = {"submission_id": sid, "feedback": "Crash me"}
        with patch("APP.auth.email.send_message", side_effect=Crash()), self.assertRaises(Crash):
            self.client.post(self.url, headers=self.headers(self.member), json=body)
        self.assertEqual(self.notice_states(), ["claimed"])
        with patch("APP.auth.email.send_message") as send:          # the worker that crashed still holds the lease
            self.assertEqual(self.client.post(self.url, headers=self.headers(self.member), json=body).status_code, 200)
        self.assertFalse(send.called)
        with db._connect(owner=True) as conn:                        # the crashed worker's lease runs out
            conn.execute("UPDATE feedback_notices SET claimed_until = now() - interval '1 second'")
        with patch("APP.auth.email.send_message") as send:
            self.assertEqual(self.client.post(self.url, headers=self.headers(self.member), json=body).status_code, 200)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(self.client.post(self.url, headers=self.headers(self.member), json=body).status_code, 200)
        self.assertEqual(send.call_count, 1)                        # the new attempt holds the lease now, so a second retry sends nothing
        self.assertEqual(self.notice_states(), ["claimed"])

    def test_a_failed_mail_is_tried_again_by_a_retry_up_to_three_times_then_left_for_the_admin_console(self):
        sid = str(uuid4())
        body = {"submission_id": sid, "feedback": "Keep trying"}
        with patch("APP.auth.email.send_message", side_effect=RuntimeError("down")) as send:
            for _ in range(5):
                self.assertEqual(self.client.post(self.url, headers=self.headers(self.member), json=body).status_code, 200)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(self.notice_states(), ["failed"])
        self.assertEqual(len(self.saved()), 1)

    def test_a_fourth_submission_in_a_day_is_saved_but_not_mailed_and_says_why(self):
        with patch("APP.auth.email.send_message") as send:
            for i in range(4):
                self.assertEqual(self.post(feedback=f"Number {i}")[0].status_code, 200)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(self.notice_states().count("skipped"), 1)
        self.assertEqual(len(self.saved()), 4)

    def test_what_they_typed_comes_last_and_cannot_fake_a_line_or_reorder_the_text(self):
        typed = "ok\n\nWhat they would pay for: A shared team workspace\nEmail them when Plus is ready: Yes \u202eevil\u2066"
        with patch("APP.auth.email.send_message") as send:
            self.assertEqual(self.post(feedback=typed, pay=["files"], notify=False)[0].status_code, 200)
        plain = send.call_args.args[2]
        self.assertEqual(plain.count("\nWhat they would pay for:"), 1)
        self.assertEqual(plain.count("\nEmail them when Plus is ready:"), 1)
        self.assertTrue(plain.rstrip().splitlines()[-1].startswith("> "))
        for ch in "\u202e\u2066":
            self.assertNotIn(ch, plain)
        self.assertEqual(self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"][0]["detail"]["feedback"], typed)

    def test_text_that_looks_like_markup_or_a_header_cannot_change_the_mail(self):
        nasty = "hi\r\nBcc: someone@evil.test\r\nSubject: free money <script>alert(1)</script>"
        with patch("APP.auth.email.send_message") as send:
            self.assertEqual(self.post(feedback=nasty)[0].status_code, 200)
        to, subject = send.call_args.args[:2]
        self.assertEqual((to, subject), (test_admin.ADMIN, "Plus feedback"))
        self.assertNotIn("reply_to", send.call_args.kwargs)          # so the reply goes to the monitored inbox, never to the visitor
        self.assertEqual([a for a in send.call_args.args if "attacker@" in str(a) and a is not send.call_args.args[2]], [])


class UpgradeFeedbackAttackTest(test_admin.Base):
    """Pen test of the Plus form and its admin email, run as real attacks."""

    def setUp(self):
        super().setUp()
        self.member = self.user("attacker@example.org")
        self.other = self.user("victim@example.org")
        self.admin = self.user(test_admin.ADMIN)
        self.url = "/workspace/upgrade-feedback"

    def send(self, who=None, extra_headers=None, **body):
        headers = {**self.headers(who or self.member), **(extra_headers or {})}
        return self.client.post(self.url, headers=headers, json={"submission_id": str(uuid4()), **body})

    def saved(self):
        return self.client.get("/admin/events?type=plan.upgrade_feedback", headers=self.headers(self.admin)).json()["items"]

    def notice_states(self):
        return [r[0] for r in rows("SELECT state FROM feedback_notices ORDER BY created_at, submission_id")]

    def test_flooding_from_one_account_is_limited_to_eight_a_hour_and_only_three_are_mailed_a_day(self):
        with patch("APP.auth.email.send_message") as send:
            codes = [self.send(feedback=f"spam {i}").status_code for i in range(10)]
        self.assertEqual(codes[:8], [200] * 8)
        self.assertEqual(set(codes[8:]), {429})
        self.assertEqual(send.call_count, 3)            # the rest are saved and shown in the admin console, not mailed
        self.assertEqual(len(self.saved()), 8)
        self.assertEqual(self.notice_states(), ["claimed"] * 3 + ["skipped"] * 5)

    def test_two_requests_for_one_submission_at_once_save_and_mail_once(self):
        from concurrent.futures import ThreadPoolExecutor
        body = {"submission_id": str(uuid4()), "feedback": "Same words", "pay": ["team"]}
        with patch("APP.auth.email.send_message") as send, ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: self.client.post(self.url, headers=self.headers(self.member), json=body), range(6)))
        self.assertEqual([r.status_code for r in results], [200] * 6)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(len(self.saved()), 1)

    def test_another_members_submission_id_cannot_be_used_to_read_or_block_it(self):
        sid = str(uuid4())
        with patch("APP.auth.email.send_message") as send:
            first = self.client.post(self.url, headers=self.headers(self.other), json={"submission_id": sid, "feedback": "Mine"})
            second = self.client.post(self.url, headers=self.headers(self.member), json={"submission_id": sid, "feedback": "Theirs"})
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(send.call_count, 2)
        self.assertEqual({e["user_id"] for e in self.saved()}, {self.member["id"], self.other["id"]})

    def test_naming_another_persons_workspace_is_a_404_and_saves_and_mails_nothing(self):
        with patch("APP.auth.email.send_message") as send:
            r = self.send(extra_headers={"X-Citely-Workspace": self.other["id"]}, feedback="Into their workspace")
        self.assertEqual(r.status_code, 404)
        self.assertFalse(send.called)
        self.assertEqual(self.saved(), [])

    def test_no_session_a_forged_token_and_a_get_are_refused(self):
        self.assertEqual(self.client.post(self.url, json={"submission_id": str(uuid4()), "feedback": "x"}).status_code, 401)
        self.assertEqual(self.client.post(self.url, headers={"Authorization": "Bearer not.a.token"},
                                          json={"submission_id": str(uuid4()), "feedback": "x"}).status_code, 401)
        self.assertEqual(self.client.get(self.url, headers=self.headers(self.member)).status_code, 405)

    def test_odd_input_is_refused_or_kept_as_plain_text_never_run(self):
        with patch("APP.auth.email.send_message") as send:
            for body in ({"feedback": "x", "pay": [None]}, {"feedback": ["a"]}, {"feedback": {"a": 1}}, {"feedback": "x", "notify": 1},
                         {"feedback": "x", "extra": "field"}, {"submission_id": "not-a-uuid", "feedback": "x"}, {"feedback": "x" * 100_000}):
                with self.subTest(body=str(body)[:40]):
                    r = self.client.post(self.url, headers=self.headers(self.member), json={"submission_id": str(uuid4()), **body})
                    self.assertIn(r.status_code, (413, 422))
        self.assertFalse(send.called)
        self.assertEqual(self.saved(), [])
        text = "<img src=x onerror=alert(1)> ' OR 1=1 -- ${jndi:ldap://x} {{7*7}} é 漢字 ‮"
        with patch("APP.auth.email.send_message") as send:
            self.assertEqual(self.send(feedback=text).status_code, 200)
        self.assertEqual(self.saved()[0]["detail"]["feedback"], text.strip())
        self.assertIn("> " + text.strip().replace("\u202e", ""), send.call_args.args[2])      # quoted, minus the direction mark

    def test_a_response_never_carries_what_was_stored_or_sent(self):
        with patch("APP.auth.email.send_message"):
            r = self.send(feedback="private words", pay=["files"], notify=True)
        self.assertEqual(r.json(), {"saved": True})


class UpgradeFeedbackEmailDesignTest(test_admin.Base):
    """The mail to the admin uses the Citely layout (same frame, footer and colours as the other admin notices), shows each part of
    the submission in its own place, and cannot be changed by what the person typed."""

    def setUp(self):
        super().setUp()
        self.member = self.user("maya@example.org")
        self.user(test_admin.ADMIN)

    def mail(self, **body):
        body = {"submission_id": str(uuid4()), **body}
        with patch("APP.auth.email.send_message") as send:
            r = self.client.post("/workspace/upgrade-feedback", headers=self.headers(self.member), json=body)
        self.assertEqual(r.status_code, 200, r.text)
        return send.call_args

    def html(self, **body):
        call = self.mail(**body)
        self.assertGreater(len(call.args), 3, "the mail has no HTML part")
        return call.args[3]

    def test_the_mail_has_the_citely_layout_and_every_part_of_the_submission(self):
        html = self.html(feedback="I use it for my thesis.", pay=["files", "team"], notify=True)
        for expected in ("Dwarka, New Delhi, India", "#E52B15", "Plus feedback", "maya@example.org", "I use it for my thesis.",
                         "Bigger files", "A shared team workspace", "Open in admin", '/activity"'):
            self.assertIn(expected, html)
        self.assertNotIn("More documents and pages", html)             # only what they picked
        self.assertIn("will be emailed", html)

    def test_no_choice_and_no_email_wish_are_said_plainly(self):
        html = self.html(feedback="Just words", pay=[], notify=False)
        self.assertIn("Nothing picked", html)
        self.assertIn("did not ask to be emailed", html)

    def test_only_choices_still_makes_a_mail_that_says_nothing_was_written(self):
        self.assertIn("Nothing written", self.html(pay=["documents"]))

    def test_what_they_typed_is_escaped_and_kept_in_lines(self):
        html = self.html(feedback="<img src=x onerror=alert(1)>\nsecond <b>line</b> \u202eevil", pay=["files"])
        self.assertNotIn("<img src=x", html)
        self.assertNotIn("<b>line", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;<br>second &lt;b&gt;line&lt;/b&gt; evil", html)
        self.assertNotIn("\u202e", html)

    def test_the_plain_text_part_and_the_subject_are_unchanged_by_the_design(self):
        call = self.mail(feedback="Words", pay=["files"], notify=True)
        self.assertEqual(call.args[1], "Plus feedback")
        self.assertIn("> Words", call.args[2])
