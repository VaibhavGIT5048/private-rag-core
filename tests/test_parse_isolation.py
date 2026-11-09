"""A hostile document cannot take the API down while it is read.

.docx, .pptx and .xlsx are zip archives: a few kilobytes can declare
gigabytes, and the page-count check, openpyxl and python-pptx all expanded
them inside the API's single process. Now:

- a cheap preflight refuses an archive before any parser opens it (too many
  members, too much declared content, an extreme compression ratio, or a DTD,
  which Office files never contain);
- parsing runs in a child process with a memory cap and a time limit, set to
  be the first thing the kernel kills, so a bomb that gets past the preflight
  kills the child and the upload fails, not the API.
"""

import io
import os
import sys
import time
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

from APP.accounts import usage
from APP.parsers import isolation, ooxml_guard
from APP.rag import service as service_module
from APP.rag.service import RAGService

MB = 1024 * 1024


def archive(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buffer.getvalue()


DOCX = archive({"[Content_Types].xml": b'<?xml version="1.0"?><Types/>', "word/document.xml": b"<w:document>hello</w:document>"})


class PreflightTest(unittest.TestCase):
    def test_an_ordinary_office_file_passes(self):
        ooxml_guard.preflight(DOCX, "report.docx")

    def test_files_that_are_not_archives_are_left_to_their_parsers(self):
        ooxml_guard.preflight(b"%PDF-1.7 ...", "report.pdf")
        ooxml_guard.preflight(b"plain text", "notes.txt")

    def test_too_many_members(self):
        with mock.patch.object(ooxml_guard, "MAX_MEMBERS", 10):
            bomb = archive({f"word/m{i}.xml": b"<a/>" for i in range(11)})
            with self.assertRaisesRegex(ooxml_guard.UnsafeDocument, "too many parts"):
                ooxml_guard.preflight(bomb, "a.docx")

    def test_too_much_declared_content(self):
        with mock.patch.object(ooxml_guard, "MAX_EXPANDED_BYTES", 1 * MB):
            bomb = archive({"xl/worksheets/sheet1.xml": b"<c>1</c>" * (MB // 4)})
            with self.assertRaisesRegex(ooxml_guard.UnsafeDocument, "expands"):
                ooxml_guard.preflight(bomb, "a.xlsx")

    def test_an_extreme_compression_ratio(self):
        with mock.patch.object(ooxml_guard, "RATIO_CHECK_FROM_BYTES", 1 * MB):
            bomb = archive({"ppt/slides/slide1.xml": b"\0" * (4 * MB)})
            with self.assertRaisesRegex(ooxml_guard.UnsafeDocument, "compressed"):
                ooxml_guard.preflight(bomb, "a.pptx")

    def test_an_entity_declaration(self):
        laughs = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]><w:document>&lol2;</w:document>'
        bomb = archive({"[Content_Types].xml": b"<Types/>", "word/document.xml": laughs})
        with self.assertRaisesRegex(ooxml_guard.UnsafeDocument, "declaration"):
            ooxml_guard.preflight(bomb, "a.docx")

    def test_an_office_name_that_is_not_an_archive_has_nothing_to_expand(self):
        ooxml_guard.preflight(b"definitely not a zip", "a.docx")       # its parser reports it as unreadable

    def test_a_disguised_archive_is_still_checked(self):
        with mock.patch.object(ooxml_guard, "MAX_MEMBERS", 2):
            with self.assertRaises(ooxml_guard.UnsafeDocument):
                ooxml_guard.preflight(archive({f"m{i}": b"x" for i in range(3)}), "innocent.txt")

    def test_unsafe_is_a_value_error_so_the_upload_fails_with_its_message(self):
        self.assertTrue(issubclass(ooxml_guard.UnsafeDocument, ValueError))


class PreflightRunsFirstTest(unittest.TestCase):
    def test_ingest_refuses_a_bomb_before_any_parser_or_inspection(self):
        s = RAGService.__new__(RAGService)
        s.settings = SimpleNamespace(qdrant_collection="test")
        s._load_upload_to_docs = mock.Mock(side_effect=AssertionError("parsed"))
        with mock.patch.object(ooxml_guard, "MAX_MEMBERS", 2), \
                mock.patch.object(service_module, "enrichment_enabled", return_value=True), \
                mock.patch("APP.extraction.inventory.inspect", side_effect=AssertionError("inspected")):
            with self.assertRaises(ooxml_guard.UnsafeDocument):
                s.ingest(owner_id="o", filename="a.docx", raw_bytes=archive({f"m{i}": b"x" for i in range(3)}),
                         chunk_size=1000, chunk_overlap=150, quality_threshold=4.0)
        s._load_upload_to_docs.assert_not_called()

    def test_the_page_count_never_expands_a_large_part(self):
        big_props = archive({"docProps/app.xml": b"<Pages>3</Pages>" + b" " * (2 * MB), "word/document.xml": b"<a/>"})
        with mock.patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("read whole part")):
            self.assertIsNone(usage.page_count(big_props, "a.docx"))
        self.assertEqual(usage.page_count(archive({"docProps/app.xml": b"<Pages>3</Pages>"}), "a.docx"), 3)


class IsolationTest(unittest.TestCase):
    def test_returns_what_the_function_returns_from_another_process(self):
        self.assertEqual(isolation.run("tests.parse_isolation_helpers:echo", 1, "two", b"three"), (1, "two", b"three"))
        self.assertNotEqual(isolation.run("tests.parse_isolation_helpers:my_pid"), os.getpid())

    def test_a_value_error_comes_back_as_one_with_its_message(self):
        with self.assertRaisesRegex(ValueError, "No text could be extracted"):
            isolation.run("tests.parse_isolation_helpers:refuse", "No text could be extracted")

    def test_a_parse_that_runs_too_long_is_stopped(self):
        started = time.monotonic()
        with self.assertRaisesRegex(isolation.ParseFailed, "too long"):
            isolation.run("tests.parse_isolation_helpers:sleep_forever", timeout=2)
        self.assertLess(time.monotonic() - started, 15)

    def test_a_child_that_is_killed_fails_the_parse_not_the_caller(self):
        with self.assertRaisesRegex(isolation.ParseFailed, "stopped"):
            isolation.run("tests.parse_isolation_helpers:die")
        self.assertEqual(isolation.run("tests.parse_isolation_helpers:echo", "still here"), ("still here",))

    @unittest.skipUnless(sys.platform.startswith("linux"), "memory caps are Linux kernel limits (the API runs on Linux; CI tests this)")
    def test_a_parse_that_eats_memory_hits_its_cap_and_the_caller_lives(self):
        with mock.patch.object(isolation, "PARSE_MEMORY_MB", 512):
            with self.assertRaises(isolation.ParseFailed):
                isolation.run("tests.parse_isolation_helpers:eat_memory", timeout=60)
        self.assertEqual(isolation.run("tests.parse_isolation_helpers:echo", "alive"), ("alive",))

    @unittest.skipUnless(sys.platform.startswith("linux"), "oom_score_adj is a Linux setting")
    def test_the_child_is_the_first_thing_the_kernel_kills(self):
        self.assertEqual(isolation.run("APP.parsers.isolation:own_oom_score_adj"), 1000)


class ServiceParsesInTheChildTest(unittest.TestCase):
    def test_parsing_and_inspection_go_through_the_child(self):
        s = RAGService.__new__(RAGService)
        with mock.patch.object(isolation, "run", return_value=([], "stub")) as run:
            s._load_upload_to_docs("a.pdf", b"%PDF")
        self.assertEqual(run.call_args.args[:3], ("APP.parsers.upload:load", "a.pdf", b"%PDF"))


if __name__ == "__main__":
    unittest.main()
