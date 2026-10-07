"""bge-m3 on Cloudflare Workers AI: request shape, batching, the daily free
budget, retries and the capacity error. No network: httpx is stubbed."""

import math
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from APP import db
from APP.providers import embedding as emb


class FakeResponse:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


class FakeClient:
    """Answers each POST with the next queued response, or with vectors of
    the right count when the queue is empty."""

    def __init__(self, queue=None):
        self.queue = list(queue or [])
        self.calls = []

    def post(self, url, json):
        self.calls.append((url, json))
        if self.queue:
            item = self.queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        n = len(json["text"])
        return FakeResponse(200, {"success": True, "result": {"shape": [n, 3], "data": [[3.0, 4.0, 0.0]] * n}})


class CloudflareEmbeddingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.object(db, "DB_PATH", Path(tmp.name) / "test.db"),
                  patch.object(emb.time, "sleep", lambda s: None),
                  patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "acct123", "CLOUDFLARE_API_TOKEN": "tok"})):
            p.start()
            self.addCleanup(p.stop)
        db.init_db()
        self.provider = emb.CloudflareEmbeddingProvider()
        self.client = FakeClient()
        self.provider._client = self.client

    def test_calls_bge_m3_on_the_account_and_normalises(self):
        vectors = self.provider.embed_documents(["a", "b"])
        url, body = self.client.calls[0]
        self.assertEqual(url, "https://api.cloudflare.com/client/v4/accounts/acct123/ai/run/@cf/baai/bge-m3")
        self.assertEqual(body, {"text": ["a", "b"]})
        self.assertEqual(vectors, [[0.6, 0.8, 0.0], [0.6, 0.8, 0.0]])
        self.assertAlmostEqual(math.sqrt(sum(x * x for x in vectors[0])), 1.0)

    def test_query_is_one_text(self):
        self.assertEqual(self.provider.embed_query("hello"), [0.6, 0.8, 0.0])
        self.assertEqual(self.client.calls[0][1], {"text": ["hello"]})

    def test_splits_into_batches_and_keeps_order(self):
        texts = [f"t{i}" for i in range(emb.CLOUDFLARE_BATCH_SIZE * 2 + 5)]
        self.assertEqual(len(self.provider.embed_documents(texts)), len(texts))
        sent = sorted((b["text"] for _, b in self.client.calls), key=lambda t: int(t[0][1:]))
        self.assertEqual([t for batch in sent for t in batch], texts)
        self.assertEqual(len(self.client.calls), 3)

    def test_counts_tokens_against_todays_budget_and_stops_before_cloudflare(self):
        with patch.object(emb, "daily_token_budget", return_value=emb.estimated_tokens("x" * 100) * 2):
            self.provider.embed_documents(["x" * 100])
            self.provider.embed_documents(["x" * 100])
            with self.assertRaises(emb.EmbeddingCapacityError):
                self.provider.embed_documents(["x" * 100])
        self.assertEqual(len(self.client.calls), 2)   # the refused one never reached Cloudflare

    def test_budget_is_80_percent_of_the_free_allowance(self):
        self.assertEqual(emb.CLOUDFLARE_DAILY_NEURON_BUDGET, 8000)
        self.assertEqual(emb.daily_token_budget(), int(8000 * 1_000_000 / 1075))

    def test_estimate_never_undercounts_dense_text(self):
        # Real bge-m3 counts measured with its tokenizer.
        for text, real in (("根据公司差旅政策，员工可以乘坐火车二等座，酒店费用每晚不超过四百元。", 25),
                           ("4,022 | 3.1 | 98.6% | 2026-10-07 | INV-000123 | ₹1,23,456.78", 35)):
            self.assertGreaterEqual(emb.estimated_tokens(text), real)

    def test_retries_transient_failures(self):
        self.client.queue = [FakeResponse(503, text="busy"), ConnectionError("reset"), FakeResponse(502)]
        self.assertEqual(len(self.provider.embed_documents(["a"])), 1)
        self.assertEqual(len(self.client.calls), 4)

    def test_gives_up_after_the_last_attempt(self):
        self.client.queue = [FakeResponse(503)] * emb.CLOUDFLARE_ATTEMPTS
        with self.assertRaises(RuntimeError):
            self.provider.embed_documents(["a"])

    def test_cloudflare_daily_limit_becomes_the_capacity_error(self):
        self.client.queue = [FakeResponse(429, text='{"errors":[{"code":4006,"message":"you have used up your daily free allocation of 10,000 neurons"}]}')]
        with self.assertRaises(emb.EmbeddingCapacityError):
            self.provider.embed_documents(["a"])
        self.assertEqual(len(self.client.calls), 1)

    def test_bad_request_is_not_retried(self):
        self.client.queue = [FakeResponse(400, text="bad")]
        with self.assertRaises(RuntimeError):
            self.provider.embed_documents(["a"])
        self.assertEqual(len(self.client.calls), 1)

    def test_wrong_vector_count_is_an_error(self):
        self.client.queue = [FakeResponse(200, {"result": {"data": [[1.0]]}})]
        with self.assertRaises(RuntimeError):
            self.provider.embed_documents(["a", "b"])

    def test_needs_both_settings(self):
        with patch.dict(os.environ, {"CLOUDFLARE_API_TOKEN": ""}):
            with self.assertRaises(RuntimeError):
                emb.CloudflareEmbeddingProvider()

    def test_backend_setting_picks_the_provider(self):
        with patch.object(emb, "EMBEDDING_BACKEND", "cloudflare"):
            self.assertIsInstance(emb.build_default_embedding_provider(), emb.CloudflareEmbeddingProvider)
        with patch.object(emb, "EMBEDDING_BACKEND", "torch"):
            self.assertIsInstance(emb.build_default_embedding_provider(), emb.BgeEmbeddingProvider)

    def test_simultaneous_reservations_never_overshoot(self):
        import threading
        granted = []
        def go():
            granted.append(db.add_daily_amount("2026-10-07", "cloudflare_embedding_tokens", 10, cap=100))
        threads = [threading.Thread(target=go) for _ in range(25)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(granted.count(True), 10)


class CapacityErrorReachesThePerson(unittest.TestCase):
    def test_query_search_does_not_swallow_it(self):
        from APP.rag.vector_store import QdrantVectorStore  # noqa: F401 (import check)
        from APP.rag import vector_store as vs

        class Exhausted:
            def embed_documents(self, texts):
                raise emb.EmbeddingCapacityError("used up")
            def embed_query(self, text):  # must not be reached
                raise AssertionError("retried after a capacity error")

        store = vs.QdrantVectorStore.__new__(vs.QdrantVectorStore)
        store.embeddings = Exhausted()
        with self.assertRaises(emb.EmbeddingCapacityError):
            store.similarity_search("q")

    def test_api_answers_503_with_the_message(self):
        from fastapi.testclient import TestClient
        from APP.main import app

        @app.get("/__test_capacity")
        def _boom():
            raise emb.EmbeddingCapacityError("Today's document processing capacity is used up. Please try again tomorrow.")

        r = TestClient(app, raise_server_exceptions=False).get("/__test_capacity")
        self.assertEqual(r.status_code, 503)
        self.assertIn("try again tomorrow", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
