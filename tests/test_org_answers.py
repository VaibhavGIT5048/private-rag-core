"""The complete shared @citely path uses only authorized organization evidence."""
from unittest.mock import patch

from APP import db
from APP.schemas import QueryResponse, SourceChunk
from tests.safety_helpers import owner_rows
from tests.test_org_routes import RouteBase


class OrgAnswers(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.editor = self.person(1)
        self.join(self.org, self.editor)
        self.doc = db.create_document(self.owner["id"], "Shared.pdf", tenant_id=self.org)
        self.chat = f"/orgs/{self.org}/documents/{self.doc}/chat"
        self.service.answer.return_value = QueryResponse(
            request_id="answer-request", answer="The result.",
            sources=[SourceChunk(content="Evidence", document_id=self.doc)], model="local-test", collection_name="test",
        )
        self.revision = self.enterContext(patch("APP.extraction.store.revision", return_value=1))

    def send(self, person, key, body):
        return self.post(self.chat + "/messages", person, {"client_message_id": key, "body": body})

    def test_an_exact_mention_answers_once_and_exact_repeat_is_free(self):
        db.set_display_name(self.owner["id"], "Study Owner")
        first = self.send(self.owner, "message-1", "@CiTeLy  what is covered?")
        self.assertEqual(first.status_code, 201, first.text)
        self.assertTrue(self.service.answer.call_args.kwargs["shared"])
        self.assertEqual(self.service.answer.call_args.args[1].document_id, self.doc)
        self.assertEqual(self.send(self.owner, "message-1", "@CiTeLy  what is covered?").status_code, 200)
        self.assertEqual(self.send(self.editor, "message-2", "@citely what is covered?").status_code, 201)
        self.service.answer.assert_called_once()
        rows = owner_rows("SELECT user_id FROM ledger_entries WHERE workspace_id = ? AND feature = 'question'", (self.org,))
        self.assertEqual(rows, [(self.owner["id"],)])
        history = self.get(self.chat, self.editor).json()["messages"]
        answers = [message for message in history if message.get("kind") == "citely"]
        self.assertEqual([message["reply_to"] for message in answers][0], first.json()["id"])
        self.assertEqual([message["cache_hit"] for message in answers], [False, True])
        self.assertEqual(answers[0]["greeting"], "Study Owner")
        db.set_display_name(self.owner["id"], "New Name")
        history = self.get(self.chat, self.editor).json()["messages"]
        self.assertEqual(history[1]["greeting"], "New Name")
        self.assertEqual(history[1]["body"], "The result.")

    def test_only_exact_unquoted_tags_are_commands_and_evidence_updates_bust_cache(self):
        for i, body in enumerate(("someone@citely.com", "`@citely` code", "> @citely quoted", "@citelybot alt",
                                  "＠citely lookalike", "ask@citely")):
            self.assertEqual(self.send(self.owner, f"message-{i}", body).status_code, 201)
        self.service.answer.assert_not_called()
        self.send(self.owner, "document-a", "@citely what is covered?")
        self.revision.return_value = 2
        self.send(self.owner, "document-b", "@citely what is covered?")
        self.assertEqual(self.service.answer.call_count, 2)
