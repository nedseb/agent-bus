"""Central HTTP server for agent-bus (Bearer token auth + SQLite WAL)."""

from __future__ import annotations

import argparse
import hmac
import json
import sqlite3
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .client import PROCESS_HEADER, SESSION_HEADER
from .config import load_config
from .db import AgentBusDB
from .presence import MAX_PROCESS
from .session_state import ONLINE_SECONDS
from .titles import TITLE_HEADER
from .topics import UnknownTopic
from .user import refuse_reserved
from .user_waits import USER_WROTE_HEADER, parse_seconds
from .waking import Daemons
from .web import Response, WebPage

MAX_BODY_BYTES = 1_048_576  # 1 MiB


class AgentBusHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        db: AgentBusDB,
        token: str,
    ) -> None:
        self.db = db
        self.token = token
        super().__init__(server_address, AgentBusHandler)
        self.daemons = Daemons()
        self.web = WebPage(db, int(self.server_address[1]), self.daemons)


class AgentBusHandler(BaseHTTPRequestHandler):
    server: AgentBusHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write(f"[agent-bus] {self.address_string()} - {format % args}\n")

    def _send_json(self, status: int, payload: Any) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_page(self, response: Response) -> None:
        self.send_response(response.status)
        for name, value in response.headers.items():
            self.send_header(name, value)
        if response.status != HTTPStatus.NOT_MODIFIED:
            self.send_header("Content-Length", str(len(response.body)))
        self.end_headers()
        self.wfile.write(response.body)

    def _title(self) -> str | None:
        """Return the title that the hook of a session sent, or None."""
        title = self.headers.get(TITLE_HEADER)
        return None if title is None else unquote(title)

    def _user_wrote(self) -> float | None:
        return parse_seconds(self.headers.get(USER_WROTE_HEADER))

    def _session_id(self) -> str:
        """Return the conversation that calls, or "" from a tool server of a previous version."""
        return unquote(self.headers.get(SESSION_HEADER) or "").strip()

    def _process(self) -> str:
        return unquote(self.headers.get(PROCESS_HEADER) or "")[:MAX_PROCESS]

    def _contact(self, agent_id: str, body: dict[str, Any], metadata: dict[str, Any] | None = None) -> str:
        """Record the contact of a session, and return its address."""
        return self.server.db.touch_agent(
            agent_id,
            client_type=str(body.get("client_type", "unknown")),
            hostname=str(body.get("hostname", "")),
            repo=str(body.get("repo", "")),
            metadata_update={"session_id": self._session_id(), **(metadata or {})},
            status=str(body.get("status", "")).strip(),
            title=self._title(),
            user_wrote=self._user_wrote(),
            process=self._process(),
        )

    def _caller(self, agent_id: str) -> str:
        return self.server.db.own_address(agent_id, self._session_id())

    def _is_agent(self, identities: dict[str, Any]) -> bool:
        """Refuse a request made under the name reserved for the user."""
        metadata = identities.get("metadata")
        try:
            refuse_reserved(
                *(identities.get(name) for name in ("agent_id", "previous_id", "from_agent", "session_id")),
                metadata.get("session_id") if isinstance(metadata, dict) else None,
                self._session_id(),
            )
        except ValueError as exc:
            self._send_refusal(exc)
            return False
        return True

    def _send_refusal(self, exc: ValueError) -> None:
        """Tell the client why its request was refused."""
        if isinstance(exc, UnknownTopic):
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc), "topics": exc.topics})
        else:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _check_auth(self) -> bool:
        expected = self.server.token
        if not expected:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "Server token is not configured"},
            )
            return False
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Missing Bearer token"})
            return False
        provided = auth[7:].strip()
        if not hmac.compare_digest(provided, expected):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid token"})
            return False
        return True

    def _read_json(self) -> dict[str, Any] | None:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
            return None
        if length < 0 or length > MAX_BODY_BYTES:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": "Request body too large"},
            )
            return None
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body"})
            return None
        if not isinstance(data, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON body must be an object"})
            return None
        return data

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        if path == "/health":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if self.server.web.handles(path):
            self._send_page(self.server.web.get(path, parse_qs(parsed.query), self.headers))
            return

        if not self._check_auth():
            return

        qs = parse_qs(parsed.query)
        if not self._is_agent({name: values[0] for name, values in qs.items()}):
            return

        if path == "/api/agents":
            online_only = qs.get("online_only", ["0"])[0] in ("1", "true", "yes")
            agents = self.server.db.list_agents(online_only=online_only)
            self._send_json(HTTPStatus.OK, {"agents": agents})
            return

        if path == "/api/topics":
            self._send_json(HTTPStatus.OK, {"topics": self.server.db.list_topics()})
            return

        if path == "/api/inbox":
            agent_id = qs.get("agent_id", [""])[0].strip()
            if not agent_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "agent_id is required"})
                return
            mark_read = qs.get("mark_read", ["1"])[0] not in ("0", "false", "no")
            try:
                limit = max(1, min(200, int(qs.get("limit", ["50"])[0])))
            except ValueError:
                limit = 50
            meta_update: dict[str, Any] = {}
            session_id = qs.get("session_id", [""])[0].strip()
            cwd = qs.get("cwd", [""])[0].strip()
            if session_id:
                meta_update["session_id"] = session_id
            if cwd:
                meta_update["cwd"] = cwd
            if qs.get("watching", ["0"])[0] in ("1", "true", "yes"):
                meta_update["watching_at"] = time.time()
            touch = qs.get("touch", ["1"])[0] not in ("0", "false", "no")
            if touch:
                agent_id = self._contact(agent_id, {name: values[0] for name, values in qs.items()}, meta_update)
            else:
                agent_id = self._caller(agent_id)
            messages = self.server.db.fetch_inbox(agent_id, mark_read=mark_read, limit=limit)
            consume_meta = (
                qs.get("consume_meta", [""])[0] in ("1", "true", "yes") if "consume_meta" in qs else mark_read
            )
            include_notes = qs.get("include_wake_notes", ["0"])[0] in ("1", "true", "yes")
            wake_notes = self.server.db.fetch_wake_notes(agent_id, mark_delivered=consume_meta) if include_notes else []
            inbox: dict[str, Any] = {"agent_id": agent_id, "messages": messages, "wake_notes": wake_notes}
            # Only for clients that show it: the others would lose the notice
            if qs.get("include_missed", ["0"])[0] in ("1", "true", "yes") and (
                missed := self.server.db.take_missed(agent_id, keep=not consume_meta)
            ):
                inbox["missed"] = missed
            if qs.get("include_unread", ["0"])[0] in ("1", "true", "yes") and (
                unread := self.server.db.take_unread(agent_id, keep=not consume_meta)
            ):
                inbox["unread"] = unread
            self._send_json(HTTPStatus.OK, inbox)
            return

        if path == "/api/wake/pending":
            hostname = qs.get("hostname", [""])[0].strip()
            if not hostname:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "hostname is required"})
                return
            try:
                grace = max(0.0, float(qs.get("grace_seconds", ["5"])[0]))
            except ValueError:
                grace = 5.0
            try:
                busy_ttl = max(0.0, float(qs.get("busy_ttl_seconds", [ONLINE_SECONDS])[0]))
            except ValueError:
                busy_ttl = ONLINE_SECONDS
            try:
                max_idle_age = max(0.0, float(qs.get("max_idle_age_seconds", ["86400"])[0]))
            except ValueError:
                max_idle_age = 86400.0
            wake_client = qs.get("client_type", [""])[0].strip() or None
            reminders = qs.get("reminders", ["0"])[0] in ("1", "true", "yes")
            if wake_client:
                self.server.daemons.heard(hostname, wake_client, time.time(), reminders=reminders)
            pending = self.server.db.fetch_wake_pending(
                hostname=hostname,
                grace_seconds=grace,
                client_type=wake_client,
                busy_ttl_seconds=busy_ttl,
                max_idle_age_seconds=max_idle_age,
                reminders=reminders,
            )
            self._send_json(HTTPStatus.OK, {"pending": pending})
            return

        if path == "/api/messages":
            filter_id = qs.get("agent_id", [""])[0].strip() or None
            if filter_id:
                filter_id = self._caller(filter_id)
            try:
                limit = max(1, min(200, int(qs.get("limit", ["30"])[0])))
            except ValueError:
                limit = 30
            try:
                if number := qs.get("conversation", [""])[0].strip():
                    self._send_json(HTTPStatus.OK, self.server.db.conversation(filter_id or "", int(number)))
                    return
                messages = self.server.db.list_messages(
                    agent_id=filter_id, limit=limit, topic=qs.get("topic", [""])[0].strip()
                )
            except ValueError as exc:
                self._send_refusal(exc)
                return
            self._send_json(HTTPStatus.OK, {"messages": messages})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        for_browsers = self.server.web.handles(path)
        if not for_browsers and not self._check_auth():
            return

        body = self._read_json()
        if body is None:
            return

        if for_browsers:
            self._send_page(self.server.web.post(path, body, self.headers))
            return

        if not self._is_agent(body):
            return

        if path == "/api/web/links":
            self._send_json(HTTPStatus.CREATED, {"code": self.server.web.create_link()})
            return

        if path == "/api/processes":
            process, session_id = str(body.get("process") or ""), str(body.get("session_id") or "").strip()
            try:
                if session_id:
                    self.server.db.link_session(process, session_id)
                else:
                    self.server.db.sign_of_life(process)
            except ValueError as exc:
                self._send_refusal(exc)
                return
            self._send_json(HTTPStatus.OK, {})
            return

        if path == "/api/agents/register":
            # Tool servers of the previous versions ask for a name: the session keeps the one it had
            agent_id = str(body.get("previous_id") or body.get("agent_id") or "").strip()
            if not agent_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "agent_id is required"})
                return
            metadata = body.get("metadata")
            try:
                agent = self.server.db.register_agent(
                    agent_id=agent_id,
                    client_type=str(body.get("client_type", "unknown")),
                    hostname=str(body.get("hostname", "")),
                    repo=str(body.get("repo", "")),
                    task=str(body.get("task", "")),
                    status=str(body.get("status", "active")),
                    metadata={"session_id": self._session_id(), **(metadata if isinstance(metadata, dict) else {})},
                    process=self._process(),
                )
            except ValueError as exc:
                self._send_refusal(exc)
                return
            self._send_json(HTTPStatus.OK, {"agent": agent})
            return

        if path == "/api/agents/status":
            agent_id = str(body.get("agent_id", "")).strip()
            status = str(body.get("status", "")).strip()
            if not agent_id or not status:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "agent_id and status are required"},
                )
                return
            metadata = body.get("metadata")
            agent_id = self._contact(agent_id, body, metadata if isinstance(metadata, dict) else None)
            self._send_json(HTTPStatus.OK, {"agent_id": agent_id, "status": status})
            return

        if path == "/api/agents/wait":
            agent_id = str(body.get("agent_id", "")).strip()
            question = str(body.get("question") or "").strip()
            done = bool(body.get("done", False))
            if not agent_id or (not question and not done):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "agent_id and question (or done) are required"})
                return
            agent_id = self._contact(agent_id, body)
            try:
                self.server.db.set_user_wait(agent_id, "" if done else question)
            except ValueError as exc:
                self._send_refusal(exc)
                return
            self._send_json(HTTPStatus.OK, {"agent_id": agent_id, "waits_for_user": not done})
            return

        if path in ("/api/topics/join", "/api/topics/leave"):
            agent_id = str(body.get("agent_id", "")).strip()
            topic = str(body.get("topic", "")).strip()
            if not agent_id or not topic:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "agent_id and topic are required"})
                return
            agent_id = self._contact(agent_id, body)
            try:
                if path == "/api/topics/join":
                    followed = self.server.db.join_topic(agent_id, topic, create=bool(body.get("create", False)))
                else:
                    followed = self.server.db.leave_topic(agent_id, topic)
            except ValueError as exc:
                self._send_refusal(exc)
                return
            self._send_json(HTTPStatus.OK, {"topics": followed})
            return

        if path == "/api/messages":
            from_agent = str(body.get("from_agent", "")).strip()
            to_agent = str(body.get("to_agent", "")).strip()
            text = str(body.get("body", "")).strip()
            if not from_agent or not to_agent or not text:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "from_agent, to_agent, and body are required"},
                )
                return
            subject = str(body.get("subject", "")).strip()
            reply_to = body.get("reply_to")
            if reply_to is not None:
                try:
                    reply_to = int(reply_to)
                except (TypeError, ValueError):
                    reply_to = None
            wake = bool(body.get("wake", False))
            from_agent = self._contact(from_agent, body)
            warning = self.server.db.check_recipient_warning(to_agent, from_agent=from_agent, reply_to=reply_to)
            try:
                msg = self.server.db.send_message(
                    from_agent=from_agent,
                    to_agent=to_agent,
                    body=text,
                    subject=subject,
                    reply_to=reply_to,
                    wake=wake,
                    topic=str(body.get("topic") or "").strip(),
                    expects_reply=str(body.get("expects_reply") or "").strip(),
                    awaiting_user=bool(body.get("awaiting_user", False)),
                )
            except ValueError as exc:
                self._send_refusal(exc)
                return
            resp_payload: dict[str, Any] = {"message": msg}
            if warning:
                resp_payload["warning"] = warning
            self._send_json(HTTPStatus.CREATED, resp_payload)
            return

        if path == "/api/messages/claim":
            agent_id = str(body.get("agent_id", "")).strip()
            ids = body.get("message_ids")
            if not agent_id or not isinstance(ids, list):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "agent_id and message_ids[] are required"},
                )
                return
            ttl = float(body.get("ttl_seconds", 180.0))
            claimed_at, claimed = self.server.db.claim_messages(
                self._caller(agent_id), [int(i) for i in ids], ttl_seconds=ttl
            )
            self._send_json(HTTPStatus.OK, {"claimed_at": claimed_at, "claimed_ids": claimed})
            return

        if path in ("/api/reminders/claim", "/api/reminders/release"):
            agent_id = str(body.get("agent_id", "")).strip()
            ids = body.get("reminder_ids")
            if not agent_id or not isinstance(ids, list):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "agent_id and reminder_ids[] are required"})
                return
            numbers = [int(i) for i in ids]
            if path.endswith("claim"):
                ttl = float(body.get("ttl_seconds", 180.0))
                at, taken = self.server.db.claim_reminders(self._caller(agent_id), numbers, ttl_seconds=ttl)
                self._send_json(HTTPStatus.OK, {"claimed_at": at, "claimed_ids": taken})
            else:
                released = self.server.db.release_reminders(self._caller(agent_id), numbers)
                self._send_json(HTTPStatus.OK, {"released": released})
            return

        if path == "/api/messages/release":
            agent_id = str(body.get("agent_id", "")).strip()
            ids = body.get("message_ids")
            if not agent_id or not isinstance(ids, list):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "agent_id and message_ids[] are required"},
                )
                return
            since = body.get("only_if_no_reply_since")
            res = self.server.db.release_claims(
                self._caller(agent_id),
                [int(i) for i in ids],
                only_if_no_reply_since=float(since) if since is not None else None,
            )
            self._send_json(HTTPStatus.OK, res)
            return

        if path == "/api/messages/ack":
            agent_id = str(body.get("agent_id", "")).strip()
            ids = body.get("message_ids")
            if not agent_id or not isinstance(ids, list):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "agent_id and message_ids[] are required"},
                )
                return
            mark = self.server.db.mark_reserved_read if body.get("reserved_only") else self.server.db.mark_read
            count = mark(self._caller(agent_id), [int(i) for i in ids])
            self._send_json(HTTPStatus.OK, {"acked": count})
            return

        if path == "/api/wake/note":
            agent_id = str(body.get("agent_id", "")).strip()
            handled = body.get("handled_messages")
            since_ts = body.get("since_ts")
            if not agent_id or not isinstance(handled, list) or since_ts is None:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "agent_id, handled_messages[], and since_ts are required"},
                )
                return
            note = self.server.db.record_wake_note(self._caller(agent_id), handled, float(since_ts))
            self._send_json(HTTPStatus.CREATED, {"note": note})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_DELETE(self) -> None:
        if not self._check_auth():
            return
        if urlparse(self.path).path == "/api/web/sessions":
            self._send_json(HTTPStatus.OK, {"signed_out": self.server.web.sign_out_all()})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})


