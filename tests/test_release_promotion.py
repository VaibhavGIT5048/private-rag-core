"""Promotion of a release from dev to prod (.github/scripts/release.py, deploy-oracle.yml, ghcr-cleanup.yml).

A release is the API image (by digest) together with the files the deploy runs it with (deploy/oracle/ and the deploy
workflow). Its key, release-<image hash>-<deploy hash>, comes from git, so develop and its merge into main name the same
release. Its state lives in ONE registry tag, the key itself: a small record image whose labels say the state and the
image digest. The states and the moves between them are declared once in release.py, and every move goes through it:

    (none) / any --dev attempt--> built --dev healthy--> dev-approved --prod healthy--> promoted
                                  built --dev failed---> dev-failed

Prod deploys only a release that is dev-approved (or already promoted), and only the digest the record names: it never
asks a moving tag what it points at now. The registry cleanup never deletes the image of a dev-approved release, nor what
oracle-dev or oracle-prod point at.

The registry is a fake `docker` on PATH (the record and pointer commands release.py uses); the release key is computed in
a throwaway git repository."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "release.py"
WORKFLOWS = ROOT / ".github" / "workflows"
IMAGE = "ghcr.io/example/api"
D1 = "sha256:" + "1" * 64
D2 = "sha256:" + "2" * 64
D3 = "sha256:" + "3" * 64
K = "release-" + "a" * 20 + "-" + "b" * 20
K2 = "release-" + "a" * 20 + "-" + "c" * 20      # same image files, different deploy files
SIGNING_KEY = "test-only-release-signing-key"   # RELEASE_SIGNING_KEY: an oracle-dev / oracle-prod environment secret

FAKE_DOCKER = r'''#!/usr/bin/env python3
"""A registry and a docker CLI, just enough for release.py. State in $FAKE_DOCKER_STORE (JSON)."""
import hashlib, json, os, sys
store_path = os.environ["FAKE_DOCKER_STORE"]
store = json.load(open(store_path)) if os.path.exists(store_path) else {"registry": {}, "local": {}, "calls": []}
args = sys.argv[1:]
store["calls"].append(args)
def save(): json.dump(store, open(store_path, "w"))
def fail(msg): save(); sys.stderr.write(msg + "\n"); sys.exit(1)
fail_on = os.environ.get("FAKE_DOCKER_FAIL", "")
if fail_on and fail_on in " ".join(args): fail("injected failure: " + fail_on)
def tag_of(ref): return ref.rsplit(":", 1)[1]
if args[:3] == ["buildx", "imagetools", "inspect"]:
    entry = store["registry"].get(tag_of(args[3]))
    if entry is None: fail("ERROR: " + args[3] + ": not found")
    if "--raw" in args:
        if entry["kind"] == "list":
            print(json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.list.v2+json",
                              "manifests": [{"digest": d, "platform": {"os": "linux", "architecture": "arm64"}} for d in entry["manifests"]]}))
        else:
            print(json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json", "layers": []}))
    elif args[args.index("--format") + 1] == "{{json .Image.Config.Labels}}":
        print(json.dumps(entry.get("labels")))
    else:
        fail("unexpected format")
elif args[:3] == ["buildx", "imagetools", "create"]:
    ref, src = args[args.index("-t") + 1], args[-1]
    store["registry"][tag_of(ref)] = {"kind": "list", "manifests": [src.split("@", 1)[1]]}
elif args[0] == "build":
    labels = dict(a.split("=", 1) for a in [args[i + 1] for i, x in enumerate(args) if x == "--label"])
    context = args[-1]
    if not os.path.isfile(os.path.join(context, "Dockerfile")): fail("no Dockerfile")
    record = json.load(open(os.path.join(context, "release.json")))
    if record != {"release": labels["org.citely.release"], "state": labels["org.citely.release.state"], "image": labels["org.citely.release.image"]}:
        fail("the record file and its labels disagree")
    store["local"][args[args.index("-t") + 1]] = labels
elif args[0] == "push":
    ref = args[-1]
    if ref not in store["local"]: fail("no such local image " + ref)
    labels = store["local"][ref]
    if os.environ.get("FAKE_DOCKER_RACE"):        # another deploy writes the same tag right after this push
        labels = dict(labels, **{"org.citely.release.state": os.environ["FAKE_DOCKER_RACE"]})
    store["registry"][tag_of(ref)] = {"kind": "record", "labels": labels,
                                      "digest": "sha256:" + hashlib.sha256(json.dumps(labels).encode()).hexdigest()}
else:
    fail("unexpected docker call: " + " ".join(args))
save()
'''


class FakeRegistry:
    def __init__(self, test: unittest.TestCase):
        self.dir = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, self.dir, True)
        docker = self.dir / "docker"
        docker.write_text(FAKE_DOCKER)
        docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
        self.store = self.dir / "store.json"
        self.env = {**os.environ, "PATH": f"{self.dir}{os.pathsep}{os.environ['PATH']}", "IMAGE": IMAGE,
                    "FAKE_DOCKER_STORE": str(self.store), "RELEASE_SIGNING_KEY": SIGNING_KEY}

    def run(self, *args, fail_on: str = "", race: str = "", key: str | None = SIGNING_KEY) -> subprocess.CompletedProcess:
        env = dict(self.env, FAKE_DOCKER_FAIL=fail_on, FAKE_DOCKER_RACE=race)
        if key is None:
            env.pop("RELEASE_SIGNING_KEY", None)
        else:
            env["RELEASE_SIGNING_KEY"] = key
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env)

    def data(self) -> dict:
        return json.loads(self.store.read_text()) if self.store.exists() else {"registry": {}, "local": {}, "calls": []}

    def put(self, tag: str, entry: dict):
        data = self.data()
        data["registry"][tag] = entry
        self.store.write_text(json.dumps(data))

    def record(self, release: str):
        entry = self.data()["registry"].get(release)
        return None if entry is None else (entry["labels"]["org.citely.release.state"], entry["labels"]["org.citely.release.image"])


class ReleaseStateMachineTests(unittest.TestCase):
    def setUp(self):
        self.reg = FakeRegistry(self)

    def ok(self, *args) -> str:
        r = self.reg.run(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def refused(self, *args, **kw) -> subprocess.CompletedProcess:
        r = self.reg.run(*args, **kw)
        self.assertNotEqual(r.returncode, 0, f"{args} was allowed")
        return r

    # --- every allowed move ---
    def test_the_whole_happy_path(self):
        self.ok("move", K, "built", D1)
        self.assertEqual(self.reg.record(K), ("built", D1))
        self.ok("move", K, "dev-approved", D1)
        self.assertEqual(self.reg.record(K), ("dev-approved", D1))
        self.assertEqual(self.ok("approved", K).strip(), D1)
        self.ok("move", K, "promoted", D1)
        self.assertEqual(self.reg.record(K), ("promoted", D1))
        self.ok("move", K, "promoted", D1)                              # a prod redeploy of the same release
        self.assertEqual(self.ok("approved", K, D1).strip(), D1)

    def test_a_failed_dev_deploy_marks_the_release_dev_failed(self):
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-failed", D1)
        self.assertEqual(self.reg.record(K), ("dev-failed", D1))

    def test_a_new_dev_attempt_starts_from_any_state_and_withdraws_the_approval_at_once(self):
        for before in ("dev-approved", "dev-failed", "promoted"):
            self.ok("move", K, "built", D1)
            if before != "dev-failed":
                self.ok("move", K, "dev-approved", D1)
            if before == "dev-failed":
                self.ok("move", K, "dev-failed", D1)
            if before == "promoted":
                self.ok("move", K, "promoted", D1)
            self.ok("move", K, "built", D2)                              # a rebuild of the same release starts on dev
            self.assertEqual(self.reg.record(K), ("built", D2), before)
            self.refused("approved", K)                                  # nothing is approved while it runs

    # --- every illegal move refused ---
    def test_nothing_but_a_dev_attempt_can_start_a_release(self):
        for to in ("dev-approved", "dev-failed", "promoted"):
            r = self.refused("move", K, to, D1)
            self.assertIn("::error::", r.stderr)
            self.assertIsNone(self.reg.record(K), to)

    def test_prod_cannot_promote_what_is_not_dev_approved(self):
        self.ok("move", K, "built", D1)
        self.refused("move", K, "promoted", D1)                         # built: dev has not finished
        self.ok("move", K, "dev-failed", D1)
        self.refused("move", K, "promoted", D1)                         # dev failed
        self.assertEqual(self.reg.record(K), ("dev-failed", D1))

    def test_dev_cannot_approve_or_fail_twice_or_backwards(self):
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-approved", D1)
        self.refused("move", K, "dev-failed", D1)
        self.refused("move", K, "dev-approved", D1)
        self.ok("move", K, "promoted", D1)
        self.refused("move", K, "dev-approved", D1)
        self.refused("move", K, "dev-failed", D1)
        self.assertEqual(self.reg.record(K), ("promoted", D1))

    def test_every_move_but_a_new_attempt_must_name_the_digest_the_record_holds(self):
        self.ok("move", K, "built", D1)
        self.refused("move", K, "dev-approved", D2)
        self.ok("move", K, "dev-approved", D1)
        self.refused("move", K, "promoted", D2)
        self.assertEqual(self.reg.record(K), ("dev-approved", D1))

    def test_bad_arguments_are_refused_before_anything_is_written(self):
        for args in (("move", "content-abc-arm64", "built", D1), ("move", K, "approved", D1), ("move", K, "built", "sha256:12"),
                     ("move", K + "x", "built", D1), ("move", K, "built", D1 + "\n"), ("approved", "latest"),
                     ("point", "staging", D1), ("point", "prod", "oracle-prod"), ("move", K, "built"), ()):
            self.refused(*args)
        self.assertEqual(self.reg.data()["registry"], {})

    # --- prod looks up exactly its release ---
    def test_approved_refuses_every_state_but_dev_approved_and_promoted(self):
        self.refused("approved", K)                                      # no record
        self.ok("move", K, "built", D1)
        self.assertIn("built", self.refused("approved", K).stderr)
        self.ok("move", K, "dev-failed", D1)
        self.assertIn("dev-failed", self.refused("approved", K).stderr)

    def test_approved_with_a_digest_refuses_any_other_digest(self):
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-approved", D1)
        self.refused("approved", K, D2)

    def test_an_approval_of_one_release_never_counts_for_another(self):
        # Bug 1: same image files, but the deploy files changed and their dev deploy failed.
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-approved", D1)
        self.ok("move", K2, "built", D1)
        self.ok("move", K2, "dev-failed", D1)
        self.assertIn("dev-failed", self.refused("approved", K2).stderr)
        self.assertEqual(self.ok("approved", K).strip(), D1)

    def test_prod_never_reads_the_image_tag_so_a_moved_tag_cannot_drift_from_the_approval(self):
        # Bug 2: the content tag was rebuilt (D2) for another release whose dev deploy failed; this release still holds D1.
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-approved", D1)
        self.reg.put("content-" + "a" * 20 + "-arm64", {"kind": "list", "manifests": [D2]})
        self.ok("move", K2, "built", D2)
        self.ok("move", K2, "dev-failed", D2)
        self.assertEqual(self.ok("approved", K).strip(), D1)
        inspected = [c for c in self.reg.data()["calls"] if c[:3] == ["buildx", "imagetools", "inspect"]]
        self.assertTrue(all(c[3].startswith(f"{IMAGE}:release-") for c in inspected), inspected)

    def test_a_record_copied_under_another_release_tag_does_not_count(self):
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-approved", D1)
        self.reg.put(K2, self.reg.data()["registry"][K])                 # K's record, tagged as K2
        self.assertIn("names release", self.refused("approved", K2).stderr)

    def test_an_unreadable_or_odd_record_fails_closed(self):
        good = {"org.citely.release": K, "org.citely.release.state": "dev-approved", "org.citely.release.image": D1}
        for labels in (None, {}, {**good, "org.citely.release.state": "approved"}, {**good, "org.citely.release.image": "sha256:1"},
                       {**good, "org.citely.release.image": D1 + " "}, ["x"], "dev-approved"):
            self.reg.put(K, {"kind": "record", "labels": labels})
            self.refused("approved", K)
            self.refused("move", K, "promoted", D1)

    # --- only a deploy job (which holds RELEASE_SIGNING_KEY) can write a state prod accepts ---
    def test_a_record_written_by_hand_is_never_deployed_to_prod(self):
        forged = {"org.citely.release": K, "org.citely.release.state": "dev-approved", "org.citely.release.image": D1}
        for signature in (None, "0" * 64, "nonsense"):
            labels = forged if signature is None else {**forged, "org.citely.release.signature": signature}
            self.reg.put(K, {"kind": "record", "labels": labels})
            r = self.refused("approved", "--signed", K, D1)
            self.assertIn("signed", r.stderr)
            self.refused("move", K, "promoted", D1)

    def test_a_record_signed_with_another_key_or_for_another_state_does_not_count(self):
        self.ok("move", K, "built", D1)
        self.refused("approved", "--signed", K, D1)                       # built, honestly signed: still not approved
        built = self.reg.data()["registry"][K]["labels"]
        self.reg.put(K, {"kind": "record", "labels": {**built, "org.citely.release.state": "dev-approved"}})
        self.refused("approved", "--signed", K, D1)                       # the state was edited after signing
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-approved", D1)
        self.refused("approved", "--signed", K, D1, key="another-key")

    def test_no_move_is_written_without_the_signing_key(self):
        r = self.refused("move", K, "built", D1, key=None)
        self.assertIn("RELEASE_SIGNING_KEY", r.stderr)
        self.assertIsNone(self.reg.record(K))
        self.refused("approved", "--signed", K, D1, key=None)

    def test_a_signed_approval_is_accepted(self):
        self.ok("move", K, "built", D1)
        self.ok("move", K, "dev-approved", D1)
        self.assertEqual(self.ok("approved", "--signed", K, D1).strip(), D1)

    def test_a_registry_failure_fails_the_move_and_says_so(self):
        self.ok("move", K, "built", D1)
        r = self.refused("move", K, "dev-approved", D1, fail_on="push")
        self.assertIn("injected failure", r.stderr)
        self.assertEqual(self.reg.record(K), ("built", D1))             # nothing half-done: still not approved

    def test_two_writers_at_once_the_move_that_lost_fails(self):
        # The registry has no compare-and-set; the read-back catches a write that was overtaken.
        self.ok("move", K, "built", D1)
        r = self.refused("move", K, "dev-approved", D1, race="dev-failed")
        self.assertIn("another deploy", r.stderr)
        self.refused("approved", K)

    def test_a_move_reads_back_what_it_wrote(self):
        self.ok("move", K, "built", D1)
        calls = self.reg.data()["calls"]
        self.assertEqual([c[0] if c[0] != "buildx" else c[2] for c in calls], ["build", "push", "inspect"])

    # --- the environment pointers ---
    def test_point_moves_the_environment_tag_to_the_digest(self):
        self.ok("point", "prod", D1)
        self.assertEqual(self.reg.data()["registry"]["oracle-prod"], {"kind": "list", "manifests": [D1]})
        self.ok("point", "dev", D2)
        self.assertEqual(self.reg.data()["registry"]["oracle-dev"], {"kind": "list", "manifests": [D2]})
        create = [c for c in self.reg.data()["calls"] if c[:3] == ["buildx", "imagetools", "create"]]
        self.assertEqual(create[0], ["buildx", "imagetools", "create", "-t", f"{IMAGE}:oracle-prod", f"{IMAGE}@{D1}"])

    def test_without_the_image_name_nothing_runs(self):
        env = {k: v for k, v in self.reg.env.items() if k != "IMAGE"}
        r = subprocess.run([sys.executable, str(SCRIPT), "move", K, "built", D1], capture_output=True, text=True, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.reg.data()["registry"], {})


class ReleaseKeyTests(unittest.TestCase):
    """The key is a hash of the image's files and a hash of the deploy's files, from git (the same commit tree gives the
    same key on develop and main)."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, True)
        (self.repo / ".github" / "scripts").mkdir(parents=True)
        (self.repo / ".github" / "workflows").mkdir(parents=True)
        for name in ("release.py", "image-tag.sh"):
            shutil.copy2(ROOT / ".github" / "scripts" / name, self.repo / ".github" / "scripts" / name)
        self.write("APP/main.py", "print(1)\n")
        self.write("deploy/oracle/deploy.sh", "echo deploy\n")
        self.write("deploy/oracle/settings/prod.env", "A=1\n")
        self.write(".github/workflows/deploy-oracle.yml", "name: x\n")
        self.write("docs/notes.md", "hello\n")
        self.git("init", "-q")
        self.git("-c", "user.email=t@example.com", "-c", "user.name=t", "add", "-A")
        self.commit()

    def write(self, path, text):
        p = self.repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "c", "--allow-empty")

    def key(self) -> str:
        r = subprocess.run([sys.executable, ".github/scripts/release.py", "key"], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def image_hash(self) -> str:
        return subprocess.run([".github/scripts/image-tag.sh"], cwd=self.repo, capture_output=True, text=True, check=True).stdout.strip()

    def test_the_key_names_the_image_hash_and_the_deploy_hash(self):
        key = self.key()
        self.assertRegex(key, r"^release-[0-9a-f]{20}-[0-9a-f]{20}$")
        self.assertEqual(key.split("-")[1], self.image_hash().removeprefix("content-"))

    def test_a_change_to_any_deploy_file_is_a_new_release_with_the_same_image(self):
        before = self.key()
        for path in ("deploy/oracle/deploy.sh", "deploy/oracle/settings/prod.env", "deploy/oracle/new-file.yml",
                     ".github/workflows/deploy-oracle.yml"):
            self.write(path, "changed " + path + "\n")
            self.commit()
            after = self.key()
            self.assertNotEqual(after, before, path)
            self.assertEqual(after.split("-")[1], before.split("-")[1], path)   # the image is the same
            before = after

    def test_a_change_to_the_image_is_a_new_release(self):
        before = self.key()
        self.write("APP/main.py", "print(2)\n")
        self.commit()
        self.assertNotEqual(self.key().split("-")[1], before.split("-")[1])

    def test_a_documentation_change_is_the_same_release(self):
        before = self.key()
        self.write("docs/notes.md", "changed\n")
        self.commit()
        self.assertEqual(self.key(), before)

    def test_the_key_is_taken_from_the_commit_not_from_uncommitted_files(self):
        before = self.key()
        self.write("deploy/oracle/deploy.sh", "uncommitted\n")
        self.assertEqual(self.key(), before)


def version(vid, tags, days, digest=None):
    created = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat().replace("+00:00", "Z")
    return {"id": vid, "name": digest or "sha256:" + f"{vid:064x}", "created_at": created,
            "metadata": {"container": {"tags": tags}}}


class CleanupTests(unittest.TestCase):
    """ghcr-cleanup.yml asks release.py which versions may go. Never: the image of a dev-approved release (waiting for
    prod), the image oracle-dev or oracle-prod points at, the newest five, anything under 14 days, untagged versions."""

    def setUp(self):
        self.reg = FakeRegistry(self)
        self.versions = self.reg.dir / "versions.jsonl"

    def plan(self, versions, ok=True) -> list[int]:
        self.versions.write_text("".join(json.dumps(v) + "\n" for v in versions))
        r = self.reg.run("cleanup-plan", str(self.versions))
        if not ok:
            self.assertNotEqual(r.returncode, 0)
            return []
        self.assertEqual(r.returncode, 0, r.stderr)
        return [int(line.split("\t")[0]) for line in r.stdout.splitlines() if line.strip()]

    def old_images(self, n=8, start=100):
        # n content images, the newest first, all older than 14 days
        return [version(start + i, [f"content-{i:020x}-arm64"], 20 + i) for i in range(n)]

    def test_keeps_the_newest_five_and_anything_young_and_untagged(self):
        images = self.old_images(8)
        young = version(1, ["content-" + "f" * 20 + "-arm64"], 3)
        untagged = version(2, [], 300)
        doomed = self.plan([young, untagged] + images)
        self.assertEqual(sorted(doomed), [104, 105, 106, 107])      # the young one counts among the newest five

    def test_never_deletes_the_image_of_a_dev_approved_release_waiting_for_prod(self):
        # Bug 4: an approved release older than 14 days and beyond the newest five.
        images = self.old_images(8)
        waiting = images[-1]["name"]
        self.reg.put(K, {"kind": "record", "labels": {"org.citely.release": K, "org.citely.release.state": "dev-approved",
                                                      "org.citely.release.image": waiting}})
        doomed = self.plan(images + [version(50, [K], 40)])
        self.assertNotIn(107, doomed)
        self.assertNotIn(50, doomed)
        self.assertIn(106, doomed)

    def test_never_deletes_what_oracle_dev_or_oracle_prod_points_at(self):
        images = self.old_images(8)
        self.reg.put("oracle-prod", {"kind": "list", "manifests": [images[6]["name"]]})
        self.reg.put("oracle-dev", {"kind": "list", "manifests": [images[7]["name"]]})
        pointers = [version(60, ["oracle-prod"], 30), version(61, ["oracle-dev", "content-x-arm64-devok"], 30)]
        doomed = self.plan(images + pointers)
        self.assertEqual(sorted(doomed), [105])                     # 100-104 are the newest five

    def record(self, i, state, age):
        tag = f"release-{i:020x}-{'b' * 20}"
        self.reg.put(tag, {"kind": "record", "labels": {"org.citely.release": tag, "org.citely.release.state": state,
                                                        "org.citely.release.image": D3}})
        return version(200 + i, [tag], age)

    def test_old_records_that_are_not_waiting_for_prod_go_but_the_newest_five_stay(self):
        # The newest first (i = 0). 208 was approved on dev but prod has since taken a newer release (200): it was
        # passed over and will never be promoted, so it is not waiting any more (one branch: most dev releases never
        # go to prod, and keeping all of them would grow the registry without end).
        states = ["promoted"] * 5 + ["dev-failed", "built", "promoted", "dev-approved"]
        doomed = self.plan([self.record(i, state, 20 + i) for i, state in enumerate(states)])
        self.assertEqual(sorted(doomed), [205, 206, 207, 208])

    def test_a_release_approved_on_dev_after_the_newest_promotion_is_waiting_and_stays(self):
        # Newer than anything prod took: prod may still take it, however old and however many came after on dev.
        states = ["dev-approved"] * 6 + ["promoted", "dev-approved"]
        doomed = self.plan([self.record(i, state, 20 + i) for i, state in enumerate(states)])
        self.assertNotIn(205, doomed)                               # beyond the newest five, newer than the promotion
        self.assertIn(206, doomed)                                  # the old promoted record beyond the newest five
        self.assertIn(207, doomed)                                  # approved before the newest promotion: passed over

    def test_an_unreadable_pointer_or_record_stops_the_cleanup_before_anything_is_planned(self):
        images = self.old_images(8)
        self.plan(images + [version(60, ["oracle-prod"], 30)], ok=False)                   # oracle-prod cannot be read
        self.reg.put(K, {"kind": "record", "labels": {"org.citely.release": K, "org.citely.release.state": "nonsense",
                                                      "org.citely.release.image": D1}})
        self.reg.put("oracle-prod", {"kind": "list", "manifests": [D1]})
        self.plan(images + [version(60, ["oracle-prod"], 30), version(50, [K], 40)], ok=False)

    def test_other_pointers_and_the_build_cache_are_never_deleted(self):
        images = self.old_images(5)
        others = [version(70 + i, [t], 400) for i, t in enumerate(["latest", "staging", "hack", "buildcache", "buildcache-arm64"])]
        self.assertEqual(self.plan(images + others), [])


def workflow(name: str) -> dict:
    data = yaml.safe_load((WORKFLOWS / name).read_text())
    data["on"] = data.pop(True, data.get("on"))
    return data


def flat(value) -> str:
    return " ".join(str(value).split())


class DeployWorkflowUsesTheReleaseTests(unittest.TestCase):
    def setUp(self):
        self.oracle = workflow("deploy-oracle.yml")
        self.image = self.oracle["jobs"]["image"]
        self.deploy = self.oracle["jobs"]["deploy"]
        self.dsteps = self.deploy["steps"]

    def step(self, steps, name_start):
        return next(s for s in steps if s.get("name", "").startswith(name_start))

    def index(self, name_start):
        return next(i for i, s in enumerate(self.dsteps) if s.get("name", "").startswith(name_start))

    def test_the_image_job_names_the_release_from_git(self):
        self.assertIn("release", self.image["outputs"])
        key = next(s for s in self.image["steps"] if s.get("id") == "release")
        self.assertIn("release.py key", key["run"])

    def test_prod_takes_the_digest_dev_approved_for_exactly_this_release(self):
        prod = self.step(self.image["steps"], "Prod: the digest dev approved")
        self.assertEqual(prod["if"], "inputs.target == 'prod'")
        self.assertIn('release.py approved "$RELEASE"', prod["run"])
        self.assertNotIn("$IMAGE:$TAG", prod["run"])                    # never what a moving tag points at now
        dev = self.step(self.image["steps"], "Dev: the digest of the image it just pushed")
        self.assertEqual(dev["if"], "inputs.target == 'dev'")
        outputs = flat(self.image["outputs"]["digest"])
        self.assertIn("steps.dev_digest.outputs.digest", outputs)
        self.assertIn("steps.prod_digest.outputs.digest", outputs)

    def test_prod_checks_again_right_before_deploying(self):
        check = self.step(self.dsteps, "Prod deploys only a release still approved on dev")
        self.assertEqual(flat(check["if"]), "steps.guard.outputs.stale != 'true' && inputs.target == 'prod'")
        self.assertIn('release.py approved --signed "$RELEASE" "$DIGEST"', check["run"])
        self.assertLess(self.index("Prod deploys only a release still approved"), self.index("Deploy (rolls back"))

    def test_only_the_deploy_job_holds_the_signing_key(self):
        self.assertEqual(self.deploy["env"]["RELEASE_SIGNING_KEY"], "${{ secrets.RELEASE_SIGNING_KEY }}")
        self.assertIn("environment", self.deploy)                          # an environment secret: main's runs only
        self.assertNotIn("RELEASE_SIGNING_KEY", json.dumps(self.image))

    def test_a_dev_attempt_withdraws_any_approval_before_deploying(self):
        attempt = self.step(self.dsteps, "A dev attempt")
        self.assertEqual(attempt["id"], "attempt")
        self.assertEqual(flat(attempt["if"]), "steps.guard.outputs.stale != 'true' && inputs.target == 'dev'")
        self.assertIn('release.py move "$RELEASE" built "$DIGEST"', attempt["run"])
        self.assertLess(self.index("A dev attempt"), self.index("Deploy (rolls back"))

    def test_only_a_healthy_deploy_points_the_environment_and_moves_the_release(self):
        point = self.step(self.dsteps, "Point the environment")
        self.assertIn('release.py point "${{ inputs.target }}" "$DIGEST"', point["run"])
        move = self.step(self.dsteps, "Approve or promote the release")
        self.assertIn("release.py move \"$RELEASE\" \"${{ inputs.target == 'prod' && 'promoted' || 'dev-approved' }}\" \"$DIGEST\"", move["run"])
        for s in (point, move):
            self.assertEqual(flat(s["if"]), "steps.guard.outputs.stale != 'true' && !inputs.dry_run")      # default success(): after a healthy deploy only
        # the pointer first: if the release move then fails, the running image is still protected from the cleanup
        self.assertLess(self.index("Deploy (rolls back"), self.index("Point the environment"))
        self.assertLess(self.index("Point the environment"), self.index("Approve or promote the release"))

    def test_a_failed_dev_deploy_marks_the_release_dev_failed_and_still_fails(self):
        failed = self.step(self.dsteps, "A failed dev deploy")
        self.assertEqual(flat(failed["if"]), "failure() && steps.attempt.outcome == 'success'")
        self.assertIn('release.py move "$RELEASE" dev-failed "$DIGEST"', failed["run"])
        self.assertNotIn("continue-on-error", failed)
        self.assertNotIn("|| true", failed["run"])
        self.assertGreater(self.index("A failed dev deploy"), self.index("Approve or promote the release"))

    def test_the_deploy_knows_its_release(self):
        self.assertEqual(self.deploy["env"]["RELEASE"], "${{ needs.image.outputs.release }}")

    def test_release_py_is_the_only_writer_of_release_and_pointer_tags(self):
        # (deploy-backend.yml, the retired Azure deploy, labels its own latest/staging/hack tags and nothing here.)
        for name in ("deploy-oracle.yml", "ci.yml", "ghcr-cleanup.yml"):
            path = WORKFLOWS / name
            text = path.read_text()
            self.assertNotIn("imagetools create", text, path.name)
            self.assertNotIn("devok", text, path.name)
        self.assertFalse((ROOT / ".github" / "scripts" / "ran-on-dev.py").exists())

    def test_the_script_runs_after_the_checkout_in_each_job(self):
        text = (WORKFLOWS / "deploy-oracle.yml").read_text()
        for job in ("\n  image:", "\n  deploy:"):
            part = text[text.index(job):]
            self.assertLess(part.index("actions/checkout"), part.index("release.py"), job)


class CleanupWorkflowUsesThePlanTests(unittest.TestCase):
    def setUp(self):
        self.job = workflow("ghcr-cleanup.yml")["jobs"]["cleanup"]
        self.run = next(s for s in self.job["steps"] if s.get("name") == "Delete old images")["run"]

    def test_the_plan_comes_from_release_py_and_is_written_whole_before_anything_is_deleted(self):
        self.assertIn("release.py cleanup-plan versions.jsonl > doomed.tsv", self.run)
        self.assertLess(self.run.index("cleanup-plan"), self.run.index("-X DELETE"))
        self.assertNotIn("<(", self.run)                                # a failed plan must fail the step

    def test_it_can_read_the_registry_and_check_out_the_script(self):
        self.assertEqual(self.job["permissions"], {"contents": "read", "packages": "write"})
        uses = [str(s.get("uses", "")) for s in self.job["steps"]]
        self.assertTrue(any(u.startswith("actions/checkout@") for u in uses))
        self.assertTrue(any(u.startswith("docker/login-action@") for u in uses))


if __name__ == "__main__":
    unittest.main()
