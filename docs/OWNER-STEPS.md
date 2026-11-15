# Owner steps: everything only you can do, in order

Written 9 November 2026. Two environments only: dev and prod. Never paste a key, token or password into chat, a doc or a
screenshot. Each step says what to send back to me (only ever names, verdicts or `ok` lines).

**Order** (later steps rely on earlier ones):

1. Datadog (independent, can be done first or last)
2. VM runner split, `SECRETS_FOR` lines (`docs/VM-RUNNER-SPLIT.md`)
3. Separate keys for dev (compare script, then rotate)
4. GitHub rules
5. Small checks (DMARC, Mistral)
6. Cloudflare DNS and firewall (last, and dev before prod)

---

## 1. Datadog (setup from nothing)

You have claimed the free tier. Do these in order.

**1a. Site.** Your account is on the US5 site (`app.us5.datadoghq.com`, found by testing the key), so the repo is set to `us5.datadoghq.com` (the agent in
`compose.monitoring.yml`, and the alert script, which reads `DD_SITE` and defaults to it). Only counts and timings are sent, never personal data
(`tests/test_metrics.py` checks the packets), so no EU location is needed. If you ever want EU residency anyway, a new free account on
`app.datadoghq.eu` takes minutes: tell me and I switch the one setting back.

**1b. Make the two keys** (Datadog, bottom-left your name, **Organization Settings**):
- **API Keys, New Key**, name it `citely-vm`. This one goes on the VM only.
- **Application Keys, New Key**, name it `citely-alerts`, and if it asks for scopes give only **monitors_read** and **monitors_write**.
  This one stays on your Mac and is used once to create the alerts. Never put it on the VM.
Copy each value into a note you can delete afterwards. Do not paste them anywhere else.

**1c. Put the API key on the VM** (as your admin user; replace nothing in the first command):
```bash
sudo install -o github-runner -g github-runner -m 600 /dev/null /opt/citely/datadog.env
sudo -u github-runner nano /opt/citely/datadog.env       # one line:  DD_API_KEY=<paste the citely-vm key>   then save
sudo stat -c '%a %U' /opt/citely/datadog.env              # must print: 600 github-runner
```

**1d. Start the agent.** `monitoring.sh` sits in `deploy/oracle/` of the runner's checkout of this repo:
```bash
sudo -iu github-runner
cd ~/actions-runner/_work/*/*/deploy/oracle          # the path ends in the repo name twice; adjust if yours differs
./monitoring.sh up
docker ps --format '{{.Names}} {{.Status}}' | grep -E 'datadog|docker-proxy'     # both "Up ... (healthy)"
docker exec citely-monitoring-datadog-1 agent status 2>&1 | grep -E 'API Key|Site|Status' | head
exit
```
The status must say the API key is valid and the site is `us5.datadoghq.com`. If `monitoring.sh` is not in that folder yet (the branch
is not merged), copy `deploy/oracle/{monitoring.sh,compose.monitoring.yml}` from your Mac with `scp` into a temporary folder and run it there.

**1e. See data arrive** (takes a few minutes): Datadog, **Infrastructure, Host Map** shows the host `citely-oracle-vm`.
**Metrics, Explorer**, search `citely` after the apps are redeployed with the new image. (The apps send counts and timings only.)

**1f. Create the 11 alerts** from your Mac, in the repo folder (the script only creates or updates monitors named `[citely] ...`, never deletes):
```bash
python scripts/datadog_monitors.py --check                       # offline check of the file
DD_API_KEY=... DD_APP_KEY=... CITELY_ALERT_HANDLE=@your-email@example.org python scripts/datadog_monitors.py --apply
```
(Type the keys into the command yourself.) Then delete the application key note.

**Free tier caveat.** I do not know exactly what your plan allows: free plans have limits on hosts (we use one), how long metrics
are kept, and possibly on alerting. If `--apply` is refused with a plan or permission error, send me only the error line. Uptime alerts already
exist through UptimeRobot; we would then keep Datadog for graphs only.

