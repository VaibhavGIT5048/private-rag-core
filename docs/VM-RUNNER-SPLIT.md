# VM runner split: one runner user per environment (S3)

**Goal.** A dev deploy can never read prod's secrets, and a prod deploy never runs on the dev runner.

**Today.** One Linux user, `github-runner`, runs both deploys. It owns `/opt/citely/env/dev` and `/opt/citely/env/prod`, so any
dev deploy job can read prod's `app.env`, database passwords and certificates.

**After.** Two users and two runners:

| | dev | prod |
|---|---|---|
| Linux user | `github-runner` (exists) | `github-runner-prod` (new) |
| Runner label | `citely-oracle` | `citely-oracle-prod` (new) |
| Owns | `/opt/citely/env/dev` | `/opt/citely/env/prod` |
| Runs | deploys of `develop` | deploys of `main` |

The workflow (`deploy-oracle.yml`) and `deploy.sh` are already changed on the branch `security/leftovers`: the prod job asks for
the prod label, and `deploy.sh` stops with a clear message if the environment's config folder belongs to another user.

## What this does and does not protect (read this)

- It stops the accidents and the easy reads: a dev deploy cannot `cat` prod's files, a prod secret never lands in the dev
  runner's workspace, and a deploy on the wrong runner stops before it touches anything.
- It does **not** stop code that is allowed to run on the dev runner from reaching prod's files **through Docker**. Both users are in
  the `docker` group, and that group can mount any folder of the machine into a container (it is root in practice). The real
  gate is therefore *who can get code onto `develop`*. So do part 6 (GitHub rules) too.
- Full isolation needs a separate VM or rootless Docker per environment. Not needed now; revisit before inviting a team.

## Order matters (do not skip)

`deploy.sh` now requires the line `SECRETS_FOR=<env>` in each `app.env`, and the prod job runs on the new runner as soon as the
change reaches `main`. So: **parts 0 to 5 on the VM first, merge afterwards, and merge nothing to `main` in between.**
Dev can keep deploying through the whole VM work; only prod needs the freeze.

## 0. Prepare (changes nothing that runs)

On the VM, as your admin user (the one with sudo), e.g. `ubuntu`:

```bash
# See what exists (read only)
ls -ld /opt/citely /opt/citely/env /opt/citely/env/* /opt/citely/caddy
systemctl list-units 'actions.runner.*' --no-pager
id github-runner

# Safety copy of both config folders, readable by root only. Delete it at the end (part 7).
sudo install -d -m 700 /root/citely-split-backup
sudo tar czf /root/citely-split-backup/env-$(date +%F).tgz -C /opt/citely env
sudo chmod 600 /root/citely-split-backup/*

# Mark each file as its own environment's (deploy.sh and the API now check this)
sudo -u github-runner sh -c 'grep -q "^SECRETS_FOR=dev$"  /opt/citely/env/dev/app.env  || echo "SECRETS_FOR=dev"  >> /opt/citely/env/dev/app.env'
sudo -u github-runner sh -c 'grep -q "^SECRETS_FOR=prod$" /opt/citely/env/prod/app.env || echo "SECRETS_FOR=prod" >> /opt/citely/env/prod/app.env'
sudo grep -c '^SECRETS_FOR=' /opt/citely/env/dev/app.env /opt/citely/env/prod/app.env     # each shows :1

# Which secrets are the same in dev and prod? (names and verdicts only, never values)
```

The repository is private, so copy the one script over from your Mac instead of cloning (run this on the Mac, in the repo folder, then the second part on the VM):

```bash
# on your Mac
scp scripts/compare-env-secrets.sh <your-admin-user>@<vm-address>:/tmp/
# on the VM
sudo bash /tmp/compare-env-secrets.sh
rm /tmp/compare-env-secrets.sh
```

Every `SAME  SECRET` line must be replaced with a different dev key: see `docs/SECRET-INVENTORY.md`, part D.

## 1. Create the prod runner user

```bash
sudo adduser --disabled-password --gecos "" github-runner-prod
sudo usermod -aG docker github-runner-prod
sudo -l -U github-runner-prod          # must say "not allowed to run sudo"
id github-runner-prod                  # groups include docker, nothing else special
```

No password is set, so nobody can log in as this user; it is entered only with `sudo -iu`.

## 2. Register the prod runner

1. GitHub: repository **Settings, Actions, Runners, New self-hosted runner**. Choose **Linux** and **ARM64**.
   GitHub shows the exact download commands (current version) and a **token that is valid for one hour**. Do not paste the token anywhere
   except the command below, and do not save it.
2. On the VM:
   ```bash
   sudo -iu github-runner-prod
   mkdir actions-runner && cd actions-runner
   # paste the download and extract commands GitHub shows (curl ... ; tar xzf ...)
   ./config.sh --url https://github.com/VaibhavGIT5048/private-rag-core \
               --token <TOKEN-FROM-THE-PAGE> --name oracle-prod \
               --labels citely-oracle-prod --work _work --unattended
   exit
   ```
   The labels come out as `self-hosted, linux, ARM64, citely-oracle-prod`. It must **not** carry `citely-oracle`.
3. Install it as a service:
   ```bash
   cd /home/github-runner-prod/actions-runner
   sudo ./svc.sh install github-runner-prod
   sudo ./svc.sh start
   sudo ./svc.sh status               # "active (running)"
   ```
4. GitHub: Settings, Actions, Runners now lists **oracle-prod** (Idle) with the label `citely-oracle-prod`. Check that your existing runner
   shows `citely-oracle` and **not** the prod label.

