"""Checks or applies the alerts in deploy/datadog/monitors.json (Datadog; the site is DD_SITE, default us5.datadoghq.com, the US5 site).

    python scripts/datadog_monitors.py --check     validate the file (CI runs this; no network)
    python scripts/datadog_monitors.py --apply     create or update the alerts

--apply needs DD_API_KEY, DD_APP_KEY (an application key that may manage monitors) and
CITELY_ALERT_HANDLE (who to notify, for example @team@example.org). It only creates or
updates monitors whose name starts with "[citely] ", matched by exact name, and never
deletes anything, so re-running it is safe and other monitors are left alone. Keys are never printed.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

SITE = re.compile(r"(us3\.|us5\.|ap1\.|ap2\.)?datadoghq\.(com|eu)")


def api_base(env=None) -> str:
    """The API address of this account's Datadog site. DD_SITE must be a real Datadog site: the keys are sent
    there, so anything else is refused rather than guessed."""
    site = (os.environ if env is None else env).get("DD_SITE", "us5.datadoghq.com").strip()
    if not SITE.fullmatch(site):
        raise SystemExit(f"DD_SITE '{site}' is not a Datadog site (datadoghq.com, datadoghq.eu, us3., us5., ap1., ap2.)")
    return f"https://api.{site}"
FILE = Path(__file__).resolve().parent.parent / "deploy" / "datadog" / "monitors.json"
PREFIX = "[citely] "


def load() -> list[dict]:
    monitors = json.loads(FILE.read_text())["monitors"]
    names = [m["name"] for m in monitors]
    if len(set(names)) != len(names):
        raise SystemExit("two monitors share a name")
    for m in monitors:
        if not m["name"].startswith(PREFIX):
            raise SystemExit(f"{m['name']}: names must start with {PREFIX!r}")
        for field in ("type", "query", "message", "options"):
            if not m.get(field):
                raise SystemExit(f"{m['name']}: missing {field}")
    return monitors


def call(method: str, path: str, keys: dict, body: dict | None = None):
    request = urllib.request.Request(api_base() + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"DD-API-KEY": keys["api"], "DD-APPLICATION-KEY": keys["app"], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or b"null")


def apply() -> int:
    keys = {"api": os.getenv("DD_API_KEY", ""), "app": os.getenv("DD_APP_KEY", "")}
    handle = os.getenv("CITELY_ALERT_HANDLE", "")
    if not keys["api"] or not keys["app"] or not handle.startswith("@"):
        print("--apply needs DD_API_KEY, DD_APP_KEY and CITELY_ALERT_HANDLE (starting with @)", file=sys.stderr)
        return 2
    existing = {m["name"]: m["id"] for m in call("GET", "/api/v1/monitor?page=0&page_size=1000", keys) if m["name"].startswith(PREFIX)}
    created = updated = 0
    for monitor in load():
        body = {**monitor, "message": monitor["message"].replace("{{notify}}", handle)}
        if monitor["name"] in existing:
            call("PUT", f"/api/v1/monitor/{existing[monitor['name']]}", keys, body)
            updated += 1
        else:
            call("POST", "/api/v1/monitor", keys, body)
            created += 1
    print(f"alerts: {created} created, {updated} updated")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--check"]:
        print(f"{len(load())} alerts, all valid")
        return 0
    if args == ["--apply"]:
        return apply()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
