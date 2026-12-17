"""The web page: its files, the sign-in of browsers, and its data. `server.py` dispatches to it.

Two doors that never mix: `/web/…` needs a signed-in browser, `/api/…` the token shared by the agents.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import secrets
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from email.message import Message
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import address, feed, lifetime, topics, user_waits, waking
from .db import AgentBusDB
from .lifetime import EXPECTS
from .user import USER, is_user

LINK_SECONDS = 300.0
REMIND_SECONDS = 60.0
SIGNED_IN_SECONDS = 30 * 86400
MAX_NUMBER = 2**53  # beyond, neither the page nor the database counts right

_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
# Only these files are served: a path received from a browser is never opened
_FILES = {p.name: p for p in (Path(__file__).parent / "web").iterdir() if p.suffix in _TYPES}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


class Refused(Exception):
    """A request the page gets refused; it translates `code` for the user."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8", errors="replace")).hexdigest()


def _json(payload: dict[str, Any], status: int = HTTPStatus.OK, cookie: str = "") -> Response:
    headers = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}
    if cookie:
        headers["Set-Cookie"] = cookie
    return Response(status, json.dumps(payload, ensure_ascii=False).encode(), headers)


def _number(value: object) -> int:
    if isinstance(value, (str, int)):
        with contextlib.suppress(ValueError):
            return max(0, min(int(value), MAX_NUMBER))
    raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")


