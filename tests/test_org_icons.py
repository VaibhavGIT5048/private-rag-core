"""An organization's icon is not an avatar: a Lucide icon on a colour, initials on a colour, or an uploaded logo. Owner only, validated on the
server; a logo is checked by its bytes, re-encoded without metadata, stored per organization and removed when replaced or purged."""
import io
import os
import tempfile
import time
from pathlib import Path

from PIL import Image

from APP import db
from APP.accounts import org_logos
from tests.test_org_routes import RouteBase


def image(fmt="PNG", size=(300, 200), **save):
    buffer = io.BytesIO()
    Image.new("RGB", size, "#C93A26").save(buffer, fmt, **save)
    return buffer.getvalue()


class Icons(RouteBase):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory()
        os.environ["CITELY_ORG_LOGO_DIR"] = self.dir.name
        self.addCleanup(lambda: (os.environ.pop("CITELY_ORG_LOGO_DIR", None), self.dir.cleanup()))
        self.org = self.make_org()
        self.editor = self.person(1)
        self.join(self.org, self.editor)
        self.reader = self.person(2)
        self.join(self.org, self.reader, role="reader")
        self.outsider = self.person(3)

    def put_icon(self, user, icon, org=None):
        return self.request("PUT", f"/orgs/{org or self.org}/icon", user, json=icon)

    def upload(self, user, data, content_type="image/png", org=None):
        return self.client.post(f"/orgs/{org or self.org}/icon/logo", headers=self.headers(user) | {"Content-Type": content_type}, content=data)

    def icon_of(self, user, org=None):
        org = org or self.org
        return next(w for w in self.get("/me/workspaces", user).json()["workspaces"] if w["id"] == org)["icon"]

    def files(self):
        return sorted(p.name for p in Path(self.dir.name).glob("*"))


class Settings(Icons):
    def test_a_new_organization_has_a_default_icon_every_member_sees(self):
        for user in (self.owner, self.editor, self.reader):
            self.assertEqual(self.icon_of(user), {"kind": "mono", "color": 0})

    def test_the_owner_picks_a_lucide_icon_or_initials_on_a_colour(self):
        icon = {"kind": "icon", "set": "Study", "name": "graduation-cap", "color": 3}
        self.assertEqual(self.put_icon(self.owner, icon).status_code, 200)
        for user in (self.owner, self.editor, self.reader):
            self.assertEqual(self.icon_of(user), icon)
        self.assertEqual(self.put_icon(self.owner, {"kind": "mono", "color": 5}).status_code, 200)
        self.assertEqual(self.icon_of(self.editor), {"kind": "mono", "color": 5})

    def test_only_the_owner_may_change_it(self):
        icon = {"kind": "mono", "color": 4}
        for user in (self.editor, self.reader, self.outsider):
            self.assertIn(self.put_icon(user, icon).status_code, (403, 404), user["email"])
        self.assertEqual(self.icon_of(self.owner), {"kind": "mono", "color": 0})

    def test_one_owner_cannot_touch_another_organization(self):
        other_owner = self.person(4)
        other = self.make_org(other_owner)
        self.assertIn(self.put_icon(self.owner, {"kind": "mono", "color": 2}, org=other).status_code, (403, 404))
        self.assertEqual(self.icon_of(other_owner, other), {"kind": "mono", "color": 0})

    def test_anything_the_picker_cannot_produce_is_refused(self):
        bad = {
            "unknown kind": {"kind": "emoji", "color": 1},
            "an address": {"kind": "photo", "src": "https://evil.example/x.png"},
            "photo without an upload": {"kind": "photo"},
            "icon of another set": {"kind": "icon", "set": "Study", "name": "dumbbell", "color": 1},
            "unknown icon": {"kind": "icon", "set": "Study", "name": "<script>", "color": 1},
            "unknown set": {"kind": "icon", "set": "Evil", "name": "graduation-cap", "color": 1},
            "colour out of range": {"kind": "mono", "color": 8},
            "colour below range": {"kind": "mono", "color": -1},
            "colour of the wrong type": {"kind": "mono", "color": "1"},
            "extra key": {"kind": "mono", "color": 1, "x": 1},
            "icon without a colour": {"kind": "icon", "set": "Study", "name": "graduation-cap"},
        }
        for name, icon in bad.items():
            with self.subTest(name):
                self.assertEqual(self.put_icon(self.owner, icon).status_code, 422, name)
        self.assertEqual(self.icon_of(self.owner), {"kind": "mono", "color": 0})


