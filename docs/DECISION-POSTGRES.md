# Decision: where PostgreSQL runs

Task T1.1.4. Decided 31 Oct 2026. Revisit when a trigger at the bottom fires.

## Decision

Run PostgreSQL as a container on the existing Oracle Always Free VM, one per environment
(`citely-dev`, `citely-prod`), next to the API, Qdrant and Redis. TLS is required on every connection and
row-level security (RLS) is on for every table that holds a user's data. Sharding is deferred.

## Why a database is changing at all

SQLite cannot do RLS, and the plan needs tenant isolation enforced below the application code (T1.1.3).
Today isolation is `WHERE owner_id = ?` written by hand in each query (`docs/DATA-FLOWS.md`, gap 4).

## Options

| | A. Container on the Oracle VM | B. Azure Database for PostgreSQL Flexible Server | C. OCI Database with PostgreSQL (managed) | D. Oracle Autonomous Database |
|---|---|---|---|---|
| Cost | $0 on the free VM | About $12 a month for the smallest tier (1 vCore, 2 GiB), about $50 for 2 vCores; storage and backup extra | Paid: a per-OCPU fee plus storage; backups billed as Object Storage. Not in the Always Free list | Free tier exists, but it is Oracle Database, not PostgreSQL |
| RLS and TLS | Yes: stock PostgreSQL, we set both | Yes | Yes | Different product; the code would be rewritten for Oracle SQL |
| Backups and restore | We run them (below); restore time measured in T1.1.2 | Built in, 7 to 35 days retention | Built in | Built in |
| Where it sits | Same host as the API: no network hop | Another cloud, another country from the VM in Frankfurt: a hop on every query and egress risk | Same cloud, near the VM | Same cloud |
| Work for us | Patching, backups, restore drills | Little | Little | A rewrite |
| Fits "smallest deployment that meets the workload" | Yes | Over-spec for about 4 MB of data | Over-spec | No |

## Why A

- The data is tiny: the dev and prod data folders hold about 4 to 5 MB today.
- The VM has room: on 31 Oct it used 1.5 GB of 11.9 GB of memory and had 47 GB free on the boot disk, with
  the two data volumes almost empty (dev 9.3 GB free, prod 102 GB free).
- It costs nothing and keeps the whole stack on Always Free.
- Plain PostgreSQL keeps the exit open: moving to B or C later is a dump and restore, as long as we use no
  extension a managed service lacks.

## What A must do (these become tests in T1.1.2 and T1.1.3)

**TLS.** The server runs with `ssl=on` and a private CA. `pg_hba.conf` has only `hostssl` lines, so a
plain connection is refused. The API connects with `sslmode=verify-full` against that CA. The database port is
never published to the host; it is reachable only on the environment's internal Docker network. Certificates
and keys live in `/opt/citely/env/<env>/`, mode 600, never in git.

**RLS.** Two roles: a migration role that owns the tables, and an application role that is not the owner and
has `NOBYPASSRLS`. Every protected table has `ENABLE` and `FORCE ROW LEVEL SECURITY` and a policy on
`current_setting('app.tenant_id')`. The API sets that with `SET LOCAL` at the start of each transaction, from
the verified login and never from the request. If it is unset the policy returns no rows.

**Backups.** A nightly `pg_dump` (custom format) into `/srv/citely-<env>/backups`, with a rolling retention.
A copy kept off the VM would normally be required before prod switches, because the VM is one machine. The
owner waived it for the first switch (below).

**Limits.** Container memory caps proposed at 384 MB for dev and 1 GB for prod, which fits beside what runs
now. Both are proposals; owners and numbers need team agreement.

## Risks accepted

- One VM is one failure domain, as it is today for everything else. Without an off-VM backup, losing the VM
  loses the database. The owner accepted this for now, while prod has no users.
- No automatic failover, and patching is ours: the image is pinned and bumped through `deploy.sh`.
- Oracle can reclaim an idle Always Free instance. This one is not idle.

## Decided on 1 Nov 2026: prod switches with no off-VM backup

The owner chose to move prod to PostgreSQL with no off-VM backup and no scheduled dump, because prod has no
users yet. What protects the switch instead: the deploy copies prod's SQLite file into PostgreSQL, proves
every table row by row, and restores a dump into a scratch database before the API moves; the SQLite file
(`rag.db`) is mounted read-only and stays on the volume as the rollback.

What this leaves open, on purpose: once real users exist, losing the VM or the volume loses their data.
**Revisit before the first real user signs up**: a scheduled `pg_dump` and a copy kept off the VM.

## Not decided

- Where an off-VM backup copy goes, and its schedule (see above).
- Numeric restore-time and recovery-point targets.
- Sharding: deferred.

## Revisit when (proposed triggers, to agree with the team)

The database passes 50 GB, CPU stays above 70% for a week, a restore takes longer than the agreed target, or
customer contracts require a managed service or a second region.

## Sources checked 31 Oct 2026

Prices change; verify before relying on them. Azure tier sizes: Microsoft Learn, "Compute options in Azure
Database for PostgreSQL - Flexible Server". Azure monthly figures: a third-party price list (bytebase.com),
not Microsoft's own page. Oracle: the Always Free resources reference lists Ampere A1 compute, block volume
and Autonomous Database with no PostgreSQL entry; OCI Database with PostgreSQL is billed per OCPU and per GB.
Oracle's own pricing page was not read, so no OCI figure is quoted.
