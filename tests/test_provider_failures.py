"""Provider trouble is a clean answer, never a hang or a 500.

- The Azure reading step waited as long as Azure took; it now gives up after a fixed time.
- A rejected API key (a person's own, sent with a question) was an unhandled 500; it is now
  a plain 422. Never 401: the app treats 401 as "your session ended" and signs people out.
"""

from unittest.mock import Mock, patch

import openai
import httpx

import APP.main as main_module
from APP.parsers import adapters
from tests.test_review_signin import Base


class FakePoller:
    def __init__(self, finishes):
        self.finishes, self.waited = finishes, None

    def wait(self, timeout=None):
        self.waited = timeout

    def done(self):
        return self.finishes

    def result(self, timeout=None):
        return Mock(pages=[], paragraphs=[], content="text")


class AzurePollTimeoutTest(Base):
    def parse(self, poller):
        fake_client = Mock()
        fake_client.begin_analyze_document.return_value = poller
        with patch.dict("os.environ", {"AZURE_DOC_INTEL_ENDPOINT": "https://x", "AZURE_DOC_INTEL_KEY": "k"}), \
                patch("azure.ai.documentintelligence.DocumentIntelligenceClient", return_value=fake_client):
            return adapters.AzureDocumentIntelligenceParser().parse(b"raw", "a.docx")

    def test_a_poll_that_does_not_finish_in_time_fails_with_a_clear_message(self):
        poller = FakePoller(finishes=False)
        with patch.object(adapters, "AZURE_POLL_TIMEOUT_SECONDS", 7):
            with self.assertRaisesRegex(RuntimeError, "took too long"):
                self.parse(poller)
        self.assertEqual(poller.waited, 7)

    def test_a_poll_that_finishes_is_read_as_before(self):
        self.assertTrue(self.parse(FakePoller(finishes=True)))


class RejectedKeyTest(Base):
    def test_a_rejected_api_key_is_a_422_with_a_plain_message(self):
        user = self.member()
        from APP import db
        document = db.create_document(user["id"], "a.pdf", pages=1)
        response = httpx.Response(401, request=httpx.Request("POST", "https://api.openai.com"))
        service = Mock()
        service.answer.side_effect = openai.AuthenticationError("bad key", response=response, body=None)
        with patch.object(main_module.app.state, "rag_service", service, create=True):
            r = self.client.post("/query", headers={**self.headers(user), "X-OpenAI-Api-Key": "sk-wrong"},
                                 json={"document_id": document, "question": "What?"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("rejected", r.json()["detail"])
        self.assertNotIn("sk-wrong", r.text)
