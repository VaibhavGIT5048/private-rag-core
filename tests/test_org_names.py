"""Story A, names beside emails (docs/EPIC3-ORG-STORY-A-DESIGN.md, section 12).

State design: no state. `users.display_name` is the only copy of a person's name (nullable; a password account has none until the
person sets one, and shows the email alone). It is seeded from the sign-in provider only while empty, edited by the person from
their own Profile page (the email is never editable there), and shown beside the email wherever a person appears in an
organization. The name is untrusted text that Story B will put in a prompt, so it is validated at the one place that sets it."""
from unittest.mock import patch

from APP import db
from tests.test_org_routes import RouteBase


class SettingAName(RouteBase):
    def name_of(self, user):
        with db.as_service(), db._connect() as conn:
            return conn.execute("SELECT display_name FROM users WHERE id = ?", (user["id"],)).fetchone()[0]

    def test_a_person_starts_without_a_name_and_sets_one(self):
        self.assertIsNone(self.name_of(self.owner))
        r = self.request("PATCH", "/me/name", self.owner, {"name": "  Asha Rao "})
        self.assertEqual((r.status_code, r.json()), (200, {"name": "Asha Rao"}))
        self.assertEqual(self.name_of(self.owner), "Asha Rao")
        self.assertEqual(self.get("/me", self.owner).json()["name"], "Asha Rao")

    def test_an_empty_name_clears_it_and_the_email_alone_is_shown_again(self):
        self.request("PATCH", "/me/name", self.owner, {"name": "Asha Rao"})
        self.assertEqual(self.request("PATCH", "/me/name", self.owner, {"name": "   "}).json(), {"name": None})
        self.assertIsNone(self.name_of(self.owner))

    def test_the_email_cannot_be_changed_through_it(self):
        before = self.owner["email"]
        r = self.request("PATCH", "/me/name", self.owner, {"name": "Asha", "email": "someone@else.example"})
        self.assertEqual(r.status_code, 422)                      # an unknown field is refused, not ignored
        self.assertEqual(db.get_user_by_id(self.owner["id"])["email"], before)
        self.assertIsNone(self.name_of(self.owner))

    def test_names_that_could_mislead_or_steer_are_refused(self):
        for bad in ("x" * 61, "Asha\nRao", "Asha‮Rao", "Asha​Rao", "👨‍👩‍👧 Family", "owner@example.com", "Citely", "the CITELY assistant",
                    "Asha https://evil.example", "<b>Asha</b>"):
            with self.subTest(bad=bad[:20]):
                r = self.request("PATCH", "/me/name", self.owner, {"name": bad})
                self.assertEqual(r.status_code, 422, bad)
                self.assertIsNone(self.name_of(self.owner))

    def test_a_lookalike_of_the_product_name_or_a_mixed_script_word_is_refused(self):
        for bad in ("\u0421itely Support", "C\u0456tely", "Ρriya Shah", "Pr\u0456ya"):          # Cyrillic/Greek letters inside Latin words
            with self.subTest(bad=bad):
                self.assertEqual(self.request("PATCH", "/me/name", self.owner, {"name": bad}).status_code, 422, bad)
                self.assertIsNone(self.name_of(self.owner))
        for fine in ("Priya Shah", "Ælfred", "Zoë", "李小龍", "Владимир Петров", "Σοφία", "O'Brien", "Jean-Luc"):    # a whole word in one script is fine
            with self.subTest(fine=fine):
                self.assertEqual(self.request("PATCH", "/me/name", self.owner, {"name": fine}).status_code, 200, fine)

    def test_it_is_rate_limited(self):
        statuses = [self.request("PATCH", "/me/name", self.owner, {"name": f"Asha {n}"}).status_code for n in range(35)]
        self.assertIn(429, statuses)

    def test_a_stranger_cannot_set_it_without_signing_in(self):
        self.assertEqual(self.client.patch("/me/name", json={"name": "Asha"}).status_code, 401)


