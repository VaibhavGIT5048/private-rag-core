"""One user's data must never reach another's: vector search and deletes always carry both the
document and the owner, and logs never carry what a user typed or named (T1.1.1 gaps 2 and 3)."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

from APP.rag.service import RAGService
from APP.rag.vector_store import QdrantVectorStore

ROOT = Path(__file__).resolve().parent.parent


class FakeEmbeddings:
    def embed_documents(self, texts):
        return [[0.1, 0.2] for _ in texts]


class Recorder:
    """A Qdrant client that records every search it is asked to run."""
    def __init__(self, reject_search_params=False):
        self.calls, self.reject = [], reject_search_params
    def query_points(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(points=[])
    def search(self, *args, **kw):
        if self.reject and "search_params" in kw:
            raise TypeError("unexpected keyword search_params")
        self.calls.append(kw)
        return []
    def delete(self, **kw):
        self.calls.append(kw)


class OldRecorder(Recorder):
    """A client from before query_points existed."""
    @property
    def query_points(self):
        raise AttributeError("query_points")


def keys(flt):
    return {c.key: c.match.value for c in flt.must}


def store(client, **kw):
    return QdrantVectorStore(client, "c", FakeEmbeddings(), **{"document_id": "doc-1", "owner_id": "owner-1", **kw})


class VectorSearchIsScopedToOneOwnersDocument(unittest.TestCase):
    def test_a_store_without_a_document_or_an_owner_cannot_be_built(self):
        for missing in ("document_id", "owner_id"):
            with self.assertRaises(ValueError, msg=missing):
                store(Recorder(), **{missing: None})

    def test_the_search_filter_carries_document_and_owner(self):
        client = Recorder()
        store(client).similarity_search("q")
        self.assertEqual(keys(client.calls[0]["query_filter"]), {"document_id": "doc-1", "owner_id": "owner-1"})

    def test_the_older_client_fallbacks_are_filtered_too(self):
        client = OldRecorder(reject_search_params=True)
        store(client).similarity_search("q")
        self.assertTrue(client.calls)
        for call in client.calls:
            self.assertEqual(keys(call["query_filter"]), {"document_id": "doc-1", "owner_id": "owner-1"})

    def test_deleting_a_document_purges_only_that_owners_copy(self):
        client = Recorder()
        service = RAGService.__new__(RAGService)
        service.qdrant, service.settings = client, SimpleNamespace(qdrant_collection="c")
        service._purge_vectors("doc-1", "owner-1")
        self.assertEqual(keys(client.calls[0]["points_selector"].filter), {"document_id": "doc-1", "owner_id": "owner-1"})


class LogsCarryNoUserContent(unittest.TestCase):
    NAMES = {"filename", "file_name", "email", "question", "answer", "text", "query", "password", "token", "to_address"}
    LEVELS = {"debug", "info", "warning", "warn", "error", "exception", "critical"}

    def test_no_log_call_in_the_backend_names_a_file_an_address_or_a_question(self):
        found = []
        for path in sorted((ROOT / "APP").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in self.LEVELS):
                    continue
                if "log" not in ast.unparse(node.func.value).lower():
                    continue
                inside = {k.arg for k in node.keywords} | {n.id for a in node.args for n in ast.walk(a) if isinstance(n, ast.Name)}
                if inside & self.NAMES:
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno} {sorted(inside & self.NAMES)}")
        self.assertEqual(found, [], "log the document id or the file extension instead")


if __name__ == "__main__":
    unittest.main()
