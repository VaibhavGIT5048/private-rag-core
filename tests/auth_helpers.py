"""A signed session token for tests that stand in their own user (dependency_overrides).

Upload routes check the caller's token before their body is read
(APP/ops/request_guard.py), ahead of FastAPI's dependencies, so a test client
must send one, as every real browser does."""

import os
from unittest.mock import patch

from APP import auth


def signed_in_headers(test, user_id: str, token_version: int = 0) -> dict:
    if not os.getenv("JWT_SECRET_KEY"):
        p = patch.dict(os.environ, {"JWT_SECRET_KEY": "test-only-secret-key-not-for-production"})
        p.start()
        test.addCleanup(p.stop)
    return {"Authorization": "Bearer " + auth.create_access_token(user_id, token_version)}