class SeededFromTheProvider(RouteBase):
    def sign_in(self, email, name, uid="g-1"):
        user_id = db.get_or_create_user_for_oauth(email, "google", uid, name=name)
        return db.get_user_by_id(user_id)

    def test_a_new_account_takes_the_provider_name(self):
        self.assertEqual(self.sign_in("new@example.org", "Priya Shah")["display_name"], "Priya Shah")

    def test_a_name_the_person_set_is_never_overwritten_by_a_later_sign_in(self):
        user = self.sign_in("new@example.org", "Priya Shah")
        db.set_display_name(user["id"], "Pri")
        self.assertEqual(self.sign_in("new@example.org", "Priya S. Shah")["display_name"], "Pri")

    def test_an_account_without_a_name_gets_one_on_its_first_provider_sign_in(self):
        user = self.user("pw@example.org")                                    # a password account: no name
        self.assertIsNone(user["display_name"])
        again = self.sign_in("pw@example.org", "Maya Rao", uid="g-2")
        self.assertEqual((again["id"], again["display_name"]), (user["id"], "Maya Rao"))

    def test_a_provider_name_that_fails_the_rules_is_ignored_not_stored(self):
        for bad in ("Citely Support", "evil‮name", "a@b.example", "", None, 42):
            with self.subTest(bad=bad):
                self.assertIsNone(self.sign_in(f"u{abs(hash(str(bad)))}@example.org", bad, uid=f"g-{abs(hash(str(bad)))}")["display_name"])


class NamesBesideEmails(RouteBase):
    def setUp(self):
        super().setUp()
        self.org_id = self.make_org()
        self.editor = self.person(1)
        self.join(self.org_id, self.editor)
        db.set_display_name(self.owner["id"], "Asha Rao")
        db.set_display_name(self.editor["id"], "Priya Shah")

    def test_the_member_list_carries_name_and_email(self):
        members = {m["id"]: m for m in self.get(f"/orgs/{self.org_id}/members", self.owner).json()["members"]}
        self.assertEqual((members[self.owner["id"]]["name"], members[self.owner["id"]]["email"]), ("Asha Rao", self.owner["email"]))
        self.assertEqual(members[self.editor["id"]]["name"], "Priya Shah")

    def test_a_member_without_a_name_has_none_and_the_email_stays(self):
        third = self.person(2)
        self.join(self.org_id, third, "reader")
        entry = next(m for m in self.get(f"/orgs/{self.org_id}/members", self.owner).json()["members"] if m["id"] == third["id"])
        self.assertEqual((entry["name"], entry["email"]), (None, third["email"]))

    def test_the_library_names_the_uploader_and_the_last_viewer(self):
        doc_id = db.create_document(self.editor["id"], "Notes.pdf", pages=1, tenant_id=self.org_id)
        db.record_document_view(doc_id, self.owner["id"])
        item = next(d for d in self.get(f"/orgs/{self.org_id}/library", self.owner).json()["documents"] if d["id"] == doc_id)
        self.assertEqual((item["uploaded_by"]["name"], item["uploaded_by"]["email"]), ("Priya Shah", self.editor["email"]))
        self.assertEqual((item["last_viewer"], item["last_viewer_name"]), (self.owner["email"], "Asha Rao"))

    def test_a_former_member_has_no_name_in_the_library(self):
        doc_id = db.create_document(self.editor["id"], "Notes.pdf", pages=1, tenant_id=self.org_id)
        db.delete_user_rows(self.editor["id"])
        item = next(d for d in self.get(f"/orgs/{self.org_id}/library", self.owner).json()["documents"] if d["id"] == doc_id)
        self.assertEqual(item["uploaded_by"], {"id": None, "email": None, "name": None, "former": True, "avatar": None})

    def test_an_invitation_names_who_invited_you(self):
        invitee = self.person(3)
        with patch("APP.auth.email.send_message"):
            self.post(f"/orgs/{self.org_id}/invitations", self.owner, {"email": invitee["email"], "role": "editor"})
        mine = self.get("/me/invitations", invitee).json()["invitations"][0]
        self.assertEqual((mine["invited_by"], mine["invited_by_name"]), (self.owner["email"], "Asha Rao"))
