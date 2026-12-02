"""#66: kept citations on the organization desk, as on the personal one. Private to the member who kept them. The page names an
answer and which of its sources; the quote and its place are copied from the server's own copy of that answer, so nothing the
browser says about them is trusted. A kept citation is a row (an annotation) or nothing: no state column."""
from APP import db
from tests.test_org_live import LiveBase

SOURCES = [{"citation_id": "cit-a", "document_id": None, "page": 2, "content": "Entropy never decreases.", "quote": "Entropy never decreases.",
            "page_char_start": 10, "page_char_end": 34, "extraction_version": "v1"},
           {"citation_id": "cit-b", "document_id": None, "page": 3, "content": "Heat flows from hot to cold.", "page_char_start": None,
            "page_char_end": None, "extraction_version": "v1"}]


class KeptCitations(LiveBase):
    def setUp(self):
        super().setUp()
        question, _ = db.org_post_message(self.org, self.doc, self.editor["id"], "keep-question", "@citely entropy?")
        sources = [{**s, "document_id": self.doc} for s in SOURCES]
        self.answer = db.org_save_reply(self.org, self.doc, self.editor["id"], question["id"], "It never decreases [1][2].", sources, None, False, None)["id"]
        self.question = question["id"]
        self.url = f"/orgs/{self.org}/documents/{self.doc}/citations"

    def keep(self, who, sources=(1,), message=None, url=None):
        return self.post(url or self.url, who, {"message_id": message or self.answer, "sources": list(sources)})

    def mine(self, who):
        answer = self.get(f"/orgs/{self.org}/citations", who)
        self.assertEqual(answer.status_code, 200, answer.text)
        return answer.json()["citations"]

    def test_the_quote_and_place_are_copied_from_the_server_answer_and_keeping_twice_keeps_once(self):
        first = self.keep(self.editor, (1, 2))
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual((first.json()["added"], first.json()["already"]), (2, 0))
        again = self.keep(self.editor, (1, 2))
        self.assertEqual((again.json()["added"], again.json()["already"]), (0, 2))
        kept = sorted(self.mine(self.editor), key=lambda a: a["page_number"])
        self.assertEqual([(a["citation_id"], a["page_number"], a["quote"], a["page_char_start"], a["page_char_end"], a["extraction_version"], a["document_id"], a["kind"]) for a in kept],
                         [("cit-a", 2, "Entropy never decreases.", 10, 34, "v1", self.doc, "citation"),
                          ("cit-b", 3, "Heat flows from hot to cold.", None, None, "v1", self.doc, "citation")])

    def test_the_browser_cannot_supply_a_quote(self):
        r = self.post(self.url, self.editor, {"message_id": self.answer, "sources": [1], "quote": "forged"})
        self.assertEqual(r.status_code, 422)

    def test_kept_citations_are_private_to_the_member(self):
        self.keep(self.editor)
        self.assertEqual(self.mine(self.owner), [])
        theirs = self.mine(self.editor)[0]["id"]
        self.assertEqual(self.request("DELETE", f"/orgs/{self.org}/citations/{theirs}", self.owner).status_code, 404)
        self.assertEqual(len(self.mine(self.editor)), 1)
        self.assertEqual(self.request("DELETE", f"/orgs/{self.org}/citations/{theirs}", self.editor).status_code, 200)
        self.assertEqual(self.mine(self.editor), [])

    def test_only_those_who_read_the_chat_and_only_this_answer_of_this_file(self):
        self.assertEqual(self.keep(self.reader).status_code, 404)
        self.assertEqual(self.keep(self.outsider).status_code, 404)
        self.assertEqual(self.get(f"/orgs/{self.org}/citations", self.reader).status_code, 404)
        self.assertEqual(self.keep(self.editor, message=self.question).status_code, 404)             # a person's message has no sources
        self.assertEqual(self.keep(self.editor, message="no-such").status_code, 404)
        other = db.create_document(self.owner["id"], "other.pdf", tenant_id=self.org)
        self.assertEqual(self.keep(self.editor, url=f"/orgs/{self.org}/documents/{other}/citations").status_code, 404)
        other_org = self.make_org(self.outsider)
        self.assertEqual(self.keep(self.outsider, url=f"/orgs/{other_org}/documents/{self.doc}/citations").status_code, 404)
        for bad in ([0], [3], [], ["1"], list(range(1, 60))):
            with self.subTest(bad=bad[:4]):
                self.assertEqual(self.keep(self.editor, bad).status_code, 422)

    def test_a_removed_member_leaves_nothing_behind(self):
        self.keep(self.editor)
        self.assertEqual(self.client.put(f"/orgs/{self.org}/documents/{self.doc}/reference", headers=self.headers(self.editor),
                                         json={"title": "T", "authors": "A", "year": "2024", "publisher": "", "url": "", "expected_revision": 0}).status_code, 200)
        db.membership_remove(self.org, self.editor["id"], actor=self.owner["id"])
        with db._connect() as conn:
            db._service_in(conn)
            for table in ("annotations", "user_state"):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE tenant_id = ? AND owner_id = ?", (self.org, self.editor["id"])).fetchone()["n"], 0, table)

    def test_reference_details_are_each_members_own_and_a_stale_save_is_refused(self):
        url = f"/orgs/{self.org}/documents/{self.doc}/reference"
        put = lambda who, title, rev: self.client.put(url, headers=self.headers(who), json={"title": title, "authors": "", "year": "", "publisher": "", "url": "", "expected_revision": rev})
        self.assertEqual(self.get(url, self.editor).json(), {"reference": {}, "revision": 0})
        self.assertEqual(put(self.editor, "Mine", 0).json()["revision"], 1)
        self.assertEqual(put(self.editor, "Stale", 0).status_code, 409)
        self.assertEqual(self.get(url, self.editor).json()["reference"]["title"], "Mine")
        self.assertEqual(self.get(url, self.owner).json()["reference"], {})
        self.assertEqual(self.get(url, self.reader).status_code, 404)
        self.assertEqual(put(self.editor, "x" * 1001, 1).status_code, 422)
