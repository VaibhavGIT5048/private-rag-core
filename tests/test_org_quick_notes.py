"""#71 (owner decision 3, 2026-12-01): the 24-hour Team quick note is dropped and its saved data deleted. Its routes are gone and
the migration drops both tables. The chat-workspace notes and Story C's shared note stay (tested in test_org_notes and Story C)."""

from APP import db
from tests.test_org_live import LiveBase


class QuickNotesAreGone(LiveBase):
    def test_every_quick_note_route_is_gone(self):
        url = f"/orgs/{self.org}/quick-notes"
        for method, path in (("GET", url), ("PUT", url + "/mine"), ("DELETE", url + "/n1"), ("PUT", url + "/n1/reactions/fire"),
                             ("DELETE", url + "/n1/reactions/fire")):
            with self.subTest(route=f"{method} {path}"):
                body = {"text": "Out till 3", "audience": "everyone", "client_id": "c" * 12} if method == "PUT" else None
                self.assertIn(self.request(method, path, self.owner, body).status_code, (404, 405))

    def test_the_migration_drops_both_tables_and_their_data(self):
        with db._connect() as conn:
            db._service_in(conn)
            found = {r["table_name"] for r in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() AND table_name IN ('org_quick_notes', 'org_quick_note_reactions')").fetchall()}
        self.assertEqual(found, set())
        self.assertIn("DROP TABLE IF EXISTS org_quick_note_reactions", db._MIGRATIONS)
        self.assertIn("DROP TABLE IF EXISTS org_quick_notes", db._MIGRATIONS)
        self.assertLess(db._MIGRATIONS.index("DROP TABLE IF EXISTS org_quick_note_reactions"),
                        db._MIGRATIONS.index("DROP TABLE IF EXISTS org_quick_notes"))     # the reactions point at the notes
        self.assertFalse(hasattr(db, "org_quick_post"))
