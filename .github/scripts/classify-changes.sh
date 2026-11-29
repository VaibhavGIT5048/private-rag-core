#!/usr/bin/env bash
# Reads changed paths (one per line on stdin) and prints which checks they
# need, as GitHub output lines:
#   backend=true|false   unit tests: APP/, tests/, prompts/, requirements-api.txt, and the
#                        frontend's tests/fixtures/ and deploy/oracle/ (the backend tests read them)
#   frontend=true|false  typecheck, build and browser tests: Citely-Modernist-Next-Final/
#   image=true|false     what goes into the API image: APP/, prompts/, docker/,
#                        requirements-api.txt, .dockerignore
#   deploy=true|false    what the Oracle VM runs: the image's files, deploy/oracle/ and its
#                        workflow. A merge to main with deploy=true ships to dev (prod: a promotion, promote.yml).
# Documentation and tooling nothing builds from need none of them. Anything
# not recognised needs all of them, so a new kind of file can never skip a check.
set -euo pipefail
backend=false; frontend=false; image=false; deploy=false
while IFS= read -r f; do
  [ -z "$f" ] && continue
  if [[ "$f" != */* && "$f" == *.md ]]; then continue; fi    # root markdown (README.md, ...)
  case "$f" in
    docs/*|PROJECT_DOCUMENTATION.txt|citely-content-handoff/*) ;;   # documentation and content drafts
    scripts/*) ;;                                         # helper scripts
    security/*) ;;                                        # accepted audit findings (the audit job always runs)
    .env.example|.env.docker|docker-compose.yml) ;;   # local development only
    .github/dependabot.yml|.github/ISSUE_TEMPLATE/*|.github/pull_request_template.md|.gitleaks.toml) ;;
    .github/workflows/ghcr-cleanup.yml|.github/workflows/secret-scan.yml) ;;   # scheduled housekeeping
    # CI configuration can affect any check, but does not change what the VM runs.
    .github/workflows/ci.yml|.github/scripts/classify-changes.sh) backend=true; frontend=true; image=true ;;
    .github/scripts/backend-tests.py|.github/scripts/backend-test-seconds.json) backend=true ;;
    APP/*|prompts/*|requirements-api.txt) backend=true; image=true; deploy=true ;;
    tests/*) backend=true ;;
    docker/*|.dockerignore) image=true; deploy=true ;;
    # The backend tests read the frontend's fixtures, so a fixture change needs both.
    Citely-Modernist-Next-Final/tests/fixtures/*) backend=true; frontend=true ;;
    Citely-Modernist-Next-Final/*|.github/workflows/deploy-frontend.yml) frontend=true ;;
    # The frontend's unit tests read this workflow (viewer switches per environment).
    .github/workflows/deploy-backend.yml) image=true; frontend=true ;;
    # The Oracle VM's deploy files: tests/test_oracle_deploy.py reads them; nothing builds from them.
    deploy/oracle/*) backend=true; deploy=true ;;
    .github/workflows/deploy-oracle.yml) image=true; deploy=true ;;
    *) backend=true; frontend=true; image=true; deploy=true      # incl. ci.yml and these scripts
       echo "unrecognised path, running every check: $f" >&2 ;;
  esac
done
echo "backend=$backend"
echo "frontend=$frontend"
echo "image=$image"
echo "deploy=$deploy"