def erase_regularly(db: AgentBusDB, history_days: float, stop: threading.Event, every: float = 3600.0) -> None:
    """Erase what is older than `history_days`, now then every hour: a day would not pass on a laptop that sleeps."""
    while True:
        try:
            db.erase(history_days)
        except sqlite3.Error as exc:
            sys.stderr.write(f"[agent-bus] Old conversations were not erased: {exc}\n")
        if stop.wait(every):
            return


def run_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    db_path: str | None = None,
    token: str | None = None,
    config_path: str | None = None,
) -> None:
    cfg = load_config(config_path)
    resolved_token = token if token is not None else cfg["token"]
    if not resolved_token:
        sys.stderr.write(
            "[agent-bus] ERROR: No auth token configured. Set AGENT_BUS_TOKEN or run scripts/install-server.sh.\n"
        )
        sys.exit(1)

    db = AgentBusDB(db_path or cfg["db_path"])
    httpd = AgentBusHTTPServer((host, port), db=db, token=resolved_token)
    stop = threading.Event()
    threading.Thread(target=erase_regularly, args=(db, cfg["history_days"], stop), daemon=True).start()
    sys.stderr.write(f"[agent-bus] Listening on http://{host}:{port} (db: {db.db_path})\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("\n[agent-bus] Shutting down.\n")
    finally:
        stop.set()
        httpd.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the central agent-bus HTTP server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument("--db", default=None, help="Path to SQLite database")
    parser.add_argument("--config", default=None, help="Path to config.json")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, db_path=args.db, config_path=args.config)


if __name__ == "__main__":
    main()
