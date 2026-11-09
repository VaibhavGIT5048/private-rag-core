"""The dependency-audit gate (scripts/audit_gate.py): an accepted finding needs a reason and an
expiry; an expired or reason-less entry fails; only high/critical findings count."""
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import audit_gate  # noqa: E402

TODAY = datetime.date(2026, 11, 8)


def entry(**kw):
    base = {"id": "GHSA-aaaa-bbbb-cccc", "reason": "not reachable: dev only", "expires": "2027-01-31"}
    base.update(kw)
    return base


class AllowlistRules(unittest.TestCase):
    def test_valid_entry_passes(self):
        self.assertEqual(audit_gate.check_allowlist([entry()], TODAY), [])

    def test_expired_entry_fails(self):
        problems = audit_gate.check_allowlist([entry(expires="2026-11-07")], TODAY)
        self.assertTrue(any("expired" in p for p in problems))

    def test_entry_expiring_today_still_passes(self):
        self.assertEqual(audit_gate.check_allowlist([entry(expires="2026-11-08")], TODAY), [])

    def test_entry_without_reason_fails(self):
        for bad in ("", "   ", None):
            problems = audit_gate.check_allowlist([entry(reason=bad)], TODAY)
            self.assertTrue(any("reason" in p for p in problems), bad)

    def test_entry_without_or_with_bad_expiry_fails(self):
        for bad in (None, "", "soon", "31-01-2027"):
            problems = audit_gate.check_allowlist([entry(expires=bad)], TODAY)
            self.assertTrue(any("expires" in p for p in problems), bad)

    def test_entry_without_id_fails(self):
        self.assertTrue(audit_gate.check_allowlist([entry(id="")], TODAY))


class PipReport(unittest.TestCase):
    def report(self, *vulns):
        return {"dependencies": [{"name": "pkg", "version": "1", "vulns": list(vulns)}], "fixes": []}

    def test_clean_report_has_no_findings(self):
        self.assertEqual(audit_gate.pip_findings(self.report()), [])

    def test_finding_is_reported_with_all_its_ids(self):
        v = {"id": "PYSEC-1", "aliases": ["CVE-2026-1", "GHSA-x"], "fix_versions": ["2"]}
        found = audit_gate.pip_findings(self.report(v))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["ids"], {"PYSEC-1", "CVE-2026-1", "GHSA-x"})

    def test_allowlisted_by_any_alias(self):
        v = {"id": "PYSEC-1", "aliases": ["CVE-2026-1"]}
        found = audit_gate.pip_findings(self.report(v))
        self.assertEqual(audit_gate.unaccepted(found, [entry(id="CVE-2026-1")]), [])
        self.assertEqual(len(audit_gate.unaccepted(found, [entry(id="CVE-2026-2")])), 1)


class NpmReport(unittest.TestCase):
    def report(self, severity, via):
        return {"vulnerabilities": {"left-pad": {"name": "left-pad", "severity": severity, "via": via}}}

    def test_only_high_and_critical_count(self):
        via = [{"source": 1, "url": "https://github.com/advisories/GHSA-1111-2222-3333", "severity": "moderate"}]
        self.assertEqual(audit_gate.npm_findings(self.report("moderate", via)), [])
        self.assertEqual(len(audit_gate.npm_findings(self.report("high", via))), 1)
        self.assertEqual(len(audit_gate.npm_findings(self.report("critical", via))), 1)

    def test_advisory_id_comes_from_the_url(self):
        via = [{"source": 1, "url": "https://github.com/advisories/GHSA-1111-2222-3333"}]
        found = audit_gate.npm_findings(self.report("high", via))
        self.assertIn("GHSA-1111-2222-3333", found[0]["ids"])
        self.assertEqual(audit_gate.unaccepted(found, [entry(id="GHSA-1111-2222-3333")]), [])


class Cli(unittest.TestCase):
    def run_gate(self, kind, report, allowlist):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d) / "r.json"
            a = Path(d) / "a.json"
            if report is not None:
                r.write_text(json.dumps(report))
            a.write_text(json.dumps(allowlist))
            return audit_gate.main([kind, str(r), "--allowlist", str(a)], today=TODAY)

    def test_clean_passes(self):
        self.assertEqual(self.run_gate("pip", {"dependencies": [], "fixes": []}, []), 0)

    def test_finding_fails_until_accepted(self):
        rep = {"dependencies": [{"name": "p", "version": "1", "vulns": [{"id": "PYSEC-9", "aliases": []}]}]}
        self.assertEqual(self.run_gate("pip", rep, []), 1)
        self.assertEqual(self.run_gate("pip", rep, [entry(id="PYSEC-9")]), 0)

    def test_expired_entry_fails_even_when_report_is_clean(self):
        self.assertEqual(self.run_gate("pip", {"dependencies": []}, [entry(expires="2026-01-01")]), 1)

    def test_missing_report_fails(self):
        self.assertEqual(self.run_gate("pip", None, []), 1)

    def test_committed_allowlist_is_valid(self):
        data = json.loads((ROOT / "security" / "audit-allowlist.json").read_text())
        self.assertEqual(audit_gate.check_allowlist(data, datetime.date.today()), [])


if __name__ == "__main__":
    unittest.main()
