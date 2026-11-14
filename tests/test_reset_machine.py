"""Password reset as one machine: requested, then completed (or not).

The request used to look the account up by the exact spelling typed, while the
reset itself accepted any spelling of the same inbox (lower case, Gmail dots,
"+tag"). So "Member@Gmail.com" silently sent nothing. Neither step was audited.
Now both steps find the account the same way, the link goes to the address on
the account, and each step leaves an event; the completion's event is written
in the same transaction as the new password, so one never exists without the other.
"""

import json
from unittest.mock import patch

import APP.main as main_module
from APP import auth, db
from tests.test_password_reset import PasswordResetTestBase

NEW_PASSWORD = "Velvet-Harbor-73x"


class ResetRequestFindsTheAccountTest(PasswordResetTestBase):
    def events(self, kind):
        return [dict(e) for e in db.list_events(types=[kind])]

    def test_any_spelling_of_the_inbox_gets_the_link_at_the_accounts_address(self):
        self._create_password_user("member@gmail.com")
        for spelling in ("Member@Gmail.com", "mem.ber@gmail.com", "member+work@gmail.com"):
            with self.subTest(spelling=spelling):
                self.sent_reset_emails.clear()
                main_module.throttle.reset()      # the per-address cooldown is not what this tests
                self.assertEqual(self._request_reset(spelling).status_code, 202)
                self.assertEqual([to for to, _ in self.sent_reset_emails], ["member@gmail.com"])

    def test_a_link_that_is_sent_is_audited_and_names_no_token(self):
        user_id = self._create_password_user("member@gmail.com")
        self._request_reset("Member@Gmail.com")
        [event] = self.events("auth.password_reset_requested")
        self.assertEqual((event["user_id"], event["email"]), (user_id, "member@gmail.com"))
        token = self._latest_token_for("member@gmail.com")
        self.assertNotIn(token, json.dumps(event))

    def test_an_unknown_address_sends_nothing_and_records_nothing(self):
        self.assertEqual(self._request_reset("nobody@gmail.com").status_code, 202)
        self.assertEqual(self.sent_reset_emails, [])
        self.assertEqual(self.events("auth.password_reset_requested"), [])


class ResetCompletionIsAuditedTest(PasswordResetTestBase):
    def _reset(self, email, token):
        return self.client.post("/auth/reset-password", json={"email": email, "token": token, "new_password": NEW_PASSWORD})

    def _token(self, user_id):
        token = auth.generate_reset_token()
        db.create_password_reset_token(user_id, auth.hash_reset_token(token))
        return token

    def test_a_completed_reset_leaves_one_event(self):
        user_id = self._create_password_user("member@gmail.com")
        self.assertEqual(self._reset("member@gmail.com", self._token(user_id)).status_code, 200)
        [event] = [dict(e) for e in db.list_events(types=["auth.password_reset"])]
        self.assertEqual((event["user_id"], event["email"]), (user_id, "member@gmail.com"))

    def test_a_refused_reset_leaves_no_event(self):
        self._create_password_user("member@gmail.com")
        self.assertEqual(self._reset("member@gmail.com", "x" * 43).status_code, 400)
        self.assertEqual(list(db.list_events(types=["auth.password_reset"])), [])

    def test_the_new_password_and_its_event_are_written_together_or_not_at_all(self):
        user_id = self._create_password_user("member@gmail.com", password="originalpass1")
        token = self._token(user_id)
        with patch.object(db, "_record_event_in", side_effect=RuntimeError("events table unavailable")):
            with self.assertRaises(RuntimeError):
                db.reset_password_with_token(user_id, auth.hash_reset_token(token), auth.hash_password(NEW_PASSWORD),
                                             email="member@gmail.com")
        # Nothing moved: the link still works and the old password still signs in.
        self.assertTrue(db.reset_token_is_live(user_id, auth.hash_reset_token(token)))
        self.assertTrue(auth.verify_password("originalpass1", db.get_user_by_id(user_id)["password_hash"]))
