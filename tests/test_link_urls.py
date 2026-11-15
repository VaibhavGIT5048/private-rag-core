"""Emailed links carry their secrets in the URL fragment, never the query.

A fragment is not sent to any server, not kept in a referrer and not written to access logs; the page removes it
from the address bar at once (lib/link-token.mjs). The query is all three.
"""

import unittest
from urllib.parse import urlsplit, parse_qs

from APP.auth import email_templates as t

TOKEN = "Zk3-_abcdefghijklmnopqrstuvwxyz0123456789ABC"


class LinkUrlsTest(unittest.TestCase):
    def check(self, url, route):
        parts = urlsplit(url)
        self.assertTrue(parts.path.endswith(route), url)
        self.assertEqual(parts.query, "", url)                      # nothing in the query
        self.assertIn(TOKEN, parts.fragment)
        return parse_qs(parts.fragment)

    def test_sign_up_and_sign_in_links(self):
        self.assertEqual(self.check(t.build_signup_link_url(TOKEN), "/complete-signup/")["token"], [TOKEN])
        self.assertEqual(self.check(t.build_signin_link_url(TOKEN), "/confirm-signin/")["token"], [TOKEN])

    def test_the_reset_link_carries_the_address_and_the_token_in_the_fragment(self):
        found = self.check(t.build_reset_url("a+b@example.org", TOKEN), "/reset-password/")
        self.assertEqual((found["email"], found["token"]), (["a+b@example.org"], [TOKEN]))


if __name__ == "__main__":
    unittest.main()
