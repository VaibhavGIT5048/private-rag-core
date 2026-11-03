"""The demo requester's address goes into a mailto: link in the admin's email.

Addresses may legally contain ? & = % /, which a mailto: link reads as
parameters: "x?bcc=a%40evil.example&subject=Re@example.com" would make
"Email" open a reply with an attacker's Bcc and subject. HTML escaping does
not stop that; the address must be percent-encoded inside the link.
"""

import re
import unittest

from APP.auth import email_templates as t

CRAFTED = "x?bcc=a%40evil.example&subject=Re@example.com"


class MailtoEncodingTest(unittest.TestCase):
    def test_the_address_cannot_add_mailto_parameters(self):
        html = t.access_request_html(name="A", email=CRAFTED, phone="+91 98765 43210", reason="x", review_url="https://x/")
        [href] = [h for h in re.findall(r'href="(mailto:[^"]*)"', html) if t.CONTACT_EMAIL not in h]
        target = href[len("mailto:"):]
        for raw in ("?", "&", "="):
            self.assertNotIn(raw, target)
        self.assertIn("%3F", target)            # the ? is encoded, so the whole value is one address

    def test_a_normal_address_is_unchanged(self):
        html = t.access_request_html(name="A", email="visitor@work.example", phone="+91 98765 43210", reason="x", review_url="https://x/")
        self.assertIn('href="mailto:visitor@work.example"', html)
