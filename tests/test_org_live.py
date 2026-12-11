"""Short-lived organization live tickets use the shared Redis test instance."""
from contextlib import ExitStack
from unittest.mock import patch

from starlette.websockets import WebSocketDisconnect

import redis

from APP import db
from APP.auth import service
from tests.test_dev_key_gate import KEY
from tests.test_org_routes import RouteBase


class LiveBase(RouteBase):
    """An organization with an editor, a read-only member and one shared file; no tests of its own."""

    def setUp(self):
        super().setUp()
        self.org = self.make_org()
        self.reader, self.outsider, self.editor = self.person(1), self.person(2), self.person(3)
        self.join(self.org, self.reader, "reader")
        self.join(self.org, self.editor, "editor")
        self.doc = db.create_document(self.owner["id"], "shared.pdf", tenant_id=self.org)
        self.path = f"/orgs/{self.org}/documents/{self.doc}/live-ticket"

    def connect(self, origin="http://localhost:3000", path="/ws/orgs"):
        return self.client.websocket_connect(path, headers={"Origin": origin} if origin else {})


class LiveTickets(LiveBase):
    def test_ticket_is_scoped_has_expiry_and_is_consumed_once(self):
        from APP import org_live

        headers = self.headers(self.reader)
        issued = self.client.post(self.path, headers=headers)
        self.assertEqual(issued.status_code, 200, issued.text)
        ticket = issued.json()["ticket"]
        self.assertEqual(issued.json()["expires_in"], 30)
        self.assertEqual(issued.headers["cache-control"], "no-store")
        store = org_live.redis_client()
        self.assertIn(store.ttl(org_live.ticket_key(ticket)), range(1, 31))
        data = org_live.consume_ticket(ticket)
        self.assertEqual((data["user_id"], data["org_id"], data["doc_id"]),
                         (self.reader["id"], self.org, self.doc))
        token = service.bearer_token({k.lower(): v for k, v in headers.items()})
        self.assertEqual(data["session_digest"], service.session_digest(token))
        self.assertNotIn(token, str(data))
        self.assertIsNone(org_live.consume_ticket(ticket))

    def test_ticket_does_not_bypass_dev_key_or_document_scope(self):
        foreign = db.create_document(self.outsider["id"], "private.pdf")
        with patch.dict("os.environ", {"DEV_API_KEY": KEY}):
            self.assertEqual(self.post(self.path, self.reader).status_code, 403)
            self.assertEqual(self.client.post(self.path, headers=self.headers(self.reader) | {"X-Dev-Key": KEY}).status_code, 200)
        self.assertEqual(self.post(self.path, self.outsider).status_code, 404)
        self.assertEqual(self.post(self.path.replace(self.doc, foreign), self.reader).status_code, 404)
        self.assertEqual(self.client.post(self.path).status_code, 401)

    def test_unavailable_redis_returns_no_ticket(self):
        from APP import org_live

        with patch.object(org_live, "redis_client", side_effect=redis.ConnectionError):
            response = self.post(self.path, self.reader)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("ticket", response.json())


    def test_origin_is_checked_before_accepting(self):
        for origin in ("", "https://foreign.example"):
            with self.assertRaises(WebSocketDisconnect) as closed, self.connect(origin):
                self.fail("Socket accepted an unapproved origin.")
            self.assertEqual(closed.exception.code, 4403)

    def test_dev_allows_only_the_socket_and_replay_is_refused(self):
        with patch.dict("os.environ", {"DEV_API_KEY": KEY}):
            headers = self.headers(self.reader) | {"X-Dev-Key": KEY}
            ticket = self.client.post(self.path, headers=headers).json()["ticket"]
            self.assertEqual(self.client.get("/ws/orgs").status_code, 403)
            for path in ("/ws/orgs/", "/ws/orgs-extra", "/ws/%6frgs"):
                with self.assertRaises(WebSocketDisconnect) as closed, self.connect(path=path):
                    self.fail("Dev key gate accepted a different path.")
                self.assertEqual(closed.exception.code, 1008)
            with self.connect() as ws:
                ws.send_json({"t": "auth", "ticket": ticket, "since": 0})
                hello = ws.receive_json()
                self.assertEqual((hello["t"], hello["you"]["id"]),
                                 ("hello", self.reader["id"]))
                self.assertNotIn(self.reader["email"], str(hello))
            with self.connect() as ws, self.assertRaises(WebSocketDisconnect) as closed:
                ws.send_json({"t": "auth", "ticket": ticket})
                ws.receive_json()
            self.assertEqual(closed.exception.code, 4401)

    def test_removed_member_cannot_use_a_ticket_or_an_open_socket(self):
        ticket = self.post(self.path, self.reader).json()["ticket"]
        spare = self.post(self.path, self.reader).json()["ticket"]
        with self.connect() as ws:
            ws.send_json({"t": "auth", "ticket": ticket})
            self.assertEqual(ws.receive_json()["t"], "hello")
            db.membership_remove(self.org, self.reader["id"], actor=self.owner["id"])
            with self.assertRaises(WebSocketDisconnect) as closed:
                ws.send_json({"t": "pong"})
                ws.receive_json()
            self.assertEqual(closed.exception.code, 4403)
        with self.connect() as ws, self.assertRaises(WebSocketDisconnect) as closed:
            ws.send_json({"t": "auth", "ticket": spare})
            ws.receive_json()
        self.assertEqual(closed.exception.code, 4403)

    def test_first_frame_cannot_write_or_request_data(self):
        with self.connect() as ws, self.assertRaises(WebSocketDisconnect) as closed:
            ws.send_json({"t": "message", "body": "unauthenticated"})
            ws.receive_json()
        self.assertEqual(closed.exception.code, 4401)


    def test_a_committed_message_reaches_editors(self):
        ticket = self.post(self.path, self.editor).json()["ticket"]
        with self.connect() as ws:
            ws.send_json({"t": "auth", "ticket": ticket})
            self.assertEqual(ws.receive_json()["t"], "hello")
            message = self.post(self.path.replace("/live-ticket", "/chat/messages"), self.owner,
                                {"client_message_id": "test-delivery", "body": "Hello"})
            self.assertEqual(message.status_code, 201)
            event = ws.receive_json()
            self.assertEqual(event, {"t": "message", "message": message.json()})
        history = self.get(self.path.replace("/live-ticket", "/chat"), self.editor).json()
        self.assertEqual(history["messages"], [message.json()])

    def test_replay_does_not_send_a_second_event(self):
        from APP import org_live

        path = self.path.replace("/live-ticket", "/chat/messages")
        body = {"client_message_id": "test-replay", "body": "Hello"}
        with patch.object(org_live, "publish_message", wraps=org_live.publish_message) as publish:
            self.assertEqual(self.post(path, self.owner, body).status_code, 201)
            self.assertEqual(self.post(path, self.owner, body).status_code, 200)
        publish.assert_called_once()


    def open_reader_socket(self, stack, member=None):
        ticket = self.post(self.path, member or self.reader).json()["ticket"]
        ws = stack.enter_context(self.connect())
        ws.send_json({"t": "auth", "ticket": ticket})
        self.assertEqual(ws.receive_json()["t"], "hello")
        return ws

    def test_opening_an_extra_tab_replaces_the_oldest(self):
        from APP import org_live

        with patch.object(org_live, "MAX_ACTIVE_PER_USER", 2), ExitStack() as sockets:
            oldest = self.open_reader_socket(sockets)
            self.open_reader_socket(sockets)
            self.open_reader_socket(sockets)
            with self.assertRaises(WebSocketDisconnect) as closed:
                oldest.receive_json()
            self.assertEqual(closed.exception.code, 4409)

    def test_pending_limit_releases_a_slot_after_a_timeout(self):
        from APP import org_live

        with patch.object(org_live, "AUTH_SECONDS", .4), patch.object(org_live, "MAX_PENDING_PER_IP", 1):
            with self.connect() as pending:
                with self.assertRaises(WebSocketDisconnect) as denied, self.connect():
                    self.fail("Pending connection cap was bypassed.")
                self.assertEqual(denied.exception.code, 4429)
                with self.assertRaises(WebSocketDisconnect) as closed:
                    pending.receive_json()
                self.assertEqual(closed.exception.code, 4401)
            with ExitStack() as sockets:
                self.open_reader_socket(sockets)


    def test_hello_includes_document_presence_without_email(self):
        with ExitStack() as sockets:
            self.open_reader_socket(sockets)
            ticket = self.post(self.path, self.owner).json()["ticket"]
            with self.connect() as ws:
                ws.send_json({"t": "auth", "ticket": ticket})
                hello = ws.receive_json()
                self.assertEqual({person["id"] for person in hello["presence"]},
                                 {self.owner["id"], self.reader["id"]})
                self.assertEqual(hello["you"]["role"], "owner")
                self.assertNotIn(self.reader["email"], str(hello))

    def test_a_spectator_cannot_type(self):
        with ExitStack() as sockets:
            ws = self.open_reader_socket(sockets)
            ws.send_json({"t": "typing"})
            self.assertEqual(ws.receive_json(), {"t": "error", "code": "typing_forbidden"})


    def test_owner_typing_reaches_an_editor(self):
        db.set_display_name(self.owner["id"], "Desk Owner")
        with ExitStack() as sockets:
            editor = self.open_reader_socket(sockets, self.editor)
            ticket = self.post(self.path, self.owner).json()["ticket"]
            writer = sockets.enter_context(self.connect())
            writer.send_json({"t": "auth", "ticket": ticket})
            self.assertEqual(writer.receive_json()["t"], "hello")
            self.assertEqual(editor.receive_json()["t"], "presence")
            writer.send_json({"t": "typing"})
            self.assertEqual(editor.receive_json(),
                             {"t": "typing", "user": {"id": self.owner["id"], "name": "Desk Owner"}, "ms": 5000})

    def test_signed_out_session_cannot_send_more_frames(self):
        headers = self.headers(self.reader)
        token = headers["Authorization"].split(" ", 1)[1]
        ticket = self.client.post(self.path, headers=headers).json()["ticket"]
        with self.connect() as ws:
            ws.send_json({"t": "auth", "ticket": ticket})
            self.assertEqual(ws.receive_json()["t"], "hello")
            service.revoke_session(token, self.reader["id"])
            with self.assertRaises(WebSocketDisconnect) as closed:
                ws.send_json({"t": "pong"})
                ws.receive_json()
            self.assertEqual(closed.exception.code, 4403)


    def test_spectator_socket_has_no_chat_head_or_message_events(self):
        chat = self.path.replace("/live-ticket", "/chat/messages")
        body = {"client_message_id": "no-chat-one", "body": "Private to editors and owner"}
        self.assertEqual(self.post(chat, self.owner, body).status_code, 201)
        ticket = self.post(self.path, self.reader).json()["ticket"]
        with self.connect() as ws:
            ws.send_json({"t": "auth", "ticket": ticket})
            hello = ws.receive_json()
            self.assertEqual(hello["t"], "hello")
            self.assertNotIn("head", hello)
            self.assertEqual(self.post(chat, self.owner, body | {"client_message_id": "no-chat-two"}).status_code, 201)
            ws.send_json({"t": "check"})
            self.assertEqual(ws.receive_json(), {"t": "error", "code": "unknown_frame"})
