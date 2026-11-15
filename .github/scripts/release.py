#!/usr/bin/env python3
"""The one place that names a release, keeps its state and moves it (deploy-oracle.yml, ghcr-cleanup.yml).

A release is the API image (by digest) together with the files the deploy runs it with. Its key comes from git:
    release-<hash of the image's files (image-tag.sh)>-<hash of DEPLOY_INPUTS>
so every commit with the same image and deploy files names the same release, and a change to a deploy file is a new
release. One branch (main): a merge deploys dev and approves the release; a "Promote to prod" run (promote.yml) deploys
it to prod.

Its state is ONE registry tag, the key itself: a tiny record image whose labels hold the release, its state and the
image digest (a label-only image, because GHCR drops annotations on the Docker manifest lists our images use). A move
writes a new record over that tag and reads it back. States and moves:

    any (or none) --dev attempt--> built --dev healthy--> dev-approved --prod healthy--> promoted (--prod redeploy--> promoted)
                                   built --dev failed---> dev-failed

A new dev attempt withdraws any earlier approval of the same release at once, so a dev run that dies halfway leaves
`built`, which prod refuses; the next dev run of that release moves it on. Every other move must name the digest the
record holds. Prod deploys only a dev-approved (or promoted) release, and only the digest its record names.
Every record is signed (HMAC-SHA256 over release, state and digest) with RELEASE_SIGNING_KEY, a secret of the
oracle-dev and oracle-prod environments, which GitHub gives only to jobs running on main. So only a real deploy
job can write a state, and prod's last check before deploy.sh (`approved --signed`) refuses any record that a
workflow on another branch, or anyone with package write access, wrote by hand.
The registry has no compare-and-set: moves of one environment are serialised by the workflow's concurrency group, and
prod checks again right before deploy.sh, so the remaining window is one prod deploy against a concurrent dev attempt.

Usage (IMAGE=ghcr.io/<owner>/<package> in the environment, a registry login already done):
    release.py key                                print this commit's release key
    release.py approved [--signed] <release> [<digest>]   print the approved digest, or fail (--signed: verify the record's signature)
    release.py move <release> <state> <digest>    a guarded move
    release.py point <dev|prod> <digest>          oracle-<env> now points at what that environment runs
    release.py cleanup-plan <versions.jsonl>      the package versions the cleanup may delete (id<TAB>description)
"""
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY_INPUTS = ("deploy/oracle", ".github/workflows/deploy-oracle.yml")   # everything deploy.sh and the deploy job run with
STATES = ("built", "dev-approved", "dev-failed", "promoted")
MOVES = {   # to: the states it may come from (None: no record yet)
    "built": {None, "built", "dev-approved", "dev-failed", "promoted"},
    "dev-approved": {"built"},
    "dev-failed": {"built"},
    "promoted": {"dev-approved", "promoted"},
}
DEPLOYABLE = ("dev-approved", "promoted")
POINTERS = ("oracle-dev", "oracle-prod")
RELEASE_RE = re.compile(r"release-[0-9a-f]{20}-[0-9a-f]{20}")
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
KEEP_NEWEST, KEEP_DAYS = 5, 14


class Refused(Exception):
    pass


SIGNATURE_LABEL = "org.citely.release.signature"


def signature(release: str, state: str, digest: str) -> str:
    key = os.environ.get("RELEASE_SIGNING_KEY", "")
    if not key:
        raise Refused("RELEASE_SIGNING_KEY is not set: only a deploy job in the oracle-dev or oracle-prod environment "
                      "may write or verify a release record")
    return hmac.new(key.encode(), f"{release}\n{state}\n{digest}".encode(), hashlib.sha256).hexdigest()


def image() -> str:
    name = os.environ.get("IMAGE", "")
    if not re.fullmatch(r"[a-z0-9.-]+(:[0-9]+)?/[a-z0-9._/-]+", name):
        raise Refused(f"IMAGE must name the registry repository (got '{name}')")
    return name


def docker(*args: str) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise Refused(f"docker {' '.join(args[:3])} failed: {r.stderr.strip()[-500:]}")
    return r.stdout


