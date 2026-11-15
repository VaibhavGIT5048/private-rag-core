"""Automatic category tagging: the classifier order (Jev, then the chat model),
storage on the document, the upload path, and the one-time backlog."""

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from APP import categorize, db
from APP.categorize import backlog
from tests.test_originals import OriginalsTestCase


def chat_answering(subcategory=None, error=None):
    """A stand-in for the service's chat provider (OpenAI SDK shaped)."""
    def create(**kwargs):
        if error:
            raise error
        create.calls.append(kwargs)
        message = SimpleNamespace(content=json.dumps({"subcategory": subcategory}))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])
    create.calls = []
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return SimpleNamespace(client=client, chat_model="gpt-5-mini", reasoning_effort="minimal", create=create)


class TaxonomyTests(unittest.TestCase):
    def test_size_and_shape(self):
        subs = [s for c in categorize.TAXONOMY.values() for s in c["subcategories"]]
        self.assertGreaterEqual(len(categorize.TAXONOMY), 50)
        self.assertGreaterEqual(len(subs), 100)
        self.assertLessEqual(len(subs), 255)                 # a Jev choice question's limit
        self.assertEqual(len(subs), len(set(subs)))
        for category in categorize.TAXONOMY.values():
            self.assertTrue(category["label"] and category["description"] and category["subcategories"])

    def test_subjects_research_and_career_are_there(self):
        self.assertEqual(categorize.label_for("maths"), "Education › Maths")
        self.assertEqual(categorize.label_for("physics"), "Education › Physics")
        self.assertEqual(categorize.label_for("job_description"), "Career & placements › Job description")
        self.assertEqual(categorize.label_for("resume_cv"), "Career & placements › Resume / CV")
        self.assertEqual(categorize.PARENT["thesis_dissertation"], "research")


@mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "test-key"})
class ClassifierOrderTests(unittest.TestCase):
    def test_a_confident_jev_answer_is_used_and_the_chat_model_is_not_asked(self):
        chat = chat_answering("invoice")
        with mock.patch.object(categorize, "ask_jev", return_value=("maths", 0.97)):
            tag = categorize.categorize("Unit 3 notes.pdf", "Integration by parts", chat)
        self.assertEqual((tag.category, tag.subcategory, tag.label, tag.source), ("education", "maths", "Education › Maths", "jev"))
        self.assertEqual(chat.create.calls, [])

    def test_an_unsure_jev_answer_goes_to_the_chat_model(self):
        chat = chat_answering("insurance_quote")
        with mock.patch.object(categorize, "ask_jev", return_value=("insurance_policy", 0.41)):
            tag = categorize.categorize("renewal.pdf", "Your renewal price", chat)
        self.assertEqual((tag.subcategory, tag.source, tag.confidence), ("insurance_quote", "gpt-5-mini", None))
        # The chat model is held to the taxonomy: its answer must be one of the subcategories.
        schema = chat.create.calls[0]["response_format"]["json_schema"]["schema"]
        self.assertEqual(set(schema["properties"]["subcategory"]["enum"]), set(categorize.PARENT))

    def test_a_failed_jev_call_goes_to_the_chat_model(self):
        chat = chat_answering("job_description")
        with mock.patch.object(categorize, "ask_jev", side_effect=categorize.JevError("Jev returned HTTP 500")):
            tag = categorize.categorize("JD - Intern, SDET.pdf", "About the role", chat)
        self.assertEqual(tag.label, "Career & placements › Job description")

    def test_without_a_jev_key_only_the_chat_model_is_asked(self):
        chat = chat_answering("resume_cv")
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}), mock.patch.object(categorize, "ask_jev") as jev:
            tag = categorize.categorize("cv.pdf", "Experience", chat)
        jev.assert_not_called()
        self.assertEqual(tag.subcategory, "resume_cv")

    def test_an_unsure_jev_answer_is_kept_when_the_chat_model_fails(self):
        chat = chat_answering(error=RuntimeError("429 rate limited"))
        with mock.patch.object(categorize, "ask_jev", return_value=("insurance_policy", 0.41)):
            tag = categorize.categorize("renewal.pdf", "text", chat)
        self.assertEqual((tag.subcategory, tag.source), ("insurance_policy", "jev"))

    def test_nothing_is_invented_when_both_fail(self):
        chat = chat_answering(error=RuntimeError("down"))
        with mock.patch.object(categorize, "ask_jev", side_effect=categorize.JevError("down")):
            self.assertIsNone(categorize.categorize("a.pdf", "text", chat))

    def test_an_answer_outside_the_taxonomy_is_rejected(self):
        chat = chat_answering("made_up_type")
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}):
            self.assertIsNone(categorize.categorize("a.pdf", "text", chat))

    def test_only_the_file_name_and_the_opening_text_are_sent(self):
        chat = chat_answering("maths")
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": ""}):
            categorize.categorize("notes.pdf", "x" * 50_000, chat)
        sent = chat.create.calls[0]["messages"][1]["content"]
        self.assertTrue(sent.startswith("File name: notes.pdf"))
        self.assertLess(len(sent), categorize.MAX_TEXT_CHARS + 100)


