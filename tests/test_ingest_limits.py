"""How a document is cut up is the server's choice, and a document has a chunk ceiling.

The upload form took chunk_size, chunk_overlap and quality_threshold from the
caller with no bounds: chunk_size=1 turned one page into thousands of paid
embeddings, and nothing capped the number of chunks a document could produce.
"""

import unittest
from types import SimpleNamespace
from unittest import mock

from langchain_core.documents import Document

import APP.main as main_module
from APP.rag import service as service_module
from APP.rag.service import RAGService
from tests.test_review_signin import Base


class ServerChoosesTheChunkingTest(Base):
    def test_the_caller_cannot_choose_chunk_size_overlap_or_quality(self):
        user = self.member()
        seen = {}
        done = mock.MagicMock()

        def record(**kwargs):
            seen.update(kwargs)
            done()
            raise RuntimeError("not under test")

        fake = SimpleNamespace(ingest=record)
        with mock.patch.object(main_module.app.state, "rag_service", fake, create=True), \
                mock.patch.object(main_module._ingest_pool, "submit", side_effect=lambda fn: fn()):
            r = self.client.post("/ingest/async", headers=self.headers(user),
                                 data={"chunk_size": "1", "chunk_overlap": "0", "quality_threshold": "-1e9"},
                                 files={"file": ("a.txt", b"hello world " * 20, "text/plain")})
        self.assertEqual(r.status_code, 202)
        done.assert_called_once()
        self.assertEqual((seen["chunk_size"], seen["chunk_overlap"], seen["quality_threshold"]),
                         (main_module.INGEST_CHUNK_SIZE, main_module.INGEST_CHUNK_OVERLAP, main_module.INGEST_QUALITY_THRESHOLD))
        self.assertEqual((main_module.INGEST_CHUNK_SIZE, main_module.INGEST_CHUNK_OVERLAP, main_module.INGEST_QUALITY_THRESHOLD),
                         (1000, 150, 4.0))                    # what the browser always sent


class ChunkCeilingTest(unittest.TestCase):
    def _service(self, chunks):
        s = RAGService.__new__(RAGService)
        s.settings = SimpleNamespace(qdrant_collection="test")
        s._load_upload_to_docs = lambda filename, raw: ([Document(page_content="x", metadata={"page": 1})], "stub")
        s._embed_all = mock.Mock(side_effect=AssertionError("embedded"))
        p = mock.patch.object(service_module, "chunk_documents", return_value=[Document(page_content=f"c{i}", metadata={"page": 1}) for i in range(chunks)])
        p.start()
        self.addCleanup(p.stop)
        return s

    def test_a_document_over_the_chunk_ceiling_fails_before_any_embedding(self):
        with mock.patch.object(service_module, "MAX_CHUNKS_PER_DOCUMENT", 50):
            s = self._service(51)
            with self.assertRaisesRegex(ValueError, "too long"):
                s.ingest(owner_id="o", filename="a.txt", raw_bytes=b"x", chunk_size=1000, chunk_overlap=150, quality_threshold=4.0)
        s._embed_all.assert_not_called()

    def test_the_ceiling_is_set_and_generous(self):
        self.assertGreaterEqual(service_module.MAX_CHUNKS_PER_DOCUMENT, 5000)


class LeftoverUploadSweepTest(unittest.TestCase):
    """A queued upload waits as a temp file and is removed when its job ends. A process
    that stops mid-job (a deploy, a crash, an OOM kill) used to leave it on disk forever."""

    def test_old_leftovers_are_removed_and_recent_ones_kept(self):
        import os
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as folder:
            old = [os.path.join(folder, n) for n in ("citely-upload-a", "citely-sample-b")]
            recent = os.path.join(folder, "citely-upload-c")
            other = os.path.join(folder, "someone-else")
            for path in (*old, recent, other):
                open(path, "w").close()
            hours_ago = time.time() - 3 * 3600
            for path in (*old, other):
                os.utime(path, (hours_ago, hours_ago))
            removed = main_module.sweep_leftover_uploads(folder)
            self.assertEqual(removed, 2)
            self.assertEqual(sorted(os.listdir(folder)), ["citely-upload-c", "someone-else"])

    def test_startup_runs_the_sweep(self):
        from fastapi.testclient import TestClient
        state = main_module.app.state._state            # startup writes mocks here; put back what other tests expect
        before = dict(state)
        self.addCleanup(lambda: (state.clear(), state.update(before)))
        with mock.patch.object(main_module, "sweep_leftover_uploads") as swept, \
                mock.patch.object(main_module, "RAGService"), mock.patch.object(main_module, "DependencyMonitor"):
            with mock.patch.dict("os.environ", {"CITELY_ENV": "local"}), TestClient(main_module.app):
                pass
        swept.assert_called_once()


if __name__ == "__main__":
    unittest.main()
