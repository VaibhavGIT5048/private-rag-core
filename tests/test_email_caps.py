"""The email caps are taken all or none, atomically.

They used to be checked all, then taken all, so sends arriving together could pass a cap. throttle.take_all takes
them under a process and Redis lock, and a refused send uses none of them.
"""

import threading
from unittest.mock import patch

from APP.auth import email as mail
from tests.test_review_signin import Base


class EmailCapsAreTakenAtomicallyTest(Base):
    def test_a_full_cap_uses_none_of_the_others(self):
        with patch.dict("os.environ", {"EMAIL_PER_RECIPIENT_HOURLY": "1"}):
            self.assertIsNone(mail._take_caps("a@example.org", "x", user_facing=True, anonymous=True, admin_notice=False))
            self.assertEqual(mail._take_caps("a@example.org", "x", user_facing=True, anonymous=True, admin_notice=False),
                             "per-recipient hourly cap")
            # The daily per-recipient cap was not used by the refused send: 19 more fit in the day.
            with patch.dict("os.environ", {"EMAIL_PER_RECIPIENT_HOURLY": "100"}):
                taken = sum(mail._take_caps("a@example.org", "x", user_facing=True, anonymous=True, admin_notice=False) is None
                            for _ in range(25))
            self.assertEqual(taken, 19)

    def test_sends_together_never_pass_a_cap(self):
        results, start = [], threading.Barrier(12)

        def one():
            start.wait()
            results.append(mail._take_caps("b@example.org", "x", user_facing=True, anonymous=True, admin_notice=False))

        with patch.dict("os.environ", {"EMAIL_PER_RECIPIENT_HOURLY": "5"}):
            threads = [threading.Thread(target=one) for _ in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(results.count(None), 5)
