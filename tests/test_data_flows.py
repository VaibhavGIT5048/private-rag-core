"""docs/DATA-FLOWS.md is the inventory of every place user data can go: each outside service, each
store, and the path of one upload and one question from the browser to deletion. These tests keep it
true: add an outside host, a secret setting or a database table to the code without listing it in the
document and CI fails."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "DATA-FLOWS.md"
FRONTEND = ROOT / "Citely-Modernist-Next-Final"

# Addresses that are only a link, a comment or a schema name: nothing is sent to them.
LINK_ONLY = {"schema.org", "doi.org", "x.com", "www.instagram.com", "learn.microsoft.com", "www.w3.org", "schemas.openxmlformats.org"}
OUR_OWN = ("citelyapp.tech", "localhost", "127.0.0.1", "example.com", "example.org", ".invalid")   # .invalid never resolves (RFC 2606)
HOST = re.compile(r"https?://([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
ENV = re.compile(r"os\.(?:getenv|environ(?:\.get)?)\(?\[?[\"']([A-Z][A-Z0-9_]+)[\"']")
SECRET_SETTING = re.compile(r"ENDPOINT|_KEY$|TOKEN$|SECRET|CONNECTION|_URL$")
TABLE = re.compile(r"^CREATE TABLE IF NOT EXISTS (\w+)", re.M)


def doc() -> str:
    return DOC.read_text()


def sources(base: Path, patterns: tuple[str, ...]):
    for pattern in patterns:
        for path in sorted(base.rglob(pattern)):
            if "node_modules" not in path.parts and ".next" not in path.parts and "out" not in path.parts:
                yield path


class InventoryExists(unittest.TestCase):
    def test_the_document_exists_and_traces_upload_question_and_deletion(self):
        text = doc()
        for heading in ("## Upload", "## Question", "## Deletion", "## Outside services", "## Stores"):
            self.assertIn(heading, text, heading)

    def test_every_outside_service_names_its_owner_and_what_it_receives(self):
        section = doc().split("## Outside services", 1)[1].split("\n## ", 1)[0]
        rows = [r for r in section.splitlines() if r.startswith("| ") and not r.startswith("| Service") and not r.startswith("| ---")]
        self.assertGreaterEqual(len(rows), 10)
        for row in rows:
            cells = [c.strip() for c in row.strip("|").split("|")]
            self.assertGreaterEqual(len(cells), 4, row)
            self.assertTrue(all(cells[:4]), f"an empty cell: {row}")


class InventoryMatchesTheCode(unittest.TestCase):
    def test_every_outside_host_in_the_code_is_listed(self):
        text, missing = doc(), set()
        files = list(sources(ROOT / "APP", ("*.py",))) + [p for d in ("app", "components", "lib", "services") for p in sources(FRONTEND / d, ("*.ts", "*.tsx", "*.mjs", "*.js"))]
        for path in files:
            for host in HOST.findall(path.read_text(errors="ignore")):
                if host in LINK_ONLY or host.endswith(OUR_OWN) or host in OUR_OWN:
                    continue
                if host not in text:
                    missing.add(f"{host} (first seen in {path.relative_to(ROOT)})")
        self.assertEqual(sorted(missing), [], "list these hosts under 'Outside services' in docs/DATA-FLOWS.md")

    def test_every_endpoint_or_secret_setting_in_the_backend_is_listed(self):
        text, names = doc(), set()
        for path in sources(ROOT / "APP", ("*.py",)):
            names |= {n for n in ENV.findall(path.read_text()) if SECRET_SETTING.search(n)}
        self.assertGreaterEqual(len(names), 15)
        self.assertEqual(sorted(n for n in names if n not in text), [], "list these settings in docs/DATA-FLOWS.md")

    def test_every_database_table_is_listed_as_a_store(self):
        text, tables = doc(), set()
        for path in (ROOT / "APP" / "db.py", ROOT / "APP" / "extraction" / "store.py", ROOT / "APP" / "accounts" / "catalog_store.py"):
            tables |= set(TABLE.findall(path.read_text()))
        self.assertGreaterEqual(len(tables), 35)
        self.assertEqual(sorted(t for t in tables if f"`{t}`" not in text), [], "list these tables under 'Stores'")


if __name__ == "__main__":
    unittest.main()
