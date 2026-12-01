import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from APP import db
from APP.auth import get_current_user
from APP.main import app
from APP.schemas import HealthStatus, QueryResponse, SourceChunk
from tests.auth_helpers import signed_in_headers

FAKE_USER = {"id": "test-user-id", "email": "test@example.com"}


class FakeService:
    def health(self):
        return HealthStatus(status="ok", service="rag-api", qdrant="up", openai="up", collection_name="chunks_collection")

    def answer(self, owner_id, request, byo_openai_key=None):
        return QueryResponse(
            request_id="stub",
            answer="stub answer",
            sources=[SourceChunk(chunk_id=1, source="demo.pdf", page=1, score=0.99, content="demo chunk")],
            model="gpt-4o-mini",
            collection_name="chunks_collection",
        )


class Phase2ApiTests(unittest.TestCase):
    def setUp(self):
        # Its own database: the question limits are read from it.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(db, "DB_PATH", Path(tmp.name) / "rag.db")
        p.start()
        self.addCleanup(p.stop)
        db.init_db()
        # The app is shared by every test module in the process: put back what was there, or a later module gets this fake.
        self.addCleanup(setattr, app.state, "rag_service", getattr(app.state, "rag_service", None))
        app.state.rag_service = FakeService()
        # Auth is exercised separately (OAuth exchange, OTP flow, JWT
        # decoding) — these route-level tests stub the identity so they
        # only assert on request/response shape, not on the real auth path.
        self.user = {"id": db.create_user(FAKE_USER["email"]), "email": FAKE_USER["email"]}
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.document = db.create_document(self.user["id"], "demo.pdf", pages=1)
        self.client = TestClient(app, headers=signed_in_headers(self, self.user["id"]))

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_health_route(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertIn("X-Request-ID", response.headers)

    def test_query_route(self):
        response = self.client.post(
            "/query",
            json={"document_id": self.document, "question": "What is the summary?", "top_k": 3},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["answer"], "stub answer")
        self.assertEqual(payload["model"], "gpt-4o-mini")
        self.assertEqual(len(payload["sources"]), 1)

    def test_query_route_requires_auth(self):
        app.dependency_overrides.clear()  # exercise the real dependency for this one case
        self.client.headers.pop("Authorization")   # ...with no token, as an anonymous caller
        response = self.client.post(
            "/query",
            json={"document_id": self.document, "question": "What is the summary?", "top_k": 3},
        )
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
