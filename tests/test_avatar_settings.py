"""The profile avatar is settings, never an uploaded image, and the server accepts only what the picker can produce."""
import json

from APP.accounts import avatars, catalog_store as store
from tests.test_org_routes import RouteBase

GOOD = {"theme": "micah", "skin": 6, "hairColor": 0, "bg": 0, "parts": {"mouth": "smile"}, "initials": False}


class AvatarSettings(RouteBase):
    def save(self, avatar, revision=0, user=None, **profile):
        return self.request("PUT", "/me/profile", user or self.owner, json={"profile": {"avatar": avatar, **profile}, "revision": revision})

    def stored(self, user=None):
        return store.read_profile((user or self.owner)["id"])[0]

    def test_a_picker_avatar_is_saved_and_read_back_unchanged_beside_other_profile_settings(self):
        response = self.save(GOOD, compact=True, name="Asha")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.stored(), {"avatar": GOOD, "compact": True, "name": "Asha"})

    def test_every_style_the_picker_offers_is_accepted_with_every_part_it_lists(self):
        for theme, categories in avatars.OPTIONS.items():
            parts = {category: names[0] for category, names in categories.items()}
            ok = {"theme": theme, "skin": 11, "hairColor": 12, "bg": 7, "parts": parts, "initials": False}
            revision = store.read_profile(self.owner["id"])[1]
            self.assertEqual(self.save(ok, revision).status_code, 200, theme)

    def test_initials_instead_of_a_face_is_accepted(self):
        self.assertEqual(self.save({**GOOD, "initials": True}).status_code, 200)

    def test_anything_else_is_refused_and_nothing_is_stored(self):
        bad = {
            "unknown style": {**GOOD, "theme": "orks"},
            "style of the wrong type": {**GOOD, "theme": ["micah"]},
            "skin out of range": {**GOOD, "skin": 12},
            "skin below range": {**GOOD, "skin": -1},
            "hair colour out of range": {**GOOD, "hairColor": 13},
            "background out of range": {**GOOD, "bg": 8},
            "a boolean is not a number": {**GOOD, "skin": True},
            "a float is not an index": {**GOOD, "skin": 1.5},
            "a string is not an index": {**GOOD, "skin": "3"},
            "unknown part kind": {**GOOD, "parts": {"script": "smile"}},
            "part that belongs to another style": {**GOOD, "parts": {"mouth": "tongue1"}},
            "markup as a part name": {**GOOD, "parts": {"mouth": "<img src=x onerror=alert(1)>"}},
            "a very long part name": {**GOOD, "parts": {"mouth": "smile" * 100}},
            "part name that is not text": {**GOOD, "parts": {"mouth": 3}},
            "parts that are not an object": {**GOOD, "parts": ["smile"]},
            "extra key": {**GOOD, "extra": 1},
            "extra key that looks like an address": {**GOOD, "url": "https://evil.example/x.png"},
            "initials that are not a boolean": {**GOOD, "initials": "yes"},
            "missing style": {key: value for key, value in GOOD.items() if key != "theme"},
            "not an object": "micah",
            "a list": [GOOD],
            "an image address instead": "data:image/png;base64,AAAA",
        }
        for name, avatar in bad.items():
            with self.subTest(name):
                response = self.save(avatar)
                self.assertEqual(response.status_code, 422, f"{name}: {response.text}")
        self.assertEqual(self.stored(), {}, "a refused avatar writes nothing")

    def test_a_profile_without_an_avatar_still_saves(self):
        response = self.request("PUT", "/me/profile", self.owner, json={"profile": {"compact": False}, "revision": 0})
        self.assertEqual(response.status_code, 200)

    def test_the_revision_check_still_protects_the_avatar(self):
        self.assertEqual(self.save(GOOD).status_code, 200)
        self.assertEqual(self.save({**GOOD, "skin": 2}, revision=0).status_code, 409)
        self.assertEqual(self.stored()["avatar"]["skin"], 6)

    def test_one_person_cannot_write_another_persons_avatar(self):
        other = self.person(1)
        self.assertEqual(self.save(GOOD, user=other).status_code, 200)
        self.assertEqual(self.stored(), {}, "the owner's profile is untouched")
        self.assertEqual(json.dumps(self.stored(other)), json.dumps({"avatar": GOOD}))
