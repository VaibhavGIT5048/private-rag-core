"""The first checks every request meets, before FastAPI reads or parses it.

Two ASGI middlewares (wired in APP/main.py, inside CORS so a refusal still
reaches the browser readably):

- DefaultLimit: one allowance per caller (the signed-in user, or a visitor's
  address) across every route, on top of the tighter named limits on auth and
  cost routes. Keyed by path, not by route, because slowapi's own default
  middleware finds no handler behind an included router (the admin console)
  and would treat all of it as exempt. Counted in the shared limits store.
- BodyLimit: a byte cap per route, checked on the declared length and again
  on the bytes actually streamed, so nothing over the cap is ever buffered,
  parsed or spooled to disk. Upload routes also need a signed-in caller before
  their body is read at all.

Caddy holds the same caps from outside (deploy/oracle/site-block.sh); these
are the exact ones.
"""

from __future__ import annotations

import hmac
import json
from typing import Awaitable, Callable

import structlog

from limits import parse_many

from APP.ops import metrics, throttle

logger = structlog.get_logger("rag_api.request_guard")

UNLIMITED_PATHS = frozenset({"/health", "/ready"})      # the deploy check, Docker and the uptime monitors

Scope = dict
Receive = Callable[[], Awaitable[dict]]
Send = Callable[[dict], Awaitable[None]]


async def _answer(send: Send, status: int, detail: str, headers: list[tuple[bytes, bytes]] = ()) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *headers]})
    await send({"type": "http.response.body", "body": body})


class DevKeyGate:
    """Dev only (DEV_API_KEY set): refuses a request without the secret X-Dev-Key header, whatever its
    path. A second layer behind Caddy's lock (deploy/oracle/site-block.sh), so the lock never depends on
    Caddy and this API reading a path alike. The exact /health and /ready are open. The organization
    socket authenticates its upgrade with a session-bound ticket."""

    def __init__(self, app, *, key: Callable[[], str]):
        self.app, self.key = app, key

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        secret = self.key()
        kind = scope["type"]
        if not secret or kind == "lifespan" or (kind == "http" and (scope["method"] == "OPTIONS" or scope["path"] in UNLIMITED_PATHS)):
            return await self.app(scope, receive, send)
        if (kind == "websocket" and scope["path"] == "/ws/orgs"
                and scope.get("raw_path", b"/ws/orgs") == b"/ws/orgs" and not scope.get("query_string")):
            return await self.app(scope, receive, send)
        given = dict(scope.get("headers") or []).get(b"x-dev-key", b"")
        if not hmac.compare_digest(given, secret.encode()):
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await _answer(send, 403, "This browser is not unlocked for the dev environment.",
                                 [(b"x-citely-lock", b"dev")])     # the same marker as Caddy's lock, readable by the page
        await self.app(scope, receive, send)


class CookieCsrf:
    """A browser sends its cookie on its own, from any page, so a state-changing request authenticated
    by the session cookie must name an allowed Origin (the CORS list). SameSite=Lax is not enough: a
    sibling subdomain is same-site. A request with a Bearer header carries a credential a foreign page
    cannot add, so it is not checked. Runs before BodyLimit: a refused upload is never read."""

    CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    def __init__(self, app, *, origins: Callable[[], list[str]], by_cookie: Callable[[Scope], bool]):
        self.app, self.origins, self.by_cookie = app, origins, by_cookie

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in self.CHANGING and self.by_cookie(scope):
            origin = dict(scope.get("headers") or []).get(b"origin", b"").decode("latin-1")
            if origin not in self.origins():
                return await _answer(send, 403, "Forbidden")
        await self.app(scope, receive, send)


class DefaultLimit:
    """An allowance per caller. By default it covers every route ("all-routes"); with `applies` it covers only the requests that
    function accepts, counted under its own `name`, so a tighter allowance for some routes is separate from the general one."""

    def __init__(self, app, *, rule: Callable[[], str], key: Callable[[Scope], str], name: str = "all-routes",
                 applies: Callable[[Scope], bool] | None = None):
        self.app, self.rule, self.key, self.name, self.applies = app, rule, key, name, applies

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] != "http" or scope["method"] == "OPTIONS" or scope["path"] in UNLIMITED_PATHS
                or (self.applies is not None and not self.applies(scope))):
            return await self.app(scope, receive, send)
        key = self.key(scope)
        try:
            # Every window is counted, so a caller over the hourly allowance cannot keep using the per-minute one.
            allowed = all([throttle.take(str(item), self.name, key) for item in parse_many(self.rule())])
        except Exception:  # noqa: BLE001 — the limits store is down: refuse visibly, never let the request through unlimited
            logger.exception("limits_store_error")
            metrics.incr("limits_store.error")
            return await _answer(send, 503, "The service is busy. Please try again in a moment.", [(b"retry-after", b"30")])
        if not allowed:
            return await _answer(send, 429, "Too many requests. Please wait a moment and try again.", [(b"retry-after", b"60")])
        await self.app(scope, receive, send)


class _TooLarge(Exception):
    pass


class BodyLimit:
    def __init__(self, app, *, caps: Callable[[str, str], int], needs_caller: Callable[[str], bool],
                 caller_ok: Callable[[Scope], bool]):
        self.app, self.caps, self.needs_caller, self.caller_ok = app, caps, needs_caller, caller_ok

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        path = scope["path"]
        if self.needs_caller(path) and not self.caller_ok(scope):
            return await _answer(send, 401, "Not authenticated", [(b"www-authenticate", b"Bearer")])

        cap = self.caps(scope["method"], path)
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            if not declared.isdigit():
                return await _answer(send, 400, "Invalid Content-Length.")
            if int(declared) > cap:
                return await _answer(send, 413, "This request is too large.")

        # The declared length can be absent (chunked) or wrong, so the bytes themselves are counted too.
        state = {"received": 0, "over": False, "started": False}

        async def counted_receive() -> dict:
            message = await receive()
            if message["type"] == "http.request":
                state["received"] += len(message.get("body", b""))
                if state["received"] > cap:
                    state["over"] = True
                    raise _TooLarge
            return message

        async def guarded_send(message: dict) -> None:
            # Once over the cap, whatever the app makes of the cut-off body (FastAPI turns it
            # into a 400 or 500) is dropped and replaced by the 413 below.
            if state["over"] and not state["started"]:
                return
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        try:
            await self.app(scope, counted_receive, guarded_send)
        except _TooLarge:
            pass
        if state["over"] and not state["started"]:
            await _answer(send, 413, "This request is too large.")
