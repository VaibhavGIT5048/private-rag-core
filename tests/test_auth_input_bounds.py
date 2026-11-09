"""Auth inputs are bounded, and long passwords work.

Most auth routes took an email of any length (the reset one kept it in memory
forever), and login a password of any length. And bcrypt 5 refuses passwords
over 72 bytes outright, while Citely allows up to 128 characters: sign-up,
reset and login with a long password were server errors, and on login only
for an account that exists.
"""

from tests.test_review_signin import Base
from tests.signup_helpers import SIGNUP_ID

LONG_EMAIL = "a" * 250 + "@x.io"            # 255 characters: one over the limit for an address
LONG_PASSWORD = "Velvet-Harbor-73x-" * 6      # 108 characters: over bcrypt's 72 bytes, under Citely's 128


class EmailLengthTest(Base):
    def test_every_auth_route_refuses_an_over_long_address(self):
        bodies = {
            "/auth/login": {"email": LONG_EMAIL, "password": "x"},
            "/auth/verify-otp": {"email": LONG_EMAIL, "code": "123456", "signup_id": SIGNUP_ID},
            "/auth/resend-otp": {"email": LONG_EMAIL, "signup_id": SIGNUP_ID},
            "/auth/request-password-reset": {"email": LONG_EMAIL},
            "/auth/reset-password": {"email": LONG_EMAIL, "token": "x" * 43, "new_password": "x"},
            "/auth/signup": {"email": LONG_EMAIL, "password": "x", "signup_id": SIGNUP_ID},
        }
        for path, body in bodies.items():
            with self.subTest(path):
                self.assertEqual(self.client.post(path, json=body).status_code, 422)

    def test_login_refuses_an_over_long_password(self):
        self.assertEqual(self.client.post("/auth/login", json={"email": "a@b.co", "password": "x" * 129}).status_code, 422)


class LongPasswordTest(Base):
    env = {"LOGIN_EMAIL_CODE": "off"}

    def test_a_long_password_signs_up_and_signs_in(self):
        email = "long.password@example.org"
        self.assertEqual(self.client.post("/auth/signup", json={"signup_id": SIGNUP_ID, "email": email, "password": LONG_PASSWORD}).status_code, 201)
        self.assertEqual(self.client.post("/auth/verify-otp", json={"signup_id": SIGNUP_ID, "email": email, "code": self.last("signup-code")[2]}).status_code, 200)
        self.assertEqual(self.client.post("/auth/login", json={"email": email, "password": LONG_PASSWORD}).status_code, 200)

    def test_a_long_wrong_password_is_a_plain_401_for_a_real_account(self):
        self.member()
        r = self.client.post("/auth/login", json={"email": "judge@example.org", "password": "Wrong-" * 20})
        self.assertEqual(r.status_code, 401)
