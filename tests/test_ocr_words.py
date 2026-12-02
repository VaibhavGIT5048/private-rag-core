"""Word positions of a scanned PDF (#21, #30, #32): the viewer needs them to place a citation and to let a passage be
selected on a picture of a page. Azure's reply to the OCR call already carries them; they are taken from that same reply
(no new cost), placed on the stored page text, and served with the page. They are a convenience: they never fail an upload,
never change the extraction version, and never reach the search chunks."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from langchain_core.documents import Document

from APP.parsers import ocr_words
from APP.rag.chunking import extraction_version
from tests.test_originals import OriginalsTestCase


def word(content, x, y, w=1.0, h=0.2):
    return SimpleNamespace(content=content, polygon=[x, y, x + w, y, x + w, y + h, x, y + h])


def page(words, width=8.0, height=10.0, number=1):
    return SimpleNamespace(page_number=number, width=width, height=height, words=words)


class FromAzurePages(unittest.TestCase):
    def test_boxes_are_fractions_of_the_page(self):
        got = ocr_words.from_azure_page(page([word("Lucerne", 0.8, 1.0, 1.6, 0.5)]))
        self.assertEqual(got, [{"text": "Lucerne", "box": [0.1, 0.1, 0.2, 0.05]}])

    def test_a_tilted_word_gets_the_box_around_it_clipped_to_the_page(self):
        tilted = SimpleNamespace(content="a", polygon=[-0.1, 1.0, 1.0, 0.9, 1.1, 1.3, 0.0, 1.4])
        self.assertEqual(ocr_words.from_azure_page(page([tilted]))[0]["box"], [0.0, 0.09, 0.1375, 0.05])

    def test_unusable_input_gives_no_words_and_never_raises(self):
        for bad in (None, page(None), page([word("a", 1, 1)], width=0), page([word("a", 1, 1)], width=None),
                    page([SimpleNamespace(content="a", polygon=None)]), page([SimpleNamespace(content="a", polygon=[1, 2, 3])]),
                    page([SimpleNamespace(content=None, polygon=[0, 0, 1, 0, 1, 1, 0, 1])]),
                    page([SimpleNamespace(content="a", polygon=[float("nan")] * 8)]), object()):
            with self.subTest(bad=repr(bad)[:60]):
                self.assertEqual(ocr_words.from_azure_page(bad), [])

    def test_a_page_keeps_at_most_the_cap(self):
        many = page([word("a", 1, 1)] * (ocr_words.MAX_WORDS_PER_PAGE + 50))
        self.assertEqual(len(ocr_words.from_azure_page(many)), ocr_words.MAX_WORDS_PER_PAGE)


class PlacedOnTheStoredText(unittest.TestCase):
    TEXT = "Lucerne Office Services\nInvoice LMT-2026-001\nTotal 35,162.25 Total"

    def placed(self, texts):
        return ocr_words.place(self.TEXT, [{"text": t, "box": [0, 0, 0.1, 0.1]} for t in texts])

    def test_each_placed_word_is_exactly_that_text_in_reading_order(self):
        got = self.placed(["Lucerne", "Office", "Services", "Invoice", "LMT-2026-001", "Total", "35,162.25", "Total"])
        self.assertEqual(len(got), 8)
        for w in got:
            self.assertEqual(self.TEXT[w["start"]:w["end"]], w["text"])
        self.assertEqual([w["start"] for w in got], sorted(w["start"] for w in got))

    def test_a_word_that_cannot_be_placed_is_left_out_and_does_not_pull_later_words_astray(self):
        got = self.placed(["Lucerne", "NOT-THERE", "Office", "Lucerne", "Invoice"])
        self.assertEqual([(w["text"], w["start"]) for w in got], [("Lucerne", 0), ("Office", 8), ("Invoice", 24)])

    def test_a_word_far_ahead_does_not_swallow_the_words_between(self):
        long = "start " + "filler " * 200 + "needle end"
        got = ocr_words.place(long, [{"text": t, "box": [0, 0, 1, 1]} for t in ("start", "needle", "filler")])
        self.assertEqual([w["text"] for w in got], ["start", "filler"])


class AzureParserKeepsThem(unittest.TestCase):
    def parse(self, filename, pages):
        from APP.parsers import adapters
        result = SimpleNamespace(pages=pages, content="x", paragraphs=[SimpleNamespace(content="Lucerne Office", bounding_regions=[SimpleNamespace(page_number=1)])])
        poller = SimpleNamespace(wait=lambda t: None, done=lambda: True, result=lambda: result)
        client = mock.Mock(begin_analyze_document=mock.Mock(return_value=poller))
        parser = adapters.AzureDocumentIntelligenceParser()
        with mock.patch("azure.ai.documentintelligence.DocumentIntelligenceClient", return_value=client), \
                mock.patch("azure.core.credentials.AzureKeyCredential"), mock.patch.object(adapters, "paid"), mock.patch.object(adapters, "_record_ocr"):
            docs = parser.parse(b"%PDF", filename)
        self.assertEqual(client.begin_analyze_document.call_count, 1)                # no second, paid, call
        return docs

    def test_a_pdf_page_carries_its_words_and_another_format_does_not(self):
        pages = [page([word("Lucerne", 1, 1), word("Office", 3, 1)])]
        self.assertEqual([w["text"] for w in self.parse("scan.pdf", pages)[0].metadata["ocr_words"]], ["Lucerne", "Office"])
        self.assertNotIn("ocr_words", self.parse("letter.docx", pages)[0].metadata)

    def test_broken_words_never_fail_the_parse(self):
        docs = self.parse("scan.pdf", [SimpleNamespace(page_number=1)])
        self.assertEqual(docs[0].page_content, "Lucerne Office")
        self.assertNotIn("ocr_words", docs[0].metadata)


class Ingested(OriginalsTestCase):
    WORDS = [{"text": "Lucerne", "box": [0.1, 0.1, 0.2, 0.05]}, {"text": "Office", "box": [0.4, 0.1, 0.2, 0.05]}]

    def with_words(self, words):
        def load(filename, raw):
            meta = {"page": 1, "source": filename, **({"ocr_words": words} if words is not None else {})}
            return [Document(page_content="Lucerne Office Services", metadata=meta)], "azure-document-intelligence"
        self.service._load_upload_to_docs = load

    def test_words_are_stored_and_served_with_the_page_and_never_reach_a_search_chunk(self):
        self.with_words(self.WORDS)
        doc = self.ingest(os.urandom(500), "scan.pdf").document_id
        served = self.service.get_document_pages(doc, self.owner)
        self.assertEqual(served[0]["ocr_words"], [{**self.WORDS[0], "start": 0, "end": 7}, {**self.WORDS[1], "start": 8, "end": 14}])
        self.assertEqual(served[0]["extraction_version"], extraction_version({1: "Lucerne Office Services"}))   # text only
        chunks = self.build.call_args.args[0]
        self.assertTrue(chunks)
        self.assertFalse([c for c in chunks if "ocr_words" in c.metadata])

    def test_a_page_without_words_is_served_as_before(self):
        self.with_words(None)
        doc = self.ingest(os.urandom(500), "typed.pdf").document_id
        self.assertEqual(set(self.service.get_document_pages(doc, self.owner)[0]), {"page", "text", "extraction_version"})

    def test_the_route_passes_them_through(self):
        from APP.schemas import DocumentPage
        sent = {"page": 1, "text": "Lucerne", "extraction_version": "v", "ocr_words": [{"text": "Lucerne", "box": [0, 0, 1, 1], "start": 0, "end": 7}]}
        self.assertEqual(DocumentPage(**sent).model_dump(exclude_none=True), sent)
        self.assertEqual(DocumentPage(page=1, text="x").model_dump(exclude_none=True), {"page": 1, "text": "x", "extraction_version": ""})
