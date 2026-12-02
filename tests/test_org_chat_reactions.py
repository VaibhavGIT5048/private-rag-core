"""#72: WhatsApp-style reactions on organization chat messages (owner decision 5: the quick-note emoji set moves into the chat).
A reaction is a row (message, person, emoji) or nothing: no state column, so adding twice or removing what is not there is a no-op."""
from unittest.mock import patch

from APP import db
from tests.test_org_live import LiveBase


class ChatReactions(LiveBase):
    def setUp(self):
        super().setUp()
        self.chat = f"/orgs/{self.org}/documents/{self.doc}/chat"
        sent = self.post(self.chat + "/messages", self.editor, {"client_message_id": "react-one", "body": "Page two?"})
        self.assertEqual(sent.status_code, 201, sent.text)
        self.message = sent.json()["id"]

    def react(self, person, emoji="heart", on=True, message=None, chat=None):
        return self.request("PUT" if on else "DELETE", f"{chat or self.chat}/messages/{message or self.message}/reactions/{emoji}", person)

    def history(self, person):
        return {m["id"]: m for m in self.get(self.chat, person).json()["messages"]}

    def test_add_twice_is_one_reaction_and_remove_is_idempotent(self):
        for _ in range(2):
            answer = self.react(self.owner)
            self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json(), {"message_id": self.message, "reactions": [{"emoji": "heart", "user_id": self.owner["id"]}]})
        self.react(self.editor, "fire")
        self.assertEqual(sorted((r["emoji"], r["user_id"]) for r in self.history(self.owner)[self.message]["reactions"]),
                         [("fire", self.editor["id"]), ("heart", self.owner["id"])])
        for _ in range(2):
            self.assertEqual(self.react(self.owner, on=False).status_code, 200)
        self.assertEqual(self.history(self.editor)[self.message]["reactions"], [{"emoji": "fire", "user_id": self.editor["id"]}])

    def test_only_the_offered_emoji(self):
        for emoji in ("skull", "%F0%9F%92%80", "heart%00", "x" * 40):
            with self.subTest(emoji=emoji):
                self.assertIn(self.react(self.owner, emoji).status_code, (404, 422))
        self.assertEqual(self.history(self.owner)[self.message]["reactions"], [])

    def test_who_may_react(self):
        self.assertEqual(self.react(self.reader).status_code, 404)        # a read-only member does not see the chat
        self.assertEqual(self.react(self.outsider).status_code, 404)
        other_doc = db.create_document(self.owner["id"], "other.pdf", tenant_id=self.org)
        self.assertEqual(self.react(self.owner, chat=f"/orgs/{self.org}/documents/{other_doc}/chat").status_code, 404)   # the message is not in that file
        self.assertEqual(self.react(self.owner, message="no-such-message").status_code, 404)
        other_org = self.make_org(self.outsider)
        self.assertEqual(self.react(self.outsider, chat=f"/orgs/{other_org}/documents/{self.doc}/chat").status_code, 404)
        self.assertEqual(self.history(self.owner)[self.message]["reactions"], [])

    def test_a_change_is_published_live_after_it_is_saved(self):
        with patch("APP.org_live.publish_event") as publish:
            self.react(self.owner, "clap")
        publish.assert_called_once_with(self.org, self.doc, {"t": "reactions", "message_id": self.message,
                                                             "reactions": [{"emoji": "clap", "user_id": self.owner["id"]}]})

    def test_a_removed_member_takes_their_reactions_with_them(self):
        self.react(self.editor, "joy")
        self.assertEqual(self.request("DELETE", f"/orgs/{self.org}/members/{self.editor['id']}", self.owner).status_code, 200)
        self.assertEqual(self.history(self.owner)[self.message]["reactions"], [])