def check(value: str, pattern: re.Pattern, what: str) -> str:
    if not pattern.fullmatch(value):
        raise Refused(f"not a {what}: {value!r}")
    return value


def key() -> str:
    def tree_hash(*paths: str) -> str:
        listing = subprocess.run(["git", "ls-tree", "-r", "HEAD", "--", *paths], cwd=ROOT, check=True, capture_output=True).stdout
        return hashlib.sha256(listing).hexdigest()[:20]
    tag = subprocess.run([str(ROOT / ".github/scripts/image-tag.sh")], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    return check(f"release-{tag.removeprefix('content-')}-{tree_hash(*DEPLOY_INPUTS)}", RELEASE_RE, "release key")


def read(release: str, *, verify: bool = False) -> tuple[str, str]:
    """(state, digest) of a release's record. Missing, unreadable or odd: Refused (never 'probably fine').
    verify: the record must carry the signature of a deploy job for exactly this release, state and digest."""
    return parse(release, fetch(release), verify=verify)


def fetch(release: str):
    out = docker("buildx", "imagetools", "inspect", f"{image()}:{release}", "--format", "{{json .Image.Config.Labels}}")
    try:
        return json.loads(out)
    except ValueError:
        raise Refused(f"{release}: the record is not readable")


def parse(release: str, labels, *, verify: bool = False) -> tuple[str, str]:
    if not isinstance(labels, dict):
        raise Refused(f"{release}: the record has no labels")
    named, state, digest = (labels.get(f"org.citely.release{k}") for k in ("", ".state", ".image"))
    if named != release:
        raise Refused(f"{release}: the record names release {named!r}")
    if state not in STATES or not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise Refused(f"{release}: the record holds state {state!r} and image {digest!r}")
    if verify and not hmac.compare_digest(str(labels.get(SIGNATURE_LABEL, "")), signature(release, state, digest)):
        raise Refused(f"{release}: the record is not signed by a deploy job (written by hand, or edited after signing)")
    return state, digest


def write(release: str, state: str, digest: str) -> None:
    ref = f"{image()}:{release}"
    labels = {"org.citely.release": release, "org.citely.release.state": state, "org.citely.release.image": digest,
              SIGNATURE_LABEL: signature(release, state, digest)}
    with tempfile.TemporaryDirectory() as context:
        # One small file as its layer: a record with no layers at all is not a valid image for every registry.
        Path(context, "release.json").write_text(json.dumps({"release": release, "state": state, "image": digest}))
        Path(context, "Dockerfile").write_text("FROM scratch\nCOPY release.json /release.json\n")
        docker("build", "--quiet", *[a for k, v in labels.items() for a in ("--label", f"{k}={v}")], "-t", ref, context)
    docker("push", "--quiet", ref)
    back = fetch(release)
    if parse(release, back) != (state, digest):
        raise Refused(f"{release}: the registry does not hold the {state} record just written (another deploy at the same time?)")
    parse(release, back, verify=True)


def move(release: str, to: str, digest: str) -> None:
    check(release, RELEASE_RE, "release key")
    check(digest, DIGEST_RE, "digest")
    if to not in MOVES:
        raise Refused(f"unknown state {to!r} (states: {', '.join(STATES)})")
    signature(release, to, digest)         # no key, no move: refused before anything is read or written
    if to != "built":                      # a new dev attempt starts from anything; every other move is guarded
        try:
            state, held = read(release, verify=True)
        except Refused as e:
            raise Refused(f"{release} cannot become {to}: {e}")
        if state not in MOVES[to]:
            raise Refused(f"{release} is {state}: it cannot become {to} (only from {', '.join(sorted(s or 'none' for s in MOVES[to]))})")
        if held != digest:
            raise Refused(f"{release} holds {held}, not {digest}: it cannot become {to}")
    write(release, to, digest)
    print(f"{release} is now {to} ({digest})")


def approved(release: str, digest: str | None = None, *, signed: bool = False) -> str:
    """The digest dev approved for this release. signed (the deploy job, right before deploy.sh): the record's
    signature must verify. Unsigned only where it cannot deploy anything (the image job names the digest)."""
    check(release, RELEASE_RE, "release key")
    if digest is not None:
        check(digest, DIGEST_RE, "digest")
    try:
        state, held = read(release, verify=signed)
    except Refused as e:
        raise Refused(f"{release} has not been approved on dev ({e}). Merge it to main and let the dev deploy finish first.")
    if state not in DEPLOYABLE:
        raise Refused(f"{release} is {state}, not approved on dev: prod takes only a release whose dev deploy came up healthy.")
    if digest is not None and held != digest:
        raise Refused(f"{release} was approved with {held}, not {digest}: prod takes only the image that ran on dev.")
    return held


def point(env: str, digest: str) -> None:
    if env not in ("dev", "prod"):
        raise Refused(f"unknown environment {env!r}")
    check(digest, DIGEST_RE, "digest")
    docker("buildx", "imagetools", "create", "-t", f"{image()}:oracle-{env}", f"{image()}@{digest}")
    print(f"oracle-{env} now points at {digest}")


def wrapped(tag: str) -> set[str]:
    try:
        raw = json.loads(docker("buildx", "imagetools", "inspect", f"{image()}:{tag}", "--raw"))
    except ValueError:
        raise Refused(f"{tag}: the manifest is not readable")
    manifests = raw.get("manifests") if isinstance(raw, dict) else None
    return {m["digest"] for m in manifests or [] if isinstance(m, dict) and isinstance(m.get("digest"), str)}


def cleanup_plan(versions: list[dict], now: datetime) -> list[dict]:
    """Versions nothing will deploy again. Any unreadable pointer or record raises: nothing is planned then."""
    def tags(v): return v["metadata"]["container"]["tags"]
    def old(v): return now - datetime.fromisoformat(v["created_at"].replace("Z", "+00:00")) > timedelta(days=KEEP_DAYS)
    newest = sorted(versions, key=lambda v: v["created_at"], reverse=True)
    protected = set()
    for v in newest:
        for tag in tags(v):
            if tag in POINTERS:            # the pointer itself and the image it wraps
                protected |= {v["name"]} | wrapped(tag)
    # A dev-approved release is waiting for prod only while it is newer than the newest release prod took: one approved
    # before that was passed over and will never be promoted (one branch: most dev releases never go to prod).
    records, waiting, promoted_seen = [], set(), False
    for v in newest:
        if tags(v) and all(RELEASE_RE.fullmatch(t) for t in tags(v)):
            records.append(v)
            for tag in tags(v):
                state, digest = read(tag)
                if state == "promoted":
                    promoted_seen = True
                elif state == "dev-approved" and not promoted_seen:     # waiting for prod: its record and its image stay
                    waiting.add(v["id"])
                    protected.add(digest)
    content = [v for v in newest if tags(v) and all(t.startswith("content-") for t in tags(v))]
    legacy = [v for v in newest if tags(v) and all(re.fullmatch(r"[0-9a-f]{40}", t) for t in tags(v))]
    doomed = [v for v in content[KEEP_NEWEST:] + legacy[3:] if old(v) and v["name"] not in protected]
    return doomed + [v for v in records[KEEP_NEWEST:] if old(v) and v["id"] not in waiting]


def main(argv: list[str]) -> int:
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    try:
        if cmd == "key" and not args:
            print(key())
        elif cmd == "approved" and args[:1] == ["--signed"] and len(args) in (2, 3):
            print(approved(*args[1:], signed=True))
        elif cmd == "approved" and len(args) in (1, 2):
            print(approved(*args))
        elif cmd == "move" and len(args) == 3:
            move(*args)
        elif cmd == "point" and len(args) == 2:
            point(*args)
        elif cmd == "cleanup-plan" and len(args) == 1:
            versions = [json.loads(line) for line in Path(args[0]).read_text().splitlines() if line.strip()]
            now = datetime.now(timezone.utc)
            for v in cleanup_plan(versions, now):
                print(f"{v['id']}\t{', '.join(v['metadata']['container']['tags'])} ({v['created_at'][:10]})")
        else:
            raise Refused("usage: release.py key | approved [--signed] <release> [<digest>] | move <release> <state> <digest> | "
                          "point <dev|prod> <digest> | cleanup-plan <versions.jsonl>")
    except Refused as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
