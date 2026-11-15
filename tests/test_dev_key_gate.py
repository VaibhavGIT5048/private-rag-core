"""The dev API checks X-Dev-Key itself, as a second layer behind Caddy's lock, so the lock does not
depend on Caddy and the API reading a path the same way."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import APP.main as main_module

KEY = "k3Y9" + "aB" * 14


class DevKeyGateTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main_module.app, raise_server_exceptions=False)
        patcher = patch.dict(os.environ, {"DEV_API_KEY": KEY})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_request_without_the_key_is_refused_before_any_route(self):
        for method, path in [("get", "/me"), ("post", "/auth/login"), ("get", "/admin/users"), ("get", "/nothing-here")]:
            self.assertEqual(getattr(self.client, method)(path).status_code, 403, path)

    def test_a_wrong_key_is_refused(self):
        self.assertEqual(self.client.get("/me", headers={"X-Dev-Key": KEY[:-1] + "z"}).status_code, 403)

    def test_the_right_key_reaches_the_route(self):
        self.assertEqual(self.client.get("/me", headers={"X-Dev-Key": KEY}).status_code, 401)   # the route's own answer

    def test_a_locked_answer_says_so_in_a_header_a_browser_page_can_read(self):
        r = self.client.get("/me", headers={"Origin": "https://dev.citelyapp.tech"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.headers.get("x-citely-lock"), "dev")
        self.assertIn("x-citely-lock", r.headers.get("access-control-expose-headers", "").lower())
        self.assertIn("not unlocked", r.json()["detail"])
        ok = self.client.get("/health", headers={"Origin": "https://dev.citelyapp.tech"})
        self.assertIsNone(ok.headers.get("x-citely-lock"))                # an open path never claims to be locked

    def test_only_the_exact_health_and_ready_paths_stay_open(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertIn(self.client.get("/ready").status_code, (200, 503))
        for path in ["/health/", "//health", "/HEALTH", "/ready/x"]:
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_a_path_with_dot_segments_is_not_the_health_check(self):
        # httpx collapses dots itself, so this one goes straight to the ASGI app as a server would see it.
        import asyncio
        from APP.ops.request_guard import DevKeyGate
        sent = []

        async def inner(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})

        async def send(message):
            sent.append(message)

        for path in ["/x/../health", "/health/../me", "/ready/./x"]:
            sent.clear()
            asyncio.run(DevKeyGate(inner, key=lambda: KEY)({"type": "http", "method": "GET", "path": path, "headers": []}, None, send))
            self.assertEqual(sent[0]["status"], 403, path)

    def test_a_websocket_without_the_key_is_refused_so_a_future_one_cannot_skip_the_lock(self):
        import asyncio
        from APP.ops.request_guard import DevKeyGate
        sent, reached = [], []

        async def inner(scope, receive, send):
            reached.append(scope["type"])

        async def send(message):
            sent.append(message)

        gate = DevKeyGate(inner, key=lambda: KEY)
        asyncio.run(gate({"type": "websocket", "path": "/live", "headers": []}, None, send))
        self.assertEqual(reached, [])
        self.assertEqual(sent[0]["type"], "websocket.close")
        asyncio.run(gate({"type": "websocket", "path": "/live", "headers": [(b"x-dev-key", KEY.encode())]}, None, send))
        self.assertEqual(reached, ["websocket"])                      # with the key it goes through
        asyncio.run(gate({"type": "lifespan"}, None, send))
        self.assertEqual(reached, ["websocket", "lifespan"])          # the server's own start-up and shutdown are never gated

    def test_a_browser_preflight_is_not_refused(self):
        r = self.client.options("/me", headers={"Origin": "https://dev.citelyapp.tech", "Access-Control-Request-Method": "GET"})
        self.assertNotEqual(r.status_code, 403)

    def test_a_refusal_is_readable_by_the_browser(self):
        r = self.client.get("/me", headers={"Origin": "http://localhost:3000"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.headers.get("access-control-allow-origin"), "http://localhost:3000")

    def test_without_a_configured_key_nothing_changes(self):
        with patch.dict(os.environ, {"DEV_API_KEY": ""}):
            self.assertEqual(self.client.get("/me").status_code, 401)


if __name__ == "__main__":
    unittest.main()
