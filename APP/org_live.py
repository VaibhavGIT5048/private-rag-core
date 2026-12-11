"""Session-bound tickets for organization live updates."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import threading
import time
from collections import Counter, deque
from contextlib import contextmanager
from functools import lru_cache

import redis
import redis.asyncio as async_redis
import structlog
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from starlette.concurrency import run_in_threadpool

from APP import db
from APP.accounts import authz
from APP.accounts.access_control import client_ip
from APP.auth import service

log = structlog.get_logger("rag_api")

TICKET_SECONDS = 30
_TICKET_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")


@lru_cache(maxsize=1)
def _redis_for(url: str) -> redis.Redis:
    return redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)


def redis_url() -> str:
    url = os.getenv("REDIS_STATE_URL", "").strip()
    if not url:
        raise redis.ConnectionError("Live updates require shared Redis.")
    return url


def redis_client() -> redis.Redis:
    return _redis_for(redis_url())


def ticket_key(ticket: str) -> str:
    return "orgws:ticket:" + hashlib.sha256(ticket.encode("ascii")).hexdigest()


def issue_ticket(token: str, org_id: str, doc_id: str) -> str:
    session = service.decode_access_token(token)
    details = {
        "user_id": session["sub"],
        "org_id": org_id,
        "doc_id": doc_id,
        "session_digest": service.session_digest(token),
        "token_version": session["tv"],
        "session_expires_at": session["exp"],
    }
    ticket = secrets.token_urlsafe(32)
    if not redis_client().set(ticket_key(ticket), json.dumps(details), ex=TICKET_SECONDS, nx=True):
        raise redis.RedisError("Live ticket could not be stored.")
    return ticket


def consume_ticket(ticket: str) -> dict | None:
    if not _TICKET_FORMAT.fullmatch(ticket):
        return None
    details = redis_client().getdel(ticket_key(ticket))
    return json.loads(details) if details is not None else None



def channel(org_id: str, doc_id: str) -> str:
    return f"orgws:document:{org_id}:{doc_id}"


def publish_message(org_id: str, doc_id: str, message: dict) -> None:
    publish_event(org_id, doc_id, {"t": "message", "message": message})


def publish_event(org_id: str, doc_id: str, event: dict) -> None:
    event = jsonable_encoder(event)
    try:
        redis_client().publish(channel(org_id, doc_id), json.dumps(event))
    except redis.RedisError:
        # HTTP already committed. Reconnect and polling read the durable history.
        log.warning("org_live_publish_failed")


AUTH_SECONDS = 5
PING_SECONDS = 25
IDLE_SECONDS = 60
MAX_FRAME_BYTES = 16 * 1024
MAX_PENDING_PER_IP = 8
MAX_ACTIVE_PER_USER = 5
MAX_ACTIVE_PER_ORG = 30
_pending = Counter()
_sockets_by_user: dict[str, deque] = {}
_sockets_by_org = Counter()
_connections_lock = threading.Lock()


@contextmanager
def pending_slot(ip: str):
    with _connections_lock:
        allowed = _pending[ip] < MAX_PENDING_PER_IP
        if allowed:
            _pending[ip] += 1
    try:
        yield allowed
    finally:
        if allowed:
            with _connections_lock:
                _pending[ip] -= 1
                if not _pending[ip]:
                    del _pending[ip]


@contextmanager
def active_slot(user_id: str, org_id: str):
    loop = asyncio.get_running_loop()
    replaced = asyncio.Event()
    entry = (org_id, loop, replaced)

    def remove(sockets, item):
        sockets.remove(item)
        _sockets_by_org[item[0]] -= 1
        if not _sockets_by_org[item[0]]:
            del _sockets_by_org[item[0]]

    with _connections_lock:
        sockets = _sockets_by_user.get(user_id, deque())
        oldest = sockets[0] if len(sockets) >= MAX_ACTIVE_PER_USER else None
        same_org = oldest is not None and oldest[0] == org_id
        if _sockets_by_org[org_id] >= MAX_ACTIVE_PER_ORG and not same_org:
            raise LiveClose(4429)
        if oldest is not None:
            remove(sockets, oldest)
            oldest[1].call_soon_threadsafe(oldest[2].set)
        sockets.append(entry)
        _sockets_by_user[user_id] = sockets
        _sockets_by_org[org_id] += 1
    try:
        yield replaced
    finally:
        with _connections_lock:
            if entry in sockets:
                remove(sockets, entry)
            if not sockets and _sockets_by_user.get(user_id) is sockets:
                del _sockets_by_user[user_id]


class LiveClose(Exception):
    def __init__(self, code: int):
        self.code = code


async def receive_frame(socket: WebSocket) -> dict:
    message = await socket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    raw = message.get("text")
    if raw is None:
        if len(message.get("bytes", b"")) > MAX_FRAME_BYTES:
            raise LiveClose(4413)
        return {}
    if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
        raise LiveClose(4413)
    try:
        frame = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return frame if isinstance(frame, dict) else {}


def validate_connection(ticket: dict) -> None:
    user_id, org_id, doc_id = (ticket[k] for k in ("user_id", "org_id", "doc_id"))
    user = db.get_user_by_id(user_id)
    if (user is None or user["status"] not in {"approved", "member_only"}
            or user["token_version"] != ticket["token_version"] or ticket["session_expires_at"] <= time.time()
            or service.account_block(user) is not None or db.session_is_revoked(ticket["session_digest"])):
        raise LiveClose(4403)
    decision = authz.authorize(user_id, "read_document", tenant_id=org_id, only_kind="org", record=False)
    if not decision.allowed:
        raise LiveClose(4410 if decision.reason == "workspace_unavailable" and db.workspace_state(org_id) == "closed" else 4403)
    with db.as_tenant(org_id, user_id):
        if db.get_document(doc_id, user_id) is None:
            raise LiveClose(4403)


def can_read_chat(ticket: dict) -> bool:
    return authz.authorize(ticket["user_id"], "chat_read", tenant_id=ticket["org_id"], only_kind="org",
                           record=False).allowed


def chat_head(ticket: dict) -> int | None:
    if not can_read_chat(ticket):
        return None
    try:
        return db.org_chat_history(ticket["org_id"], ticket["doc_id"], ticket["user_id"], 2**63 - 1, 1)["head"]
    except db.OrgError:
        raise LiveClose(4403) from None


def member_cards(org_id: str) -> list[dict]:
    roles = {"owner": "owner", **{stored: label for label, stored in db.ORG_ROLES.items()}}
    return [{"id": person["id"], "name": person["name"], "role": roles[person["role"]], "avatar": person["avatar"]}
            for person in db.org_members(org_id)]


async def present_ids(client, channel_name: str, *, actor: str | None = None) -> list[str]:
    key = f"{channel_name}:presence"
    now = time.time()
    async with client.pipeline() as commands:
        commands.zremrangebyscore(key, "-inf", now - IDLE_SECONDS)
        if actor:
            commands.zadd(key, {actor: now})
            commands.expire(key, IDLE_SECONDS + PING_SECONDS)
        commands.zrange(key, 0, -1)
        results = await commands.execute()
    if results[0] or (actor and results[1]):
        await client.publish(channel_name, json.dumps({"t": "presence_changed", "actor": actor}))
    return results[-1]


async def typing(socket: WebSocket, ticket: dict, client, channel_name: str):
    actor, org_id = ticket["user_id"], ticket["org_id"]
    decision = await run_in_threadpool(authz.authorize, actor, "chat_post", tenant_id=org_id, only_kind="org")
    if not decision.allowed:
        await socket.send_json({"t": "error", "code": "typing_forbidden"})
        return
    if await client.set(f"{channel_name}:typing:{actor}", "1", ex=2, nx=True):
        await client.publish(channel_name, json.dumps({"t": "typing", "actor": actor}))


async def socket_session(socket: WebSocket, origins: list[str]) -> None:
    if socket.headers.get("origin") not in origins:
        await socket.close(code=4403)
        return
    try:
        with pending_slot(client_ip(socket)) as allowed:
            if not allowed:
                raise LiveClose(4429)
            await socket.accept()
            try:
                frame = await asyncio.wait_for(receive_frame(socket), timeout=AUTH_SECONDS)
            except TimeoutError:
                raise LiveClose(4401) from None
            if frame.get("t") != "auth" or not isinstance(frame.get("ticket"), str):
                raise LiveClose(4401)
            ticket = await run_in_threadpool(consume_ticket, frame["ticket"])
            if ticket is None:
                raise LiveClose(4401)
            await run_in_threadpool(validate_connection, ticket)
        with active_slot(ticket["user_id"], ticket["org_id"]) as replaced:
            channel_name = channel(ticket["org_id"], ticket["doc_id"])
            async with async_redis.Redis.from_url(redis_url(), decode_responses=True, socket_connect_timeout=2) as client:
                async with client.pubsub() as subscription:
                    await subscription.subscribe(channel_name)
                    confirmed = await subscription.get_message(timeout=2)
                    if confirmed is None or confirmed["type"] != "subscribe":
                        raise LiveClose(1013)
                    actor = ticket["user_id"]
                    members = await run_in_threadpool(member_cards, ticket["org_id"])
                    you = next((person for person in members if person["id"] == actor), None)
                    if you is None:
                        raise LiveClose(4403)
                    online = await present_ids(client, channel_name, actor=actor)
                    head = await run_in_threadpool(chat_head, ticket)
                    await run_in_threadpool(validate_connection, ticket)
                    hello = {"t": "hello", "you": you, "members": members,
                             "presence": [{"id": person["id"]} for person in members if person["id"] in online]}
                    if head is not None:
                        hello.update(head=head, limits={"message_chars": 4000, "typing_ms": 5000})
                    await socket.send_json(hello)
                    await read_frames(socket, ticket, client, subscription, channel_name, replaced, you["role"], members)
    except WebSocketDisconnect:
        return
    except LiveClose as error:
        await socket.close(code=error.code)
    except redis.RedisError:
        await socket.close(code=1013)


async def read_frames(socket: WebSocket, ticket: dict, client, subscription,
                      channel_name: str, replaced: asyncio.Event, role: str, shown: list[dict]) -> None:
    now = asyncio.get_running_loop().time
    next_ping = now() + PING_SECONDS
    last_frame = now()
    received = deque()
    unknown = 0
    incoming = asyncio.create_task(receive_frame(socket))
    delivery = asyncio.create_task(subscription.get_message(ignore_subscribe_messages=True, timeout=None))
    eviction = asyncio.create_task(replaced.wait())
    try:
        while True:
            await asyncio.wait((incoming, delivery, eviction), timeout=max(0, min(next_ping, last_frame + IDLE_SECONDS) - now()),
                               return_when=asyncio.FIRST_COMPLETED)
            if eviction.done():
                raise LiveClose(4409)
            if now() >= last_frame + IDLE_SECONDS:
                raise LiveClose(4408)
            await run_in_threadpool(validate_connection, ticket)
            if incoming.done():
                frame = incoming.result()
                incoming = asyncio.create_task(receive_frame(socket))
                last_frame = now()
                while received and received[0] <= last_frame - 10:
                    received.popleft()
                if len(received) >= 30:
                    raise LiveClose(4429)
                received.append(last_frame)
                if frame == {"t": "pong"}:
                    await present_ids(client, channel_name, actor=ticket["user_id"])
                elif frame == {"t": "typing"}:
                    await typing(socket, ticket, client, channel_name)
                else:
                    unknown += 1
                    if unknown >= 3:
                        raise LiveClose(4403)
                    await socket.send_json({"t": "error", "code": "unknown_frame"})
            if delivery.done():
                event = delivery.result()
                delivery = asyncio.create_task(subscription.get_message(ignore_subscribe_messages=True, timeout=None))
                if event and event["type"] == "message":
                    await send_event(socket, ticket, client, channel_name, json.loads(event["data"]))
            if now() >= next_ping:
                role, people = await check_membership(socket, ticket, role)
                if people != shown:                    # a changed avatar, name or membership reaches an open desk at the next heartbeat
                    await socket.send_json({"t": "members", "members": people})
                    shown = people
                await present_ids(client, channel_name)
                await socket.send_json({"t": "ping"})
                next_ping = now() + PING_SECONDS
    finally:
        incoming.cancel()
        delivery.cancel()
        eviction.cancel()
        await asyncio.gather(incoming, delivery, eviction, return_exceptions=True)



async def check_membership(socket: WebSocket, ticket: dict, role: str) -> tuple[str, list[dict]]:
    """Every heartbeat asks again whether this person may still be here: a removed member's socket closes even when nothing is
    happening, and a changed role is told to the page once. Also returns the member cards as they are now."""
    await run_in_threadpool(validate_connection, ticket)
    people = await run_in_threadpool(member_cards, ticket["org_id"])
    now_role = next((person["role"] for person in people if person["id"] == ticket["user_id"]), None)
    if now_role is None:
        raise LiveClose(4403)
    if now_role != role:
        await socket.send_json({"t": "role", "role": now_role})
    return now_role, people


async def send_event(socket: WebSocket, ticket: dict, client, channel_name: str, event: dict) -> None:
    if event["t"] in {"message", "typing", "note", "note_deleted"} and not await run_in_threadpool(can_read_chat, ticket):
        return
    if event["t"] in {"message", "highlight", "highlight_deleted", "note", "note_deleted"}:
        await run_in_threadpool(validate_connection, ticket)
        await socket.send_json(event)
    elif event.get("actor") != ticket["user_id"]:
        people = await run_in_threadpool(member_cards, ticket["org_id"])
        if event["t"] == "presence_changed":
            online = await present_ids(client, channel_name)
            await run_in_threadpool(validate_connection, ticket)
            await socket.send_json({"t": "presence", "users": [{"id": p["id"], "name": p["name"]} for p in people
                                                                if p["id"] in online]})
        elif event["t"] == "typing":
            person = next((p for p in people if p["id"] == event["actor"] and p["role"] in {"owner", "editor"}), None)
            if person:
                await run_in_threadpool(validate_connection, ticket)
                await socket.send_json({"t": "typing", "user": {"id": person["id"], "name": person["name"]}, "ms": 5000})
