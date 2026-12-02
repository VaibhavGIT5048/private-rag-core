"""A long answer must keep the connection busy: the proxy in front (Cloudflare) cuts one that is silent for about 100 seconds.

The stream opens with a line at once and then writes a ping whenever nothing else has been written for HEARTBEAT_S seconds.
Cloudflare's own limit cannot be reproduced here; the test is that a silent run longer than the interval still produces lines.
"""
import json
import time
from unittest.mock import patch

from APP import db
from tests.test_question_once import Base, KEY, answer


class StreamHeartbeatTest(Base):
    def setUp(self):
        super().setUp()
        self.member = self.user("member@example.org")
        self.body = {"document_id": db.create_document(self.member["id"], "a.pdf"), "question": "what is the price",
                     "client_question_id": KEY}

    def stream(self):
        r = self.client.post("/query/stream", headers=self.headers(self.member), json=self.body)
        self.assertEqual(r.status_code, 200, r.text)
        return [json.loads(line) for line in r.text.splitlines() if line]

    def test_a_silent_run_longer_than_the_interval_still_produces_lines(self):
        def slow(*_args, **_kwargs):
            time.sleep(0.5)
            return answer()
        self.service.answer.side_effect = slow
        with patch("APP.main.HEARTBEAT_S", 0.05):
            lines = self.stream()
        kinds = [line["type"] for line in lines]
        self.assertEqual(kinds[0], "started")
        self.assertGreaterEqual(kinds.count("ping"), 3)
        self.assertEqual(kinds[-1], "done")

    def test_a_quick_answer_still_ends_with_done_and_no_pings(self):
        self.service.answer.return_value = answer()
        kinds = [line["type"] for line in self.stream()]
        self.assertEqual((kinds[0], kinds[-1], kinds.count("ping")), ("started", "done", 0))
