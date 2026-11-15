"""The admin console and the workspace never share a session.

Both call the same API host with credentials, so one cookie used to serve
both: an admin signing in to the console in a browser where someone uses the
workspace replaced that person's session, and signing out of either ended
both. Now a sign-in from the console (X-Citely-Client: admin) gets its own
cookie, citely_admin_session, sent only to /admin/*; /admin/* reads only that
cookie, every other route reads only citely_session, and each has its own
logout.
"""

from http.cookies import SimpleCookie

from APP import auth, db
from tests.test_review_signin import ADMIN, STRONG, Base

ADMIN_CLIENT = {"X-Citely-Client": "admin"}


def cookies_set(response):
    jar = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        jar.load(header)
    return jar


class AdminSessionTest(Base):
    env = {"LOGIN_EMAIL_CODE": "off"}

    def setUp(self):
        super().setUp()
        self.admin = self.member(ADMIN)

    def admin_login(self):
        return self.client.post("/auth/login", headers=ADMIN_CLIENT, json={"email": ADMIN, "password": STRONG})

    def test_a_console_sign_in_gets_its_own_cookie_scoped_to_admin_routes(self):
        r = self.admin_login()
        self.assertEqual(r.status_code, 200, r.text)
        jar = cookies_set(r)
        self.assertNotIn(auth.SESSION_COOKIE, jar)
        cookie = jar[auth.ADMIN_SESSION_COOKIE]
        self.assertEqual(cookie["path"], "/admin")
        self.assertTrue(cookie["httponly"] and cookie["secure"])
        self.assertEqual(cookie["samesite"].lower(), "lax")

    def test_the_console_session_opens_admin_routes_only(self):
        self.admin_login()
        self.assertEqual(self.client.get("/admin/overview").status_code, 200)
        self.assertEqual(self.client.get("/me").status_code, 401)
        self.assertEqual(self.client.get("/documents").status_code, 401)

    def test_a_workspace_session_never_opens_admin_routes(self):
        r = self.client.post("/auth/login", json={"email": ADMIN, "password": STRONG})
        self.assertIn(auth.SESSION_COOKIE, cookies_set(r))
        self.assertEqual(self.client.get("/me").status_code, 200)
        self.assertEqual(self.client.get("/admin/overview").status_code, 401)

    def test_both_live_side_by_side_and_end_separately(self):
        self.member("judge@example.org")
        self.client.post("/auth/login", json={"email": "judge@example.org", "password": STRONG})
        self.admin_login()
        self.assertEqual(self.client.get("/me").json()["email"], "judge@example.org")   # the workspace user stays themselves
        self.assertEqual(self.client.get("/admin/overview").status_code, 200)

        r = self.client.post("/admin/session/logout")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(cookies_set(r)[auth.ADMIN_SESSION_COOKIE]["max-age"], "0")
        self.assertEqual(self.client.get("/admin/overview").status_code, 401)
        self.assertEqual(self.client.get("/me").json()["email"], "judge@example.org")

        self.admin_login()
        self.assertEqual(self.client.post("/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/me").status_code, 401)
        self.assertEqual(self.client.get("/admin/overview").status_code, 200)

    def test_a_console_logout_revokes_the_token_itself(self):
        self.admin_login()
        token = self.client.cookies.get(auth.ADMIN_SESSION_COOKIE)
        self.client.post("/admin/session/logout")
        replay = self.client.get("/admin/overview", headers={"Cookie": f"{auth.ADMIN_SESSION_COOKIE}={token}"})
        self.assertEqual(replay.status_code, 401)
        self.assertEqual([e["type"] for e in map(dict, db.list_events(types=["auth.logout"]))], ["auth.logout"])

    def test_a_console_logout_without_a_session_is_refused(self):
        self.assertEqual(self.client.post("/admin/session/logout").status_code, 401)

    def test_the_browser_may_send_the_client_header(self):
        r = self.client.options("/auth/login", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
                                                        "Access-Control-Request-Headers": "content-type,x-citely-client"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("x-citely-client", r.headers.get("access-control-allow-headers", "").lower())


class MeIsTheIdentity(Base):
    def test_me_says_who_is_signed_in_and_whether_the_current_policy_is_accepted(self):
        user = self.member(privacy=None)
        body = self.client.get("/me", headers=self.headers(user)).json()
        self.assertEqual((body["id"], body["email"], body["status"], body["privacy_policy_accepted"]),
                         (user["id"], "judge@example.org", "approved", False))
        from APP.main import PRIVACY_POLICY_VERSION
        self.client.post("/auth/accept-privacy-policy", headers=self.headers(user), json={"version": PRIVACY_POLICY_VERSION})
        self.assertTrue(self.client.get("/me", headers=self.headers(user)).json()["privacy_policy_accepted"])
