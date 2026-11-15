# Citely on the Oracle VM

Dev and prod run side by side on one Oracle Cloud Always Free VM
(eu-frankfurt-1, VM.Standard.A1.Flex, 2 OCPU / 12 GB, Ubuntu 26.04 arm64),
each with its own Qdrant and data volume, behind one Caddy.

| | dev | prod |
|---|---|---|
| Public address | `https://dev-api.citelyapp.tech` | `https://api.citelyapp.tech` |
| Data volume (LVM `citely_vg`) | `/srv/citely-dev` (10 GB) | `/srv/citely-prod` (105 GB) |
| Settings and secrets | `/opt/citely/env/dev/app.env` | `/opt/citely/env/prod/app.env` |
| Compose project | `citely-dev` | `citely-prod` |
| Memory caps (API / Qdrant) | 2 GB / 768 MB | 4 GB / 2 GB |
| Redis document cache (ceiling / container cap) | 128 MB / 192 MB | 768 MB / 1 GB |

Files here:
- `compose.app.yml`: one environment (API + Qdrant + Redis document cache). No port is published.
- `compose.edge.yml`, `Caddyfile`: the shared Caddy (HTTPS for every host).
- `settings/<env>.env`: what every deploy sets (no secrets).
- `deploy.sh`: checks, pull, start, Caddy site, public health check.
- `migrate_qdrant.py`: copies a collection from Qdrant Cloud, same ids.

## How changes reach the VM (one branch: `main`)
1. **Pull request** (to `main`): CI scans the new commits for secrets (gitleaks), lints the workflows, and runs the
   checks the change needs; the arm64 image is built and checked once on GitHub's arm64 runner.
2. **Merge to `main`**: dev updates itself (CI → `deploy-oracle.yml`, target `dev`). The deploy runs on the
   self-hosted runner on the VM. What it ships is a **release**: the image (by digest) plus the deploy files (this
   folder and `deploy-oracle.yml`), named `release-<image hash>-<deploy hash>` from git. The attempt marks the release
   `built` (withdrawing any earlier approval of it), then `dev-approved` once dev is healthy, or `dev-failed` if not.
3. **Promote to prod** (Actions → Promote to prod, started by hand): prod takes a commit that is on `main` with a green
   CI run, and only with its release when that is `dev-approved`, by the digest its record names; once prod is healthy
   it becomes `promoted`. Prod never builds. The prod website is built from the same commit afterwards.
   The states, the allowed moves and the registry tags live in `.github/scripts/release.py`; the promotion's checks in
   `.github/scripts/promote.py`. Every record is signed with `RELEASE_SIGNING_KEY`, a secret of both the `oracle-dev`
   and `oracle-prod` environments (the same value in each). GitHub gives it only to jobs running on `main`, so a record
   written by hand, or by a workflow on another branch, is refused before prod deploys. Without it every deploy stops
   at its first release step. One-time setup, never printed:
   `KEY=$(openssl rand -hex 32); for e in oracle-dev oracle-prod; do printf %s "$KEY" | gh secret set RELEASE_SIGNING_KEY --env $e; done; unset KEY`
4. **Every deploy** counts only once the public address reports its commit and `/ready`
   is 200. If not, `deploy.sh` puts the previous image back and the run fails.
   An older commit never overwrites a newer one.

Manual run (emergencies only): Actions → Deploy backend to Oracle → Run workflow.
Rolling back by hand: `deploy.sh <env> <older image>` on the VM.

## Free-tier rules (Oracle Always Free)
- Never upgrade the account to Pay As You Go: that is what keeps it unbillable.
- A1 total stays at 2 OCPU / 12 GB. Block storage (boot + volumes) stays at or
  below about 190 GB of the 200 GB limit (now 60 + 120 = 180 GB).
- Oracle may reclaim an instance that is idle for 7 days (CPU p95, network and
  memory all under 20%). Real use keeps memory above that; watch it in monitoring.

## One-time setup on the VM (already done unless noted)
1. Docker, firewall (80/443 open in the security list and in iptables, saved
   with `netfilter-persistent`), swap, the LVM volumes in `/etc/fstab` (`nofail`),
   and `/srv/citely-<env>/{app-data,qdrant,backups,redis-state}` (`redis-state`: added Nov 2026 for shared rate limits). `app-data` must be owned by
   **uid 1000**, the image's appuser (`sudo chown -R 1000:1000 .../app-data`). On this
   VM uid 1000 is Oracle's `opc` account and `ubuntu` is 1001, so a folder owned by
   `ubuntu` is not writable by the app; `deploy.sh` refuses to start in that case.
2. **Config folders** (owned by the runner user, which runs `deploy.sh`):
   ```
   sudo mkdir -p /opt/citely/env/dev /opt/citely/env/prod /opt/citely/caddy
   sudo chown -R github-runner:github-runner /opt/citely
   ```
3. **`app.env` per environment**: the Azure Container App's settings and secrets,
   minus what no longer applies (`QDRANT_URL`/`QDRANT_API_KEY` for Qdrant Cloud,
   `REDIS_URL`, `SHARED_API_KEY`). Owned by `github-runner`, mode 600. Never commit it.
4. **Runners, one per environment**: `github-runner` (label `citely-oracle`, deploys dev, owns
   `/opt/citely/env/dev`) and `github-runner-prod` (label `citely-oracle-prod`, deploys prod, owns
   `/opt/citely/env/prod`). Each is a user in the `docker` group with no sudo, with its own GitHub Actions
   runner for linux-arm64 installed as a service. Step by step, and what the split does and does not
   protect: [docs/VM-RUNNER-SPLIT.md](../../docs/VM-RUNNER-SPLIT.md). The registration token comes from
   **Settings → Actions → Runners → New self-hosted runner**. Builds never run here, only deploys.
   Each `app.env` must also contain `SECRETS_FOR=<env>` (the deploy and the API check it).

## Moving an environment's data from Azure
1. Deploy the environment once (empty data), so its containers exist.
2. Copy `rag.db` and `documents/` from its Azure Files share into
   `/srv/citely-<env>/app-data/` (while nothing writes to the Azure copy), then
   restart the API: `docker compose -p citely-<env> -f compose.app.yml restart api`.
   A manual compose command needs the variables deploy.sh sets, including the edge network's
   range (the API trusts X-Forwarded-For only from it):
   `export EDGE_NETWORK=citely-edge-<env> EDGE_SUBNET=$(docker network inspect citely-edge-<env> -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}')`.
3. Copy the vectors: run `migrate_qdrant.py` in the API container with the
   Qdrant Cloud URL and key and the collection name (see the script's docstring).
   It exits non-zero unless both sides hold the same number of points.

## Cloudflare in front of the API

Browser -> Cloudflare -> Caddy -> API. The Caddy side is built and tested (`cloudflare-ips.txt`, `CF=` in `deploy.sh`,
`site-block.sh`); it stays off (`CF=off`) until the DNS move is done. Steps, record list and rollback:
[docs/CLOUDFLARE-FRONT.md](../../docs/CLOUDFLARE-FRONT.md).
