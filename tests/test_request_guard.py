"""Request size caps, the real visitor address, and a rate limit on every route.

- No route capped its body: FastAPI parses JSON (and spools a multipart upload to
  disk) before auth, validation or any rate limit run, so one request could
  hold the single worker's memory or fill the disk.
- An upload was written to disk before the caller was even known.
- The visitor address came from a header parsed by hand, trusted from whoever
  connected.
- Only 14 routes had a rate limit; everything else (the workspace, the admin
  console, 404 probing) had none. slowapi's own default-limit middleware cannot
  fix that here: it finds no handler behind an included router, so every admin
  route would count as exempt.
"""

import asyncio
import ipaddress
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import APP.main as main_module
from APP.accounts import access_control as ac
from APP.ops import request_guard
from tests.test_review_signin import ADMIN, STRONG, Base

MB = 1024 * 1024


class BodyCapTest(Base):
    def test_an_oversize_declared_body_is_refused_before_it_is_read(self):
        with patch.object(main_module.auth, "verify_password") as checked:
            r = self.client.post("/auth/login", content=b"x" * (MB + 1), headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 413)
        checked.assert_not_called()

    def test_an_oversize_streamed_body_without_a_length_is_refused(self):
        def chunks():                                   # chunked transfer: no Content-Length to check
            for _ in range(5):
                yield b" " * (MB // 2)
        r = self.client.post("/auth/login", content=chunks(), headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 413)

    def test_workspace_state_up_to_its_own_limit_still_saves(self):
        user = self.member()
        value = "x" * (main_module.MAX_STATE_BYTES - 100)
        r = self.client.put("/state/big", json={"value": value}, headers=self.headers(user))
        self.assertNotEqual(r.status_code, 413)
        too_big = "x" * (main_module.MAX_STATE_BYTES + 200_000)
        self.assertEqual(self.client.put("/state/big", json={"value": too_big}, headers=self.headers(user)).status_code, 413)

    def test_an_upload_may_be_larger_than_the_default_cap(self):
        user = self.member()
        with patch("APP.rag.service.RAGService.ingest", side_effect=RuntimeError("not under test")):
            r = self.client.post("/ingest/async", files={"file": ("a.txt", b"a" * (2 * MB), "text/plain")}, headers=self.headers(user))
        self.assertEqual(r.status_code, 202)

    def test_a_413_still_carries_cors_headers(self):
        r = self.client.post("/auth/login", content=b"x" * (MB + 1),
                             headers={"Content-Type": "application/json", "Origin": "http://localhost:3000"})
        self.assertEqual(r.status_code, 413)
        self.assertIn("access-control-allow-origin", r.headers)


class UploadNeedsTheCallerFirstTest(Base):
    def test_an_anonymous_upload_is_refused_before_anything_is_read_or_written(self):
        with patch("tempfile.SpooledTemporaryFile") as spooled, patch("tempfile.NamedTemporaryFile") as named:
            r = self.client.post("/ingest/async", files={"file": ("a.pdf", b"%PDF" + b"0" * (20 * MB), "application/pdf")})
        self.assertEqual(r.status_code, 401)
        spooled.assert_not_called()
        named.assert_not_called()

    def test_a_forged_or_expired_token_counts_as_anonymous(self):
        for token in ("not-a-token", "Bearer abc.def.ghi"):
            with self.subTest(token):
                r = self.client.post("/ingest/async", files={"file": ("a.txt", b"a", "text/plain")}, headers={"Authorization": token})
                self.assertEqual(r.status_code, 401)

    def test_the_admin_sample_upload_needs_a_signed_in_caller_too(self):
        r = self.client.post("/admin/samples", files={"file": ("a.pdf", b"%PDF" + b"0" * MB, "application/pdf")})
        self.assertEqual(r.status_code, 401)


class BodyCapMiddlewareTest(unittest.TestCase):
    """The middleware on its own: it stops reading the moment the cap is passed."""

    def _run(self, chunks, headers=(), path="/x"):
        reads = []
        sent = []

        async def app(scope, receive, send):
            while True:
                message = await receive()
                if not message.get("more_body"):
                    break
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        async def receive():
            body = chunks[len(reads)] if len(reads) < len(chunks) else b""
            reads.append(body)
            return {"type": "http.request", "body": body, "more_body": len(reads) < len(chunks)}

        async def send(message):
            sent.append(message)

        guard = request_guard.BodyLimit(app, caps=lambda method, path: 10, needs_caller=lambda path: False, caller_ok=lambda scope: True)
        scope = {"type": "http", "method": "POST", "path": path, "headers": list(headers)}
        asyncio.run(guard(scope, receive, send))
        return sent[0]["status"], len(reads)

    def test_stops_reading_at_the_first_chunk_over_the_cap(self):
        status, reads = self._run([b"123456", b"789012", b"never", b"never"])
        self.assertEqual((status, reads), (413, 2))

    def test_a_declared_length_over_the_cap_reads_nothing(self):
        status, reads = self._run([b"x" * 50], headers=[(b"content-length", b"50")])
        self.assertEqual((status, reads), (413, 0))

    def test_a_malformed_length_is_refused(self):
        status, reads = self._run([b"x"], headers=[(b"content-length", b"1e9")])
        self.assertEqual((status, reads), (400, 0))

    def test_a_body_within_the_cap_passes_through(self):
        status, _ = self._run([b"12345", b"678"])
        self.assertEqual(status, 200)


class EveryRouteIsLimitedTest(Base):
    def setUp(self):
        super().setUp()
        p = patch.object(main_module, "DEFAULT_RATE_LIMIT", "5/minute")
        p.start()
        self.addCleanup(p.stop)

    def _until_limited(self, call, tries=8):
        return [call().status_code for _ in range(tries)]

    def test_a_workspace_route_without_its_own_limit_is_limited(self):
        headers = self.headers(self.member())
        self.assertIn(429, self._until_limited(lambda: self.client.get("/documents", headers=headers)))

    def test_admin_routes_are_limited(self):
        headers = self.headers(self.member(ADMIN))
        self.assertIn(429, self._until_limited(lambda: self.client.get("/admin/overview", headers=headers)))

    def test_unknown_paths_are_limited(self):
        self.assertIn(429, self._until_limited(lambda: self.client.get("/no/such/route")))

    def test_health_checks_are_never_limited(self):
        for path in ("/health", "/ready"):
            with self.subTest(path):
                self.assertNotIn(429, self._until_limited(lambda: self.client.get(path), tries=12))

    def test_each_caller_has_their_own_allowance(self):
        first, second = self.headers(self.member("one@example.org")), self.headers(self.member("two@example.org"))
        self._until_limited(lambda: self.client.get("/documents", headers=first))
        self.assertEqual(self.client.get("/documents", headers=second).status_code, 200)

    def test_the_only_exempt_paths_are_the_health_checks(self):
        self.assertEqual(request_guard.UNLIMITED_PATHS, frozenset({"/health", "/ready"}))


class SharedBucketsTest(Base):
    def test_query_and_stream_share_one_allowance(self):
        headers = self.headers(self.member())
        body = {"question": "What is this?", "document_id": "00000000-0000-4000-8000-000000000000"}
        with patch.object(main_module, "QUERY_RATE_LIMIT", "2/hour"):
            codes = [self.client.post("/query", json=body, headers=headers).status_code,
                     self.client.post("/query/stream", json=body, headers=headers).status_code,
                     self.client.post("/query", json=body, headers=headers).status_code]
        self.assertNotEqual(codes[1], 429)
        self.assertEqual(codes[2], 429)


class VisitorAddressTest(unittest.TestCase):
    """uvicorn sets the client from X-Forwarded-For only when the connection comes from a
    trusted proxy (FORWARDED_ALLOW_IPS, the Caddy network). The app reads only the result."""

    EDGE = "172.18.0.0/16"

    def _client_seen(self, peer, forwarded):
        seen = {}

        async def app(scope, receive, send):
            seen["ip"] = ac.client_ip(SimpleNamespace(client=SimpleNamespace(host=scope["client"][0]), headers={}))

        scope = {"type": "http", "client": (peer, 5000), "headers": [(b"x-forwarded-for", forwarded.encode())]}
        asyncio.run(ProxyHeadersMiddleware(app, trusted_hosts=self.EDGE)(scope, None, None))
        return seen["ip"]

    def test_through_caddy_the_visitor_is_the_forwarded_address(self):
        self.assertEqual(self._client_seen("172.18.0.2", "203.0.113.7"), "203.0.113.7")

    def test_a_direct_caller_cannot_choose_its_address(self):
        self.assertEqual(self._client_seen("198.51.100.9", "6.6.6.6"), "198.51.100.9")

    def test_the_app_ignores_a_forwarded_header_it_is_handed(self):
        request = SimpleNamespace(headers={"x-forwarded-for": "6.6.6.6"}, client=SimpleNamespace(host="203.0.113.7"))
        self.assertEqual(ac.client_ip(request), "203.0.113.7")

    def test_ipv6_visitors_share_one_key_per_64_block(self):
        a = ac.client_ip(SimpleNamespace(headers={}, client=SimpleNamespace(host="2001:db8:1:2:aaaa::1")))
        b = ac.client_ip(SimpleNamespace(headers={}, client=SimpleNamespace(host="2001:db8:1:2:bbbb::9")))
        c = ac.client_ip(SimpleNamespace(headers={}, client=SimpleNamespace(host="2001:db8:1:3::1")))
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(ipaddress.ip_network(a), ipaddress.ip_network("2001:db8:1:2::/64"))

    def test_no_client_is_unknown(self):
        self.assertEqual(ac.client_ip(SimpleNamespace(headers={}, client=None)), "unknown")


if __name__ == "__main__":
    unittest.main()
