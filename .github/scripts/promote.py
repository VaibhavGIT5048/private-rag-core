#!/usr/bin/env python3
"""The gate of a "Promote to prod" run (.github/workflows/promote.yml): which commit prod may take.

Prod takes a commit only when
  1. it is a full commit id that is on main (an ancestor of main's tip): a commit from any other branch never reaches
     the prod runner, and nothing of it runs before this check;
  2. its newest CI run on main (a push) finished green: every check that commit runs passed, and its dev deploy too;
     and if the dev websites were published for it ("Deploy dev websites", only for frontend changes), that finished
     green too;
  3. its release is dev-approved (or already promoted) and signed: checked afterwards by the deploy job, which alone
     holds the signing key (deploy-oracle.yml, `release.py approved --signed`).
Without a commit, it takes main's newest commit (GITHUB_SHA in a run on main). Not dev's /health: that only moves when
the dev backend redeploys, so after a frontend-only merge it would name an older commit and leave out frontend changes
already on the dev site. Main's newest commit is what dev runs, once its CI run (which includes the dev deploy) is green.

Usage (in a checkout of main with its full history; GH_TOKEN, GITHUB_REPOSITORY and GITHUB_SHA set):
    promote.py verify [<commit>]      prints the commit prod may take, or fails with the reason
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

COMMIT_RE = re.compile(r"[0-9a-f]{40}")
GATED_WORKFLOWS = ("CI", "Deploy dev websites")   # CI must have a green run; the dev websites, if they ran, too


class Refused(Exception):
    pass


def is_on_main(commit: str, ref: str = "origin/main", cwd: Path | None = None) -> bool:
    """True when `commit` exists and is `ref` or one of its ancestors."""
    exists = subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=cwd, capture_output=True)
    if exists.returncode != 0:
        return False
    return subprocess.run(["git", "merge-base", "--is-ancestor", commit, ref], cwd=cwd, capture_output=True).returncode == 0


def ci_runs(commit: str) -> list[dict]:
    """The workflow runs GitHub has for this commit."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs?head_sha={commit}&per_page=100"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                                                   "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)["workflow_runs"]


def verify(commit: str, *, main_tip: str, is_on_main=is_on_main, ci_runs=ci_runs) -> str:
    commit = commit or main_tip
    if not COMMIT_RE.fullmatch(commit or ""):
        raise Refused(f"{commit!r} is not a full commit id (40 lowercase hex characters).")
    if not is_on_main(commit):
        raise Refused(f"{commit} is not on main. Only a commit already merged to main can go to prod.")
    found = ci_runs(commit)
    for name in GATED_WORKFLOWS:
        pushes = [r for r in found if r.get("name") == name and r.get("event") == "push"
                  and r.get("head_branch") == "main" and r.get("head_sha") == commit]
        if not pushes:
            if name == "CI":
                raise Refused(f"{commit} has no CI run on main. Merge it to main and let CI and the dev deploy finish first.")
            continue                                   # the dev websites run only when the frontend changed
        newest = max(pushes, key=lambda r: r.get("created_at", ""))
        if newest.get("status") != "completed" or newest.get("conclusion") != "success":
            raise Refused(f"{commit}'s {name} run on main is {newest.get('status')}/{newest.get('conclusion')}, not a green finish.")
    return commit


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "verify" or len(argv) > 2:
        print("usage: promote.py verify [<commit>]", file=sys.stderr)
        return 2
    try:
        print(verify(argv[1] if len(argv) == 2 else "", main_tip=os.environ.get("GITHUB_SHA", "")))
    except Refused as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
