"""Fixes from the independent review of phase 2.

- The zip entry-count check read a count that zipfile itself ignores: a file whose
  directory is huge but whose count field says 1 made the API build every entry
  before refusing it. The directory's byte size, which zipfile does use, is bounded
  first.
- The XML-declaration scan read only the first 16 KB, in ASCII, of parts named .xml.
- A new conversation id gave a fresh per-conversation cap, so notes and highlights
  had no account-wide ceiling.
- Every IPv4-mapped IPv6 visitor shared one address.
- A parse is "paid" only when an OCR service is really called, and that fact now
  crosses out of the child process even if the child is killed afterwards.
- A limits store that errors answered with an exception that carried no CORS headers.
"""

import io
import struct
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

import APP.main as main_module
from APP import db
from APP.accounts import access_control as ac
from APP.accounts import usage
from APP.ops import paid, request_guard, throttle
from APP.parsers import isolation, ooxml_guard
from tests.test_review_signin import Base

MB = 1024 * 1024


def zip_with(members: dict[str, bytes], **kw) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, **kw) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buffer.getvalue()


def lie_about_the_count(raw: bytes) -> bytes:
    """Set the end record's entry counts to 1; zipfile reads the directory by its byte size anyway."""
    end = raw.rfind(b"PK\x05\x06")
    return raw[:end + 8] + struct.pack("<HH", 1, 1) + raw[end + 12:]


