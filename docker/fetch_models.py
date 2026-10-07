"""Downloads the reranker weights and tokenizer files baked into the API image.

Runs in its own build stage, and this file is the ONLY input to that stage's
cache key, so dependency bumps and code edits leave the layer untouched.
Without it, FlashRank would fetch its ranker into a container directory that
does not survive scale-to-zero, on the first question after every wake.

The same goes for tiktoken's encoding files: tiktoken.get_encoding() runs at
import (APP/rag/service.py, quality_gate.py) and otherwise downloads them
from openaipublic.blob.core.windows.net on every cold start. CI's offline
image check caught it.

Embeddings no longer need weights here: bge-m3 runs on Cloudflare Workers AI
(APP/providers/embedding.py).
"""

from __future__ import annotations

import os
import sys

TARGET = os.environ.get("MODEL_DIR", "/opt/models")


def main() -> int:
    flashrank_dir = os.path.join(TARGET, "flashrank")
    os.makedirs(flashrank_dir, exist_ok=True)
    from flashrank import Ranker

    print(f"↓ flashrank default ranker -> {flashrank_dir}", flush=True)
    Ranker(cache_dir=flashrank_dir)

    # TIKTOKEN_CACHE_DIR must be set before tiktoken is imported.
    tiktoken_dir = os.path.join(TARGET, "tiktoken")
    os.makedirs(tiktoken_dir, exist_ok=True)
    os.environ["TIKTOKEN_CACHE_DIR"] = tiktoken_dir
    import tiktoken

    for name in ("cl100k_base", "o200k_base"):
        print(f"↓ tiktoken {name} -> {tiktoken_dir}", flush=True)
        tiktoken.get_encoding(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
