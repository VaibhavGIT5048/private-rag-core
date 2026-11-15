"""Sign-up and login do the same expensive work whether or not an account exists.

Both answer the same words either way, but sign-up skipped the password hash
for an existing account and login skipped bcrypt for an unknown one. A hash
takes a measurable fraction of a second, so response time told a stranger
which addresses have accounts.
"""

from unittest.mock import patch

import APP.main as main_module
from APP import auth
from tests.test_review_signin import STRONG, Base


class SignupTimingTest(Base):
    def _answer(self, email):
        with patch.object(main_module.auth, "hash_password", wraps=auth.hash_password) as hashed:
            r = self.client.post("/auth/signup", json={"email": email})
        return r.status_code, r.json(), hashed.call_count

    def test_the_answer_and_the_work_are_the_same_whether_or_not_the_account_exists(self):
        self.member("existing@example.org")
        known = self._answer("existing@example.org")
        main_module.throttle.reset()
        main_module.limiter.reset()
        unknown = self._answer("brand.new@example.org")
        self.assertEqual(known[:2], unknown[:2])
        self.assertEqual((known[2], unknown[2]), (0, 0))              # no password is taken or hashed at sign-up now


class LoginTimingTest(Base):
    def _checks_for(self, email):
        with patch.object(main_module.auth, "verify_password", wraps=auth.verify_password) as checked:
            r = self.client.post("/auth/login", json={"email": email, "password": "Wrong-Password-99"})
        return r.status_code, checked.call_count

    def test_an_unknown_address_costs_the_same_password_check_as_a_real_one(self):
        self.member("existing@example.org")
        self.assertEqual(self._checks_for("existing@example.org"), (401, 1))
        self.assertEqual(self._checks_for("nobody.here@example.org"), (401, 1))

    def test_an_account_without_a_password_costs_the_same_check(self):
        from APP import db
        db.create_user("oauth.only@example.org", email_verified=True)
        self.assertEqual(self._checks_for("oauth.only@example.org"), (401, 1))