class JevRequestTests(unittest.TestCase):
    def response(self, body):
        handle = mock.MagicMock()
        handle.__enter__.return_value.read.return_value = json.dumps(body).encode()
        return handle

    def test_one_choice_question_over_every_subcategory_with_a_pinned_model(self):
        answer = {"answers": {"doc_type": {"choice": "physics", "confidence": 0.99}}}
        with mock.patch("urllib.request.urlopen", return_value=self.response(answer)) as urlopen:
            self.assertEqual(categorize.ask_jev("phy.pdf", "Faraday's law", "k"), ("physics", 0.99))
        request = urlopen.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["model"], categorize.JEV_MODEL)
        self.assertEqual(set(body["questions"]["doc_type"]["criteria"]), set(categorize.PARENT))
        self.assertEqual(request.get_header("Authorization"), "Bearer k")

    def test_an_unknown_choice_is_an_error(self):
        answer = {"answers": {"doc_type": {"choice": "nope", "confidence": 1.0}}}
        with mock.patch("urllib.request.urlopen", return_value=self.response(answer)):
            with self.assertRaises(categorize.JevError):
                categorize.ask_jev("a.pdf", "t", "k")


class UploadTaggingTests(OriginalsTestCase):
    tag = categorize.Categorization("education", "maths", "Education › Maths", 0.98, "jev")

    def test_an_upload_comes_back_tagged_and_the_tag_is_stored(self):
        with mock.patch.object(categorize, "categorize", return_value=self.tag) as classify:
            result = self.ingest(b"calculus notes " * 20, filename="Unit 3 notes.pdf")
        self.assertEqual((result.category, result.subcategory, result.category_label),
                         ("education", "maths", "Education › Maths"))
        filename, text, _ = classify.call_args.args
        self.assertEqual(filename, "Unit 3 notes.pdf")
        self.assertIn("calculus notes", text)
        listed = self.service.list_documents(self.owner)[0]
        self.assertEqual(listed.category_label, "Education › Maths")
        row = db.get_document(result.document_id, self.owner)
        self.assertEqual((row["category_source"], row["category_confidence"]), ("jev", 0.98))
        self.assertIsNotNone(row["categorized_at"])
        self.assertEqual((row["category_state"], row["category_attempts"]), ("tagged", 1))

    def test_a_tagging_failure_never_fails_the_upload(self):
        with mock.patch.object(categorize, "categorize", side_effect=RuntimeError("boom")):
            result = self.ingest(b"some text " * 20)
        self.assertIsNone(result.category_label)
        row = db.get_document(result.document_id, self.owner)
        self.assertEqual(row["status"], "ready")
        self.assertIsNone(row["categorized_at"])             # still to do: the backlog retries it
        self.assertEqual((row["category_state"], row["category_attempts"]), ("todo", 1))

    def test_turned_off_it_asks_nobody(self):
        with mock.patch.dict(os.environ, {"AUTO_CATEGORIZE": "false"}), \
                mock.patch.object(categorize, "categorize") as classify:
            result = self.ingest(b"some text " * 20)
        classify.assert_not_called()
        self.assertIsNone(result.category_label)