class DirectoryIsBoundedBeforeItIsReadTest(unittest.TestCase):
    def test_a_huge_directory_with_a_lying_count_is_refused_without_building_it(self):
        many = lie_about_the_count(zip_with({f"p{i}": b"" for i in range(30_000)}))
        with patch.object(ooxml_guard, "MAX_DIRECTORY_BYTES", 100_000), \
                patch.object(zipfile, "ZipFile", side_effect=AssertionError("the zip was opened")):
            with self.assertRaisesRegex(ooxml_guard.UnsafeDocument, "too many parts"):
                ooxml_guard.preflight(many, "a.xlsx")

    def test_the_zip64_form_is_bounded_too(self):
        many = zip_with({f"p{i}": b"" for i in range(70_000)})           # over 65,535 entries: zip64 end record
        self.assertIn(b"PK\x06\x06", many)
        with patch.object(ooxml_guard, "MAX_DIRECTORY_BYTES", 500_000), \
                patch.object(zipfile, "ZipFile", side_effect=AssertionError("the zip was opened")):
            with self.assertRaisesRegex(ooxml_guard.UnsafeDocument, "too many parts"):
                ooxml_guard.preflight(many, "a.xlsx")

    def test_an_ordinary_file_is_unaffected(self):
        ooxml_guard.preflight(zip_with({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:d/>"}), "a.docx")


class DeclarationScanTest(unittest.TestCase):
    DOCTYPE = '<!DOCTYPE x [<!ENTITY a "aaaa">]><root>&a;</root>'

    def refused(self, part_name, body: bytes):
        with self.assertRaises(ooxml_guard.UnsafeDocument):
            ooxml_guard.preflight(zip_with({"[Content_Types].xml": b"<Types/>", part_name: body}), "a.docx")

    def test_a_declaration_after_a_long_comment_is_still_found(self):
        self.refused("word/document.xml", b"<!--" + b" " * 200_000 + b"-->" + self.DOCTYPE.encode())

    def test_utf16_and_utf32_declarations_are_found(self):
        for encoding in ("utf-16", "utf-16-le", "utf-16-be", "utf-32"):
            with self.subTest(encoding):
                self.refused("word/document.xml", self.DOCTYPE.encode(encoding))

    def test_a_part_declared_as_xml_under_another_name_is_scanned(self):
        types = (b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 b'<Override PartName="/word/doc.dat" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        with self.assertRaises(ooxml_guard.UnsafeDocument):
            ooxml_guard.preflight(zip_with({"[Content_Types].xml": types, "word/doc.dat": self.DOCTYPE.encode()}), "a.docx")

    def test_a_default_extension_declared_as_xml_is_scanned(self):
        types = (b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                 b'<Default Extension="dat" ContentType="application/xml"/></Types>')
        with self.assertRaises(ooxml_guard.UnsafeDocument):
            ooxml_guard.preflight(zip_with({"[Content_Types].xml": types, "word/doc.dat": self.DOCTYPE.encode()}), "a.docx")

    def test_a_declaration_in_the_content_types_part_itself_is_refused(self):
        with self.assertRaises(ooxml_guard.UnsafeDocument):
            ooxml_guard.preflight(zip_with({"[Content_Types].xml": b"<!--" + b" " * 100_000 + b"-->" + self.DOCTYPE.encode()}), "a.docx")

    def test_a_real_powerpoint_with_a_plist_in_its_printer_settings_still_passes(self):
        from pptx import Presentation
        deck = Presentation()
        deck.slides.add_slide(deck.slide_layouts[5])
        buffer = io.BytesIO()
        deck.save(buffer)
        raw = buffer.getvalue()
        self.assertIn(b"printerSettings", raw)                       # python-pptx's own template carries one
        ooxml_guard.preflight(raw, "deck.pptx")

    def test_a_declaration_split_across_read_blocks_is_found(self):
        with patch.object(ooxml_guard, "_BLOCK", 7):
            self.refused("word/document.xml", b"<root/>" + self.DOCTYPE.encode())

    def test_an_ordinary_part_passes(self):
        ooxml_guard.preflight(zip_with({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:d>text</w:d>" * 1000}), "a.docx")


class AccountWideCapsTest(Base):
    def setUp(self):
        super().setUp()
        self.user = self.member()
        self.h = self.headers(self.user)
        self.document = db.create_document(self.user["id"], "a.pdf", pages=1)

    def test_new_conversation_ids_do_not_reset_the_note_cap(self):
        with patch.object(db, "MAX_NOTES_PER_ACCOUNT", 3):
            codes = [self.client.put(f"/conversations/c{i}/notes", json={"content": "x", "expected_revision": 0}, headers=self.h).status_code
                     for i in range(5)]
            self.assertEqual(codes, [200, 200, 200, 413, 413])
            self.assertEqual(self.client.put("/conversations/c0/notes", json={"content": "y", "expected_revision": 1}, headers=self.h).status_code, 200)

    def test_new_conversation_ids_do_not_reset_the_highlight_cap(self):
        with patch.object(db, "MAX_ANNOTATIONS_PER_ACCOUNT", 3):
            codes = [self.client.post(f"/conversations/c{i}/annotations", headers=self.h,
                                      json={"document_id": self.document, "kind": "manual-highlight", "page_number": 1, "quote": "q"}).status_code
                     for i in range(5)]
        self.assertEqual(codes, [201, 201, 201, 413, 413])

    def test_the_caps_are_per_account(self):
        other = self.headers(self.member("other@example.org"))
        with patch.object(db, "MAX_NOTES_PER_ACCOUNT", 1):
            self.client.put("/conversations/a/notes", json={"content": "x", "expected_revision": 0}, headers=self.h)
            self.assertEqual(self.client.put("/conversations/a/notes", json={"content": "x", "expected_revision": 0}, headers=other).status_code, 200)

    def test_the_counted_writes_take_the_write_lock_first(self):
        import inspect
        for fn in (db.create_annotation, db.save_note, db.write_state):
            self.assertIn("_immediate()", inspect.getsource(fn), fn.__name__)


class VisitorAddressTest(unittest.TestCase):
    def seen(self, host):
        return ac.client_ip(SimpleNamespace(headers={}, client=SimpleNamespace(host=host)))

    def test_ipv4_mapped_addresses_are_the_ipv4_visitor(self):
        self.assertEqual(self.seen("::ffff:1.2.3.4"), "1.2.3.4")
        self.assertNotEqual(self.seen("::ffff:1.2.3.4"), self.seen("::ffff:5.6.7.8"))

    def test_real_ipv6_is_still_one_visitor_per_64_block(self):
        self.assertEqual(self.seen("2001:db8:1:2:aaaa::1"), self.seen("2001:db8:1:2:bbbb::9"))


class PaidMarkCrossesTheChildTest(unittest.TestCase):
    def test_a_paid_call_in_the_child_marks_the_request_even_if_the_child_is_killed_after(self):
        box = usage.track()
        with self.assertRaises(isolation.ParseFailed):
            isolation.run("tests.parse_isolation_helpers:pay_then_die")
        self.assertTrue(box["paid"])

    def test_and_when_the_child_finishes_normally(self):
        box = usage.track()
        self.assertEqual(isolation.run("tests.parse_isolation_helpers:pay_then_return"), "done")
        self.assertTrue(box["paid"])

    def test_a_parse_that_calls_no_paid_service_does_not_mark_the_request(self):
        box = usage.track()
        isolation.run("tests.parse_isolation_helpers:echo", 1)
        with self.assertRaises(ValueError):
            isolation.run("tests.parse_isolation_helpers:refuse", "no text")
        self.assertFalse(box["paid"])

    def test_the_paid_parsers_mark_before_calling_out(self):
        import inspect
        from APP.parsers import adapters
        for cls in (adapters.AzureDocumentIntelligenceParser, adapters.MistralOcrParser):
            self.assertIn('paid.mark("ocr")', inspect.getsource(cls.parse), cls.__name__)     # an OCR read, so a kill switch can refuse it

    def test_a_local_format_is_never_marked_by_its_name(self):
        from APP.rag import service as service_module
        self.assertFalse(hasattr(service_module, "_FREE_TO_PARSE"))


class LimitsStoreErrorTest(Base):
    def test_a_store_that_errors_answers_503_with_cors_headers_not_an_exception(self):
        with patch.object(throttle, "take", side_effect=RuntimeError("redis is down")):
            r = self.client.get("/me", headers={"Origin": "http://localhost:3000"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["detail"], "The service is busy. Please try again in a moment.")
        self.assertIn("access-control-allow-origin", r.headers)
        self.assertEqual(r.headers["retry-after"], "30")

    def test_the_failure_is_logged_and_counted_not_swallowed(self):
        from APP.ops import metrics
        sent = []
        with patch.object(throttle, "take", side_effect=RuntimeError("redis is down")), \
                patch.object(metrics, "_send", side_effect=sent.append):
            self.client.get("/me")
        self.assertTrue([s for s in sent if s.startswith("limits_store.error:")])

    def test_health_checks_are_still_answered(self):
        with patch.object(throttle, "take", side_effect=RuntimeError("redis is down")):
            self.assertEqual(self.client.get("/health").status_code, 200)


if __name__ == "__main__":
    unittest.main()
