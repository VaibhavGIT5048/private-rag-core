"""Epic 03, T3.1.2: today's browser-written catalog record <-> server rows, as pure functions (docs/EPIC3-3.1-DESIGN.md, section 16).

`plan` turns the old record into rows, `rebuild` turns rows back into the same shape the browser reads, and `verify` compares the
two as the migration does before it switches a person over. Nothing here touches a database. An unknown key makes `plan` fail
with the key named: a field is never dropped silently."""
import copy
import unittest

from APP.accounts import catalog

OWNED = {"d1": {"category_source": "auto"}, "d2": {"category_source": "auto"}, "d3": {"category_source": "auto"}}


def legacy():
    return {
        "orgs": [{"id": "personal", "name": "Personal", "spaces": [
            {"id": "org", "name": "My workspace",
             "docs": [
                 {"id": "d1", "name": "a.pdf", "pages": 3, "size": "1.2 MB", "kind": "document", "status": "Ready", "folder": "f1",
                  "added": "Today", "ingestedAt": "2026-11-01T00:00:00+00:00", "category": "Finance", "categorySource": "user"},
                 {"id": "d2", "name": "b.pdf", "pages": 1, "size": "—", "kind": "document", "status": "Ready", "folder": None,
                  "added": "Today", "category": "Law", "categorySource": "auto"},
                 {"id": "up", "name": "c.pdf", "pages": 0, "size": "2 MB", "kind": "document", "status": "Processing", "folder": "f1",
                  "added": "Just now", "jobId": "job-1", "uploadNote": "Uploading"},
                 {"id": "gone", "name": "deleted.pdf", "pages": 1, "status": "Ready", "folder": None}],
             "folders": [{"id": "f1", "name": "Reports"}, {"id": "f2", "name": "Archive"}],
             "collections": [{"id": "c1", "name": "Q3", "documentIds": ["d2", "d1", "gone"]}]},
            {"id": "sp2", "name": "Research", "docs": [{"id": "d3", "name": "r.pdf", "pages": 2, "status": "Ready", "folder": None}],
             "folders": [], "collections": []}]}],
        "profile": {"name": "Asha", "compact": True},
    }


def rows_for(source=None):
    return catalog.plan(source or legacy(), OWNED)


class Plan(unittest.TestCase):
    def test_spaces_folders_collections_and_their_order_become_rows(self):
        plan = rows_for()
        self.assertEqual(plan["spaces"], [("org", "My workspace", 0), ("sp2", "Research", 1)])
        self.assertEqual(plan["folders"], [("org", "f1", "Reports", 0), ("org", "f2", "Archive", 1)])
        self.assertEqual(plan["collections"], [("org", "c1", "Q3", 0)])
        self.assertEqual(plan["collection_documents"], [("c1", "d2", 0), ("c1", "d1", 1)], "a document that no longer exists is not kept")

    def test_every_place_a_document_is_listed_becomes_a_placement_in_its_space_and_folder(self):
        self.assertEqual(set(rows_for()["placements"]), {("d1", "org", "f1"), ("d2", "org", None), ("d3", "sp2", None)})

    def test_a_document_copied_into_a_second_space_is_placed_in_both_with_its_own_folder(self):
        source = legacy()
        source["orgs"][0]["spaces"][1]["docs"].append({"id": "d1", "name": "a.pdf", "pages": 3, "status": "Ready", "folder": None})
        placements = rows_for(source)["placements"]
        self.assertEqual({p for p in placements if p[0] == "d1"}, {("d1", "org", "f1"), ("d1", "sp2", None)})

    def test_the_same_document_twice_in_one_space_fails_instead_of_picking_one(self):
        source = legacy()
        source["orgs"][0]["spaces"][0]["docs"].append(dict(source["orgs"][0]["spaces"][0]["docs"][0]))
        with self.assertRaises(catalog.CatalogShapeError):
            rows_for(source)

    def test_only_a_category_a_person_set_by_hand_is_kept_the_automatic_one_comes_from_the_document(self):
        self.assertEqual(rows_for()["categories"], {"d1": "Finance"})

    def test_a_category_with_no_source_is_treated_as_hand_set_like_the_browser_does(self):
        source = legacy()
        source["orgs"][0]["spaces"][0]["docs"][1].pop("categorySource")
        self.assertEqual(rows_for(source)["categories"], {"d1": "Finance", "d2": "Law"})

    def test_uploads_in_flight_and_vanished_documents_are_counted_and_not_migrated(self):
        plan = rows_for()
        self.assertEqual(plan["dropped"], {"in_flight": 1, "missing_documents": 1})
        self.assertNotIn("up", {p[0] for p in plan["placements"]})

    def test_a_category_a_person_cleared_by_hand_stays_cleared(self):
        source = legacy()
        source["orgs"][0]["spaces"][0]["docs"][1].update(category="", categorySource="user")
        self.assertEqual(rows_for(source)["categories"], {"d1": "Finance", "d2": ""})

    def test_the_profile_is_carried_over_untouched(self):
        self.assertEqual(rows_for()["profile"], {"name": "Asha", "compact": True})

    def test_an_unknown_key_anywhere_fails_with_the_key_named_instead_of_being_dropped(self):
        for where, mutate in {
            "catalog": lambda c: c.update(surprise=1),
            "org": lambda c: c["orgs"][0].update(surprise=1),
            "space": lambda c: c["orgs"][0]["spaces"][0].update(surprise=1),
            "folder": lambda c: c["orgs"][0]["spaces"][0]["folders"][0].update(surprise=1),
            "collection": lambda c: c["orgs"][0]["spaces"][0]["collections"][0].update(surprise=1),
            "document": lambda c: c["orgs"][0]["spaces"][0]["docs"][0].update(surprise=1),
        }.items():
            with self.subTest(where=where):
                source = legacy()
                mutate(source)
                with self.assertRaises(catalog.CatalogShapeError) as caught:
                    rows_for(source)
                self.assertIn("surprise", str(caught.exception))

    def test_a_second_organization_or_a_missing_default_space_fails_visibly(self):
        source = legacy()
        source["orgs"].append({"id": "other", "name": "Other", "spaces": []})
        with self.assertRaises(catalog.CatalogShapeError):
            rows_for(source)
        with self.assertRaises(catalog.CatalogShapeError):
            rows_for({"orgs": [{"id": "personal", "name": "Personal", "spaces": []}]})

    def test_a_record_that_is_not_a_catalog_fails(self):
        for bad in (None, [], {"orgs": "x"}, {"orgs": [{"id": "personal", "name": "P", "spaces": [{"id": "org", "name": "n", "docs": "x"}]}]}):
            with self.subTest(bad=bad), self.assertRaises(catalog.CatalogShapeError):
                catalog.plan(bad, OWNED)

    def test_a_folder_pointing_at_a_folder_that_does_not_exist_fails_instead_of_losing_the_document(self):
        source = legacy()
        source["orgs"][0]["spaces"][0]["docs"][0]["folder"] = "no-such-folder"
        with self.assertRaises(catalog.CatalogShapeError):
            rows_for(source)


