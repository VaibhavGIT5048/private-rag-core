#!/usr/bin/env python3
"""Compares the live repository's settings with .github/repo-policy.json and lists every difference.

Read-only: it only reads settings (through the gh CLI, signed in as someone who administers the repository).
Changing a setting is a deliberate, separate command, and the same pull request changes the policy file.
Exit code 0: the repository matches. 1: it differs (each difference is printed). 2: a setting could not be read.
    python3 .github/scripts/check_repo_policy.py
"""
import json
import subprocess
import sys
from pathlib import Path

POLICY = json.loads((Path(__file__).resolve().parents[1] / "repo-policy.json").read_text())
REPO = POLICY["repository"]


def gh(path: str):
    out = subprocess.run(["gh", "api", f"repos/{REPO}" + (f"/{path}" if path else "")], capture_output=True, text=True)
    if out.returncode != 0:
        print(f"Could not read {path}: {out.stderr.strip()[:200]}", file=sys.stderr)
        sys.exit(2)
    return json.loads(out.stdout)


def check_branch(name: str, want: dict) -> list[str]:
    live = gh(f"branches/{name}/protection")
    found = []
    checks = {c["context"] for c in live.get("required_status_checks", {}).get("checks", [])} | set(live.get("required_status_checks", {}).get("contexts", []))
    if checks != set(want["required_checks"]):
        found.append(f"{name}: required checks are {sorted(checks)}, policy says {sorted(want['required_checks'])}")
    pairs = {
        "strict (branch must be up to date)": (live.get("required_status_checks", {}).get("strict"), want["strict"]),
        "enforce_admins": (live.get("enforce_admins", {}).get("enabled"), want["enforce_admins"]),
        "conversation resolution": (live.get("required_conversation_resolution", {}).get("enabled"), want["conversation_resolution"]),
        "force pushes allowed": (live.get("allow_force_pushes", {}).get("enabled"), want["force_push"]),
        "deletions allowed": (live.get("allow_deletions", {}).get("enabled"), want["deletions"]),
        "pull request required": ("required_pull_request_reviews" in live, want["pull_request_required"]),
    }
    for label, (have, wanted) in pairs.items():
        if bool(have) != wanted:
            found.append(f"{name}: {label} is {bool(have)}, policy says {wanted}")
    return found


def check_environment(name: str, want: dict) -> list[str]:
    live = gh(f"environments/{name}")
    found = []
    reviewers = sum(len(rule.get("reviewers", [])) for rule in live.get("protection_rules", []) if rule["type"] == "required_reviewers")
    if reviewers < want["required_reviewers"] or (want["required_reviewers"] == 0 and reviewers != 0):
        found.append(f"{name}: {reviewers} required reviewer(s), policy says {want['required_reviewers']}")
    branches = sorted(p["name"] for p in gh(f"environments/{name}/deployment-branch-policies").get("branch_policies", []))
    if branches != sorted(want["branches"]):
        found.append(f"{name}: deployable branches are {branches}, policy says {sorted(want['branches'])}")
    return found


def main() -> None:
    differences = []
    for branch, want in POLICY["branches"].items():
        differences += check_branch(branch, want)
    for env, want in POLICY["environments"].items():
        differences += check_environment(env, want)
    auto = gh("").get("allow_auto_merge")
    if auto != POLICY["auto_merge"]:
        differences.append(f"auto merge is {auto}, policy says {POLICY['auto_merge']}")
    for line in differences:
        print("DRIFT:", line)
    if differences:
        print(f"{len(differences)} difference(s).")
        sys.exit(1)
    print("The repository matches the policy.")

if __name__ == "__main__":
    main()
