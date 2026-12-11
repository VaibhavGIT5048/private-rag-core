"""Replying to a message in an organization's document chat (2026-12-10): a message can quote one earlier message of the same
document's chat. The quote travels with the message (history, the post reply and the live copy), reads the quoted message as it
is now, and survives that message being deleted (the reply stays, the quote goes)."""
from unittest.mock import patch

from APP import db
from tests.test_org_routes import RouteBase


class Replies(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.editor, self.reader = self.person(1), self.person(2)
        self.join(self.org, self.editor)
        self.join(self.org, self.reader, "reader")
        self.doc = db.create_document(self.owner["id"], "report.pdf", tenant_id=self.org)
        self.chat = f"/orgs/{self.org}/documents/{self.doc}/chat"

    def send(self, user, key="message-1", body="  Read page two.  ", path=None):
        return self.post(path or self.chat + "/messages", user, {"client_message_id": key, "body": body})

    def reply(self, user, key, body, quoted, path=None):
        return self.post(path or self.chat + "/messages", user, {"client_message_id": key, "body": body, "quoted_message_id": quoted})

    def test_a_reply_carries_who_and_what_it_quotes_in_the_post_reply_and_the_history(self):
        db.set_display_name(self.editor["id"], "Eddie Editor")
        first = self.send(self.editor, body="Chapter four is the hard one." + " x" * 120).json()
        answer = self.reply(self.owner, "message-2", "Agreed, let's start there.", first["id"])
        self.assertEqual(answer.status_code, 201, answer.text)
        quoted = answer.json()["quoted"]
        self.assertEqual((quoted["id"], quoted["author_name"], quoted["kind"]), (first["id"], "Eddie Editor", "user"))
        self.assertTrue(quoted["excerpt"].startswith("Chapter four is the hard one."))
        self.assertLessEqual(len(quoted["excerpt"]), 160)
        self.assertNotIn("email", str(answer.json()))
        history = self.get(self.chat, self.owner).json()["messages"]
        self.assertIsNone(history[0]["quoted"])
        self.assertEqual(history[1]["quoted"], quoted)

    def test_the_live_copy_carries_the_quote(self):
        first = self.send(self.editor).json()
        with patch("APP.org_live.publish_message") as published:
            self.reply(self.owner, "message-2", "Yes.", first["id"])
        self.assertEqual(published.call_args.args[2]["quoted"]["id"], first["id"])

    def test_only_a_message_of_the_same_document_chat_can_be_quoted(self):
        other_doc = db.create_document(self.owner["id"], "other.pdf", tenant_id=self.org)
        elsewhere = self.send(self.editor, path=f"/orgs/{self.org}/documents/{other_doc}/chat/messages").json()
        for quoted in (elsewhere["id"], "no-such-message", "x" * 65, "bad id!"):
            r = self.reply(self.owner, "message-9", "Hi", quoted)
            self.assertIn(r.status_code, (404, 422), (quoted, r.text))
        self.assertEqual(self.get(self.chat, self.owner).json()["messages"], [])          # nothing was posted

    def test_an_answer_that_failed_cannot_be_quoted_but_a_good_one_can(self):
        with patch("APP.org_answers.respond"):                                                     # no model: the answers are saved below
            question = self.send(self.editor, body="@citely what is entropy?").json()
        failed = db.org_save_reply(self.org, self.doc, self.editor["id"], question["id"], "Citely could not answer.", [], None, False, "provider_down")
        self.assertEqual(self.reply(self.owner, "message-2", "Try again?", failed["id"]).status_code, 404)
        good = db.org_save_reply(self.org, self.doc, self.editor["id"], question["id"], "Entropy measures disorder [1].", [], None, False, None)
        r = self.reply(self.owner, "message-3", "Nice answer.", good["id"])
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual((r.json()["quoted"]["author_name"], r.json()["quoted"]["kind"]), ("Citely", "citely"))

    def test_a_retried_reply_is_the_same_message_and_a_different_quote_with_the_same_key_is_refused(self):
        a, b = self.send(self.editor, "message-1").json(), self.send(self.editor, "message-2").json()
        first = self.reply(self.owner, "message-3", "Yes.", a["id"])
        self.assertEqual(self.reply(self.owner, "message-3", "Yes.", a["id"]).json(), first.json())
        self.assertEqual(self.reply(self.owner, "message-3", "Yes.", b["id"]).status_code, 409)
        self.assertEqual(self.send(self.owner, "message-3", body="Yes.").status_code, 409)          # the same key without the quote

    def test_a_reader_cannot_reply(self):
        first = self.send(self.editor).json()
        self.assertEqual(self.reply(self.reader, "message-2", "Me too", first["id"]).status_code, 404)

    def test_when_the_quoted_message_is_gone_the_reply_stays_without_its_quote(self):
        first = self.send(self.editor).json()
        reply = self.reply(self.owner, "message-2", "Answering this.", first["id"]).json()
        with db._connect(owner=True) as conn:
            conn.execute("DELETE FROM org_messages WHERE id = ?", (first["id"],))
        [kept] = self.get(self.chat, self.owner).json()["messages"]
        self.assertEqual((kept["id"], kept["body"], kept["quoted"]), (reply["id"], "Answering this.", None))
