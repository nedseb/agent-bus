"""Tests for the web page: the reserved name, the sign-in and the data it shows."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from agent_bus import open_page
from agent_bus.client import AgentBusClient, AgentBusError
from agent_bus.db import AgentBusDB
from agent_bus.server import AgentBusHTTPServer

DAY = 86400.0
TOKEN = "shared-token"


class Reply:
    def __init__(self, response: http.client.HTTPResponse) -> None:
        self.status = response.status
        self.headers = response.headers
        self.raw = response.read()

    @property
    def json(self) -> dict[str, Any]:
        data = json.loads(self.raw)
        assert isinstance(data, dict)
        return data


class WebTestCase(unittest.TestCase):
    """A real server on a temporary database, and a minimal browser."""

    def setUp(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.base = Path(tmpdir.name)
        self.db = AgentBusDB(self.base / "bus.db")
        self.log = io.StringIO()
        redirect = contextlib.redirect_stderr(self.log)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.start()
        self.config = self.base / "config.json"
        self.config.write_text(json.dumps({"url": self.url, "token": TOKEN}))
        self.bus = AgentBusClient(config_path=str(self.config))

    def start(self, port: int = 0) -> None:
        self.server = AgentBusHTTPServer(("127.0.0.1", port), self.db, TOKEN)
        self.port = int(self.server.server_address[1])
        self.host = f"127.0.0.1:{self.port}"
        self.url = f"http://{self.host}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def restart(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.db = AgentBusDB(self.base / "bus.db")
        self.start(self.port)

    def request(
        self,
        method: str,
        path: str,
        body: Any = None,
        cookie: str = "",
        origin: str | None = "same",
        token: str = "",
        **headers: str,
    ) -> Reply:
        sent = {name.replace("_", "-"): value for name, value in headers.items()}
        if origin is not None and method != "GET":
            sent["Origin"] = self.url if origin == "same" else origin
        if cookie:
            sent["Cookie"] = cookie
        if token:
            sent["Authorization"] = f"Bearer {token}"
        data = None if body is None else json.dumps(body)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=data, headers=sent)
            return Reply(connection.getresponse())
        finally:
            connection.close()

    def code(self) -> str:
        return self.bus.create_web_link()

    def sign_in(self) -> str:
        """Sign a browser in and return its cookie."""
        reply = self.request("POST", "/web/login", {"code": self.code()})
        self.assertEqual(reply.status, 200, reply.raw)
        return str(reply.headers["Set-Cookie"]).split(";")[0]

    def state(self, cookie: str, view: str = "all") -> dict[str, Any]:
        reply = self.request("GET", f"/web/state?view={view}", cookie=cookie)
        self.assertEqual(reply.status, 200, reply.raw)
        return reply.json

    def session(self, agent_id: str, sid: str = "", repo: str = "steamicc", status: str = "", task: str = "") -> None:
        metadata = {"session_id": sid or agent_id}
        self.db.register_agent(agent_id, agent_id.split("@")[0], "h", repo, task, status or "active", metadata)

    def execute(self, sql: str, *args: object) -> list[tuple[Any, ...]]:
        conn = sqlite3.connect(self.base / "bus.db")
        with conn:
            rows = conn.execute(sql, args).fetchall()
        conn.close()
        return rows


class ReservedNameTest(WebTestCase):
    def test_no_route_of_the_agents_accepts_the_name_of_the_user(self) -> None:
        self.session("claude@h:a")
        sent = self.db.send_message("claude@h:a", "claude@h:a", "x")
        before = self.execute("SELECT * FROM agents"), self.execute("SELECT * FROM messages")
        for name in ("user", "User", " USER "):
            quoted = name.replace(" ", "%20")
            calls: list[tuple[str, str, Any]] = [
                ("GET", f"/api/inbox?agent_id={quoted}", None),
                ("GET", f"/api/inbox?agent_id=claude@h:a&session_id={quoted}", None),
                ("GET", f"/api/messages?agent_id={quoted}", None),
                ("POST", "/api/agents/register", {"agent_id": name}),
                ("POST", "/api/agents/register", {"agent_id": "claude@h:z", "previous_id": name}),
                ("POST", "/api/agents/register", {"agent_id": "claude@h:z", "metadata": {"session_id": name}}),
                ("POST", "/api/agents/status", {"agent_id": name, "status": "idle"}),
                ("POST", "/api/agents/status", {"agent_id": "a", "status": "x", "metadata": {"session_id": name}}),
                ("POST", "/api/topics/join", {"agent_id": name, "topic": "wiki", "create": True}),
                ("POST", "/api/topics/leave", {"agent_id": name, "topic": "steamicc"}),
                ("POST", "/api/messages", {"from_agent": name, "to_agent": "claude@h:a", "body": "x"}),
                ("POST", "/api/messages/claim", {"agent_id": name, "message_ids": [sent["id"]]}),
                ("POST", "/api/messages/release", {"agent_id": name, "message_ids": [sent["id"]]}),
                ("POST", "/api/messages/ack", {"agent_id": name, "message_ids": [sent["id"]]}),
                ("POST", "/api/wake/note", {"agent_id": name, "handled_messages": [], "since_ts": 0}),
            ]
            for method, path, body in calls:
                with self.subTest(name=name, path=path, body=body):
                    reply = self.request(method, path, body, token=TOKEN)
                    self.assertEqual(reply.status, 400, reply.raw)
                    self.assertIn("reserved for the user", reply.json["error"])
        self.assertEqual((self.execute("SELECT * FROM agents"), self.execute("SELECT * FROM messages")), before)
        self.assertEqual(self.execute("SELECT * FROM message_reads"), [])

    def test_messages_to_the_user_are_refused_for_now(self) -> None:
        for name in ("user", " User "):
            with self.assertRaisesRegex(AgentBusError, "Ask the user in your own window"):
                self.bus.send_message("claude@h:a", name, "May I?")
        self.assertEqual(self.execute("SELECT * FROM messages"), [])


class SignInTest(WebTestCase):
    def test_a_link_works_once(self) -> None:
        code = self.code()
        self.assertEqual(self.request("POST", "/web/login", {"code": code}).status, 200)
        again = self.request("POST", "/web/login", {"code": code})
        self.assertEqual((again.status, again.json), (403, {"error": "link_invalid"}))
        self.assertIsNone(again.headers["Set-Cookie"])

    def test_a_link_expires_after_five_minutes(self) -> None:
        for delay, status in ((299, 200), (301, 403)):
            code = self.code()
            with mock.patch("agent_bus.web.time.time", return_value=time.time() + delay):
                self.assertEqual(self.request("POST", "/web/login", {"code": code}).status, status)

    def test_a_restart_cancels_links_and_keeps_browsers(self) -> None:
        cookie, code = self.sign_in(), self.code()
        self.restart()
        self.state(cookie)
        self.assertEqual(self.request("POST", "/web/login", {"code": code}).status, 403)

    def test_a_browser_stays_signed_in_for_30_days(self) -> None:
        cookie = self.sign_in()
        for days, status in ((29.9, 200), (30.1, 401)):
            with mock.patch("agent_bus.web.time.time", return_value=time.time() + days * DAY):
                self.assertEqual(self.request("GET", "/web/state", cookie=cookie).status, status)

    def test_cookie_attributes(self) -> None:
        local = self.request("POST", "/web/login", {"code": self.code()}).headers["Set-Cookie"]
        self.assertIn(f"agent_bus_{self.port}=", local)
        for attribute in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=2592000"):
            self.assertIn(attribute, local)
        self.assertNotIn("Secure", local)
        secure = self.request(
            "POST", "/web/login", {"code": self.code()}, origin=f"https://{self.host}", X_Forwarded_Proto="https"
        )
        self.assertIn("Secure", secure.headers["Set-Cookie"])

    def test_secrets_are_neither_stored_nor_logged(self) -> None:
        code = self.code()
        cookie = str(self.request("POST", "/web/login", {"code": code}).headers["Set-Cookie"]).split(";")[0]
        secret = cookie.split("=", 1)[1]
        self.state(cookie)
        stored = b"".join(p.read_bytes() for p in self.base.glob("bus.db*"))
        for value in (code, secret, TOKEN):
            self.assertGreaterEqual(len(value), 12)
            self.assertNotIn(value.encode(), stored)
            self.assertNotIn(value, self.log.getvalue())
        self.assertIn("/web/login", self.log.getvalue())

    def test_the_data_needs_a_signed_in_browser(self) -> None:
        for path in ("/web/state", "/web/messages?before=5"):
            for token in ("", TOKEN):
                reply = self.request("GET", path, token=token)
                self.assertEqual((reply.status, reply.json), (401, {"error": "signed_out"}))
            stranger = self.request("GET", path, cookie=f"agent_bus_{self.port}=guess")
            self.assertEqual(stranger.status, 401)
        for path in ("/web/seen", "/web/logout"):
            self.assertEqual(self.request("POST", path, {"ids": [1]}, token=TOKEN).status, 401)

    def test_a_browser_cannot_use_the_routes_of_the_agents(self) -> None:
        cookie = self.sign_in()
        self.assertEqual(self.request("GET", "/api/agents", cookie=cookie).status, 401)
        self.assertEqual(self.request("POST", "/api/web/links", {}, cookie=cookie).status, 401)
        self.assertEqual(self.request("DELETE", "/api/web/sessions", cookie=cookie).status, 401)

    def test_actions_from_another_site_are_refused(self) -> None:
        cookie, code = self.sign_in(), self.code()
        sent = self.db.send_message("claude@h:a", "codex@h:b", "x")
        for origin in (None, "https://example.com", "null", f"http://127.0.0.1:{self.port + 1}"):
            with self.subTest(origin=origin):
                for path, body in (
                    ("/web/seen", {"ids": [sent["id"]]}),
                    ("/web/logout", {}),
                    ("/web/login", {"code": code}),
                ):
                    reply = self.request("POST", path, body, cookie=cookie, origin=origin)
                    self.assertEqual((reply.status, reply.json), (403, {"error": "other_site"}))
        self.assertFalse(self.state(cookie)["messages"][0]["seen"])
        self.assertEqual(self.request("POST", "/web/login", {"code": code}).status, 200)

    def test_the_origin_is_complete_and_uses_the_same_protocol(self) -> None:
        cookie = self.sign_in()
        for origin, headers in (
            (f"http://{self.host}", {"X_Forwarded_Proto": "https"}),
            ("http://", {"Host": ""}),
        ):
            with self.subTest(origin=origin):
                reply = self.request("POST", "/web/seen", {"ids": []}, cookie=cookie, origin=origin, **headers)
                self.assertEqual((reply.status, reply.json), (403, {"error": "other_site"}))

    def test_signing_out(self) -> None:
        first, second, third = self.sign_in(), self.sign_in(), self.sign_in()
        out = self.request("POST", "/web/logout", {}, cookie=first)
        self.assertEqual(out.status, 200)
        self.assertIn("Max-Age=0", out.headers["Set-Cookie"])
        self.assertEqual(self.request("GET", "/web/state", cookie=first).status, 401)
        self.state(second)
        self.assertEqual(self.bus.sign_out_browsers(), 2)
        for cookie in (second, third):
            self.assertEqual(self.request("GET", "/web/state", cookie=cookie).status, 401)

    def test_bad_requests_get_a_code(self) -> None:
        cookie = self.sign_in()
        for method, path, body, status, error in (
            ("POST", "/web/seen", {"ids": "1"}, 400, "bad_request"),
            ("POST", "/web/seen", {"ids": ["x"]}, 400, "bad_request"),
            ("POST", "/web/login", {}, 403, "link_invalid"),
            ("POST", "/web/login", {"code": "é"}, 403, "link_invalid"),
            ("GET", "/web/state?view=topic:nowhere", None, 404, "unknown_topic"),
            ("GET", "/web/state?view=%23%23", None, 400, "bad_request"),
            ("GET", "/web/messages?before=x", None, 400, "bad_request"),
            ("GET", "/web/messages?ids=1,x", None, 400, "bad_request"),
            ("GET", "/web/nothing", None, 404, "not_found"),
            ("POST", "/web/nothing", {}, 404, "not_found"),
        ):
            with self.subTest(path=path, body=body):
                reply = self.request(method, path, body, cookie=cookie)
                self.assertEqual((reply.status, reply.json), (status, {"error": error}))


class StaticFilesTest(WebTestCase):
    def test_the_page_is_served_without_signing_in(self) -> None:
        for path, kind in (
            ("/", "text/html; charset=utf-8"),
            ("/login", "text/html; charset=utf-8"),
            ("/static/app.js", "text/javascript; charset=utf-8"),
            ("/static/style.css", "text/css; charset=utf-8"),
            ("/static/icon.svg", "image/svg+xml"),
        ):
            reply = self.request("GET", path)
            self.assertEqual((reply.status, reply.headers["Content-Type"]), (200, kind), path)
            self.assertNotIn(TOKEN.encode(), reply.raw)

    def test_security_headers(self) -> None:
        for path in ("/", "/static/app.js", "/web/state"):
            headers = self.request("GET", path).headers
            policy = headers["Content-Security-Policy"]
            for rule in ("default-src 'none'", "script-src 'self'", "connect-src 'self'", "frame-ancestors 'none'"):
                self.assertIn(rule, policy)
            self.assertNotIn("unsafe", policy)
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.request("GET", "/web/state").headers["Cache-Control"], "no-store")

    def test_no_inline_code_and_nothing_from_elsewhere(self) -> None:
        page = self.request("GET", "/").raw.decode()
        self.assertNotRegex(page, r"<style|style=|\son\w+=|https?://")
        self.assertNotRegex(page, r"<script(?![^>]*\ssrc=)")

    def test_other_paths_are_refused(self) -> None:
        for path in ("/static/../web.py", "/static/%2e%2e/web.py", "/static/..%2fweb.py", "/static/x.js"):
            self.assertEqual(self.request("GET", path).status, 404, path)


class OpenCommandTest(WebTestCase):
    def run_command(self, *args: str) -> tuple[str, mock.MagicMock]:
        out = io.StringIO()
        with (
            mock.patch("agent_bus.open_page.webbrowser.open", return_value=True) as browser,
            contextlib.redirect_stdout(out),
        ):
            open_page.main(["--config", str(self.config), *args])
        return out.getvalue(), browser

    def test_opens_a_link_that_signs_in(self) -> None:
        out, browser = self.run_command()
        link = browser.call_args.args[0]
        self.assertTrue(link.startswith(f"{self.url}/login#"))
        self.assertNotIn(link, out)
        self.assertEqual(self.request("POST", "/web/login", {"code": link.split("#")[1]}).status, 200)

    def test_prints_a_link_for_another_address(self) -> None:
        out, browser = self.run_command("--print", "--url", "https://pc.example.ts.net:8765/")
        browser.assert_not_called()
        self.assertRegex(out, r"(?m)^https://pc\.example\.ts\.net:8765/login#[\w-]{40,}$")

    def test_prints_the_link_when_no_browser_opens(self) -> None:
        out = io.StringIO()
        with (
            mock.patch("agent_bus.open_page.webbrowser.open", return_value=False),
            contextlib.redirect_stdout(out),
        ):
            open_page.main(["--config", str(self.config)])
        self.assertIn(f"{self.url}/login#", out.getvalue())

    def test_signs_every_browser_out(self) -> None:
        cookie = self.sign_in()
        out, _ = self.run_command("--sign-out-all")
        self.assertIn("1 browser", out)
        self.assertEqual(self.request("GET", "/web/state", cookie=cookie).status, 401)

    def test_refuses_an_address_that_is_not_one(self) -> None:
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_command("--url", "javascript:alert(1)")


class FeedTest(WebTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.session("claude@h:a", "sa", task="docs")
        self.session("codex@h:b", "sb", repo="wiki", status="idle")
        self.cookie = self.sign_in()

    def age(self, message_id: int, seconds: float) -> None:
        self.execute("UPDATE messages SET created_at = created_at - ? WHERE id = ?", seconds, message_id)

    def send(self, sender: str, target: str, body: str = "x", **fields: Any) -> int:
        return int(self.db.send_message(sender, target, body, **fields)["id"])

    def ids(self, view: str = "all") -> list[int]:
        return [m["id"] for m in self.state(self.cookie, view)["messages"]]

    def test_views(self) -> None:
        self.db.join_topic("claude@h:a", "wiki")
        self.db.join_topic("claude@h:a", "steamicc")
        topic = self.send("claude@h:a", "#wiki")
        everyone = self.send("claude@h:a", "all")
        self.assertEqual(self.ids(), [topic, everyone])
        self.assertEqual(self.ids("topic:wiki"), [topic])
        self.assertEqual(self.ids("topic:steamicc"), [])
        message = self.state(self.cookie, "topic:wiki")["messages"][0]
        self.assertEqual((message["from"], message["to"], message["topic"]), ("claude@h:a", "#wiki", "wiki"))
        self.assertEqual(message["status"]["state"], "unread")
        self.assertEqual([r["agent_id"] for r in message["status"]["recipients"]], ["codex@h:b"])

    def test_sessions_and_their_state(self) -> None:
        self.session("antigravity@h:c", "sc", repo="")
        self.session("claude@h:busy", "sd", status="busy")
        self.session("claude@h:watch", "se", status="idle")
        self.db.touch_agent("claude@h:watch", metadata_update={"watching_at": time.time()})
        self.session("claude@h:off", "sf")
        self.session("claude@h:old", "sg")
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = 'claude@h:off'", time.time() - 2 * DAY)
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = 'claude@h:old'", time.time() - 31 * DAY)
        state = self.state(self.cookie)
        sessions = {s["id"]: s for s in state["sessions"]}
        self.assertEqual(
            {name: s["state"] for name, s in sessions.items()},
            {
                "claude@h:a": "idle",
                "codex@h:b": "idle",
                "antigravity@h:c": "idle",
                "claude@h:busy": "working",
                "claude@h:watch": "watching",
                "claude@h:off": "offline",
            },
        )
        self.assertEqual(sessions["antigravity@h:c"]["topics"], [])
        self.assertEqual(sessions["codex@h:b"]["topics"], ["wiki"])
        first = self.execute("SELECT registered_at FROM agents WHERE agent_id = 'claude@h:a'")[0][0]
        self.assertEqual(
            state["agents"]["claude@h:a"],
            {
                "session": "sa",
                "client": "claude",
                "machine": "h",
                "folder": "steamicc",
                "task": "docs",
                "title": "",
                "since": first,
            },
        )
        self.assertIn("claude@h:old", state["agents"])  # old messages still need its name

    def test_a_renamed_session_is_listed_once(self) -> None:
        self.db.register_agent("claude@h:new", "claude", "h", previous_id="claude@h:a")
        state = self.state(self.cookie)
        self.assertEqual(sorted(s["id"] for s in state["sessions"]), ["claude@h:new", "codex@h:b"])
        agents = state["agents"]
        self.assertEqual(agents["claude@h:new"]["since"], agents["claude@h:a"]["since"])
        self.assertEqual(state["agents"]["claude@h:a"]["session"], state["agents"]["claude@h:new"]["session"])

    def test_nothing_is_sent_again_when_nothing_changed(self) -> None:
        self.send("claude@h:a", "codex@h:b")
        first = self.request("GET", "/web/state", cookie=self.cookie)
        self.db.touch_agent("claude@h:a")  # a contact alone changes nothing on the page
        same = self.request("GET", "/web/state", cookie=self.cookie, If_None_Match=first.headers["ETag"])
        self.assertEqual((same.status, same.raw), (304, b""))
        self.db.fetch_inbox("codex@h:b")
        changed = self.request("GET", "/web/state", cookie=self.cookie, If_None_Match=first.headers["ETag"])
        self.assertEqual((changed.status, changed.json["messages"][0]["status"]["state"]), (200, "read"))

    def test_waiting_requests(self) -> None:
        info = self.send("claude@h:a", "codex@h:b")
        waiting = self.send("claude@h:a", "codex@h:b", expects_reply="one")
        approval = self.send("claude@h:a", "codex@h:b", expects_reply="one")
        hold = self.send("codex@h:b", "claude@h:a", reply_to=approval, awaiting_user=True)
        answered = self.send("claude@h:a", "codex@h:b", expects_reply="one")
        self.send("codex@h:b", "claude@h:a", reply_to=answered)
        closed = self.send("claude@h:a", "codex@h:b", expects_reply="one")
        self.db.close_request(closed)
        old = self.send("claude@h:a", "codex@h:b", expects_reply="one")
        self.age(old, 25 * 3600)

        state = self.state(self.cookie, "waiting")
        requests = [m for m in state["messages"] if m["expects_reply"]]
        self.assertEqual([m["id"] for m in requests], [waiting, approval, old])
        self.assertEqual([m["older"] for m in requests], [False, False, True])
        self.assertIn(hold, [m["id"] for m in state["messages"]])
        self.assertNotIn(info, [m["id"] for m in state["messages"]])
        for view in ("all", "waiting"):
            summary = self.state(self.cookie, view)["waiting"]
            self.assertEqual(summary["count"], 2)
            self.assertEqual(summary["approvals"], [{"request": approval, "reply": hold, "agent": "codex@h:b"}])

    def test_activity_brings_a_request_back(self) -> None:
        old = self.send("claude@h:a", "codex@h:b", expects_reply="one")
        self.age(old, 48 * 3600)
        self.assertEqual(self.state(self.cookie)["waiting"]["count"], 0)
        self.send("codex@h:b", "claude@h:a", reply_to=old, awaiting_user=True)
        state = self.state(self.cookie, "waiting")
        self.assertEqual((state["waiting"]["count"], state["messages"][0]["older"]), (1, False))

    def test_older_messages(self) -> None:
        sent = [self.send("claude@h:a", "codex@h:b", str(i)) for i in range(500)]
        state = self.state(self.cookie)
        found = [m["id"] for m in state["messages"]]
        self.assertEqual((len(found), state["has_older"]), (200, True))
        more = True
        while more:
            page = self.request("GET", f"/web/messages?view=all&before={found[0]}", cookie=self.cookie).json
            found, more = [m["id"] for m in page["messages"]] + found, page["has_older"]
        self.assertEqual(found, sent)

    def test_messages_by_number(self) -> None:
        first, second = self.send("claude@h:a", "codex@h:b"), self.send("claude@h:a", "codex@h:b")
        page = self.request("GET", f"/web/messages?ids={second},{first},999", cookie=self.cookie).json
        self.assertEqual([m["id"] for m in page["messages"]], [first, second])

    def test_seen_everywhere_and_never_read_for_the_recipient(self) -> None:
        sent = self.send("claude@h:a", "#wiki")
        other = self.sign_in()
        for cookie in (self.cookie, other):
            state = self.state(cookie)
            self.assertEqual((state["unseen"], {t["name"]: t["unseen"] for t in state["topics"]}["wiki"]), (1, 1))
        self.assertEqual(self.request("POST", "/web/seen", {"ids": [sent, 999]}, cookie=self.cookie).status, 200)
        for cookie in (self.cookie, other):
            state = self.state(cookie, "topic:wiki")
            self.assertEqual((state["unseen"], state["messages"][0]["seen"]), (0, True))
            self.assertEqual(state["messages"][0]["status"]["state"], "unread")
        self.assertEqual(len(self.db.fetch_inbox("codex@h:b")), 1)

    def test_10000_messages_stay_fast(self) -> None:
        now = time.time()
        conn = sqlite3.connect(self.base / "bus.db")
        with conn:
            conn.executemany(
                """INSERT INTO messages (from_agent, to_agent, body, created_at, topic, expects_reply, from_key, to_key)
                VALUES ('claude@h:a', ?, 'some text', ?, 'wiki', ?, 'sa', ?)""",
                [
                    (
                        "#wiki" if i % 3 else "codex@h:b",
                        now - (10000 - i) * 60,
                        "one" if i % 2 else "",
                        "" if i % 3 else "sb",
                    )
                    for i in range(10000)
                ],
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, session_key, agent_id) "
                "SELECT m.id, s.k, s.n FROM messages m, (SELECT 'sb' AS k, 'codex@h:b' AS n UNION SELECT 'sc', 'x' "
                "UNION SELECT 'sd', 'y' UNION SELECT 'se', 'z') s WHERE m.to_agent = '#wiki'"
            )
        conn.close()
        for view in ("all", "waiting"):
            durations = []
            for _ in range(5):
                start = time.perf_counter()
                self.state(self.cookie, view)
                durations.append(time.perf_counter() - start)
            # The target is 100 ms on a workstation; leave room for a loaded CI machine
            self.assertLess(min(durations), 0.4, view)


class FirstSignInTest(WebTestCase):
    def test_messages_older_than_the_first_sign_in_are_seen(self) -> None:
        self.db.send_message("claude@h:a", "codex@h:b", "before")
        cookie = self.sign_in()
        self.assertEqual(self.state(cookie)["unseen"], 0)
        self.db.send_message("claude@h:a", "codex@h:b", "after")
        self.assertEqual(self.state(self.sign_in())["unseen"], 1)


if __name__ == "__main__":
    unittest.main()
