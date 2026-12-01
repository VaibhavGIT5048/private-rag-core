"""Epic 04 T4.1.6.1 (owner, 2026-12-01): files embedded in an uploaded PDF are read at upload. Their pages come after the
document's own pages, carry which attachment and page they are, and are searchable like any page. A file that cannot be read is
listed as not read, with why; nothing is guessed. Attachment pages count toward the page limits before anything is paid for."""
import io
import unittest
from unittest.mock import patch

import os

from langchain_core.documents import Document
from pypdf import PdfWriter

from APP.accounts import usage
from APP.parsers import attachments, upload
from APP.rag.chunking import extraction_version
from tests.test_originals import OriginalsTestCase


def text_pdf(*pages: str) -> bytes:
    """A PDF whose pages carry the given lines as real text."""
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    kids = []
    for i, body in enumerate(pages):
        page_obj, content_obj = 4 + 2 * i, 5 + 2 * i
        kids.append(f"{page_obj} 0 R")
        lines = " ".join(f"({line}) Tj 0 -16 Td" for line in body.split("\n"))
        content = f"BT /F1 12 Tf 72 740 Td {lines} ET"
        objects[page_obj] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                             f"/Contents {content_obj} 0 R >>").encode()
        objects[content_obj] = f"<< /Length {len(content)} >>\nstream\n{content}\nendstream".encode()
    objects[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode()
    out, offsets = io.BytesIO(), {}
    out.write(b"%PDF-1.4\n")
    for number in sorted(objects):
        offsets[number] = out.tell()
        out.write(f"{number} 0 obj\n".encode() + objects[number] + b"\nendobj\n")
    xref = out.tell()
    size = max(objects) + 1
    out.write(f"xref\n0 {size}\n0000000000 65535 f \n".encode())
    for number in range(1, size):
        out.write(f"{offsets.get(number, 0):010d} {'00000 n' if number in offsets else '65535 f'} \n".encode())
    out.write(f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def with_attachments(main: bytes, files: dict[str, bytes]) -> bytes:
    writer = PdfWriter(clone_from=io.BytesIO(main))
    for name, data in files.items():
        writer.add_attachment(name, data)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


MAIN = text_pdf("Invoice summary\nSee the attached invoices.", "Terms and conditions\nPayment in 30 days.")
INVOICE = text_pdf("Invoice LMT-002\nTotal INR 2,000.00", "Invoice LMT-002 page 2\nThank you.")


class ReadingAttachments(unittest.TestCase):
    def test_attachment_pages_follow_the_documents_own_pages_and_say_where_they_came_from(self):
        raw = with_attachments(MAIN, {"invoice-2.pdf": INVOICE, "notes.txt": b"Delivery note for LMT-002"})
        docs, _ = upload.load("bundle.pdf", raw)
        own = [d for d in docs if "attachment" not in d.metadata]
        self.assertEqual(sorted({d.metadata["page"] for d in own}), [1, 2])
        found = {(d.metadata["attachment"], d.metadata["attachment_page"], d.metadata["attachment_pages"], d.metadata["page"]) for d in docs
                 if "attachment" in d.metadata}
        self.assertEqual(found, {("invoice-2.pdf", 1, 2, 3), ("invoice-2.pdf", 2, 2, 4), ("notes.txt", 1, 1, 5)})
        self.assertIn("Total INR 2,000.00", next(d.page_content for d in docs if d.metadata["page"] == 3))

    def test_a_file_that_cannot_be_read_is_listed_with_why_and_nothing_else_is_lost(self):
        raw = with_attachments(MAIN, {"tool.exe": b"MZ\x90\x00", "empty.txt": b"   ", "notes.txt": b"Delivery note"})
        docs, _ = upload.load("bundle.pdf", raw)
        unread = docs[0].metadata["attachments_unread"]
        self.assertEqual({(u["name"], u["reason"]) for u in unread}, {("tool.exe", "unsupported"), ("empty.txt", "no_text")})
        self.assertTrue(any(d.metadata.get("attachment") == "notes.txt" for d in docs))

    def test_names_are_plain_file_names(self):
        raw = with_attachments(MAIN, {"../../etc/pass\x00wd.txt": b"x y z"})
        self.assertEqual([a.name for a in attachments.embedded(raw)], ["passwd.txt"])

    def test_too_many_or_too_big_are_not_read_and_say_so(self):
        files = {f"n{i}.txt": b"note" for i in range(attachments.MAX_ATTACHMENTS + 2)}
        found = attachments.embedded(with_attachments(MAIN, files))
        self.assertEqual(sum(a.status == "ok" for a in found), attachments.MAX_ATTACHMENTS)
        self.assertEqual(sum(a.status == "too_many" for a in found), 2)
        with patch.object(attachments, "MAX_ATTACHMENT_BYTES", 10):
            [big] = attachments.embedded(with_attachments(MAIN, {"big.txt": b"x" * 11}))
        self.assertEqual((big.status, big.data), ("too_large", None))

    def test_an_attachment_inside_an_attachment_is_not_opened(self):
        inner = with_attachments(INVOICE, {"deeper.txt": b"secret"})
        docs, _ = upload.load("bundle.pdf", with_attachments(MAIN, {"invoice-2.pdf": inner}))
        self.assertFalse(any("secret" in d.page_content for d in docs))
        self.assertFalse(any(d.metadata.get("attachment") == "deeper.txt" for d in docs))

    def test_a_pdf_without_attachments_is_unchanged(self):
        docs, _ = upload.load("plain.pdf", MAIN)
        self.assertEqual(sorted({d.metadata["page"] for d in docs}), [1, 2])
        self.assertFalse(any("attachment" in d.metadata or "attachments_unread" in d.metadata for d in docs))

    def test_the_page_limit_counts_attachment_pages_before_anything_is_paid(self):
        raw = with_attachments(MAIN, {"invoice-2.pdf": INVOICE, "notes.txt": b"note", "tool.exe": b"MZ"})
        self.assertEqual(usage.page_count(raw, "bundle.pdf"), 2 + 2 + 1)            # an unreadable file adds no page


class Ingested(OriginalsTestCase):
    """What ingest keeps: the attachments beside the page text (never in its version or a search chunk), and each page served with
    which attachment and page it is."""
    def setUp(self):
        super().setUp()
        def load(filename, raw):
            main = Document(page_content="Invoice summary", metadata={"page": 1, "source": filename,
                                                                     "attachments_unread": [{"name": "tool.exe", "reason": "unsupported"}]})
            att = [Document(page_content=f"Invoice LMT-002 part {n}", metadata={"page": 1 + n, "source": filename, "attachment": "invoice-2.pdf",
                                                                                 "attachment_page": n, "attachment_pages": 2}) for n in (1, 2)]
            return [main, *att], "stub"
        self.service._load_upload_to_docs = load
        self.doc = self.ingest(os.urandom(500), "bundle.pdf").document_id

    def test_each_attachment_page_is_served_with_its_attachment_and_page(self):
        pages = self.service.get_document_pages(self.doc, self.owner)
        self.assertNotIn("attachment", pages[0])
        self.assertEqual([p["attachment"] for p in pages[1:]], [{"name": "invoice-2.pdf", "page": 1, "pages": 2},
                                                                 {"name": "invoice-2.pdf", "page": 2, "pages": 2}])
        from APP.schemas import DocumentPage
        self.assertEqual(DocumentPage(**pages[1]).model_dump(exclude_none=True)["attachment"], {"name": "invoice-2.pdf", "page": 1, "pages": 2})

    def test_the_document_lists_its_attachments_read_and_not_read(self):
        self.assertEqual(self.service.document_attachments(self.doc, self.owner),
                         [{"name": "invoice-2.pdf", "first_page": 2, "pages": 2, "read": True},
                          {"name": "tool.exe", "read": False, "reason": "unsupported"}])

    def test_nothing_about_attachments_reaches_a_search_chunk_but_the_attachment_name(self):
        chunks = self.build.call_args.args[0]
        self.assertFalse([c for c in chunks if "attachments_unread" in c.metadata])
        self.assertEqual({c.metadata.get("attachment") for c in chunks}, {None, "invoice-2.pdf"})

    def test_the_text_version_is_the_text_alone(self):
        stored = self.service._load_page_texts(self.owner, self.doc)
        self.assertEqual(stored["extraction_version"], extraction_version({int(k): v for k, v in stored["pages"].items()}))


if __name__ == "__main__":
    unittest.main()


class OnlyTheFilesThatWillBeReadAreUnpacked(unittest.TestCase):
    """Unpacking an embedded file means decompressing an untrusted stream (up to 75 MB each). Only files that will be read are."""
    def loads(self, raw):
        from pypdf.generic import _files
        real = _files.EmbeddedFile.content.fget
        seen = []

        def counted(entry):
            seen.append(entry.name)
            return real(entry)
        with patch.object(_files.EmbeddedFile, "content", property(counted)):
            found = attachments.embedded(raw)
        return found, seen

    def test_files_past_the_limit_are_never_unpacked(self):
        files = {f"n{i:03d}.txt": b"note" for i in range(60)}
        found, seen = self.loads(with_attachments(MAIN, files))
        self.assertEqual(len(seen), attachments.MAX_ATTACHMENTS)
        self.assertEqual(sum(a.status == "ok" for a in found), attachments.MAX_ATTACHMENTS)

    def test_a_kind_that_cannot_be_read_is_never_unpacked_and_uses_no_place(self):
        files = {f"a{i:02d}.exe": b"MZ" for i in range(30)} | {"b-notes.txt": b"note"}
        found, seen = self.loads(with_attachments(MAIN, files))
        self.assertEqual(seen, ["b-notes.txt"])
        self.assertEqual([a.name for a in found if a.status == "ok"], ["b-notes.txt"])

    def test_the_list_of_files_not_read_is_bounded(self):
        found, _ = self.loads(with_attachments(MAIN, {f"n{i:04d}.exe": b"MZ" for i in range(500)}))
        self.assertLessEqual(len(found), attachments.MAX_LISTED)


class PaidReadingOfAttachments(unittest.TestCase):
    """Owner, 2026-12-01: a scanned or picture attachment is read by paid OCR "the same as a normal upload". When paid OCR is
    refused (a kill switch or the budget pause), a normal upload fails with that reason: so does one whose attachment needs it."""
    PAUSE = "Page reading is paused just now."

    def scan_attachment(self):
        return with_attachments(MAIN, {"scan.png": b"\x89PNG not really a picture"})

    def with_paid_reader(self, behaviour):
        from APP.parsers import router
        tiers = router.ROUTING[".png"]
        for parser in tiers:
            for name, value in (("is_available", lambda self_=parser: True), ("parse", behaviour)):
                p = patch.object(parser, name, value); p.start(); self.addCleanup(p.stop)

    def test_refused_paid_reading_refuses_the_upload_with_the_reason(self):
        from APP.ops import paid

        def refused(raw, filename):
            paid.mark("ocr")                                            # raises the pause message, as the real readers do
        self.with_paid_reader(refused)
        with patch.dict("os.environ", {paid.CHILD_OCR_REFUSED: self.PAUSE}):
            with self.assertRaisesRegex(ValueError, self.PAUSE):
                upload.load("bundle.pdf", self.scan_attachment())

    def test_an_attachment_the_reader_just_cannot_read_is_listed_and_the_upload_goes_on(self):
        def broken(raw, filename):
            raise RuntimeError("the service could not read this picture")
        self.with_paid_reader(broken)
        docs, _ = upload.load("bundle.pdf", self.scan_attachment())
        self.assertEqual([(u["name"], u["reason"]) for u in docs[0].metadata["attachments_unread"]], [("scan.png", "no_text")])


class AttachmentAttacks(unittest.TestCase):
    def test_counting_attachment_pages_never_opens_them_in_the_server_process(self):
        raw = with_attachments(MAIN, {"invoice-2.pdf": INVOICE})
        with patch.object(attachments, "embedded", side_effect=AssertionError("opened in the API process")), \
             patch("APP.parsers.isolation.run", return_value=2) as child:
            self.assertEqual(usage.page_count(raw, "bundle.pdf"), 4)
        self.assertEqual(child.call_args.args, ("APP.parsers.attachments:pages", raw))

    def test_a_pdf_without_attachments_starts_no_child(self):
        with patch("APP.parsers.isolation.run", side_effect=AssertionError("no child needed")):
            self.assertEqual(usage.page_count(MAIN, "plain.pdf"), 2)

    def test_the_child_counts_pages_of_the_files_it_would_read(self):
        raw = with_attachments(MAIN, {"invoice-2.pdf": INVOICE, "notes.txt": b"note", "tool.exe": b"MZ"})
        self.assertEqual(attachments.pages(raw), 3)
