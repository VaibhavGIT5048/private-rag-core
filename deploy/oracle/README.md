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

Files here:
- `compose.app.yml`: one environment (API + Qdrant). The API port is never published.
- `compose.edge.yml`, `Caddyfile`: the shared Caddy (HTTPS for every host).
- `settings/<env>.env`: what every deploy sets (no secrets).
- `deploy.sh`: checks, pull, start, Caddy site, public health check.
- `migrate_qdrant.py`: copies a collection from Qdrant Cloud, same ids.

Deploys: **Actions → Deploy backend to Oracle → Run workflow** (`dev` or `prod`).
The arm64 image is built on GitHub's arm64 runner; the deploy itself runs on the
self-hosted runner on the VM. Roll back by running `deploy.sh <env> <older image>`
on the VM, or the workflow from an older commit.

## Free-tier rules (Oracle Always Free)
- Never upgrade the account to Pay As You Go: that is what keeps it unbillable.
- A1 total stays at 2 OCPU / 12 GB. Block storage (boot + volumes) stays at or
  below about 190 GB of the 200 GB limit (now 60 + 120 = 180 GB).
- Oracle may reclaim an instance that is idle for 7 days (CPU p95, network and
  memory all under 20%). Real use keeps memory above that; watch it in monitoring.

## One-time setup on the VM (already done unless noted)
1. Docker, firewall (80/443 open in the security list and in iptables, saved
   with `netfilter-persistent`), swap, the LVM volumes in `/etc/fstab` (`nofail`),
   and `/srv/citely-<env>/{app-data,qdrant,backups}`. `app-data` must be owned by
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
4. **Runner**: a user `github-runner` in the `docker` group (no sudo), the GitHub
   Actions runner for linux-arm64 installed in its home, registered to this
   repository with the label `citely-oracle`, and installed as a service
   (`sudo ./svc.sh install github-runner && sudo ./svc.sh start`).
   The registration token comes from **Settings → Actions → Runners → New
   self-hosted runner**. Builds never run here, only deploys.

## Moving an environment's data from Azure
1. Deploy the environment once (empty data), so its containers exist.
2. Copy `rag.db` and `documents/` from its Azure Files share into
   `/srv/citely-<env>/app-data/` (while nothing writes to the Azure copy), then
   restart the API: `docker compose -p citely-<env> -f compose.app.yml restart api`.
3. Copy the vectors: run `migrate_qdrant.py` in the API container with the
   Qdrant Cloud URL and key and the collection name (see the script's docstring).
   It exits non-zero unless both sides hold the same number of points.
