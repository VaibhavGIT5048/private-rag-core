"""Epic 04 T4.1.6.1 (owner, 2026-12-01): a document's structure, its sections, tables and attachments, found from the stored page
text (nothing new is stored, so documents uploaded before this have it too). Used by calculations and shown as an outline."""
import unittest

from APP.rag import outline

P = lambda n, text, **extra: {"page": n, "text": text, **extra}


class TheOutline(unittest.TestCase):
    def test_headings_tables_and_attachments_in_page_order(self):
        pages = [P(1, "1. Summary\nThe year went well."), P(2, "2. February invoices\nInvoice  Vendor  Total\nLMT-1  Lucerne  100\nLMT-2  Lucerne  200"),
                 P(3, "TERMS AND CONDITIONS\nPay within thirty days."), P(4, "Invoice LMT-9\nTotal INR 9.00", attachment={"name": "inv-9.pdf", "page": 1, "pages": 1})]
        self.assertEqual(outline.outline(pages), [
            {"title": "1. Summary", "page": 1, "kind": "heading"},
            {"title": "2. February invoices", "page": 2, "kind": "heading"},
            {"title": "Table", "page": 2, "kind": "table"},
            {"title": "TERMS AND CONDITIONS", "page": 3, "kind": "heading"},
            {"title": "inv-9.pdf", "page": 4, "kind": "attachment"}])

    def test_a_running_header_on_every_page_is_not_a_section(self):
        pages = [P(n, f"ACME QUARTERLY REPORT\nBody text on page {n}.") for n in range(1, 6)]
        self.assertEqual(outline.outline(pages), [])

    def test_each_page_belongs_to_the_last_section_that_starts_at_or_before_it(self):
        found = [{"title": "Intro", "page": 1, "kind": "heading"}, {"title": "Table", "page": 2, "kind": "table"},
                 {"title": "March", "page": 3, "kind": "heading"}, {"title": "inv.pdf", "page": 5, "kind": "attachment"}]
        self.assertEqual([outline.section_of(found, n) for n in range(1, 7)], ["Intro", "Intro", "March", "March", "inv.pdf", "inv.pdf"])
        self.assertIsNone(outline.section_of([], 1))

    def test_hostile_text_is_bounded(self):
        pages = [P(n, "\n".join(f"HEADING {i}" for i in range(400))) for n in range(1, 4)]
        self.assertLessEqual(len(outline.outline(pages)), outline.MAX_ENTRIES)
        self.assertTrue(all(len(e["title"]) <= outline.MAX_TITLE for e in outline.outline([P(1, "A" * 5000)])))


if __name__ == "__main__":
    unittest.main()


from unittest.mock import Mock  # noqa: E402

from APP import db  # noqa: E402
from APP.main import app  # noqa: E402
from tests.test_admin import Base  # noqa: E402


class TheRoute(Base):
    def setUp(self):
        super().setUp()
        self.owner = self.user("outline@example.org")
        self.doc = db.create_document(self.owner["id"], "bundle.pdf", pages=3)
        service = Mock()
        service.get_document_pages = Mock(side_effect=lambda ident, who: [P(1, "1. Summary\nText."), P(2, "Invoice\nTotal 5", attachment={"name": "inv.pdf", "page": 1, "pages": 1})]
                                          if ident == self.doc else None)
        service.document_attachments = Mock(side_effect=lambda ident, who: [{"name": "inv.pdf", "first_page": 2, "pages": 1, "read": True},
                                                                           {"name": "tool.exe", "read": False, "reason": "unsupported"}])
        app.state.rag_service = service

    def test_the_owner_gets_the_sections_and_the_attachments(self):
        r = self.client.get(f"/documents/{self.doc}/outline", headers=self.headers(self.owner))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"sections": [{"title": "1. Summary", "page": 1, "kind": "heading"}, {"title": "inv.pdf", "page": 2, "kind": "attachment"}],
                                    "attachments": [{"name": "inv.pdf", "first_page": 2, "pages": 1, "read": True},
                                                    {"name": "tool.exe", "read": False, "reason": "unsupported"}]})

    def test_someone_else_gets_not_found(self):
        stranger = self.user("stranger@example.org")
        self.assertEqual(self.client.get(f"/documents/{self.doc}/outline", headers=self.headers(stranger)).status_code, 404)


class RealScannedInvoices(unittest.TestCase):
    """From the owner's scanned invoice set (OCR text, 2026-12-01): address lines and amounts are not sections."""
    def test_address_lines_and_amounts_are_not_sections(self):
        pages = [P(1, "Cedar Financial Services\n23 Example Business Avenue\nUnit 101, Sample Technology Park\nbody text here."),
                 P(2, "TOTAL AMOUNT DUE INR 78,891.22\nbody."), P(3, "INR 29,845.50\nbody."),
                 P(4, "INR 12,034.25 TOTAL AMOUNT DUE INR 78,891.22\nbody."), P(5, "1. Scope\nbody."), P(6, "2.3 Payment terms\nbody."),
                 P(7, "PAYMENT DETAILS\nbody.")]
        self.assertEqual([e["title"] for e in outline.outline(pages)], ["1. Scope", "2.3 Payment terms", "PAYMENT DETAILS"])
