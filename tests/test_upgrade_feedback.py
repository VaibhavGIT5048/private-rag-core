"""Upgrade feedback is sent once and becomes visible to an administrator."""

from uuid import uuid4

from tests import test_admin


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
