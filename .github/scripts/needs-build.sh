#!/usr/bin/env bash
# Prints "true" if any changed path (one per line on stdin) can affect the
# backend tests, the frontend build or the Docker image; "false" if every
# change is documentation or tooling that none of them read.
#
# Kept deliberately narrow. Anything not listed here runs the full checks —
# including all of APP/, prompts/ (its .md files are runtime prompt
# templates), tests/, docker/, requirements-api.txt, .github/workflows/ and
# everything under Citely-Modernist-Next-Final/.
set -euo pipefail
needs=false
while IFS= read -r f; do
  [ -z "$f" ] && continue
  # Markdown at the repository root (README.md, TODO.md, ...).
  if [[ "$f" != */* && "$f" == *.md ]]; then continue; fi
  case "$f" in
    docs/*) ;;                                   # documentation and README assets
    PROJECT_DOCUMENTATION.txt) ;;
    citely-content-handoff/*) ;;                 # content drafts
    eval/*|scripts/*) ;;                         # offline evaluation and helper scripts (not in tests or the image)
    frontend/*|"Citely-Modernist-Next updated"/*|.streamlit/*) ;;   # legacy frontends, not built or deployed
    .env.example|.env.docker|docker-compose.yml|requirements.txt) ;; # local development only
    .github/dependabot.yml|.github/ISSUE_TEMPLATE/*|.github/pull_request_template.md) ;;
    *) needs=true; echo "full checks needed: $f" >&2 ;;
  esac
done
echo "$needs"
