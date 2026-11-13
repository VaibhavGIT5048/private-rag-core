# Cloudflare in front of the API

```
browser -> Cloudflare -> Caddy (on the Oracle VM) -> API container
```

Only the two API names are proxied: `api.citelyapp.tech` (prod) and `dev-api.citelyapp.tech` (dev).
The sites stay as they are: `citelyapp.tech` and `www` on GitHub Pages, `dev`, `admin` and `hack` on Cloudflare Pages.

What the code already does (`deploy/oracle/`, tested in `tests/test_cloudflare_edge.py`, including a real Caddy):

- Caddy believes `CF-Connecting-IP` only from Cloudflare's published ranges (`cloudflare-ips.txt`). Anyone else's header is ignored.
- Always (any host, switch on or off): Caddy hands the API ONE address in `X-Forwarded-For`: the connection's own, or the one
  Cloudflare reports when the connection comes from Cloudflare. A list a visitor could extend never reaches the API, and a host that
  is already proxied but not yet switched on does not put every visitor on one rate-limit key. The API trusts that header only from
  its own Caddy network and rate-limits per address (IPv6 per /64).
- Per environment, `CF=off` in `deploy.sh` (the default) refuses nothing. `CF=on` also makes Caddy refuse every connection that did not
  come through Cloudflare.
- `cloudflare-ips.txt` is parsed as real networks before it reaches Caddy. A bad line stops the deploy at the start, before anything
  changes.

What only you can do is below. **Do dev first, then prod. Never switch `CF=on` before the DNS step is working: that takes the API offline.**

## Order for this VM (decided 9 November 2026): dev first, firewall last

Dev and prod share ONE VM and one address (`89.168.111.203`), so the firewall step (section 4) affects both. Because of that:

1. **Move the zone** to Cloudflare (section 2). Proxy **only `dev-api`**. Leave **`api` as DNS only** (grey cloud) for now.
2. **Dev `CF=on`** (section 3): Caddy then refuses any dev-api connection that did not come through Cloudflare. Dev is switched on in `deploy.sh`.
3. **Do NOT restrict ports 80/443 yet.** Prod's `api` record is still DNS only, so a firewall limited to Cloudflare's ranges would take prod's API offline.
4. After the prod promotion (its website then carries the policy text that names Cloudflare), proxy `api`, set prod `CF=on`, and only then lock the firewall.

