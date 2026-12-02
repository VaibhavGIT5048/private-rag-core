"""Document chat HTTP contract against PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from APP import db
from tests.test_org_routes import RouteBase


class DocumentChat(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.editor, self.reader, self.outsider = (self.person(i) for i in (1, 2, 3))
        self.join(self.org, self.editor)
        self.join(self.org, self.reader, "reader")
        self.doc = db.create_document(self.owner["id"], "report.pdf", tenant_id=self.org)
        self.chat = f"/orgs/{self.org}/documents/{self.doc}/chat"

    def send(self, user, key="message-1", body="  Read page two.  ", path=None):
        return self.post(path or self.chat + "/messages", user, {"client_message_id": key, "body": body})

    def test_retry_returns_original_and_rejects_changes(self):
        db.set_display_name(self.editor["id"], "Editor Name")
        first = self.send(self.editor)
        self.assertEqual(first.status_code, 201, first.text)
        message = first.json()
        self.assertEqual(message["body"], "Read page two.")
        self.assertEqual(message["author_id"], self.editor["id"])
        self.assertEqual(message["author_name"], "Editor Name")
        self.assertEqual(message["client_message_id"], "message-1")   # the sender matches the live copy to its pending bubble
        self.assertNotIn("email", str(message))
        replay = self.send(self.editor)
        self.assertEqual((replay.status_code, replay.json()), (200, message))
        self.assertEqual(self.send(self.editor, body="different").status_code, 409)
        self.assertEqual(self.send(self.owner).status_code, 201)
        self.assertEqual(len(self.get(self.chat, self.owner).json()["messages"]), 2)

    def test_latest_page_and_catch_up_use_per_document_sequence(self):
        second_doc = db.create_document(self.owner["id"], "other.pdf", tenant_id=self.org)
        other_path = f"/orgs/{self.org}/documents/{second_doc}/chat/messages"
        self.assertEqual(self.send(self.editor, path=other_path).json()["seq"], 1)
        self.assertEqual(self.send(self.editor).json()["seq"], 1)
        for i in (2, 3):
            self.assertEqual(self.send(self.editor, f"message-{i}").json()["seq"], i)
        latest = self.get(self.chat + "?limit=2", self.owner).json()
        self.assertEqual([m["seq"] for m in latest["messages"]], [2, 3])
        self.assertEqual(latest["head"], 3)
        catch_up = self.get(self.chat + "?after=0&limit=2", self.owner).json()
        self.assertEqual([m["seq"] for m in catch_up["messages"]], [1, 2])
        self.assertTrue(catch_up["has_more"])
        end = self.get(self.chat + "?after=3", self.owner).json()
        self.assertEqual(end, {"messages": [], "head": 3, "has_more": False})

    def test_reader_cannot_post_and_cannot_probe_another_workspace(self):
        self.assertEqual(self.send(self.reader).status_code, 404)
        self.assertEqual(self.get(self.chat, self.outsider).status_code, 404)
        other_doc = db.create_document(self.outsider["id"], "private.pdf")
        wrong = f"/orgs/{self.org}/documents/{other_doc}/chat"
        self.assertEqual(self.get(wrong, self.reader).status_code, 404)
        self.assertEqual(self.send(self.editor, path=wrong + "/messages").status_code, 404)
        db.membership_remove(self.org, self.editor["id"], actor=self.owner["id"])
        self.assertEqual(self.get(self.chat, self.editor).status_code, 404)

    def test_write_rechecks_role_after_route_authorization(self):
        write = db.org_post_message

        def demote_then_write(*args):
            db.membership_set_role(self.org, self.editor["id"], "reader", actor=self.owner["id"])
            return write(*args)

        with patch.object(db, "org_post_message", side_effect=demote_then_write):
            self.assertEqual(self.send(self.editor).status_code, 404)
        self.assertEqual(self.get(self.chat, self.owner).json()["messages"], [])

    def test_message_and_cursor_boundaries(self):
        for key, body in (("bad", "okay"), ("message-1", " "), ("message-1", "x" * 4001),
                          ("message-1", "spoof\u202e"), ("message-1", "null\x00")):
            self.assertEqual(self.send(self.editor, key, body).status_code, 422)
        self.assertEqual(self.get(self.chat + "?after=-1", self.owner).status_code, 422)
        self.assertEqual(self.get(self.chat + "?limit=101", self.owner).status_code, 422)
        self.assertEqual(self.send(self.editor, body="a\nb").status_code, 201)
    def test_parallel_posts_are_contiguous(self):
        with ThreadPoolExecutor(max_workers=4) as workers:
            posted = list(workers.map(lambda i: self.send(self.editor, f"parallel-{i}"), range(8)))
        self.assertEqual([r.status_code for r in posted], [201] * 8)
        history = self.get(self.chat + "?after=0", self.owner).json()
        self.assertEqual([m["seq"] for m in history["messages"]], list(range(1, 9)))

    def test_former_members_keep_current_display_name_until_account_deletion(self):
        self.assertEqual(self.send(self.editor).status_code, 201)
        db.membership_remove(self.org, self.editor["id"], actor=self.owner["id"])
        db.set_display_name(self.editor["id"], "Updated Name")
        [message] = self.get(self.chat, self.owner).json()["messages"]
        self.assertEqual(message["author_name"], "Updated Name")
        db.delete_user_rows(self.editor["id"])
        [message] = self.get(self.chat, self.owner).json()["messages"]
        self.assertEqual((message["author_name"], message["author_id"], message["body"]),
                         ("Former member", None, "Read page two."))


    def test_spectators_cannot_read_chat_even_if_they_know_the_document(self):
        self.assertEqual(self.send(self.editor).status_code, 201)
        self.assertEqual(self.get(self.chat, self.reader).status_code, 404)
        self.assertEqual(self.get(self.chat + "?after=0", self.reader).status_code, 404)
