"""The evidence route does not repeat work or take unbounded work.

- A document with no pictures was "not inventoried" forever, so every request
  to process it re-opened the original and inspected it again. It is now marked
  done, whatever the inspection found.
- Inspecting a file decodes each picture it finds: capped, so a file with
  thousands cannot make the inspection itself the cost.
- The route has its own per-account limit.
"""

import io
import zipfile
from pathlib import Path
from unittest.mock import patch

from APP import db
from APP.extraction import inventory, store
from tests.test_review_signin import Base


def docx_with_pictures(count: int) -> bytes:
    rels = "".join(f'<Relationship Id="r{i}" Target="media/p{i}.png"/>' for i in range(count))
    body = "".join(f'<a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                   f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="r{i}"/>' for i in range(count))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/_rels/document.xml.rels", f"<Relationships>{rels}</Relationships>")
        z.writestr("word/document.xml", f"<w:document xmlns:w='w'>{body}</w:document>")
        for i in range(count):
            z.writestr(f"word/media/p{i}.png", b"not a real image")
    return buffer.getvalue()


class InspectionCapTest(Base):
    def test_only_so_many_pictures_are_decoded(self):
        decoded = []
        with patch.object(inventory, "MAX_VISUALS_INSPECTED", 3), \
                patch.object(inventory, "png", side_effect=lambda data: decoded.append(1) or b"png"):
            found = inventory.inspect(docx_with_pictures(10), "report.docx")
        self.assertEqual((len(found.visuals), len(decoded)), (3, 3))

    def test_a_file_under_the_cap_is_inspected_completely(self):
        with patch.object(inventory, "png", side_effect=lambda data: b"png"):
            self.assertEqual(len(inventory.inspect(docx_with_pictures(4), "report.docx").visuals), 4)


class InventoryDoneOnceTest(Base):
    def setUp(self):
        super().setUp()
        self.user = self.member()
        self.document = db.create_document(self.user["id"], "plain.docx", pages=1)
        store.register(self.user["id"], self.document, b"raw", 1)

    def test_a_registered_document_with_no_inventory_run_is_not_done(self):
        self.assertFalse(store.has_inventory(self.user["id"], self.document))

    def test_persisting_an_inventory_with_no_pictures_marks_it_done(self):
        with patch("APP.rag.vector_store.document_index_dir", return_value=Path(self._tmp()) / "d"):
            inventory.persist(self.user["id"], self.document, b"raw", "plain.docx", inventory.Inventory(1), [])
        self.assertTrue(store.has_inventory(self.user["id"], self.document))

    def test_it_is_done_for_its_owner_only(self):
        store.mark_inventoried(self.document)
        self.assertTrue(store.has_inventory(self.user["id"], self.document))
        self.assertFalse(store.has_inventory(self.member("other@example.org")["id"], self.document))

    def _tmp(self):
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return folder.name


class EvidenceRouteTest(Base):
    env = {"EVIDENCE_ENRICHMENT": "true"}

    def setUp(self):
        super().setUp()
        self.user = self.member()
        self.h = self.headers(self.user)
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        original = Path(folder.name) / "plain.docx"
        original.write_bytes(b"raw bytes")
        self.document = db.create_document(self.user["id"], "plain.docx", pages=1)
        with db._connect() as conn:
            conn.execute("UPDATE documents SET original_path = ? WHERE id = ?", (str(original), self.document))
        self.folder = folder.name

    def post(self):
        from unittest.mock import Mock
        import APP.main as main_module
        service = Mock()
        service._load_document_artifacts.return_value = ("", None, [])
        with patch.object(main_module.app.state, "rag_service", service, create=True), \
                patch("APP.extraction.inventory.inspect", return_value=inventory.Inventory(1)) as inspected, \
                patch("APP.rag.vector_store.document_index_dir", return_value=Path(self.folder) / "idx"):
            statuses = [self.client.post(f"/documents/{self.document}/evidence", headers=self.h).status_code for _ in range(3)]
        return statuses, inspected

    def test_a_document_without_pictures_is_inspected_once_not_on_every_request(self):
        statuses, inspected = self.post()
        self.assertEqual(statuses, [200, 200, 200])
        self.assertEqual(inspected.call_count, 1)

    def test_the_route_has_its_own_limit_per_account(self):
        import APP.main as main_module
        with patch.object(main_module, "EVIDENCE_RATE_LIMIT", "2/hour"):
            statuses, _ = self.post()
        self.assertEqual(statuses, [200, 200, 429])
