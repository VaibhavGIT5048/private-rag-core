"""Story A, step 9: the organization routes. Every route that names an organization goes through the one permission check (a
refusal is a 404, the same as an organization that does not exist); creating, listing mine, and the invitation answers are about the
caller's own account and are open to a pending account (APP/auth/service.py ACCOUNT_OPEN_PATHS)."""
from unittest.mock import patch

from APP import db
from APP.accounts import demo_access
from tests.safety_helpers import owner_rows
from tests.test_orgs import OrgBase


class RouteBase(OrgBase):
    def setUp(self):
        super().setUp()
        self.mail = demo_access.mail.send_message
        self.service.get_document_pages.return_value = []

    def post(self, path, user, json=None, org=None):
        headers = self.headers(user) | ({"X-Citely-Workspace": org} if org else {})
        return self.client.post(path, headers=headers, json=json)

    def get(self, path, user, org=None):
        return self.client.get(path, headers=self.headers(user) | ({"X-Citely-Workspace": org} if org else {}))

    def request(self, method, path, user, json=None):
        return self.client.request(method, path, headers=self.headers(user), json=json)

    def make_org(self, owner=None):
        r = self.post("/orgs", owner or self.owner, {"name": "Study Group"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def join(self, org_id, user, role="editor"):
        db.membership_join(org_id, user["id"], role, actor=self.owner["id"])


class CreatingAndListing(RouteBase):
    def test_a_person_creates_one_and_sees_it_in_their_workspaces_with_what_they_may_do(self):
        org_id = self.make_org()
        body = self.get("/me/workspaces", self.owner).json()
        self.assertEqual([w["kind"] for w in body["workspaces"]], ["personal", "org"])
        org = body["workspaces"][1]
        self.assertEqual((org["id"], org["name"], org["role"], org["state"]), (org_id, "Study Group", "owner", "active"))
        self.assertTrue(org["actions"]["upload"]["allowed"])
        self.assertEqual(org["actions"]["ask"], {"allowed": False, "reason": "Asking comes with the shared workspace."})
        self.assertEqual(body["invitations"], [])

    def test_the_second_one_is_refused_and_so_are_bad_names_and_unapproved_accounts(self):
        self.make_org()
        r = self.post("/orgs", self.owner, {"name": "Second"})
        self.assertEqual((r.status_code, r.json()["code"]), (409, "already_owner"))
        for bad in ("", "x" * 41, "a\nb"):
            self.assertEqual(self.post("/orgs", self.person(1), {"name": bad}).status_code, 422, bad)
        self.assertEqual(self.post("/orgs", self.person(1), {"name": "ok", "extra": 1}).status_code, 422)
        self.assertEqual(self.client.post("/orgs", json={"name": "x"}).status_code, 401)
        member_only = self.person(2)
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE users SET status = 'member_only' WHERE id = ?", (member_only["id"],))
        r = self.post("/orgs", member_only, {"name": "Mine"})
        self.assertEqual((r.status_code, r.json()["code"]), (403, "not_approved"))

    def test_each_role_sees_its_own_locks_with_the_reason(self):
        org_id = self.make_org()
        editor, reader = self.person(1), self.person(2)
        self.join(org_id, editor, "editor")
        self.join(org_id, reader, "reader")
        mine = lambda user: next(w for w in self.get("/me/workspaces", user).json()["workspaces"] if w["id"] == org_id)["actions"]
        self.assertEqual(mine(reader)["upload"], {"allowed": False, "reason": "Only editors and the owner can upload."})
        self.assertEqual(mine(reader)["manage_workspace"], {"allowed": False, "reason": "Only the owner can do this."})
        self.assertTrue(mine(editor)["upload"]["allowed"])
        self.assertEqual(mine(editor)["manage_members"], {"allowed": False, "reason": "Only the owner can do this."})
        self.assertEqual(mine(reader)["view_activity"], {"allowed": False, "reason": "Only the owner can see this."})
        self.assertTrue(mine(self.owner)["view_activity"]["allowed"])


class RenamingDeletingAndLeaving(RouteBase):
    def test_the_owner_renames_and_only_the_owner(self):
        org_id = self.make_org()
        reader = self.person(1)
        self.join(org_id, reader, "reader")
        self.assertEqual(self.request("PATCH", f"/orgs/{org_id}", self.owner, {"name": "Circle"}).status_code, 200)
        self.assertEqual(self.request("PATCH", f"/orgs/{org_id}", reader, {"name": "Mine"}).status_code, 404)
        self.assertEqual(self.request("PATCH", f"/orgs/{org_id}", self.person(2), {"name": "Mine"}).status_code, 404)
        self.assertEqual(owner_rows("SELECT name FROM workspaces WHERE id = ?", (org_id,)), [("Circle",)])

    def test_deleting_needs_the_exact_name_and_ends_access_at_once(self):
        org_id = self.make_org()
        reader = self.person(1)
        self.join(org_id, reader, "reader")
        self.assertEqual(self.request("DELETE", f"/orgs/{org_id}", self.owner, {"confirm": "study group"}).status_code, 400)
        self.assertEqual(self.request("DELETE", f"/orgs/{org_id}", reader, {"confirm": "Study Group"}).status_code, 404)
        self.assertEqual(self.request("DELETE", f"/orgs/{org_id}", self.owner, {"confirm": "Study Group"}).status_code, 200)
        self.assertEqual(self.get(f"/orgs/{org_id}/library", reader).status_code, 404)
        self.assertEqual(self.get(f"/orgs/{org_id}/library", self.owner).status_code, 404)
        self.assertEqual(self.post("/orgs", self.owner, {"name": "Again"}).status_code, 201)       # they may create another

    def test_a_member_leaves_and_the_owner_cannot(self):
        org_id = self.make_org()
        editor = self.person(1)
        self.join(org_id, editor)
        self.assertEqual(self.post(f"/orgs/{org_id}/leave", editor).status_code, 200)
        self.assertEqual(self.get(f"/orgs/{org_id}/library", editor).status_code, 404)
        r = self.post(f"/orgs/{org_id}/leave", self.owner)
        self.assertEqual((r.status_code, r.json()["code"]), (409, "last_owner"))

    def test_a_member_of_a_suspended_organization_can_only_leave_it(self):
        org_id = self.make_org()
        editor = self.person(1)
        stranger = self.person(2)
        self.join(org_id, editor)
        db.transition_org(org_id, "suspend", actor=self.admin_user["id"])
        # Everything else is refused (404), as before ...
        self.assertEqual(self.get(f"/orgs/{org_id}/library", editor).status_code, 404)
        self.assertEqual(self.get(f"/orgs/{org_id}/members", editor).status_code, 404)
        # ... the list says leaving is the one thing they may do ...
        mine = next(w for w in self.get("/me/workspaces", editor).json()["workspaces"] if w["id"] == org_id)
        self.assertEqual(mine["state"], "suspended")
        self.assertEqual({k for k, v in mine["actions"].items() if v["allowed"]}, {"leave_organization"})
        # ... a stranger still gets nothing, and the owner is still told they cannot leave ...
        self.assertEqual(self.post(f"/orgs/{org_id}/leave", stranger).status_code, 404)
        r = self.post(f"/orgs/{org_id}/leave", self.owner)
        self.assertEqual((r.status_code, r.json()["code"]), (409, "last_owner"))
        # ... and the editor can leave, once.
        self.assertEqual(self.post(f"/orgs/{org_id}/leave", editor).json(), {"left": True})
        self.assertEqual(self.post(f"/orgs/{org_id}/leave", editor).status_code, 404)

    def test_leaving_is_an_organization_action_the_personal_workspace_never_offers(self):
        personal = next(w for w in self.get("/me/workspaces", self.owner).json()["workspaces"] if w["kind"] == "personal")
        self.assertFalse(personal["actions"]["leave_organization"]["allowed"])
        from APP.accounts import authz
        for role, actions in authz.CAPABILITIES.items():
            self.assertNotIn("leave_organization", actions, role)

    def test_nobody_can_leave_a_closed_organization_because_it_is_gone(self):
        org_id = self.make_org()
        editor = self.person(1)
        self.join(org_id, editor)
        db.transition_org(org_id, "close", actor=self.owner["id"])
        self.assertEqual(self.post(f"/orgs/{org_id}/leave", editor).status_code, 404)


class MembersAndInvitations(RouteBase):
    def test_the_owner_invites_by_email_and_the_message_names_no_id_and_no_link_to_follow(self):
        org_id = self.make_org()
        invitee = self.person(1)
        with patch("APP.auth.email.send_message") as send:
            r = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": invitee["email"], "role": "editor"})
        self.assertEqual(r.status_code, 201, r.text)
        invitation = r.json()
        self.assertEqual(set(invitation), {"id", "email", "role", "expires_at", "emailed"})
        self.assertEqual(send.call_count, 1)
        to, subject, plain = send.call_args.args[:3]
        html = send.call_args.args[3]
        self.assertEqual((to, subject), (invitee["email"], "You're invited to an organization on Citely"))     # a fixed subject: no typed text in a header
        self.assertIn("Study Group", plain)
        self.assertIn("Study Group", html)
        for body in (plain, html):
            self.assertNotIn(invitation["id"], body)

    def test_the_invited_person_sees_it_and_accepts_it_and_it_appears_in_their_workspaces(self):
        org_id = self.make_org()
        invitee = self.person(1)
        invitation = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": invitee["email"], "role": "reader"}).json()
        listed = self.get("/me/invitations", invitee).json()
        self.assertEqual([(i["id"], i["org_name"], i["role"]) for i in listed["invitations"]], [(invitation["id"], "Study Group", "reader")])
        r = self.post("/invitations/accept", invitee, {"id": invitation["id"]})
        self.assertEqual((r.status_code, r.json()), (200, {"org_id": org_id}))
        mine = self.get("/me/workspaces", invitee).json()
        self.assertEqual([w["role"] for w in mine["workspaces"]], ["owner", "reader"])
        self.assertEqual(self.post("/invitations/accept", invitee, {"id": invitation["id"]}).json()["code"], "used")

    def test_a_pending_account_can_use_exactly_the_invitation_routes(self):
        org_id = self.make_org()
        pending = self.person(1)
        with db._connect(owner=True) as conn:
            conn.execute("UPDATE users SET status = 'pending' WHERE id = ?", (pending["id"],))
        invitation = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": pending["email"], "role": "editor"}).json()
        self.assertEqual(self.get("/me/invitations", pending).status_code, 200)
        self.assertEqual(self.get("/documents", pending).status_code, 403)
        self.assertEqual(self.get("/me/workspaces", pending).status_code, 403)
        self.assertEqual(self.post("/invitations/accept", pending, {"id": invitation["id"]}).status_code, 200)
        self.assertEqual(owner_rows("SELECT status FROM users WHERE id = ?", (pending["id"],)), [("member_only",)])
        self.assertEqual(self.get("/documents", pending).status_code, 200)                         # member_only is not blocked

    def test_declining_wrong_account_and_unknown_ids(self):
        org_id = self.make_org()
        invitee, stranger = self.person(1), self.person(2)
        invitation = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": invitee["email"], "role": "editor"}).json()
        r = self.post("/invitations/accept", stranger, {"id": invitation["id"]})
        self.assertEqual((r.status_code, r.json()["code"]), (403, "wrong_email"))
        self.assertEqual(self.post("/invitations/accept", stranger, {"id": "nope"}).status_code, 404)
        self.assertEqual(self.post("/invitations/decline", stranger, {"id": invitation["id"]}).json(), {"declined": False})
        self.assertEqual(self.post("/invitations/decline", invitee, {"id": invitation["id"]}).json(), {"declined": True})

    def test_only_the_owner_manages_people_and_other_organizations_see_nothing(self):
        org_id = self.make_org()
        editor, reader, outsider = self.person(1), self.person(2), self.person(3)
        self.join(org_id, editor, "editor")
        self.join(org_id, reader, "reader")
        other = self.make_org(owner=outsider)
        for user in (editor, reader, outsider):
            for method, path, body in (("POST", f"/orgs/{org_id}/invitations", {"email": "x@example.org", "role": "editor"}),
                                       ("GET", f"/orgs/{org_id}/invitations", None),
                                       ("PATCH", f"/orgs/{org_id}/members/{reader['id']}", {"role": "editor"}),
                                       ("DELETE", f"/orgs/{org_id}/members/{reader['id']}", None),
                                       ("GET", f"/orgs/{org_id}/activity", None)):
                with self.subTest(who=user["email"], route=f"{method} {path}"):
                    self.assertEqual(self.request(method, path, user, body).status_code, 404)
        self.assertEqual(self.get(f"/orgs/{org_id}/members", outsider).status_code, 404)
        self.assertEqual(self.get(f"/orgs/{other}/members", self.owner).status_code, 404)           # nor can this owner read the other organization

    def test_the_member_list_shows_emails_and_roles_and_only_the_owner_sees_invitations_and_seats(self):
        org_id = self.make_org()
        reader = self.person(1)
        self.join(org_id, reader, "reader")
        self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": "held@example.org", "role": "editor"})
        owner_view = self.get(f"/orgs/{org_id}/members", self.owner).json()
        self.assertEqual({(m["email"], m["role"]) for m in owner_view["members"]}, {(self.owner["email"], "owner"), (reader["email"], "reader")})
        self.assertEqual(owner_view["seats"], {"members": 2, "invitations": 1, "used": 3, "limit": 6})
        self.assertEqual([i["email"] for i in owner_view["invitations"]], ["held@example.org"])
        member_view = self.get(f"/orgs/{org_id}/members", reader).json()
        self.assertEqual(set(member_view), {"members"})                                              # no invitations, no seat figures

    def test_the_member_list_carries_each_members_saved_avatar(self):
        # #67, #78: the picture a person set in their profile shows in the organization too (settings, never an image).
        from APP.accounts import catalog_store
        org_id = self.make_org()
        reader = self.person(1)
        self.join(org_id, reader, "reader")
        avatar = {"theme": "micah", "skin": 6, "hairColor": 0, "bg": 0, "parts": {"mouth": "smile"}, "initials": False}
        self.assertEqual(catalog_store.write_profile(reader["id"], {"avatar": avatar}, 0), 1)
        members = {m["id"]: m for m in self.get(f"/orgs/{org_id}/members", self.owner).json()["members"]}
        self.assertEqual(members[reader["id"]]["avatar"], avatar)
        self.assertIsNone(members[self.owner["id"]]["avatar"])                                      # never set: the page draws initials
        with self.subTest("a stored value the picker could not make is not served"):
            from APP import db
            with db._connect() as conn:
                db._service_in(conn)
                conn.execute("UPDATE person_profile SET value = ? WHERE owner_id = ?", ('{"avatar": {"theme": "orks"}}', reader["id"]))
            members = {m["id"]: m for m in self.get(f"/orgs/{org_id}/members", reader).json()["members"]}
            self.assertIsNone(members[reader["id"]]["avatar"])

    def test_the_owner_changes_a_role_removes_a_member_and_resends_or_revokes(self):
        org_id = self.make_org()
        reader = self.person(1)
        self.join(org_id, reader, "reader")
        self.assertEqual(self.request("PATCH", f"/orgs/{org_id}/members/{reader['id']}", self.owner, {"role": "editor"}).status_code, 200)
        self.assertEqual(self.request("PATCH", f"/orgs/{org_id}/members/{reader['id']}", self.owner, {"role": "owner"}).status_code, 422)
        invitation = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": "held@example.org", "role": "editor"}).json()
        with patch("APP.auth.email.send_message") as send:
            self.assertEqual(self.post(f"/orgs/{org_id}/invitations/{invitation['id']}/resend", self.owner).status_code, 200)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(self.request("DELETE", f"/orgs/{org_id}/invitations/{invitation['id']}", self.owner).status_code, 200)
        self.assertEqual(self.request("DELETE", f"/orgs/{org_id}/members/{reader['id']}", self.owner).status_code, 200)
        self.assertEqual(self.get(f"/orgs/{org_id}/library", reader).status_code, 404)             # removed: the next request is refused
        r = self.request("DELETE", f"/orgs/{org_id}/members/{self.owner['id']}", self.owner)
        self.assertEqual((r.status_code, r.json()["code"]), (409, "last_owner"))

    def test_the_invitation_email_links_to_the_workspace_with_the_invitation_marked(self):
        # #86: the link opens the workspace (signed in: straight there; signed out: sign-in first) and the page shows the invitation.
        from APP.auth import email_templates
        org_id = self.make_org()
        invitation = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": "held@example.org", "role": "editor"}).json()
        with patch("APP.auth.email.send_message") as send:
            self.post(f"/orgs/{org_id}/invitations/{invitation['id']}/resend", self.owner)
        want = email_templates.APP_PUBLIC_URL.rstrip("/") + "/home/?invited=1"
        text, html = send.call_args.args[2], send.call_args.args[3]
        self.assertIn(want, text)
        self.assertIn(want.replace("&", "&amp;"), html)

    def test_a_full_organization_refuses_another_invitation_with_the_reason(self):
        org_id = self.make_org()
        for n in range(1, 6):
            self.join(org_id, self.person(n), "reader")
        r = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": "late@example.org", "role": "reader"})
        self.assertEqual((r.status_code, r.json()["code"]), (409, "org_full"))

    def test_a_mail_that_cannot_be_sent_does_not_undo_the_invitation_and_says_so(self):
        org_id = self.make_org()
        with patch("APP.auth.email.send_message", side_effect=RuntimeError("service down")):
            r = self.post(f"/orgs/{org_id}/invitations", self.owner, {"email": "friend@example.org", "role": "editor"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["emailed"], False)                                                # the owner can resend
        self.assertEqual(len(db.org_invitations(org_id)), 1)


class OddIdsAreNeverACrash(RouteBase):
    def test_a_nul_in_any_id_is_a_clean_refusal(self):
        org_id = self.make_org()
        for method, path, body in (("PATCH", f"/orgs/{org_id}/members/%00", {"role": "editor"}), ("DELETE", f"/orgs/{org_id}/members/%00", None),
                                   ("POST", f"/orgs/{org_id}/invitations/%00/resend", None), ("DELETE", f"/orgs/{org_id}/invitations/%00", None),
                                   ("POST", "/invitations/accept", {"id": "\u0000"}), ("POST", "/invitations/decline", {"id": "a\u0000b"}),
                                   ("POST", "/invitations/accept", {"id": "x" * 65})):
            with self.subTest(route=f"{method} {path}"):
                self.assertIn(self.request(method, path, self.owner, body).status_code, (404, 422))


class TheLibraryRoutes(RouteBase):
    def test_thumbnail_returns_the_first_page_without_counting_as_an_open(self):
        org_id = self.make_org()
        reader = self.person(1)
        self.join(org_id, reader, "reader")
        doc = db.create_document(self.owner["id"], "report.txt", pages=2, tenant_id=org_id)
        self.service.get_document_pages.return_value = [
            {"page": 1, "text": "First page"},
            {"page": 2, "text": "Second page"},
        ]

        thumbnail = self.get(f"/documents/{doc}/pages?preview=true", reader, org=org_id)
        self.assertEqual(thumbnail.status_code, 200, thumbnail.text)
        self.assertEqual(thumbnail.json(), [{"page": 1, "text": "First page", "extraction_version": ""}])
        library = f"/orgs/{org_id}/library"
        self.assertIsNone(self.get(library, self.owner).json()["documents"][0]["last_viewer"])

        reader_open = self.get(f"/documents/{doc}/pages", reader, org=org_id)
        self.assertEqual(len(reader_open.json()), 2)
        self.assertEqual(self.get(library, self.owner).json()["documents"][0]["last_viewer"], reader["email"])

    def test_catalog_is_shared_inside_the_organization_and_edits_require_an_editor(self):
        org_id = self.make_org()
        editor, reader, outsider = (self.person(i) for i in (1, 2, 3))
        self.join(org_id, editor)
        self.join(org_id, reader, "reader")
        doc = db.create_document(self.owner["id"], "report.txt", pages=2, tenant_id=org_id)
        folder = {"id": "reports", "space_id": "org", "name": "Reports", "document_ids": [doc]}

        self.assertEqual(self.post("/catalog/folders", reader, folder, org=org_id).status_code, 404)
        result = self.post("/catalog/folders", editor, folder, org=org_id)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.get("/catalog", outsider, org=org_id).status_code, 404)
        for member in (self.owner, editor, reader):
            result = self.get("/catalog", member, org=org_id)
            self.assertEqual(result.status_code, 200, result.text)
            space = result.json()["catalog"]["orgs"][0]["spaces"][0]
            self.assertEqual([(item["id"], item["name"]) for item in space["folders"]], [("reports", "Reports")])
            self.assertEqual([(item["id"], item["folder"]) for item in space["docs"]], [(doc, "reports")])

    def test_the_owner_sees_last_viewed_and_nobody_else_does(self):
        org_id = self.make_org()
        editor, reader = self.person(1), self.person(2)
        self.join(org_id, editor, "editor")
        self.join(org_id, reader, "reader")
        doc = db.create_document(editor["id"], "report.pdf", pages=2, tenant_id=org_id)
        self.assertEqual(self.get(f"/documents/{doc}/pages", reader, org=org_id).status_code, 200)       # opening it records the view
        owner_view = self.get(f"/orgs/{org_id}/library", self.owner).json()["documents"]
        self.assertEqual((owner_view[0]["filename"], owner_view[0]["last_viewer"]), ("report.pdf", reader["email"]))
        self.assertEqual(owner_view[0]["uploaded_by"]["email"], editor["email"])
        for user in (editor, reader):
            member_view = self.get(f"/orgs/{org_id}/library", user).json()["documents"]
            self.assertNotIn("last_viewed_at", member_view[0])
            self.assertNotIn("last_viewer", member_view[0])
        self.assertEqual(self.get(f"/orgs/{org_id}/activity", self.owner).status_code, 200)
        self.assertEqual(self.get(f"/orgs/{org_id}/activity", editor).status_code, 404)