## 3. A shared group for the one Caddy both deploys edit

Both deploys write the shared Caddy config in `/opt/citely/caddy`. Give both users a group on it, and nothing more:

```bash
sudo groupadd -f citely-edge
sudo usermod -aG citely-edge github-runner
sudo usermod -aG citely-edge github-runner-prod
sudo chgrp -R citely-edge /opt/citely/caddy
sudo chmod -R g+rwX /opt/citely/caddy
sudo find /opt/citely/caddy -type d -exec chmod g+s {} +
```

`dev.caddy` holds the dev key and is mode 600 (only its owner reads it); that does not change.
Restart both runner services afterwards so they pick up the new group:

```bash
sudo systemctl restart 'actions.runner.*'
```

## 4. Move prod's folder to the prod user (the actual split)

Containers keep running: their settings are read when they start, not continuously. **Do not merge to `main` until part 5 passes.**

```bash
sudo chown -R github-runner-prod:github-runner-prod /opt/citely/env/prod
sudo chmod 700 /opt/citely/env/prod
sudo chown -R github-runner:github-runner /opt/citely/env/dev
sudo chmod 700 /opt/citely/env/dev
sudo chown root:root /opt/citely/env && sudo chmod 755 /opt/citely/env
```

The data folders stay as they are (`/srv/citely-<env>/app-data` belongs to uid 1000, the app); the deploy only checks them.
Check that the prod user can still see what `deploy.sh` checks:

```bash
sudo -u github-runner-prod sh -c 'mountpoint -q /srv/citely-prod && test -d /srv/citely-prod/app-data && test -d /srv/citely-prod/qdrant && test -d /srv/citely-prod/redis-state && test -d /srv/citely-prod/postgres && echo data-ok'
```

## 5. Prove the split

```bash
# each user reads its own, and is refused the other's (all four must match)
sudo -u github-runner      test -r /opt/citely/env/dev/app.env  && echo "dev-runner reads dev: ok"
sudo -u github-runner-prod test -r /opt/citely/env/prod/app.env && echo "prod-runner reads prod: ok"
sudo -u github-runner      test -r /opt/citely/env/prod/app.env || echo "dev-runner refused prod: ok"
sudo -u github-runner-prod test -r /opt/citely/env/dev/app.env  || echo "prod-runner refused dev: ok"

# both can still deploy: Docker and the shared Caddy folder
sudo -u github-runner      docker ps >/dev/null && echo "dev-runner docker: ok"
sudo -u github-runner-prod docker ps >/dev/null && echo "prod-runner docker: ok"
sudo -u github-runner-prod sh -c 'touch /opt/citely/caddy/conf/.probe && rm /opt/citely/caddy/conf/.probe && echo "prod-runner caddy: ok"'
sudo -u github-runner      sh -c 'touch /opt/citely/caddy/conf/.probe && rm /opt/citely/caddy/conf/.probe && echo "dev-runner caddy: ok"'
```

Eight `ok` lines means the split holds. (Expect the Docker-mount route to still work for both: see "does not protect" above.)

## 6. GitHub rules (the real gate)

1. **Settings, Environments, `oracle-prod`:** *Required reviewers* = you (a prod deploy waits for your click), *Deployment branches* = `main` only.
2. **Environments, `oracle-dev`:** *Deployment branches* = `develop` only.
3. **Settings, Branches:** `main` and `develop` need a pull request, and force-push is blocked (check they already are).
4. **Environment secrets:** put `CLOUDFLARE_ANALYTICS_TOKEN` in `oracle-dev` and `oracle-prod` with **different** tokens, then delete the repository-level copy
   (`docs/SECRET-INVENTORY.md`, part B). The deploy jobs already name their environment, so no code change.
5. **Settings, Actions, General:** Fork pull request workflows: *Require approval for all outside collaborators*.

## 7. Then ship it

Tell me when parts 0 to 6 are done (or paste the eight `ok` lines). Then: I push `security/leftovers`, it goes through a pull request to `develop`
(dev deploys on the dev runner; check the run used `citely-oracle`), and after the dev checklist passes, `develop` goes to `main`
(the prod deploy waits for your approval and runs on `oracle-prod`). Afterwards delete the safety copy:
`sudo shred -u /root/citely-split-backup/*` and `sudo rmdir /root/citely-split-backup`.

## Check the VM's remote access while you are there

```bash
sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin|pubkeyauthentication|kbdinteractiveauthentication) '
# wanted: passwordauthentication no, permitrootlogin no (or prohibit-password), pubkeyauthentication yes
sudo cat /home/*/.ssh/authorized_keys | cut -d' ' -f1,3      # key type and comment only: every line should be a key you recognise
sudo ss -tlnp | grep -E ':22|:80|:443'
```

## If something goes wrong (rollback)

1. Prod deploy fails before changing anything with "belongs to ..., each environment deploys on its own runner": the folder and the runner do not match.
   Check part 4 and that the job ran on `oracle-prod`.
2. To undo the split completely:
   ```bash
   sudo chown -R github-runner:github-runner /opt/citely/env/prod
   cd /home/github-runner-prod/actions-runner && sudo ./svc.sh stop && sudo ./svc.sh uninstall
   ```
   Remove **oracle-prod** in GitHub (Settings, Actions, Runners), and revert the workflow change (`git revert` that commit). The backup in
   `/root/citely-split-backup` has the original files.
3. A prod deploy that does not come up healthy rolls itself back to the previous image (existing behaviour); this change does not alter that.
