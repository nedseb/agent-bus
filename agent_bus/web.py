"""The web page: its files, the sign-in of browsers, and its data. `server.py` dispatches to it.

Two doors that never mix: `/web/…` needs a signed-in browser, `/api/…` the token shared by the agents.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from email.message import Message
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import feed, topics, user_waits
from .db import AgentBusDB

LINK_SECONDS = 300.0
SIGNED_IN_SECONDS = 30 * 86400
MAX_IDS = 500

_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}
# Only these files are served: a path received from a browser is never opened
_FILES = {p.name: p for p in (Path(__file__).parent / "web").iterdir() if p.suffix in _TYPES}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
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


def _numbers(values: object) -> list[int]:
    if not isinstance(values, list):
        raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
    try:
        return [int(value) for value in values[:MAX_IDS]]
    except (TypeError, ValueError):
        raise Refused(HTTPStatus.BAD_REQUEST, "bad_request") from None


class WebPage:
    """Answers the requests of browsers. Links live in memory, signed-in browsers in the database."""

    def __init__(self, db: AgentBusDB, port: int) -> None:
        self.db = db
        self.cookie = f"agent_bus_{port}"  # cookies ignore ports: two buses on a machine need two names
        self._links: dict[str, float] = {}
        self._lock = threading.Lock()

    # Called with the shared token, through /api/

    def create_link(self) -> str:
        """Return a code that signs one browser in."""
        code, now = secrets.token_urlsafe(32), time.time()
        with self._lock:
            self._links = {key: expiry for key, expiry in self._links.items() if expiry >= now}
            self._links[_hash(code)] = now + LINK_SECONDS
        return code

    def sign_out_all(self) -> int:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM web_sessions WHERE expires_at < ?", (time.time(),))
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
            view, topic = self._view(query)
            with self.db.reading() as conn:
                response = _json(feed.state(conn, view, topic))
            tag = f'"{hashlib.sha256(response.body).hexdigest()[:32]}"'
            if headers.get("If-None-Match") == tag:
                response = Response(HTTPStatus.NOT_MODIFIED)
            response.headers["ETag"] = tag
            return response
        if path == "/web/messages":
            if "ids" in query:
                numbers = _numbers(query["ids"][0].split(","))
                with self.db.reading() as conn:
                    return _json(feed.by_number(conn, numbers, time.time()))
            before = _numbers(query.get("before"))
            _, topic = self._view(query)
            with self.db.reading() as conn:
                return _json(feed.page(conn, topic, before[0], time.time()))
        raise Refused(HTTPStatus.NOT_FOUND, "not_found")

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
            numbers = _numbers(body.get("ids"))
            with self.db.transaction() as conn:
                feed.mark_seen(conn, numbers, time.time())
            return _json({})
        if path == "/web/hide":
            wait, reply = body.get("wait"), body.get("reply")
            if [type(wait), type(reply)] not in ([int, type(None)], [type(None), int]):
                raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
            with self.db.transaction() as conn:
                user_waits.hide(conn, wait, reply)
            return _json({})
        raise Refused(HTTPStatus.NOT_FOUND, "not_found")

    @staticmethod
    def _file(name: str) -> Response:
        path = _FILES.get(name)
        if path is None:
            raise Refused(HTTPStatus.NOT_FOUND, "not_found")
        return Response(
            HTTPStatus.OK, path.read_bytes(), {"Content-Type": _TYPES[path.suffix], "Cache-Control": "no-cache"}
        )

    def _view(self, query: Mapping[str, list[str]]) -> tuple[str, str]:
        view = query.get("view", ["all"])[0]
        if view in ("all", "waiting"):
            return view, ""
        if not view.startswith("topic:"):
            raise Refused(HTTPStatus.BAD_REQUEST, "bad_request")
        try:
            with self.db.reading() as conn:
                return "topic", topics.require_topic(conn, view.removeprefix("topic:"))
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
            if row is not None and float(row["expires_at"]) >= time.time():
                return secret
        raise Refused(HTTPStatus.UNAUTHORIZED, "signed_out")

    def _login(self, code: str, headers: Message) -> Response:
        now = time.time()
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
