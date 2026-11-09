#!/usr/bin/env python3
"""Gate for the dependency-audit CI job.

    audit_gate.py pip pip-audit.json      (pip-audit -f json)
    audit_gate.py npm npm-audit.json      (npm audit --json; only high and critical count)

Every finding must be fixed or listed in security/audit-allowlist.json with a reason and an expiry
date. An expired or reason-less entry fails the job even when the report is clean."""
import argparse
import datetime
import json
import re
import sys
from pathlib import Path

DEFAULT_ALLOWLIST = Path(__file__).resolve().parent.parent / "security" / "audit-allowlist.json"
BLOCKING = {"high", "critical"}


def check_allowlist(entries, today):
    problems = []
    for i, e in enumerate(entries):
        name = (e.get("id") or "").strip() or f"entry {i}"
        if not (e.get("id") or "").strip():
            problems.append(f"{name}: no id")
        if not (e.get("reason") or "").strip():
            problems.append(f"{name}: no reason")
        raw = e.get("expires")
        try:
            if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
                raise ValueError
            expires = datetime.date.fromisoformat(raw)
        except ValueError:
            problems.append(f"{name}: expires must be a date like 2027-01-31")
            continue
        if expires < today:
            problems.append(f"{name}: expired on {raw}; fix the dependency or renew with a reason")
    return problems


def pip_findings(report):
    found = []
    for dep in report.get("dependencies", []):
        for v in dep.get("vulns", []):
            ids = {v["id"], *v.get("aliases", [])}
            found.append({"package": f"{dep['name']} {dep.get('version', '')}".strip(), "ids": ids})
    return found


def npm_findings(report):
    found = []
    for name, v in report.get("vulnerabilities", {}).items():
        if v.get("severity") not in BLOCKING:
            continue
        ids = {name}
        for via in v.get("via", []):
            if isinstance(via, dict) and via.get("url"):
                ids.add(via["url"].rstrip("/").rsplit("/", 1)[-1])
        found.append({"package": name, "ids": ids})
    return found


def unaccepted(found, entries):
    accepted = {e["id"].strip() for e in entries if (e.get("id") or "").strip()}
    return [f for f in found if not (f["ids"] & accepted)]


def main(argv=None, today=None):
    p = argparse.ArgumentParser()
    p.add_argument("kind", choices=["pip", "npm"])
    p.add_argument("report")
    p.add_argument("--allowlist", default=str(DEFAULT_ALLOWLIST))
    args = p.parse_args(argv)
    today = today or datetime.date.today()
    try:
        report = json.loads(Path(args.report).read_text())
        entries = json.loads(Path(args.allowlist).read_text())
    except (OSError, ValueError) as exc:
        print(f"audit gate: cannot read its input ({exc})", file=sys.stderr)
        return 1
    problems = check_allowlist(entries, today)
    found = (pip_findings if args.kind == "pip" else npm_findings)(report)
    bad = unaccepted(found, entries)
    for f in bad:
        print(f"UNACCEPTED {args.kind} finding in {f['package']}: {', '.join(sorted(f['ids']))}", file=sys.stderr)
    for msg in problems:
        print(f"ALLOWLIST: {msg}", file=sys.stderr)
    if bad or problems:
        return 1
    print(f"audit gate ({args.kind}): {len(found)} finding(s), all accepted; allowlist valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
