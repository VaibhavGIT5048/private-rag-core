"""Pen-test findings 1 to 3 (pre-Story C): hidden characters, a reused retry key with new words, and rate limits."""

import uuid

from APP import db
from tests.test_org_quick_notes import QuickNoteBase


class HiddenCharacters(QuickNoteBase):
    def test_direction_tricks_and_invisible_only_notes_are_refused_with_a_sentence(self):
        for label, text in (("right-to-left override", "ok‮gnp.exe"), ("left-to-right isolate", "a⁦b"), ("zero-width only", "​​​"),
                            ("joiners only", "‍‍"), ("bell", "a\x07b"), ("line separator", "a b"), ("soft hyphen", "a­b")):
            got = self.put(self.editor, text)
            self.assertEqual(got.status_code, 422, f"{label}: {got.status_code} {got.text}")
            self.assertIsInstance(got.json()["detail"], str, label)                       # a sentence the page can show, not a list
        self.assertEqual(self.seen_by(self.owner), [])

    def test_emoji_sequences_and_other_scripts_are_kept_exactly(self):
        for text in ("Family day 👨‍👩‍👧", "Pride 🏳️‍🌈", "Go 🏴\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f", "नमस्ते 👋🏽", "مرحبا كيف الحال", "café ☕️"):
            got = self.put(self.editor, text)
            self.assertEqual(got.status_code, 200, f"{text!r}: {got.text}")
            self.assertEqual(got.json()["note"]["text"], text)


class ReusedKey(QuickNoteBase):
    def test_the_same_key_with_different_words_audience_or_people_is_refused(self):
        key = str(uuid.uuid4())
        self.assertEqual(self.put(self.editor, "first words", client_id=key).status_code, 200)
        for change in ({"text": "different words"}, {"text": "first words", "audience": "chosen", "recipients": [self.reader["id"]]}):
            got = self.put(self.editor, client_id=key, **change)
            self.assertEqual(got.status_code, 409, f"{change}: {got.text}")
            self.assertEqual(got.json()["code"], "id_reused")
        again = self.put(self.editor, "first words", client_id=key)
        self.assertEqual((again.status_code, again.json()["note"]["text"]), (200, "first words"))     # a true retry still answers


class Limits(QuickNoteBase):
    def test_reads_allow_normal_use_and_stop_a_flood(self):
        normal = [self.client.get(self.url(), headers=self.headers(self.reader)).status_code for _ in range(30)]
        self.assertEqual(set(normal), {200})                                                 # two tabs, focus and minute polls
        flood = [self.client.get(self.url(), headers=self.headers(self.reader)).status_code for _ in range(150)]
        self.assertIn(429, flood)

    def test_deletes_stop_a_flood(self):
        codes = [self.client.delete(self.url(f"/{uuid.uuid4()}"), headers=self.headers(self.reader)).status_code for _ in range(40)]
        self.assertEqual(codes[:5], [404] * 5)
        self.assertIn(429, codes)


class RemovalEndsReceivedNotes(QuickNoteBase):
    def test_a_removed_member_invited_back_sees_none_of_the_notes_sent_to_them_before(self):
        third = self.person(4)
        self.join(self.org, third, "editor")
        only = self.put(self.editor, "just for you", audience="chosen", recipients=[self.reader["id"]]).json()["note"]["id"]
        shared = self.put(third, "for both", audience="chosen", recipients=[self.reader["id"], self.editor["id"]]).json()["note"]["id"]
        db.membership_remove(self.org, self.reader["id"], actor=self.owner["id"])
        self.join(self.org, self.reader, "reader")                                     # invited back the same day
        self.assertEqual(self.seen_by(self.reader), [])
        left = {n["id"]: n for n in self.seen_by(self.owner)}
        self.assertNotIn(only, left)                                                     # it was only for them: gone
        self.assertEqual(left[shared]["recipients"], [self.editor["id"]])                # the others keep it
        self.assertEqual([n["id"] for n in self.seen_by(self.editor)], [shared])

    def test_leaving_does_the_same(self):
        self.put(self.editor, "just for you", audience="chosen", recipients=[self.reader["id"]])
        db.membership_leave(self.org, self.reader["id"])
        self.join(self.org, self.reader, "reader")
        self.assertEqual(self.seen_by(self.reader), [])
