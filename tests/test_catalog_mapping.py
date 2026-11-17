"""Epic 03, T3.1.2: today's browser-written catalog record <-> server rows, as pure functions (docs/EPIC3-3.1-DESIGN.md, section 16).

`plan` turns the old record into rows, `rebuild` turns rows back into the same shape the browser reads, and `verify` compares the
two as the migration does before it switches a person over. Nothing here touches a database. An unknown key makes `plan` fail
with the key named: a field is never dropped silently."""
import copy
import hashlib
import random
import time
import unittest

from APP.accounts import catalog, catalog_ops as ops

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


class RepeatedMembers(unittest.TestCase):
    def test_a_collection_that_lists_the_same_document_twice_keeps_it_once_in_its_first_place_and_the_move_verifies(self):
        source = legacy()
        source["orgs"][0]["spaces"][0]["collections"][0]["documentIds"] = ["d2", "d1", "d2", "d1", "d2"]
        plan = catalog.plan(source, OWNED)
        self.assertEqual(plan["collection_documents"], [("c1", "d2", 0), ("c1", "d1", 1)])
        documents = [{"id": i, "filename": f"{i}.pdf", "pages": 2, "ingested_at": f"2026-11-0{n}T00:00:00+00:00", "category_label": None,
                      "category_source": None, "original_bytes": None} for n, i in enumerate(("d1", "d2", "d3"), 1)]
        self.assertEqual(catalog.verify(source, catalog.rebuild(plan, documents), OWNED), [])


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


def messy():
    """A record the API could never have created: long, invisible, joined and clashing names, ids with a slash, a newline or only dots,
    a folder id used twice, a hand-set category that is too long, and a document in a folder whose id is bad."""
    return {"orgs": [{"id": "personal", "name": "Personal", "spaces": [
        {"id": "org", "name": "My workspace",
         "docs": [{"id": "d1", "name": "a.pdf", "folder": "a/b", "category": "x" * 100, "categorySource": "user"},
                  {"id": "d2", "name": "b.pdf", "folder": "dup"}],
         "folders": [{"id": "a/b", "name": "  Cafe\u0301  "}, {"id": "f\n", "name": "x" * 130}, {"id": ".", "name": "\u200b"},
                     {"id": "dup", "name": "Reports"}, {"id": "ok", "name": "reports"}],
         "collections": [{"id": "..", "name": "Q3", "documentIds": ["d2", "d1"]}, {"id": "c2", "name": "q3", "documentIds": ["d1"]}]},
        {"id": "sp/2", "name": "my WORKSPACE", "docs": [{"id": "d3", "name": "r.pdf", "folder": "dup"}],
         "folders": [{"id": "dup", "name": "Reports"}], "collections": []}]}], "profile": {"name": "Asha"}}


def one_space(folders=(), collections=(), name="My workspace", docs=()):
    return {"orgs": [{"id": "personal", "name": "Personal", "spaces": [
        {"id": "org", "name": name, "docs": list(docs), "folders": list(folders), "collections": list(collections)}]}], "profile": {}}


def folder_names(record):
    return [f["name"] for f in record["orgs"][0]["spaces"][0]["folders"]]


