"""Story A, step 5: an organization has its own capability table inside authorize().

Reader: list, read documents, cited passages, originals. Editor: the same plus upload and organize, and delete only their own
files. Owner: everything the enterprise owner has except asking. Nobody may ask or use private chat in an organization until the
shared workspace (Story B). The enterprise role table is untouched."""
from APP import db
from APP.accounts import authz
from tests.test_orgs import OrgBase

# Leaving is every member's: it is the one action that also works while the organization is suspended.
READER = {"list_documents", "read_document", "download_original", "read_citation_passage", "leave_organization"}
EDITOR = READER | {"upload", "organize", "delete_document", "chat_read", "chat_post"}


class TheOrganizationCapabilityTable(OrgBase):
    def test_the_table_has_exactly_these_roles_and_actions(self):
        self.assertEqual(set(authz.ORG_CAPABILITIES), {"owner", "content_manager", "member"})
        self.assertEqual(authz.ORG_CAPABILITIES["member"], READER)
        self.assertEqual(authz.ORG_CAPABILITIES["content_manager"], EDITOR)
        self.assertEqual(authz.ORG_CAPABILITIES["owner"], set(authz.ACTIONS) - {"ask", "use_private_chat"})
        for role, actions in authz.ORG_CAPABILITIES.items():
            self.assertTrue(actions <= set(authz.ACTIONS), role)
        self.assertTrue(authz.ORG_CAPABILITIES["member"] <= authz.ORG_CAPABILITIES["content_manager"] <= authz.ORG_CAPABILITIES["owner"])

    def test_view_activity_is_the_owners_and_the_enterprise_admin_s_alone(self):
        self.assertIn("view_activity", authz.ACTIONS)
        self.assertEqual({r for r, a in authz.CAPABILITIES.items() if "view_activity" in a}, {"owner", "admin"})
        self.assertEqual({r for r, a in authz.ORG_CAPABILITIES.items() if "view_activity" in a}, {"owner"})


class AuthorizeInsideAnOrganization(OrgBase):
    def setUp(self):
        super().setUp()
        self.org_id = self.org()
        self.editor, self.reader, self.outsider = self.person(1), self.person(2), self.person(3)
        db.membership_join(self.org_id, self.editor["id"], "editor", actor=self.owner["id"])
        db.membership_join(self.org_id, self.reader["id"], "reader", actor=self.owner["id"])
        self.owners_doc = db.create_document(self.owner["id"], "owner.pdf", pages=1, tenant_id=self.org_id)
        self.editors_doc = db.create_document(self.editor["id"], "editor.pdf", pages=1, tenant_id=self.org_id)

    def allowed(self, user, action, doc=None):
        resource = authz.Resource("document", doc) if doc else None
        return authz.authorize(user["id"], action, resource=resource, tenant_id=None if doc else self.org_id, record=False)

    def test_each_role_gets_exactly_its_actions(self):
        for user, granted in ((self.owner, set(authz.ORG_CAPABILITIES["owner"])), (self.editor, EDITOR), (self.reader, READER)):
            for action in authz.ACTIONS:
                with self.subTest(user=user["email"], action=action):
                    decision = self.allowed(user, action) if action not in ("delete_document",) else self.allowed(user, action, self.editors_doc if user is not self.reader else self.owners_doc)
                    self.assertEqual(decision.allowed, action in granted, decision)

    def test_nobody_asks_or_uses_private_chat_in_an_organization_not_even_the_owner(self):
        for user in (self.owner, self.editor, self.reader):
            for action in ("ask", "use_private_chat"):
                self.assertFalse(self.allowed(user, action).allowed, (user["email"], action))
        self.assertTrue(authz.authorize(self.owner["id"], "ask", record=False).allowed)           # their personal workspace is untouched

    def test_an_editor_deletes_only_their_own_files_and_the_owner_deletes_any(self):
        self.assertTrue(self.allowed(self.editor, "delete_document", self.editors_doc).allowed)
        refused = self.allowed(self.editor, "delete_document", self.owners_doc)
        self.assertEqual((refused.allowed, refused.reason), (False, "not_uploader"))
        self.assertTrue(self.allowed(self.owner, "delete_document", self.editors_doc).allowed)
        self.assertTrue(self.allowed(self.owner, "delete_document", self.owners_doc).allowed)
        self.assertFalse(self.allowed(self.reader, "delete_document", self.editors_doc).allowed)

    def test_an_outsider_and_a_removed_member_get_nothing(self):
        self.assertEqual(self.allowed(self.outsider, "list_documents").reason, "not_a_member")
        db.membership_remove(self.org_id, self.reader["id"], actor=self.owner["id"])
        self.assertEqual(self.allowed(self.reader, "read_document", self.owners_doc).reason, "not_a_member")


class AskingIsRefusedOnTheRoutes(OrgBase):
    def test_query_and_chat_routes_answer_not_available_inside_an_organization(self):
        org_id = self.org()
        doc = db.create_document(self.owner["id"], "a.pdf", pages=1, tenant_id=org_id)
        headers = {**self.headers(self.owner), "X-Citely-Workspace": org_id}
        for path, body in (("/query", {"document_id": doc, "question": "what is it"}), ("/query/stream", {"document_id": doc, "question": "what is it"})):
            with self.subTest(path=path):
                r = self.client.post(path, headers=headers, json=body)
                self.assertEqual(r.status_code, 404, r.text)
        self.assertEqual(self.client.get("/documents", headers=headers).status_code, 200)         # but the library lists
        self.assertEqual(self.client.get(f"/documents/{doc}/history", headers=headers).status_code, 404)
        from tests.safety_helpers import owner_rows
        self.assertEqual(owner_rows("SELECT COUNT(*) FROM chat_turns WHERE tenant_id = ?", (org_id,)), [(0,)])