**Status, 10 November 2026:** the zone is on Cloudflare; `dev-api` and `api` are both proxied; `CF=on` for dev (#172, #173) and prod. The firewall step (section 4) is the one left.

## 0. Before anything

- **Privacy:** once proxied, Cloudflare decrypts every API request: questions, answers, sign-in details and uploaded document bytes pass
  through it. Add Cloudflare as a processor of API traffic to `docs/DATA-FLOWS.md` and the privacy policy (bump `PRIVACY_POLICY_VERSION`
  if its text changes) BEFORE prod is proxied. Dev can go first.
- **DMARC:** the live record is `_dmarc  TXT  "v=DMARC1; p=none; adkim=r; aspf=r"`. Our notes say it was set to `quarantine` on 2026-10-11
  and should move to `reject` around 2026-10-25. It is `none` today, so that change was not applied or was reverted. Check the registrar
  panel, and fix it during this move, since the records are being copied anyway.
- Write down who can log in to the registrar (orderbox) and to Cloudflare.

## 1. Records to copy (what is public today, 2026-11-04)

`dig` cannot list a zone. This is everything visible for the known names. **Also open the registrar's DNS panel and copy anything not here.**

| Name | Type | Value | In Cloudflare |
|---|---|---|---|
| `citelyapp.tech` | A | 185.199.108.153, 185.199.109.153, 185.199.110.153, 185.199.111.153 | **DNS only** (grey) |
| `www` | CNAME | `vaibhavgit5048.github.io.` | **DNS only** |
| `dev` | CNAME | `citely-dev.pages.dev.` | check first: see the note under the table |
| `admin` | CNAME | `citely-admin.pages.dev.` | check first: see the note under the table |
| `hack` | CNAME | `citely-hack.pages.dev.` | DNS only (hack env: keep as is) |
| `api` | A | 89.168.111.203 | **Proxied** (orange) |
| `dev-api` | A | 89.168.111.203 | **Proxied** |
| `citelyapp.tech` | TXT | `v=spf1 include:spf.protection.outlook.com -all` | DNS only |
| `citelyapp.tech` | TXT | `google-site-verification=B8s2XstXfXTaguamWWSMOr2K3u03uQ-LDVDXbX3n_Bk` | DNS only |
| `citelyapp.tech` | TXT | `ms-domain-verification=4a48f4e5-8b33-4242-bf1e-acdae369943a` | DNS only |
| `_dmarc` | TXT | `v=DMARC1; p=none; adkim=r; aspf=r` (see section 0) | DNS only |
| `selector1-azurecomm-prod-net._domainkey` | CNAME | `selector1-azurecomm-prod-net._domainkey.azurecomm.net.` | **DNS only** (email signing) |
| `selector2-azurecomm-prod-net._domainkey` | CNAME | `selector2-azurecomm-prod-net._domainkey.azurecomm.net.` | **DNS only** |

Note on `dev` and `admin`: once the zone is on Cloudflare, Pages custom domains normally expect those records to be proxied (they
are Cloudflare's own sites). Look at what Cloudflare shows under the Pages project's Custom domains and follow it. The dev site must
still ask for its password afterwards. Not checked here.

Not present today: AAAA, MX (no inbound email), CAA. A missed email record (SPF, DKIM) silently stops sign-in codes.
Cloudflare's import usually finds these, but check each row. New CNAMEs default to proxied: turn the DKIM, `www`, `dev`, `admin`
and `hack` ones to DNS only.

## 2. Move the zone

1. Cloudflare: Add a site `citelyapp.tech`, Free plan. Compare its imported records with the table. Set proxy status as in the table.
2. SSL/TLS: set mode **Full (strict)**. Turn on **Always Use HTTPS**. Minimum TLS 1.2.
3. At the registrar, replace the four `*.orderbox-dns.com` nameservers with the two Cloudflare gives you.
4. Wait until Cloudflare says Active. Then check, in this order:
   - `https://citelyapp.tech/` still serves (GitHub Pages) and its certificate is still valid.
   - `https://dev.citelyapp.tech/` asks for the dev password; `https://admin.citelyapp.tech/` loads.
   - Send a real sign-in code to an address you own. It must arrive and pass DMARC (check the message headers).
   - `curl -sI https://dev-api.citelyapp.tech/health` shows `server: cloudflare` and a `cf-ray` header, and `/health` still answers.
5. Caddy's certificate for the API names: Caddy keeps its Let's Encrypt certificate, which Cloudflare "Full (strict)" accepts.
   Renewal uses the HTTP challenge through Cloudflare, which normally works. This is not proven here: watch Caddy's log
   (`docker logs citely-edge-caddy-1`) at the first renewal, or install a Cloudflare Origin certificate if it fails.

## 3. Dev: switch it on

1. In `deploy/oracle/deploy.sh` change the `dev)` line to `CF=on`, commit, and let the dev deploy run.
2. From a machine that is not Cloudflare:
   - `curl -s -o /dev/null -w '%{http_code}\n' --resolve dev-api.citelyapp.tech:443:89.168.111.203 https://dev-api.citelyapp.tech/health` must print `403` (direct hit refused).
   - `https://dev-api.citelyapp.tech/health` through Cloudflare must print the normal JSON.
3. Test dev as usual (sign in, upload, questions). Then check the rate limits still see separate visitors: two networks must not share one limit
   (the API log lines carry a hashed address, never the address itself).
4. Only after this works, close the front door (section 4).

## 4. Close the VM's front door

In Oracle Cloud (VCN, security list or network security group of the VM):

- Ingress TCP 80 and 443: allow only the ranges in `deploy/oracle/cloudflare-ips.txt` (one rule per range, IPv4 and IPv6).
- Keep TCP 22 only from your own address(es). Do not remove it before you can reach the VM another way.
- The GitHub runner on the VM only connects outward, so it is not affected.

Without this step an attacker uses `89.168.111.203` directly. Caddy would still refuse them with `CF=on`, but the connection and TLS work would still reach the VM.

## 5. Prod

Same as section 3 with the `prod)` line and `api.citelyapp.tech`, after dev has run clean for a few days and the privacy text is updated.
Refresh `cloudflare-ips.txt` from https://www.cloudflare.com/ips when Cloudflare announces a change (rare), in its own commit.

## Rollback

In this order, or the API goes dark in between:
1. Remove the firewall restriction (ports 80/443 open to everyone again).
2. `CF=off` in `deploy.sh` and redeploy. (The deploy's health check runs from the VM through public DNS, so it needs the API to be reachable while the records are still proxied.)
3. Switch the two API records to DNS only. Allow for the record's TTL before direct traffic is the only path.

## Cloudflare settings that matter

- Cache: the API is never cached (JSON is not cached by default). Do not add a cache rule for the API names.
- Turn OFF Rocket Loader and Auto Minify (they rewrite pages; the API names have none).
- Streamed answers pass through Cloudflare as they arrive. Its request body limit on the free plan is 100 MB; our upload cap is 60 MB.
- Optional later: managed WAF rules and one free rate-limit rule per API name. Leave bot challenges off for the API: browsers call it with `fetch` and cannot solve a challenge.

## Limits of this design

- `CF=on` trusts a fixed list. If Cloudflare adds a range and `cloudflare-ips.txt` is not refreshed, those visitors get 403. Refresh it.
- Caddy accepts connections from ANY Cloudflare customer's proxy, not only yours. They get their own address, never a forged one, so this
  does not let anyone choose the address the limits use, but it does let a stranger aim traffic at the origin through Cloudflare. Closing that
  needs Authenticated Origin Pulls or an Origin certificate; not built.

## Not proven until you run it

Real Cloudflare traffic, the certificate renewal behind the proxy, the dev switch-on, and the firewall rules. The Caddy behaviour with a
Cloudflare-shaped peer is tested against a real Caddy, but the peer there is simulated.
