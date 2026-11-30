"""P8: a member's quick note. One live note each, 24 hours at most, for the whole team or chosen teammates, with reactions."""

import uuid
from datetime import datetime, timedelta

from APP import db
from tests.test_org_live import LiveBase


class QuickNoteBase(LiveBase):
    """Posting and reading quick notes; no tests of its own."""

    def url(self, tail=""):
        return f"/orgs/{self.org}/quick-notes{tail}"

    def put(self, person, text="Out till 3", audience="everyone", recipients=None, client_id=None):
        body = {"text": text, "audience": audience, "client_id": client_id or str(uuid.uuid4())}
        if recipients is not None:
            body["recipients"] = recipients
        return self.client.put(self.url("/mine"), headers=self.headers(person), json=body)

    def seen_by(self, person):
        answer = self.client.get(self.url(), headers=self.headers(person))
        self.assertEqual(answer.status_code, 200, answer.text)
        return answer.json()["notes"]


class QuickNotes(QuickNoteBase):
    def test_post_for_everyone_lives_24_hours_and_a_new_post_replaces_it(self):
        first = self.put(self.reader, "First")                                     # a read-only member may post too
        self.assertEqual(first.status_code, 200, first.text)
        note = first.json()["note"]
        lived = datetime.fromisoformat(note["expires_at"]) - datetime.fromisoformat(note["created_at"])
        self.assertEqual(lived, timedelta(hours=24))
        self.assertEqual(self.put(self.reader, "Second").status_code, 200)
        for person in (self.owner, self.editor, self.reader):
            self.assertEqual([n["text"] for n in self.seen_by(person)], ["Second"])
        self.assertNotIn("@", str(self.seen_by(self.editor)))                      # no email addresses

    def test_the_same_client_id_posts_once(self):
        key = str(uuid.uuid4())
        one = self.put(self.editor, "Once", client_id=key).json()["note"]
        two = self.put(self.editor, "Once", client_id=key).json()["note"]
        self.assertEqual(one["id"], two["id"])
        self.assertEqual(one["created_at"], two["created_at"])

    def test_a_chosen_note_reaches_only_its_recipients_the_author_and_the_owner(self):
        third = self.person(4)
        self.join(self.org, third, "editor")
        got = self.put(self.editor, "Just you", audience="chosen", recipients=[self.reader["id"]])
        self.assertEqual(got.status_code, 200, got.text)
        note_id = got.json()["note"]["id"]
        for person in (self.reader, self.editor, self.owner):
            self.assertEqual(len(self.seen_by(person)), 1, person["email"])
        self.assertEqual(self.seen_by(third), [])
        self.assertNotIn("recipients", self.seen_by(self.reader)[0])               # who else got it is the author's and owner's to see
        self.assertEqual(self.seen_by(self.editor)[0]["recipients"], [self.reader["id"]])
        like = self.url(f"/{note_id}/reactions/thumbs_up")
        self.assertEqual(self.client.put(like, headers=self.headers(third)).status_code, 404)
        self.assertEqual(self.client.put(like, headers=self.headers(self.reader)).status_code, 200)

    def test_text_audience_and_recipients_are_checked(self):
        for bad in ({"text": ""}, {"text": "   "}, {"text": "x" * 121}, {"text": "a\x00b"}, {"audience": "chosen"},
                    {"audience": "chosen", "recipients": []}, {"audience": "chosen", "recipients": [self.outsider["id"]]},
                    {"audience": "chosen", "recipients": [self.reader["id"]] * 51}, {"audience": "all"}):
            got = self.put(self.editor, **bad)
            self.assertEqual(got.status_code, 422, f"{bad} -> {got.status_code} {got.text}")
        self.assertEqual(self.seen_by(self.owner), [])

    def test_expired_notes_are_never_returned(self):
        self.put(self.editor)
        with db._connect() as conn:                                               # move the clock: the note's time has passed
            db._service_in(conn)
            conn.execute("UPDATE org_quick_notes SET expires_at = CURRENT_TIMESTAMP - INTERVAL '1 second' WHERE tenant_id = ?", (self.org,))
        self.assertEqual(self.seen_by(self.owner), [])
        self.assertEqual(self.seen_by(self.editor), [])

    def test_delete_is_the_authors_or_the_owners(self):
        note_id = self.put(self.editor).json()["note"]["id"]
        self.assertEqual(self.client.delete(self.url(f"/{note_id}"), headers=self.headers(self.reader)).status_code, 404)
        self.assertEqual(self.client.delete(self.url(f"/{note_id}"), headers=self.headers(self.owner)).status_code, 200)
        self.assertEqual(self.seen_by(self.editor), [])
        mine = self.put(self.editor, "again").json()["note"]["id"]
        self.assertEqual(self.client.delete(self.url(f"/{mine}"), headers=self.headers(self.editor)).status_code, 200)

    def test_reactions_are_from_the_list_once_each_and_can_be_taken_back(self):
        note_id = self.put(self.editor).json()["note"]["id"]
        url = self.url(f"/{note_id}/reactions/thumbs_up")
        for _ in range(2):
            got = self.client.put(url, headers=self.headers(self.reader))
            self.assertEqual(got.json()["reactions"], [{"emoji": "thumbs_up", "count": 1, "mine": True}])
        self.assertEqual(self.client.put(self.url(f"/{note_id}/reactions/poop"), headers=self.headers(self.reader)).status_code, 422)
        for _ in range(2):
            self.assertEqual(self.client.delete(url, headers=self.headers(self.reader)).json()["reactions"], [])

    def test_outsiders_and_other_organizations_get_nothing(self):
        note_id = self.put(self.editor).json()["note"]["id"]
        self.assertEqual(self.client.get(self.url(), headers=self.headers(self.outsider)).status_code, 404)
        self.assertEqual(self.put(self.outsider).status_code, 404)
        other = self.make_org(self.outsider) if self.make_org.__code__.co_argcount > 1 else None
        if other:
            theirs = f"/orgs/{other}/quick-notes"
            self.assertEqual(self.client.delete(f"{theirs}/{note_id}", headers=self.headers(self.outsider)).status_code, 404)
            self.assertEqual(self.client.put(f"{theirs}/{note_id}/reactions/thumbs_up", headers=self.headers(self.outsider)).status_code, 404)

    def test_removal_takes_the_persons_notes_and_reactions_and_their_access(self):
        mine = self.put(self.reader, "from reader").json()["note"]["id"]
        theirs = self.put(self.editor, "from editor").json()["note"]["id"]
        self.client.put(self.url(f"/{theirs}/reactions/fire"), headers=self.headers(self.reader))
        db.membership_remove(self.org, self.reader["id"], actor=self.owner["id"])
        left = self.seen_by(self.editor)
        self.assertEqual([n["id"] for n in left], [theirs])
        self.assertEqual(left[0]["reactions"], [])
        self.assertEqual(self.client.get(self.url(), headers=self.headers(self.reader)).status_code, 404)

    def test_two_posts_at_once_leave_one_note(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as pool:
            done = list(pool.map(lambda text: db.org_quick_post(self.org, self.editor["id"], str(uuid.uuid4()), text, "everyone", []), ("a", "b")))
        self.assertEqual(len(done), 2)
        self.assertEqual(len(self.seen_by(self.owner)), 1)

    def test_posting_is_rate_limited(self):
        codes = [self.put(self.editor, f"n{i}").status_code for i in range(14)]
        self.assertIn(429, codes)

