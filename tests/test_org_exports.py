"""Organization export permissions and retention through production routes."""
import io
import json
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from APP import db
from tests.test_org_routes import RouteBase


class OrgExports(RouteBase):
    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.editor = self.person(1)
        self.join(self.org, self.editor)
        self.doc = db.create_document(self.owner["id"], "../../study.txt", tenant_id=self.org)
        self.url = f"/orgs/{self.org}/exports"
        self.root = self.tmp / "exports"
        self.enterContext(patch.dict("os.environ", {"CITELY_ORG_EXPORT_DIR": str(self.root)}))

    def request_export(self, key, actor=None):
        return self.post(self.url, actor or self.owner, {"client_id": key})

    def test_only_owner_can_download_even_after_ordinary_purge(self):
        self.assertEqual(self.request_export("export-001", self.editor).status_code, 404)
        db.org_post_message(self.org, self.doc, self.owner["id"], "message-1", "Study question")
        response = self.request_export("export-001")
        self.assertEqual(response.status_code, 202, response.text)
        export_id = response.json()["id"]
        path = f"/exports/{export_id}/download"
        self.assertEqual(self.get(path, self.editor).status_code, 404)
        db.transition_org(self.org, "close", actor=self.owner["id"])
        db.purge_org(self.org, lambda _doc: None)
        result = self.get(path, self.owner)
        self.assertEqual(result.status_code, 200, result.text)
        with ZipFile(io.BytesIO(result.content)) as archive:
            self.assertIn("README.txt", archive.namelist())
            self.assertIn("members.csv", archive.namelist())
            self.assertNotIn("..", "".join(archive.namelist()))
            payload = json.loads(archive.read(f"chat/{self.doc}.json"))
            self.assertEqual([item["body"] for item in payload], ["Study question"])

    def test_three_exports_per_day_and_request_replay(self):
        first = self.request_export("export-001").json()
        again = self.request_export("export-001").json()
        self.assertEqual(first["id"], again["id"])
        for key in ("export-002", "export-003"):
            self.assertEqual(self.request_export(key).status_code, 202)
        self.assertEqual(self.request_export("export-004").status_code, 429)

    def test_account_cleanup_invalidates_downloads_and_removes_ready_zip(self):
        created = self.request_export("export-001").json()
        from APP.accounts import org_exports

        path = self.root / f"{created['id']}.zip"
        self.assertTrue(path.is_file())
        org_exports.cancel_for_account(self.owner["id"])
        self.assertFalse(path.exists())
        self.assertEqual(self.get(f"/exports/{created['id']}/download", self.owner).status_code, 404)