class Repair(unittest.TestCase):
    """A legacy record that breaks the rules the API enforces today (names, ids, labels) is repaired, deterministically, so the move
    stores rows the API itself could have created instead of failing and leaving the person on the old way (design section 18)."""
    ZWJ, ZWNJ = "\u200d", "\u200c"

    def fixed_names(self, *names):
        record, count = catalog.repair(one_space(folders=[{"id": f"f{i}", "name": n} for i, n in enumerate(names)]))
        return folder_names(record), count

    def test_a_valid_record_passes_through_unchanged_with_no_repairs(self):
        source = legacy()
        repaired, count = catalog.repair(source)
        self.assertEqual((repaired, count), (legacy(), 0))
        plan = rows_for(source)
        self.assertEqual(plan["repairs"], 0)
        self.assertEqual(plan["spaces"], [("org", "My workspace", 0), ("sp2", "Research", 1)])

    def test_a_name_is_composed_and_trimmed(self):
        self.assertEqual(self.fixed_names("  Cafe\u0301  "), (["Caf\u00e9"], 1))

    def test_characters_the_api_refuses_are_removed_and_the_rest_kept(self):
        self.assertEqual(self.fixed_names("Re\u200bpo\u202ert\u0000s\ud800\u2028!\t")[0], ["Reports!"])
        self.assertEqual(self.fixed_names("a\u2060b\ufeffc\u00add")[0], ["abcd"], "every other format character goes")

    def test_a_name_with_nothing_visible_left_becomes_untitled(self):
        for bad in ("", "   ", "\u200b", "\u3164", "\u2800", "\ufe0f", "\u200d", "\u202e\u200b"):
            with self.subTest(name=repr(bad)):
                self.assertEqual(self.fixed_names(bad)[0], ["Untitled"])

    def test_a_name_is_cut_to_120_code_points_not_bytes(self):
        self.assertEqual(self.fixed_names("x" * 500)[0], ["x" * 120])
        self.assertEqual(self.fixed_names("\U0001F600" * 130)[0], ["\U0001F600" * 120])
        self.assertEqual(self.fixed_names("x" * 120)[1], 0)

    def test_a_cut_never_leaves_a_dangling_joiner_or_trailing_space(self):
        cut = self.fixed_names("a" * 119 + " b")[0][0]
        self.assertEqual(cut, "a" * 119, "the space the cut exposed is trimmed")
        cut = self.fixed_names("a" * 119 + self.ZWJ + "b")[0][0]
        self.assertEqual(cut, "a" * 119, "the joiner the cut left at the end goes")

    def test_a_joiner_between_two_visible_characters_is_kept_anywhere_else_it_goes(self):
        family = "\U0001F469\u200d\U0001F469\u200d\U0001F467"
        persian = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"
        self.assertEqual(self.fixed_names(family, persian), ([family, persian], 0))
        z = self.ZWJ
        for bad, good in ((z + "a", "a"), ("a" + z, "a"), ("a" + z + z + "b", "ab"), ("a " + z + "b", "a b"), ("a" + z + " b", "a b"),
                          ("a" + z + self.ZWNJ + "b", "ab"), ("\U0001F469\u200b\u200d\U0001F469", "\U0001F469\u200d\U0001F469")):
            with self.subTest(name=repr(bad)):
                self.assertEqual(self.fixed_names(bad)[0], [good])

    def test_a_mark_before_the_joiner_counts_with_the_letter_it_marks(self):
        indic, flag = "\u0915\u094d\u200d\u0937", "\U0001F3F3\ufe0f\u200d\U0001F308"
        self.assertEqual(self.fixed_names(indic, flag), ([indic, flag], 0))

    def test_duplicates_are_numbered_by_the_database_rule_in_the_order_of_the_record(self):
        names, count = self.fixed_names("Reports", "reports", "REPORTS", "\uff32eports", "Other")
        self.assertEqual(names, ["Reports", "reports (2)", "REPORTS (3)", "\uff32eports (4)", "Other"])
        self.assertEqual(count, 3)

    def test_a_copied_workspace_twice_gets_a_number_not_a_second_copy_label(self):
        self.assertEqual(self.fixed_names("X", "X \u2014 copy", "X \u2014 copy")[0], ["X", "X \u2014 copy", "X \u2014 copy (2)"])

    def test_the_number_makes_room_by_cutting_the_base_and_the_result_stays_within_120(self):
        names, _ = self.fixed_names("x" * 120, "x" * 127, "x" * 120)
        self.assertEqual(names, ["x" * 120, "x" * 116 + " (2)", "x" * 116 + " (3)"])
        self.assertTrue(all(len(n) <= 120 for n in names))

    def test_a_numbered_name_that_is_taken_gets_the_next_number(self):
        self.assertEqual(self.fixed_names("A", "A", "A (2)")[0], ["A", "A (2)", "A (2) (2)"])

    def test_names_clash_only_inside_their_own_scope(self):
        record = {"orgs": [{"id": "personal", "name": "P", "spaces": [
            {"id": "org", "name": "Hub", "docs": [], "folders": [{"id": "f1", "name": "Same"}],
             "collections": [{"id": "c1", "name": "Same", "documentIds": []}]},
            {"id": "s2", "name": "hub", "docs": [], "folders": [{"id": "f2", "name": "Same"}], "collections": [{"id": "c2", "name": "Same", "documentIds": []}]}]}]}
        repaired, count = catalog.repair(record)
        spaces = repaired["orgs"][0]["spaces"]
        self.assertEqual([s["name"] for s in spaces], ["Hub", "hub (2)"], "space names are unique across the workspace")
        self.assertEqual([f["name"] for s in spaces for f in s["folders"]], ["Same", "Same"], "a folder name is per space")
        self.assertEqual([c["name"] for s in spaces for c in s["collections"]], ["Same", "Same"], "folders and collections are separate")
        self.assertEqual(count, 1)

    def test_an_id_the_api_would_refuse_gets_a_stable_replacement_and_every_reference_follows(self):
        repaired, count = catalog.repair(messy())
        space = repaired["orgs"][0]["spaces"][0]
        by_name = {f["name"]: f["id"] for f in space["folders"]}
        new_id = by_name["Caf\u00e9"]
        self.assertRegex(new_id, r"r-[0-9a-f]{20}")
        self.assertEqual(new_id, "r-" + hashlib.sha1(b"a/b").hexdigest()[:20])
        self.assertEqual({d["id"]: d["folder"] for d in space["docs"]}["d1"], new_id, "the document follows its folder's new id")
        ids = [f["id"] for f in space["folders"]] + [c["id"] for c in space["collections"]] + [s["id"] for s in repaired["orgs"][0]["spaces"]]
        self.assertTrue(all(ops._id(i) == i for i in ids), ids)
        self.assertEqual(repaired["orgs"][0]["spaces"][1]["id"], "r-" + hashlib.sha1(b"sp/2").hexdigest()[:20])

    def test_two_different_bad_ids_never_become_one_and_a_repeated_bad_id_gets_two_ids(self):
        record = one_space(folders=[{"id": i, "name": f"n{n}"} for n, i in enumerate(("a/b", "a\\b", "a/b", ".", "..", "x" * 65, "x" * 66))])
        ids = [f["id"] for f in catalog.repair(record)[0]["orgs"][0]["spaces"][0]["folders"]]
        self.assertEqual(len(set(ids)), 7, ids)
        self.assertTrue(all(ops._id(i) == i for i in ids))

    def test_a_replacement_never_lands_on_an_id_the_record_already_uses(self):
        taken = "r-" + hashlib.sha1(b"a/b").hexdigest()[:20]
        record = one_space(folders=[{"id": "a/b", "name": "one"}, {"id": taken, "name": "two"}])
        folders = catalog.repair(record)[0]["orgs"][0]["spaces"][0]["folders"]
        self.assertEqual(folders[1]["id"], taken, "a valid id is never renamed to make room")
        self.assertNotEqual(folders[0]["id"], taken)

    def test_a_folder_id_used_in_two_spaces_is_replaced_in_the_second_and_its_documents_follow(self):
        repaired, count = catalog.repair(messy())
        first, second = repaired["orgs"][0]["spaces"]
        self.assertEqual(second["folders"][0]["id"] != "dup", True)
        self.assertEqual(second["docs"][0]["folder"], second["folders"][0]["id"])
        self.assertEqual({d["id"]: d["folder"] for d in first["docs"]}["d2"], "dup")

    def test_a_category_label_gets_the_same_hygiene_and_is_cut_to_80(self):
        repaired, _ = catalog.repair(messy())
        self.assertEqual(repaired["orgs"][0]["spaces"][0]["docs"][0]["category"], "x" * 80)
        for given, expected in (("Fin\u200bance ", "Finance"), ("\u200b", ""), ("", ""), ("a\u2060b", "ab")):
            record = one_space(docs=[{"id": "d1", "name": "a", "category": given, "categorySource": "user"}])
            with self.subTest(label=repr(given)):
                self.assertEqual(catalog.repair(record)[0]["orgs"][0]["spaces"][0]["docs"][0]["category"], expected)

    def test_an_automatic_category_is_not_touched_it_is_not_moved(self):
        record = one_space(docs=[{"id": "d1", "name": "a", "category": "x" * 100, "categorySource": "auto"}])
        self.assertEqual(catalog.repair(record), (record, 0))

    def test_repairing_a_repaired_record_changes_nothing(self):
        once, count = catalog.repair(messy())
        self.assertGreater(count, 8)
        self.assertEqual(catalog.repair(once), (once, 0))

    def test_repair_is_deterministic_and_does_not_change_its_input(self):
        source = messy()
        before = copy.deepcopy(source)
        self.assertEqual(catalog.repair(source), catalog.repair(messy()))
        self.assertEqual(source, before)

    def test_repair_is_stable_for_awkward_text(self):
        pieces = ["a", " ", "\u200d", "\u200c", "\u200b", "\u0301", "\ufe0f", "\U0001F469", "\u202e", "\u3164", "\uff32", "r", "R", "\ud800", "\u0130"]
        rng = random.Random(7)
        for _ in range(300):
            name = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 9)))
            fixed = catalog.repair_name(name)
            self.assertEqual(catalog.repair_name(fixed), fixed, repr(name))
            self.assertEqual(ops._name(fixed), fixed, repr(name))

    def test_what_plan_stores_is_what_the_api_would_have_accepted(self):
        plan = rows_for_messy()
        self.assertTrue(plan["repairs"] > 8)
        for _, name, _o in plan["spaces"]:
            self.assertEqual(ops._name(name), name)
        for kind in ("folders", "collections"):
            for space_id, item_id, name, _ in plan[kind]:
                self.assertEqual((ops._id(space_id), ops._id(item_id), ops._name(name)), (space_id, item_id, name))
        keys = [(s, catalog.name_key(n)) for s, _, n, _ in plan["folders"]]
        self.assertEqual(len(keys), len(set(keys)), "no two folders in one space share a database key")
        placed_folders = {f[1] for f in plan["folders"]}
        self.assertTrue(all(folder is None or folder in placed_folders for _, _, folder in plan["placements"]))
        member_collections = {c[1] for c in plan["collections"]}
        self.assertTrue(all(cid in member_collections for cid, _, _ in plan["collection_documents"]))

    def test_the_rebuilt_catalog_is_checked_against_the_repaired_source_not_the_raw_one(self):
        source = messy()
        owned = {"d1": {}, "d2": {}, "d3": {}}
        documents = [{"id": i, "filename": f"{i}.pdf", "pages": 1, "ingested_at": f"2026-11-0{n}T00:00:00+00:00", "category_label": None,
                      "category_source": None, "original_bytes": None} for n, i in enumerate(("d1", "d2", "d3"), 1)]
        rebuilt = catalog.rebuild(catalog.plan(source, owned), documents)
        self.assertEqual(catalog.verify(source, rebuilt, owned), [])
        rebuilt["orgs"][0]["spaces"][0]["folders"][0]["name"] = "Cafe"
        rebuilt["orgs"][0]["spaces"][0]["docs"][1]["folder"] = None
        self.assertEqual(sorted(catalog.verify(source, rebuilt, owned)), ["docs differ", "folders differ"])

    def test_a_thousand_equal_names_are_all_numbered_and_it_does_not_take_long(self):
        record = one_space(folders=[{"id": f"f{i}", "name": "Same"} for i in range(catalog.MAX_FOLDERS)])
        started = time.monotonic()
        names = folder_names(catalog.repair(record)[0])
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(names[:3], ["Same", "Same (2)", "Same (3)"])
        self.assertEqual(len({catalog.name_key(n) for n in names}), catalog.MAX_FOLDERS)

    def test_a_catalog_over_the_caps_fails_before_any_repair_work(self):
        too_many = one_space(folders=[{"id": f"f{i}", "name": "Same"} for i in range(catalog.MAX_FOLDERS + 1)])
        with self.assertRaises(catalog.CatalogShapeError):
            catalog.plan(too_many, OWNED)
        spaces = [{"id": f"s{i}", "name": f"S{i}", "docs": [], "folders": [], "collections": []} for i in range(catalog.MAX_SPACES + 1)]
        with self.assertRaises(catalog.CatalogShapeError):
            catalog.plan({"orgs": [{"id": "personal", "name": "P", "spaces": spaces}]}, OWNED)

    def test_a_record_that_cannot_be_repaired_still_fails(self):
        for where, mutate in {
            "folder name not text": lambda c: c["orgs"][0]["spaces"][0]["folders"][0].update(name=5),
            "folder id not text": lambda c: c["orgs"][0]["spaces"][0]["folders"][0].update(id=["x"]),
            "folder without id": lambda c: c["orgs"][0]["spaces"][0]["folders"][0].pop("id"),
            "space name missing": lambda c: c["orgs"][0]["spaces"][0].pop("name"),
            "collection name not text": lambda c: c["orgs"][0]["spaces"][0]["collections"][0].update(name=None),
            "category not text": lambda c: c["orgs"][0]["spaces"][0]["docs"][0].update(category=7),
        }.items():
            with self.subTest(where=where):
                source = legacy()
                mutate(source)
                with self.assertRaises(catalog.CatalogShapeError):
                    rows_for(source)

    def test_a_shape_error_never_echoes_a_name_or_an_id(self):
        source = legacy()
        source["orgs"][0]["spaces"][0]["folders"][0].update(name=5, id="secret-id")
        with self.assertRaises(catalog.CatalogShapeError) as caught:
            rows_for(source)
        self.assertNotIn("secret-id", str(caught.exception))


def rows_for_messy():
    return catalog.plan(messy(), {"d1": {}, "d2": {}, "d3": {}})


if __name__ == "__main__":
    unittest.main()