class RoundTrip(unittest.TestCase):
    def documents(self):
        return [{"id": i, "filename": f"{i}.pdf", "pages": 2, "ingested_at": f"2026-11-0{n}T00:00:00+00:00", "category_label": None,
                 "category_source": None, "original_bytes": None} for n, i in enumerate(("d1", "d2", "d3"), 1)]

    def test_the_rebuilt_catalog_has_the_browsers_shape_and_passes_verification(self):
        source, plan = legacy(), rows_for()
        rebuilt = catalog.rebuild(plan, self.documents())
        self.assertEqual(catalog.verify(source, rebuilt, OWNED), [])
        space = rebuilt["orgs"][0]["spaces"][0]
        self.assertEqual([d["id"] for d in space["docs"]], ["d1", "d2"])
        self.assertEqual({d["id"]: d["folder"] for d in space["docs"]}, {"d1": "f1", "d2": None})
        self.assertEqual(space["collections"], [{"id": "c1", "name": "Q3", "documentIds": ["d2", "d1"]}])
        self.assertEqual(rebuilt["profile"], {"name": "Asha", "compact": True})

    def test_a_copied_document_is_listed_in_each_space_it_was_placed_in(self):
        source = legacy()
        source["orgs"][0]["spaces"][1]["docs"].append({"id": "d1", "name": "a.pdf", "pages": 3, "status": "Ready", "folder": None})
        rebuilt = catalog.rebuild(rows_for(source), self.documents())
        spaces = {s["id"]: {d["id"]: d["folder"] for d in s["docs"]} for s in rebuilt["orgs"][0]["spaces"]}
        self.assertEqual(spaces, {"org": {"d1": "f1", "d2": None}, "sp2": {"d3": None, "d1": None}})
        self.assertEqual(catalog.verify(source, rebuilt, OWNED), [])

    def test_a_document_with_no_placement_at_all_sits_at_the_root_of_the_default_space(self):
        plan = rows_for()
        documents = self.documents() + [{"id": "new", "filename": "n.pdf", "pages": 1, "ingested_at": "2026-12-01T00:00:00+00:00",
                                         "category_label": None, "category_source": None, "original_bytes": None}]
        space = catalog.rebuild(plan, documents)["orgs"][0]["spaces"][0]
        self.assertEqual({d["id"]: d["folder"] for d in space["docs"]}["new"], None)

    def test_verification_names_each_difference(self):
        source, plan = legacy(), rows_for()
        rebuilt = catalog.rebuild(plan, self.documents())
        rebuilt["orgs"][0]["spaces"][0]["folders"].pop()
        rebuilt["profile"]["name"] = "Someone else"
        rebuilt["orgs"][0]["spaces"][0]["docs"][0]["folder"] = None
        found = catalog.verify(source, rebuilt, OWNED)
        self.assertEqual(len(found), 3, found)
        self.assertTrue(any("folders" in line for line in found) and any("profile" in line for line in found))

    def test_verification_ignores_what_is_derived(self):
        source, plan = legacy(), rows_for()
        source["orgs"][0]["spaces"][0]["docs"][0]["size"] = "9 GB"
        source["orgs"][0]["spaces"][0]["docs"][0]["added"] = "Yesterday"
        self.assertEqual(catalog.verify(source, catalog.rebuild(plan, self.documents()), OWNED), [])

    def test_planning_does_not_change_its_input(self):
        source = legacy()
        before = copy.deepcopy(source)
        rows_for(source)
        self.assertEqual(source, before)


if __name__ == "__main__":
    unittest.main()
