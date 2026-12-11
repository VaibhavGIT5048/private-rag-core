"""Epic 04 T4.2.1, in the answer the server stores: citations whose passages overlap in the same document version are one
reference (one number); a passage that only sits next to them keeps its own, so a nearby qualification is never hidden. Each
claim keeps pointing at the reference that supports it. The browser applies the same rule (citationReferences)."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from langchain_core.documents import Document

from APP.rag.service import RAGService, same_reference
from APP.schemas import QueryRequest, SourceChunk

PAGE = "Entropy never decreases in an isolated system. Except when the system is open, where it can fall."
VERSION = "v1"


def passage(text, page=1, doc="d1"):
    start = PAGE.index(text)
    return Document(page_content=text, metadata={"document_id": doc, "page": page, "page_char_start": start,
                                                  "page_char_end": start + len(text), "extraction_version": VERSION, "source": "s.pdf"})


class SameReference(unittest.TestCase):
    def src(self, start, end, page=1, doc="d1", version=VERSION):
        return SourceChunk(content="x", document_id=doc, page=page, extraction_version=version, page_char_start=start, page_char_end=end)

    def test_overlap_in_one_version_is_one_reference(self):
        self.assertTrue(same_reference(self.src(0, 40), self.src(20, 60)))

    def test_touching_ranges_are_not_one_reference(self):
        self.assertFalse(same_reference(self.src(0, 40), self.src(40, 60)))

    def test_another_page_document_or_version_is_never_merged(self):
        for other in (self.src(0, 40, page=2), self.src(0, 40, doc="d2"), self.src(0, 40, version="v2")):
            with self.subTest(other=other):
                self.assertFalse(same_reference(self.src(0, 40), other))

    def test_a_passage_without_a_range_is_never_merged(self):
        self.assertFalse(same_reference(self.src(None, None), self.src(0, 40)))
        self.assertFalse(same_reference(self.src(0, 40), self.src(None, None)))


class InTheAnswer(unittest.TestCase):
    def answer(self, kept_texts, reply, picks):
        service = RAGService.__new__(RAGService)
        service.settings = SimpleNamespace(qdrant_collection="test")
        service.chat_provider = Mock(chat_model="test")
        service._load_document_artifacts = Mock(return_value=("d1", None, []))
        service._rewrite_query_if_needed = Mock(return_value="q")
        service._generate_answer = Mock(return_value=(reply, False))
        service._check_answer = Mock(return_value=(reply, picks, None))
        service.get_document_pages = Mock(return_value=[{"page": 1, "text": PAGE, "extraction_version": VERSION}])
        kept = [(passage(t), 0.5) for t in kept_texts]
        service._build_context_blob = Mock(return_value=("ctx", kept))
        with patch('APP.rag.service.hybrid_retrieve', return_value=kept), \
             patch('APP.rag.service.expand_with_neighbors_scored', side_effect=lambda **kw: kw['results']), \
             patch('APP.rag.service.db.get_document', return_value={'id': 'd1', 'owner_id': 'o', 'tenant_id': 'o'}), \
             patch('APP.rag.service.db.context_turns', return_value=[]), \
             patch('APP.rag.service.RAGService._still_allowed_to_ask'), \
             patch('APP.rag.service.db.create_chat_turn', return_value='turn-1'):
            return service.answer('o', QueryRequest(document_id='d1', question='q'))

    def test_overlapping_passages_share_a_number_and_the_adjacent_qualification_keeps_its_own(self):
        a, b, c = "Entropy never decreases in an isolated system.", "never decreases", "Except when the system is open, where it can fall."
        result = self.answer([a, b, c], "It never decreases [C1]. Truly never [C2]. Unless open [C3].", [(0, None), (1, None), (2, None)])
        self.assertEqual(result.answer, "It never decreases [1]. Truly never [1]. Unless open [2].")
        self.assertEqual([s.quote for s in result.sources], [a, c])

    def test_passages_that_do_not_overlap_stay_separate(self):
        a, c = "Entropy never decreases in an isolated system.", "Except when the system is open, where it can fall."
        result = self.answer([a, c], "One [C1]. Two [C2].", [(0, None), (1, None)])
        self.assertEqual(result.answer, "One [1]. Two [2].")
        self.assertEqual(len(result.sources), 2)
