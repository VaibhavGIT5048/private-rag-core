# Accepted dependency findings

`audit-allowlist.json` lists findings the dependency-audit CI job may ignore. One entry per finding:

```json
{"id": "GHSA-xxxx-xxxx-xxxx", "reason": "why it cannot be exploited here", "expires": "2027-01-31"}
```

`id` can be any id the audit prints (GHSA, CVE, PYSEC). An entry with no reason, no valid date, or a date in
the past fails the job, so every acceptance is re-decided. Keep the list empty when you can.