**Send me:** the host name you see in Host Map, and whether `--apply` said created or refused.

---

## 2. VM runner split

Follow `docs/VM-RUNNER-SPLIT.md` parts 0 to 5 exactly (the guide has every command). Do **not** merge anything to `main` meanwhile.

**Send me:** the eight `ok` lines from part 5, and the output of `sudo scripts/compare-env-secrets.sh` from part 0 (it shows names and SAME or
DIFFERENT, never values).

---

## 3. Separate the keys (today's keys become dev; make new ones for prod)

Decision: the keys in use now stay as the **dev** keys. For each secret in the table, **create a new key for prod**, named `citely-prod`, and put it
in `/opt/citely/env/prod/app.env` (as the prod runner user once the split is done; before that, `sudo -u github-runner nano ...`). Prod keeps running
on the old keys until its next deploy, so do all the prod values first, then deploy prod once, check it, and run the compare script. Dev is never touched.

Exception worth considering: `JWT_SECRET_KEY`. A new prod secret signs every prod user out once. If you prefer not to, give **dev** the new one instead.

| Secret | How to get the new (prod) one |
|---|---|
| `JWT_SECRET_KEY` | **First.** `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. Dev users are signed out once; that is fine |
| Azure OpenAI | Best: a second Azure OpenAI or Foundry resource `citely-prod` with the same model deployment name, its own quota and budget alert. Minimum: the resource's **Key 2** for dev and **Key 1** for prod (then regenerating Key 2 revokes dev only) |
| Azure Document Intelligence | Same idea: Key 1 for prod, Key 2 for dev (or a second resource) |
| Azure Communication Services | **Accepted as shared for now** (docs/SECRET-INVENTORY.md, part F). To split later: the secondary connection string for one environment. The sender address stays `hello@citelyapp.tech` |
| Mistral | console.mistral.ai, **API keys, Create new key**, name `citely-prod` |
| Cloudflare Workers AI | Cloudflare dashboard, **My Profile, API Tokens, Create Token**, custom, permission **Account: Workers AI**, name `citely-prod` |
| TypeSafe | Their dashboard, a second key named `citely-prod` (ask them if keys cannot be named) |
| Turnstile (sign-up check) | Cloudflare, **Turnstile, Add widget** `citely-prod`, hostname `citelyapp.tech`. The secret goes in prod's `app.env`; the **site key** goes in a GitHub variable `PROD_TURNSTILE_SITE_KEY` (the prod build reads it, falling back to the shared one until it is set). Today's widget stays as dev's |
| GitHub sign-in | Prod and dev already have separate OAuth apps for the website (`PROD_GITHUB_CLIENT_ID`, `DEV_GITHUB_CLIENT_ID`). Check that the **secrets** in each `app.env` are different too; if prod's is the dev app's secret, make a new prod OAuth app `citely-prod` and update `PROD_GITHUB_CLIENT_ID` |
| Google sign-in | **Accepted as shared for now** (docs/SECRET-INVENTORY.md, part F). Nothing to do. To split later: a new OAuth client `citely-prod`, GitHub variable `PROD_GOOGLE_CLIENT_ID`, and a change to the admin console so it picks the client per environment |
| `CLOUDFLARE_ANALYTICS_TOKEN` (GitHub) | Two tokens (read analytics), stored as **environment secrets** in `oracle-dev` and `oracle-prod` (part 4), then delete the repository-level one |

**Send me:** the compare script's final table, which must show zero `SAME SECRET` lines.

---

## 4. GitHub rules (click by click)

Repository on github.com, **Settings**.

1. **Environments, New environment** (or open it if it exists), name `oracle-prod`:
   - **Required reviewers:** tick it, add yourself, Save. (A prod deploy now waits for your Approve click.)
   - **Deployment branches and tags:** *Selected branches and tags*, add `main`.
   - **Environment secrets:** add `CLOUDFLARE_ANALYTICS_TOKEN` (the prod token) and `UPTIMEROBOT_READONLY_KEY`.
2. **Environments, `oracle-dev`:** *Deployment branches*: `main` only (one branch since 2026-11-15; prod changes only by *Promote to prod*). **Environment secrets:** `CLOUDFLARE_ANALYTICS_TOKEN` (the dev token).
3. **Branches, Add branch ruleset** for `main`: require a pull request before merging, require status checks
   (Backend tests, Frontend typecheck + build, Docker image builds, Dependency audit, Detect changes), block force pushes, restrict deletions.
4. **Actions, General, Fork pull request workflows from outside collaborators:** *Require approval for all outside collaborators*.
5. **Secrets and variables, Actions:** delete the repository-level `CLOUDFLARE_ANALYTICS_TOKEN` and `UPTIMEROBOT_READONLY_KEY` once the
   environment copies exist. Add variables `DEV_GOOGLE_CLIENT_ID` and `DEV_TURNSTILE_SITE_KEY` when you have the dev values from step 3.
6. **Code security:** turn on *Dependabot alerts* and *Secret scanning with push protection*.

Make sure required checks exist before you require them (a check that has never run can block merges); add *Dependency audit* after it has run once on a pull request.

**Send me:** nothing secret; just "done" per item, or any option you could not find.

---

## 5. Small checks

**DMARC** (any terminal):
```bash
dig +short TXT _dmarc.citelyapp.tech
```
Wanted: `"v=DMARC1; p=quarantine; ..."`. If it still says `p=none`, change the `_dmarc` TXT record at the registrar (or in Cloudflare after the move)
to `v=DMARC1; p=quarantine; adkim=r; aspf=r`. Move to `p=reject` after two weeks with no failures in reports.

**Mistral location.** The privacy policy now says only that Mistral AI is a company based in France, which is certain. Open your Mistral
account's privacy or data-processing terms and note where document processing happens. If it is the EU, tell me and I add that sentence
(it needs the policy version bumped to 1.5 and users asked again). If it is not, tell me and I state where.

**Repository settings check (optional, weekly).** `python3 .github/scripts/check_repo_policy.py` compares branch protection and the deploy
environments with `.github/repo-policy.json` (see `docs/deployment.md`, Pipeline gates). Run it after any settings change. To have it run by
itself every week, create a fine-grained token for this repository with *Administration: read* only, store it as the secret `REPO_POLICY_TOKEN`,
and ask for the scheduled workflow; the built-in workflow token cannot read these settings.

---

## 6. Cloudflare DNS and the VM firewall (last)

Follow `docs/CLOUDFLARE-FRONT.md` sections 0 to 4, with these notes from today's review:

- The privacy policy text already says API traffic passes through Cloudflare, so prod can be proxied once it is on version 1.4.
- Do **dev first**, run it a few days, then prod. Never switch `CF=on` before the DNS step works.
- Oracle firewall (Oracle Cloud console): **Networking, Virtual cloud networks, your VCN, Security Lists** (or Network Security Groups), open the
  list used by the VM, **Add Ingress Rules**: TCP 80 and 443, source one rule per range in `deploy/oracle/cloudflare-ips.txt` (IPv4 and IPv6 ranges separately).
  Then **remove** the old rule that allowed 80 and 443 from `0.0.0.0/0` and `::/0`. Leave TCP 22 for your own address only, and test that you can still log in
  before closing the old rule.
- The VM's own firewall (iptables) is not the gate here; the security list is.
- Send me the output of the two checks in section 3 of the guide (the direct request must say `403`; the Cloudflare one must return the JSON).

---

## Where each piece is verified

| Step | Proof you can show me |
|---|---|
| Datadog | Host `citely-oracle-vm` in Host Map; `--apply` result |
| Runner split | Eight `ok` lines |
| Separate keys | Compare table with zero `SAME SECRET` |
| GitHub rules | "done" per item |
| DMARC | The `dig` output |
| Cloudflare | `403` direct, JSON through Cloudflare, `cf-ray` header present |