class WebPage:
    """Answers the requests of browsers. Links live in memory, signed-in browsers in the database."""

    def __init__(self, db: AgentBusDB, port: int, daemons: waking.Daemons | None = None) -> None:
        self.db = db
        self.daemons = daemons or waking.Daemons()
        self.cookie = f"agent_bus_{port}"  # cookies ignore ports: two buses on a machine need two names
        self._links: dict[str, float] = {}
        self._reminded: dict[int, float] = {}  # when each question was last reminded, against double clicks
        self._lock = threading.Lock()

    # Called with the shared token, through /api/

    def create_link(self) -> str:
        """Return a code that signs one browser in."""
        code, now = secrets.token_urlsafe(32), self.db.clock()
        with self._lock:
            self._links = {key: expiry for key, expiry in self._links.items() if expiry >= now}
            self._links[_hash(code)] = now + LINK_SECONDS
        return code

    def sign_out_all(self) -> int:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM web_sessions WHERE expires_at < ?", (self.db.clock(),))
            return conn.execute("DELETE FROM web_sessions").rowcount

    # Called by browsers

    @staticmethod
    def handles(path: str) -> bool:
        return path in ("/", "/login") or path.startswith(("/web/", "/static/"))

    def get(self, path: str, query: Mapping[str, list[str]], headers: Message) -> Response:
        return self._answer(lambda: self._get(path, query, headers))

    def post(self, path: str, body: dict[str, Any], headers: Message) -> Response:
        return self._answer(lambda: self._post(path, body, headers))

    @staticmethod
    def _answer(action: Callable[[], Response]) -> Response:
        try:
            response = action()
        except Refused as exc:
            response = _json({"error": exc.code}, exc.status)
        response.headers |= SECURITY_HEADERS
        return response

    def _get(self, path: str, query: Mapping[str, list[str]], headers: Message) -> Response:
        if not path.startswith("/web/"):
            return self._file("index.html" if path in ("/", "/login") else path.removeprefix("/static/"))
        self._signed_in(headers)
        if path == "/web/state":
            view = self._view(query.get("view", ["all"])[0])
            opened = _number(query["open"][0]) if "open" in query else None
            limit = _number(query["limit"][0]) if "limit" in query else feed.FINISHED
            archived = _number(query["archived"][0]) != 0 if "archived" in query else True
            with self.db.reading() as conn:
                response = _json(feed.state(conn, view, opened, limit, self.db.clock(), archived))
            tag = f'"{hashlib.sha256(response.body).hexdigest()[:32]}"'
            if headers.get("If-None-Match") == tag:
                response = Response(HTTPStatus.NOT_MODIFIED)
            response.headers["ETag"] = tag
            return response
        if path == "/web/recipients":
            if "remind" in query:
                found = self._concerned(_number(query["remind"][0]))
            else:
                to = query.get("to", [""])[0]
                reply_to = _number(query["reply_to"][0]) if "reply_to" in query else None
                found = self._recipients(to, reply_to)
            # Whether a wake-up runs a turn that the open window of a session does not show
            background = any(r.background for r in found if r.wake)
            return _json({"recipients": [r.as_dict() for r in found], "nobody": not found, "background": background})
        raise Refused(HTTPStatus.NOT_FOUND, "not_found")

    def _concerned(self, message: int) -> list[waking.Recipient]:
        try:
            with self.db.reading() as conn:
                return waking.for_reminder(conn, message, self.db.clock(), self.daemons)
        except lifetime.NotRemindable as exc:
            raise Refused(HTTPStatus.NOT_FOUND if exc.code == "not_found" else HTTPStatus.CONFLICT, exc.code) from None

    def _remind(self, body: dict[str, Any]) -> int:
        """Remind the sessions announced of a question of the user; wake those still wakeable. Return how many."""
        number, sessions, wake = body.get("message"), body.get("sessions"), body.get("wake", [])
        if type(number) is not int or not isinstance(sessions, list) or not isinstance(wake, list):
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
        found = self._concerned(number)
        now = self.db.clock()
        with self._lock:
            self._reminded = {key: at for key, at in self._reminded.items() if now - at < REMIND_SECONDS}
            if number in self._reminded:
                raise Refused(HTTPStatus.TOO_MANY_REQUESTS, "too_soon")
            self._reminded[number] = now
        keys = {key for key in sessions if isinstance(key, str)}
        count = 0
        try:
            count = self.db.remind(number, keys, waking.wakeable_keys(found, wake))
        except lifetime.NotRemindable as exc:
            raise Refused(HTTPStatus.CONFLICT, exc.code) from None
        finally:
            if not count:  # nothing was reminded: the next try is not too soon
                with self._lock:
                    self._reminded.pop(number, None)
        return count

    def _recipients(self, to: str, reply_to: int | None) -> list[waking.Recipient]:
        """Return who a message of the user to `to` reaches, or refuse as sending would."""
        if not to:
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
        if is_user(to):
            raise Refused(HTTPStatus.NOT_FOUND, "unknown_recipient")
        try:
            with self.db.reading() as conn:
                return waking.recipients(conn, to, self.db.clock(), self.daemons, reply_to)
        except topics.UnknownTopic:
            raise Refused(HTTPStatus.NOT_FOUND, "unknown_topic") from None
        except address.SharedAddress:
            raise Refused(HTTPStatus.CONFLICT, "ambiguous_recipient") from None
        except address.UnknownAddress:
            raise Refused(HTTPStatus.NOT_FOUND, "unknown_recipient") from None
        except ValueError:
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request") from None

    def _post(self, path: str, body: dict[str, Any], headers: Message) -> Response:
        self._check_origin(headers)
        if path == "/web/login":
            return self._login(str(body.get("code") or ""), headers)
        secret = self._signed_in(headers)
        if path == "/web/logout":
            with self.db.transaction() as conn:
                conn.execute("DELETE FROM web_sessions WHERE secret_hash = ?", (secret,))
            return _json({}, cookie=self._set_cookie("", 0, headers))
        if path == "/web/seen":
            view, last = self._view(body.get("view")), _number(body.get("last"))
            with self.db.transaction() as conn:
                feed.mark_seen(conn, view, last, self.db.clock(), archived=body.get("archived") is not False)
            return _json({})
        if path == "/web/hide":
            wait, reply = body.get("wait"), body.get("reply")
            if [type(wait), type(reply)] not in ([int, type(None)], [type(None), int]):
                raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
            with self.db.transaction() as conn:
                user_waits.hide(conn, wait, reply)
            return _json({})
        if path == "/web/send":
            return _json({"id": self._send(body)})
        if path == "/web/remind":
            return _json({"reminded": self._remind(body)})
        if path == "/web/settle":
            number = body.get("message")
            if type(number) is not int:
                raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
            if not self.db.settle(number):
                raise Refused(HTTPStatus.NOT_FOUND, "not_found")
            return _json({})
        if path == "/web/topic":
            self._choose_topic(body)
            return _json({})
        if path == "/web/close":
            number = body.get("conversation")
            if type(number) is not int:
                raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
            with self.db.transaction() as conn:
                lifetime.close_conversation(conn, number, self.db.clock())
            return _json({})
        raise Refused(HTTPStatus.NOT_FOUND, "not_found")

    def _choose_topic(self, body: dict[str, Any]) -> None:
        """Place a session in a topic, remove it, or give the choice back to its agent."""
        key, name, choice = (body.get(field) for field in ("session", "topic", "choice"))
        member = {"member": True, "left": False, "agent": None}
        if not isinstance(key, str) or not isinstance(name, str) or not isinstance(choice, str) or choice not in member:
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
        try:
            topic = topics.normalize_topic(name)
        except ValueError:
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request") from None
        with self.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM agents WHERE session_key = ?", (key,)).fetchone() is None:
                raise Refused(HTTPStatus.NOT_FOUND, "not_found")
            topics.set_by_user(conn, key, topic, member[choice], self.db.clock())

    def _send(self, body: dict[str, Any]) -> int:
        """Send a message of the user, and return its number."""
        to, text, expects, reply_to = (body.get(name) for name in ("to", "body", "expects_reply", "reply_to"))
        if (
            not isinstance(to, str)
            or not to
            or (expects or "") not in EXPECTS
            or type(reply_to) not in (int, type(None))
        ):
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
        if not isinstance(text, str) or not text.strip():
            raise Refused(HTTPStatus.BAD_REQUEST, "empty_message")
        is_group = to == "all" or to.startswith("#")
        with self.db.reading() as conn:
            known = conn.execute("SELECT 1 FROM agents WHERE agent_id = ?", (to,)).fetchone()
            if not is_group and (is_user(to) or known is None):
                raise Refused(HTTPStatus.NOT_FOUND, "unknown_recipient")
            if (
                reply_to is not None
                and conn.execute("SELECT 1 FROM messages WHERE id = ?", (reply_to,)).fetchone() is None
            ):
                raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
        wake = body.get("wake")
        if wake not in (None, False) and not isinstance(wake, list):
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")  # a page from before the announced keys
        keys = waking.wakeable_keys(self._recipients(to, reply_to), wake) if wake else set()
        try:
            message = self.db.send_message(
                USER, to, text.strip(), reply_to=reply_to, expects_reply=expects or "", wake_keys=keys
            )
        except topics.UnknownTopic:
            raise Refused(HTTPStatus.NOT_FOUND, "unknown_topic") from None
        except ValueError:
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request") from None
        return int(message["id"])

    @staticmethod
    def _file(name: str) -> Response:
        path = _FILES.get(name)
        if path is None:
            raise Refused(HTTPStatus.NOT_FOUND, "not_found")
        return Response(
            HTTPStatus.OK, path.read_bytes(), {"Content-Type": _TYPES[path.suffix], "Cache-Control": "no-cache"}
        )

    def _view(self, name: object) -> feed.View:
        """Read "all", "topic:…", "conversation:…", "session:…", "sent:…" or "received:…"."""
        if name == "all":
            return "all", ""
        kind, _, value = name.partition(":") if isinstance(name, str) else ("", "", "")
        if kind in ("session", "sent", "received") and value:
            return kind, value
        if kind == "conversation":
            return kind, str(_number(value))
        if kind != "topic":
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
        try:
            with self.db.reading() as conn:
                return kind, topics.require_topic(conn, value, self.db.clock())
        except topics.UnknownTopic:
            raise Refused(HTTPStatus.NOT_FOUND, "unknown_topic") from None
        except ValueError:
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request") from None

    @staticmethod
    def _check_origin(headers: Message) -> None:
        """Refuse an action sent by another site that is open in the same browser."""
        origin = urlsplit(headers.get("Origin") or "")
        schemes = ("https",) if headers.get("X-Forwarded-Proto") == "https" else ("http", "https")
        if origin.scheme not in schemes or not origin.netloc or origin.netloc != headers.get("Host"):
            raise Refused(HTTPStatus.FORBIDDEN, "other_site")

    def _signed_in(self, headers: Message) -> str:
        """Return the hash of the browser's secret, or refuse."""
        try:
            cookie = SimpleCookie(headers.get("Cookie") or "").get(self.cookie)
        except CookieError:
            cookie = None
        if cookie is not None and cookie.value:
            secret = _hash(cookie.value)
            with self.db.reading() as conn:
                row = conn.execute("SELECT expires_at FROM web_sessions WHERE secret_hash = ?", (secret,)).fetchone()
            if row is not None and float(row["expires_at"]) >= self.db.clock():
                return secret
        raise Refused(HTTPStatus.UNAUTHORIZED, "signed_out")

    def _login(self, code: str, headers: Message) -> Response:
        now = self.db.clock()
        with self._lock:
            expiry = self._links.pop(_hash(code), 0.0)
        if expiry < now:
            raise Refused(HTTPStatus.FORBIDDEN, "link_invalid")
        secret = secrets.token_urlsafe(32)
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM web_sessions WHERE expires_at < ?", (now,))
            conn.execute(
                "INSERT INTO web_sessions (secret_hash, created_at, expires_at) VALUES (?, ?, ?)",
                (_hash(secret), now, now + SIGNED_IN_SECONDS),
            )
            feed.mark_existing_seen(conn, now)
        return _json({}, cookie=self._set_cookie(secret, SIGNED_IN_SECONDS, headers))

    def _set_cookie(self, value: str, max_age: int, headers: Message) -> str:
        cookie = f"{self.cookie}={value}; Max-Age={max_age}; Path=/; HttpOnly; SameSite=Strict"
        # `tailscale serve` terminates HTTPS and says so
        return f"{cookie}; Secure" if headers.get("X-Forwarded-Proto") == "https" else cookie
