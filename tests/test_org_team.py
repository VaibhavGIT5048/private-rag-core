"""P7: only the owner sees members' email addresses, and a removal or role change reaches an open desk by the next heartbeat."""

from unittest.mock import patch

from starlette.websockets import WebSocketDisconnect

from APP import db, org_live
from tests.test_org_live import LiveBase


class Team(LiveBase):
    def get(self, path, person):
        return self.client.get(path, headers=self.headers(person))

    def emails(self):
        return [p["email"] for p in (self.owner, self.editor, self.reader)]

    def test_only_the_owner_sees_member_emails(self):
        db.set_display_name(self.editor["id"], "Eddie Editor")
        owner = self.get(f"/orgs/{self.org}/members", self.owner).json()
        self.assertEqual(sorted(m["email"] for m in owner["members"]), sorted(self.emails()))
        for person in (self.editor, self.reader):
            body = self.get(f"/orgs/{self.org}/members", person).json()
            self.assertTrue(all("email" not in m for m in body["members"]), body)
            self.assertNotIn("invitations", body)
            for email in self.emails():
                self.assertNotIn(email, str(body))

    def test_the_library_names_uploaders_and_viewers_without_their_email_for_members(self):
        db.record_document_view(self.doc, self.editor["id"])
        owner = self.get(f"/orgs/{self.org}/library", self.owner)
        self.assertEqual(owner.status_code, 200, owner.text)
        self.assertIn(self.owner["email"], owner.text)
        for person in (self.editor, self.reader):
            answer = self.get(f"/orgs/{self.org}/library", person)
            self.assertEqual(answer.status_code, 200, answer.text)
            for email in self.emails():
                self.assertNotIn(email, answer.text)

    def test_an_upload_in_progress_shows_its_uploaders_avatar(self):
        from APP.accounts import catalog_store
        from APP.ops.jobs import job_store
        from tests.test_avatar_settings import GOOD
        self.assertIsNotNone(catalog_store.write_profile(self.editor["id"], {"avatar": GOOD}, 0))
        with db.as_tenant(self.org, self.editor["id"]):
            job_store.create(self.editor["id"], "chapter-9.pdf")
        answer = self.get(f"/orgs/{self.org}/library", self.reader).json()
        self.assertEqual(answer["uploading"][0]["uploaded_by"]["avatar"], GOOD)

    def test_uploads_in_progress_reach_every_member_and_only_the_owner_sees_the_uploaders_email(self):
        from APP.ops.jobs import job_store
        with db.as_tenant(self.org, self.editor["id"]):
            job = job_store.create(self.editor["id"], "chapter-9.pdf")
        owner = self.get(f"/orgs/{self.org}/library", self.owner).json()
        self.assertEqual([(u["id"], u["filename"], u["status"]) for u in owner["uploading"]], [(job.id, "chapter-9.pdf", "queued")])
        self.assertEqual(owner["uploading"][0]["uploaded_by"]["email"], self.editor["email"])
        self.assertIsInstance(owner["uploading"][0]["started_at"], str)
        for person in (self.editor, self.reader):
            answer = self.get(f"/orgs/{self.org}/library", person)
            self.assertEqual([u["filename"] for u in answer.json()["uploading"]], ["chapter-9.pdf"])
            self.assertIsNone(answer.json()["uploading"][0]["uploaded_by"]["email"])
            for email in self.emails():
                self.assertNotIn(email, answer.text)

    def open_socket(self, person):
        ticket = self.post(self.path, person).json()["ticket"]
        context = self.connect()
        ws = context.__enter__()
        self.addCleanup(lambda: context.__exit__(None, None, None))
        ws.send_json({"t": "auth", "ticket": ticket})
        try:
            first = ws.receive_json()
        except WebSocketDisconnect as closed:
            self.fail(f"closed at hello with {closed.code}")
        self.assertEqual(first["t"], "hello")
        return ws

    def until(self, ws, kind, limit=20):
        for _ in range(limit):
            frame = ws.receive_json()
            if frame["t"] == "ping":
                ws.send_json({"t": "pong"})
            if frame["t"] == kind:
                return frame
        self.fail(f"no {kind} frame")

    def test_a_removed_members_idle_socket_closes_at_the_next_heartbeat(self):
        with patch.object(org_live, "PING_SECONDS", 1):
            ws = self.open_socket(self.reader)
            self.until(ws, "ping")
            db.membership_remove(self.org, self.reader["id"], actor=self.owner["id"])
            with self.assertRaises(WebSocketDisconnect) as closed:
                for _ in range(6):                                     # the client only answers pings; nothing else happens
                    if ws.receive_json()["t"] == "ping":
                        ws.send_json({"t": "pong"})
            self.assertEqual(closed.exception.code, 4403)

    def test_a_changed_role_is_told_to_the_open_socket_once(self):
        with patch.object(org_live, "PING_SECONDS", 1):
            ws = self.open_socket(self.editor)
            db.membership_set_role(self.org, self.editor["id"], "reader", actor=self.owner["id"])
            self.assertEqual(self.until(ws, "role"), {"t": "role", "role": "reader"})
            seen = []
            for _ in range(6):
                frame = ws.receive_json()
                seen.append(frame["t"])
                if frame["t"] == "ping":
                    ws.send_json({"t": "pong"})
            self.assertNotIn("role", seen)

    def test_a_changed_avatar_is_sent_once_to_every_open_socket_at_the_next_heartbeat_and_nothing_else_is(self):
        from APP.accounts import catalog_store
        from tests.test_avatar_settings import GOOD
        with patch.object(org_live, "PING_SECONDS", 1):
            ws = self.open_socket(self.reader)
            self.assertIsNotNone(catalog_store.write_profile(self.editor["id"], {"avatar": GOOD}, 0))
            frame = self.until(ws, "members")
            self.assertEqual(next(m for m in frame["members"] if m["id"] == self.editor["id"])["avatar"], GOOD)
            self.assertNotIn(self.reader["email"], str(frame))
            seen = []
            for _ in range(6):
                got = ws.receive_json()
                seen.append(got["t"])
                if got["t"] == "ping":
                    ws.send_json({"t": "pong"})
            self.assertNotIn("members", seen)                                  # unchanged cards are not sent again

    def test_role_changes_are_owner_only_and_never_touch_the_owner(self):
        path = f"/orgs/{self.org}/members/"
        for person in (self.editor, self.reader, self.outsider):
            got = self.client.patch(path + self.reader["id"], headers=self.headers(person), json={"role": "editor"})
            self.assertEqual(got.status_code, 404, got.text)
        mine = self.client.patch(path + self.owner["id"], headers=self.headers(self.owner), json={"role": "reader"})
        self.assertEqual(mine.status_code, 409, mine.text)
        self.assertEqual(self.client.patch(path + self.reader["id"], headers=self.headers(self.owner), json={"role": "owner"}).status_code, 422)
