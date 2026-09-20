# Repository cleanup audit — 2026-09-20

No cleanup deletions, branch removals, tag removals, resets, force pushes or history rewrites were performed by this investigation.

**Concurrent update:** Before the product-fix push, develop independently advanced to `df21a28`, which committed the 117 export deletions and the previously untracked `.next/trace`. The original checkout was then clean at that commit. The fix branch incorporated it with a normal merge; it was not reverted or rewritten. The table below records the earlier inventory and advisory risk assessment, not a claim that those files remain pending now. The committed trace is still a generated-artifact cleanup candidate; no further cleanup was performed.

## Baseline and user work

The original worktree is on local `develop` at `5ef1909`. At the inventory it had **117 unstaged tracked deletions** under `Citely-Modernist-Next updated/`, **zero staged changes**, and one untracked group, `Citely-Modernist-Next updated/.next/` (a generated `trace` file). These are 118 working-tree entries, not obsolete commits.

A read-only fetch updated remote references. `origin/develop` was `c9c4147`; `origin/main` was `01072e4`; their trees were identical. Local `develop` was two graph commits behind. Local `main` is `8eb7f17`, tracks `duo/main`, and is 62 commits ahead of that GitLab tracking branch. It does not track GitHub `origin/main`. GitLab/duo/vaibhav-rag remotes and the three Dependabot branches are separate relationships, not cleanup targets. No tags were present in the local inventory.

Product changes were made in isolated worktree `/private/tmp/citely-product-fixes`, branch `fix/citely-product-reliability`, based on `origin/develop`. The original pending deletions and untracked trace remain untouched. No pull, checkout or reset was performed over them.

## Current build and runtime ownership

- GitHub Pages builds BOTH production and dev from `Citely-Modernist-Next-Final/`, using `main` and `develop` respectively. Dev prefix is `/dev` on `citelyapp.tech`.
- CI installs the finalized lockfile and runs the finalized package's scripts. `studio-api.ts` builds into `public/studio-api.js`; `public/studio.html` loads it and `public/citely.js`. App imports resolve through `@/*` to this directory.
- `frontend/` remains a real Docker build dependency: `docker/Dockerfile.frontend` copies its package files and source; `docker-compose.yml` invokes that Dockerfile. Deleting it now breaks that build.
- Backend Docker copies `APP/` and `prompts/` explicitly; it does not build historical exports. `.dockerignore` excludes active generated dependency/build directories.
- The old export has a separate `.openai/hosting.json` pointing to its own `out/` and a historical project ID. That is a dynamic hosting convention; absence of imports does not prove nobody uses that preview.

## Deletion inventory and proposal

Git blob identities were compared with files outside the deleted group, in addition to inspecting scripts, imports, workflows, Docker paths, route/static references and integration documents.

| Path/group | Current purpose | Evidence/references | Proposed action | Risk | Verification required |
| --- | --- | --- | --- | --- | --- |
| `Citely-Modernist-Next-Final/` | Active source for CI and both Pages environments | Workflow working directories, package scripts, `@/*` imports, matching live studio JS hash | **KEEP** | High: deleting package.json/lockfile/Next config/tsconfig/source breaks builds and deployment | Current CI, static build and route checks |
| `APP/`, `prompts/`, tests and deployment workflows | Active API, safety boundaries, regression coverage and deployment | Explicit Docker COPY, API imports and Actions paths | **KEEP** | High: deleting these can break runtime or deployments | Backend tests, Docker build, deployment checks |
| `frontend/` | Previous web integration, still Docker/Compose frontend source | `docker/Dockerfile.frontend:7,10`; `docker-compose.yml:75–79` | **KEEP** pending separate build migration | High: deletion breaks Docker frontend even though Pages no longer uses it | Migrate Docker COPY/build roots first; build/run Compose and compare routes |
| `Citely-Modernist-Next updated/out/` — 56 deleted files | Historical compiled export | Old Next config/package export and `.openai/hosting.json`; hashed JS/HTML assets, 7 blobs also present elsewhere | **SAFE CLEANUP CANDIDATE**, not executed | Low for current Pages; medium for historical hosted preview | Confirm old hosting project retired; retain reference screenshots before accepting deletions |
| Old export `app/` — 11; `components/` — 6; `lib/` — 4 | Historical React source/adapter | No active workflow/Docker build root; 8/11 app blobs and 1/6 component blobs identical elsewhere; old adapter files differ | **NEEDS DECISION** | Medium: nonidentical design/adapter history may be useful; deletion prevents rebuilding old preview | Owner confirms archival value and retirement; compare source/reference parity |
| Old export `styles/` — 5 | Original visual design styles | 4 of 5 blobs identical elsewhere; final source is active | **NEEDS DECISION** | Medium: one unique stylesheet version | Diff unique style and archive intended reference |
| Old export `public/` — 9 | Historical static studio and brand/media assets | 7/9 blobs identical elsewhere, including video, poster, captions and favicon; old `citely.js` and `studio.html` differ | **NEEDS DECISION** | Medium for old preview, low for current assets | Confirm unique static shell is no longer needed; keep active copies |
| Old export `reference-modernist/` — 12 | HTML/CSS/JS visual references | 3/12 blobs identical elsewhere; dynamic preview/reference use is possible | **NEEDS DECISION** | Medium: unique design evidence | Archive/screenshot required references before removal |
| Old export root config/documents — 13 | Reproducibility and integration handoff | 5/13 blobs identical elsewhere; old `.gitignore`, README, validation, wiring, package.json, lockfile, tsconfig and Next config differ | **NEEDS DECISION** as one retired-package group | Medium: deleting package/config selectively makes the historical export unbuildable; removal of `.gitignore` exposes `.next/trace` as untracked | Confirm package retirement; retain unique requirements/migration details; never retain source while silently dropping its build config |
| Old export `.openai/hosting.json` — 1 | Old preview hosting configuration | Explicit `static.directory: out` and unique project ID | **NEEDS DECISION** | Medium: external hosting reference cannot be disproved by repository text search | Confirm whether that preview project is still used; separate approval for any external hosting change |
| Old export `.next/trace` — untracked | Local generated Next trace | Only remaining untracked file found; old `.gitignore` deletion exposes it | **SAFE CLEANUP CANDIDATE**, not executed | Low; useful only for local diagnostics | Confirm no active local Next process needs it; restore ignore rule or approve targeted deletion |
| Active `node_modules/`, `.next/`, `out/`, generated `studio-api.js`, test artifacts | Reproducible local build/test output | Package build and ignore rules; active Pages publishes generated `out/` | **SAFE CLEANUP CANDIDATE** for local caches only | Low after processes stop; deleting a published artifact or changing source exclusions is different | Rebuild from lockfile; preserve requested screenshots/reports |
| Integration docs, requirements and committed screenshots | Design and migration evidence | Referenced by README and reports; user expressly preserves approved design | **KEEP** | Medium: loss of review context | Review references before any later consolidation |
| Branches, tags and shared commits | Repository history and deployment reference points | `git branch -a -vv`, graph and tag inventory | **NEEDS DECISION** for any graph/remote cleanup | High; unrelated to 118 worktree entries | Explicit owner approval, reachability/PR/deployment review; no shared-history rewrite |

The tracked deletion groups total 117 files: 56 + 11 + 6 + 4 + 5 + 9 + 12 + 13 + 1. None were staged by this investigation. Historical files remain recoverable from existing commits; the separate `df21a28` update accepted their deletions while this work was in progress.