class Logos(Icons):
    def test_a_png_jpeg_or_webp_becomes_the_logo_and_members_can_read_it(self):
        for fmt, content_type in (("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")):
            with self.subTest(fmt):
                response = self.upload(self.owner, image(fmt), content_type)
                self.assertEqual(response.status_code, 200, response.text)
                icon = self.icon_of(self.reader)
                self.assertEqual(icon["kind"], "photo")
                fetched = self.get(f"/orgs/{self.org}/icon/logo", self.reader)
                self.assertEqual((fetched.status_code, fetched.headers["content-type"]), (200, "image/png"))
                self.assertEqual(fetched.headers["x-content-type-options"], "nosniff")
                self.assertLessEqual(max(Image.open(io.BytesIO(fetched.content)).size), org_logos.MAX_SIDE)

    def test_the_stored_logo_is_re_encoded_without_metadata_or_trailing_data(self):
        exif = Image.Exif()
        exif[0x010E] = "secret location 51.5N 0.1W"
        data = image("JPEG", exif=exif.tobytes()) + b"<script>alert(1)</script>"
        self.assertIn(b"secret location", data)
        self.assertEqual(self.upload(self.owner, data, "image/jpeg").status_code, 200)
        stored = self.get(f"/orgs/{self.org}/icon/logo", self.owner).content
        self.assertNotIn(b"secret location", stored)
        self.assertNotIn(b"<script>", stored)
        picture = Image.open(io.BytesIO(stored))
        self.assertEqual((picture.format, dict(picture.getexif())), ("PNG", {}))

    def test_anything_that_is_not_one_of_the_three_image_types_by_its_bytes_is_refused(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        bad = {
            "svg": (svg, "image/svg+xml"), "svg claiming to be a png": (svg, "image/png"),
            "gif": (image("GIF"), "image/gif"), "gif claiming to be a png": (image("GIF"), "image/png"),
            "html": (b"<html><script>alert(1)</script></html>", "image/png"), "plain text": (b"hello", "image/png"),
            "empty": (b"", "image/png"), "truncated png": (image("PNG")[:40], "image/png"),
            "png with the wrong type header": (image("PNG"), "text/html"),
        }
        for name, (data, content_type) in bad.items():
            with self.subTest(name):
                self.assertIn(self.upload(self.owner, data, content_type).status_code, (400, 413, 415, 422), name)
        self.assertEqual(self.icon_of(self.owner), {"kind": "mono", "color": 0})
        self.assertEqual(self.files(), [])

    def test_too_large_in_bytes_or_in_pixels_is_refused_before_it_is_decoded(self):
        self.assertIn(self.upload(self.owner, image("PNG") + b"0" * (1024 * 1024)).status_code, (413, 422))
        too_wide = io.BytesIO()
        Image.new("L", (6000, 6000), 0).save(too_wide, "PNG")
        self.assertLess(len(too_wide.getvalue()), 1024 * 1024, "a small file that expands to 36 million pixels")
        self.assertIn(self.upload(self.owner, too_wide.getvalue()).status_code, (413, 422))
        self.assertEqual(self.files(), [])

    def test_only_the_owner_may_upload_or_remove_and_strangers_cannot_read(self):
        for user in (self.editor, self.reader, self.outsider):
            self.assertIn(self.upload(user, image()).status_code, (403, 404), user["email"])
        self.assertEqual(self.upload(self.owner, image()).status_code, 200)
        self.assertEqual(self.get(f"/orgs/{self.org}/icon/logo", self.outsider).status_code, 404)
        self.assertEqual(self.client.get(f"/orgs/{self.org}/icon/logo").status_code, 401)
        for user in (self.editor, self.reader, self.outsider):
            self.assertIn(self.request("DELETE", f"/orgs/{self.org}/icon/logo", user).status_code, (403, 404))
        self.assertEqual(len(self.files()), 1)

    def test_a_logo_belongs_to_one_organization(self):
        other_owner = self.person(4)
        other = self.make_org(other_owner)
        self.assertEqual(self.upload(self.owner, image()).status_code, 200)
        self.assertEqual(self.get(f"/orgs/{other}/icon/logo", other_owner).status_code, 404, "the other organization has no logo")
        self.assertEqual(self.get(f"/orgs/{self.org}/icon/logo", other_owner).status_code, 404, "and cannot read this one")

    def test_replacing_or_removing_the_logo_deletes_the_old_file(self):
        self.upload(self.owner, image())
        first = self.files()
        self.assertEqual(len(first), 1)
        self.upload(self.owner, image("JPEG", size=(120, 120)), "image/jpeg")
        second = self.files()
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first, second)
        self.assertEqual(self.put_icon(self.owner, {"kind": "mono", "color": 2}).status_code, 200, "choosing an icon replaces the logo")
        self.assertEqual(self.files(), [])
        self.upload(self.owner, image())
        self.assertEqual(self.request("DELETE", f"/orgs/{self.org}/icon/logo", self.owner).status_code, 200)
        self.assertEqual((self.files(), self.icon_of(self.owner)["kind"]), ([], "mono"))

    def test_an_invited_person_sees_the_icon_and_the_logo_on_their_invitation_and_nobody_else_does(self):
        invitee = self.person(5)
        self.assertEqual(self.post(f"/orgs/{self.org}/invitations", self.owner, {"email": invitee["email"], "role": "editor"}).status_code, 201)
        self.upload(self.owner, image())
        [invitation] = self.get("/me/invitations", invitee).json()["invitations"]
        self.assertEqual(invitation["icon"]["kind"], "photo")
        self.assertEqual(self.get(f"/me/invitations/{invitation['id']}/logo", invitee).status_code, 200)
        self.assertEqual(self.get(f"/me/invitations/{invitation['id']}/logo", self.outsider).status_code, 404)

    def test_the_logo_file_goes_when_the_organization_is_purged_and_stray_files_are_swept_by_age(self):
        self.upload(self.owner, image())
        self.assertEqual(len(self.files()), 1)
        db.transition_org(self.org, "close", actor=self.owner["id"])
        self.assertTrue(db.purge_org(self.org, lambda document_id: None))
        real = next(Path(self.dir.name).glob(f"{self.org}.*.png"))
        stray = Path(self.dir.name) / "no-such-org.0123456789abcdef.png"
        stray.write_bytes(b"x")
        fresh = Path(self.dir.name) / "no-such-org.fedcba9876543210.png"
        fresh.write_bytes(b"x")
        for old in (real, stray):
            os.utime(old, (time.time() - 3600, time.time() - 3600))
        org_logos.maintain()
        self.assertEqual(self.files(), [fresh.name], "orphans older than ten minutes are removed; a just-written file is left alone")
