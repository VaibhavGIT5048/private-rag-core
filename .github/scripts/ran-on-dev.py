#!/usr/bin/env python3
"""Is the image about to be deployed to prod the one that ran on dev?

    docker buildx imagetools inspect "$IMAGE:$TAG-devok" --raw | ran-on-dev.py <digest to deploy> <the -devok tag's own digest>

The dev deploy marks a tested image with `<tag>-devok`, made by `docker buildx imagetools create`: a manifest LIST that wraps the image,
so the marker's own digest is not the image's. The image ran on dev if the marker IS that digest or WRAPS it. Exit 0: yes.
Exit 1: the marker is something else. Anything unreadable stops the deploy too (non-zero), never lets it through."""
import json
import sys

if len(sys.argv) != 3:
    sys.exit("usage: ran-on-dev.py <digest to deploy> <digest of the -devok tag>")
deploy, outer = sys.argv[1], sys.argv[2]
try:
    marker = json.load(sys.stdin)
except ValueError:
    sys.exit("the -devok marker is not a readable manifest")
if deploy == outer:
    sys.exit(0)
wrapped = marker.get("manifests") if isinstance(marker, dict) else None
if isinstance(wrapped, list) and any(isinstance(m, dict) and m.get("digest") == deploy for m in wrapped):
    sys.exit(0)
sys.exit(1)
