"""POST /auth/reset-password checks the link before anything else.

It used to look the account up, then check the new password's strength,
then hash it, and only then check the link. So an anonymous caller could
learn which emails have accounts (a weak password got the policy message for
a real account, "invalid link" otherwise) and could make the server run a
bcrypt hash per request with a made-up link. It had no rate limit either.
"""

from unittest.mock import patch

import APP.main as main_module
from APP import auth, db
from tests.test_password_reset import PasswordResetTestBase

FAKE_TOKEN = "x" * 43


class ResetChecksTheLinkFirstTest(PasswordResetTestBase):
    def _reset(self, email, password, token=FAKE_TOKEN):
        return self.client.post("/auth/reset-password", json={"email": email, "token": token, "new_password": password})

    def test_a_made_up_link_never_costs_a_password_hash(self):
        self._create_password_user("member@gmail.com")
        with patch.object(main_module.auth, "hash_password", wraps=auth.hash_password) as hashed:
            r = self._reset("member@gmail.com", "Velvet-Harbor-73x")
        self.assertEqual(r.status_code, 400)
        hashed.assert_not_called()

    def test_a_weak_password_with_a_made_up_link_answers_the_same_for_every_address(self):
        self._create_password_user("member@gmail.com")
        known = self._reset("member@gmail.com", "a")
        main_module.limiter.reset()
        unknown = self._reset("nobody-here@gmail.com", "a")
        # request_id differs per request by design; everything else must match.
        self.assertEqual((known.status_code, known.json()["detail"]), (unknown.status_code, unknown.json()["detail"]))

    def test_a_valid_link_with_a_weak_password_explains_the_rule(self):
        user_id = self._create_password_user("member@gmail.com")
        token = auth.generate_reset_token()
        db.create_password_reset_token(user_id, auth.hash_reset_token(token))
        r = self._reset("member@gmail.com", "a", token)
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("Invalid or expired", r.json()["detail"])
        self.assertEqual(self._reset("member@gmail.com", "Velvet-Harbor-73x", token).status_code, 200)

    def test_the_route_is_rate_limited(self):
        codes = [self._reset("member@gmail.com", "Velvet-Harbor-73x").status_code for _ in range(7)]
        self.assertIn(429, codes)
        self.assertEqual(codes[:5], [400] * 5)