class BacklogTests(OriginalsTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(backlog, "PAUSE_SECONDS", 0); p.start(); self.addCleanup(p.stop)

    def test_existing_documents_are_tagged_once_from_their_stored_text(self):
        with mock.patch.dict(os.environ, {"AUTO_CATEGORIZE": "false"}):
            old = self.ingest(b"old upload text " * 20, filename="old.pdf")      # uploaded before tagging
        tag = categorize.Categorization("career", "resume_cv", "Career & placements › Resume / CV", None, "gpt-5-mini")
        with mock.patch.object(categorize, "categorize", return_value=tag) as classify:
            backlog.Backlog(self.service).run()
            self.assertIn("old upload text", classify.call_args.args[1])        # read back from pages.json
            backlog.Backlog(self.service).run()                                 # a second start finds nothing to do
        self.assertEqual(classify.call_count, 1)
        self.assertEqual(db.get_document(old.document_id, self.owner)["category_label"], "Career & placements › Resume / CV")

    def test_a_document_that_could_not_be_tagged_is_tried_once_per_start(self):
        with mock.patch.dict(os.environ, {"AUTO_CATEGORIZE": "false"}):
            doc = self.ingest(b"text " * 40)
        with mock.patch.object(categorize, "categorize", return_value=None) as classify:
            backlog.Backlog(self.service).run()
        self.assertEqual(classify.call_count, 1)
        row = db.get_document(doc.document_id, self.owner)
        self.assertIsNone(row["categorized_at"])
        self.assertEqual((row["category_state"], row["category_attempts"]), ("todo", 1))

    def test_a_document_that_never_tags_ends_uncategorizable_and_stops_costing_money(self):
        with mock.patch.dict(os.environ, {"AUTO_CATEGORIZE": "false"}):
            doc = self.ingest(b"text " * 40)
        with mock.patch.object(categorize, "categorize", return_value=None) as classify:
            for _ in range(db.CATEGORY_MAX_ATTEMPTS):
                backlog.Backlog(self.service).run()                 # one attempt per start
            self.assertEqual(classify.call_count, db.CATEGORY_MAX_ATTEMPTS)
            row = db.get_document(doc.document_id, self.owner)
            self.assertEqual((row["category_state"], row["category_attempts"]),
                             ("uncategorizable", db.CATEGORY_MAX_ATTEMPTS))
            backlog.Backlog(self.service).run()                     # the next start skips it
            self.assertEqual(classify.call_count, db.CATEGORY_MAX_ATTEMPTS)
        self.assertEqual(db.documents_to_categorize(), [])

    def test_a_late_result_never_moves_a_finished_document(self):
        with mock.patch.dict(os.environ, {"AUTO_CATEGORIZE": "false"}):
            doc = self.ingest(b"text " * 40)
        first = categorize.Categorization("career", "resume_cv", "Career & placements › Resume / CV", None, "x")
        late = categorize.Categorization("education", "maths", "Education › Maths", 0.9, "jev")
        self.assertTrue(db.record_category_attempt(doc.document_id, self.owner, first))
        self.assertFalse(db.record_category_attempt(doc.document_id, self.owner, late))     # only todo moves
        self.assertFalse(db.record_category_attempt(doc.document_id, self.owner, None))
        row = db.get_document(doc.document_id, self.owner)
        self.assertEqual((row["category_state"], row["category_label"], row["category_attempts"]),
                         ("tagged", "Career & placements › Resume / CV", 1))

    def test_only_the_owner_moves_a_document(self):
        with mock.patch.dict(os.environ, {"AUTO_CATEGORIZE": "false"}):
            doc = self.ingest(b"text " * 40)
        self.assertFalse(db.record_category_attempt(doc.document_id, "someone-else", None))
        self.assertEqual(db.get_document(doc.document_id, self.owner)["category_attempts"], 0)

    def test_it_does_not_start_without_a_classifier(self):
        with mock.patch.dict(os.environ, {"TYPESAFE_API_KEY": "", "AZURE_OPENAI_API_KEY": "", "OPENAI_API_KEY": ""}):
            self.assertIsNone(backlog.start(self.service))


if __name__ == "__main__":
    unittest.main()
