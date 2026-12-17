"""Lightweight HTTP client for agent-bus (pure Python stdlib)."""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, TypedDict, Unpack

from .config import load_config
from .operations import SEND
from .session_state import ONLINE_SECONDS
from .titles import TITLE_HEADER
from .user_waits import USER_WROTE_HEADER

SESSION_HEADER = "X-Agent-Bus-Session"
PROCESS_HEADER = "X-Agent-Bus-Process"


class AgentBusError(RuntimeError):
    """Raised when communicating with the central agent-bus server fails."""


class UnknownTopicError(AgentBusError):
    """Raised when a topic does not exist; `topics` lists those that do."""

    def __init__(self, message: str, topics: list[str]) -> None:
        super().__init__(message)
        self.topics = topics


def _refusal(detail: str) -> AgentBusError | None:
    """Build the error for a request the server refused, from its JSON body."""
    try:
        data = json.loads(detail)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not data.get("error"):
        return None
    if isinstance(data.get("topics"), list):
        return UnknownTopicError(str(data["error"]), [str(t) for t in data["topics"]])
    return AgentBusError(str(data["error"]))


def _session_headers(title: str | None, user_wrote: float | None) -> dict[str, str]:
    """Say what a hook knows of its session in headers, because servers and proxies write addresses in their logs."""
    headers = {}
    if title is not None:
        headers[TITLE_HEADER] = urllib.parse.quote(title)
    if user_wrote is not None:
        headers[USER_WROTE_HEADER] = f"{user_wrote:.3f}"
    return headers


class Session(TypedDict, total=False):
    """What a session says of itself each time it contacts the bus."""

    client_type: str
    hostname: str
    repo: str
    session_id: str
    cwd: str
    status: str
    title: str | None  # an empty one makes the server forget the title of the conversation
    user_wrote: float | None  # seconds since the user wrote to it


class AgentBusClient:
    """HTTP client talking to the central agent-bus server with Bearer auth.

    `session_id` is the conversation that calls, when it is known: the server works out its address from it, whatever
    the `agent_id` of the request. `process` is the one of its client, which only says whether the session is open.
    """

    def __init__(
        self,
        url: str | None = None,
        token: str | None = None,
        timeout: float | None = None,
        ca_cert: str | None = None,
        config_path: str | None = None,
    ) -> None:
        cfg = load_config(config_path)
        self.url = (url or cfg["url"]).rstrip("/")
        self.token = token if token is not None else cfg["token"]
        self.timeout = timeout if timeout is not None else float(cfg["timeout"])
        self.ca_cert = ca_cert if ca_cert is not None else cfg["ca_cert"]
        self.session_id = ""
        self.process = ""
        self._ssl_ctx: ssl.SSLContext | None = None
        if self.url.startswith("https://"):
            if self.ca_cert:
                self._ssl_ctx = ssl.create_default_context(cafile=self.ca_cert)
            else:
                self._ssl_ctx = ssl.create_default_context()

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        full_url = f"{self.url}{path}"
        if params:
            filtered = {k: str(v) for k, v in params.items() if v is not None and v != ""}
            if filtered:
                full_url += "?" + urllib.parse.urlencode(filtered)

        headers = {**(headers or {}), "Accept": "application/json"}
        if self.session_id:
            headers[SESSION_HEADER] = urllib.parse.quote(self.session_id)
        if self.process:
            headers[PROCESS_HEADER] = urllib.parse.quote(self.process)
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        data: bytes | None = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"

        req = urllib.request.Request(full_url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl_ctx) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except OSError:
                pass
            finally:
                exc.close()
            refusal = _refusal(detail) if exc.code in (400, 409) else None
            if refusal is not None:
                raise refusal from exc
            raise AgentBusError(f"HTTP {exc.code} from {path}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AgentBusError(f"Connection error to {self.url}{path}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise AgentBusError(f"Invalid JSON response from {path}: {exc}") from exc

    def sign_of_life(self, process: str) -> None:
        """Say that a client runs. This is not a contact of its sessions."""
        self._request("POST", "/api/processes", body={"process": process})

    def link_session(self, process: str, session_id: str) -> None:
        """Say which conversation a client shows now. This is not a contact either."""
        self._request("POST", "/api/processes", body={"process": process, "session_id": session_id})

    def create_web_link(self) -> str:
        """Return a single-use code that signs a browser in to the web page."""
        return str(self._request("POST", "/api/web/links", body={})["code"])

    def sign_out_browsers(self) -> int:
        return int(self._request("DELETE", "/api/web/sessions")["signed_out"])

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def register_agent(
        self,
        agent_id: str,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        task: str = "",
        status: str = "active",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        res = self._request(
            "POST",
            "/api/agents/register",
            body={
                "agent_id": agent_id,
                "client_type": client_type,
                "hostname": hostname,
                "repo": repo,
                "task": task,
                "status": status,
                "metadata": metadata or {},
            },
        )
        return res.get("agent", res)

    def set_user_wait(
        self,
        agent_id: str,
        question: str,
        done: bool = False,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
    ) -> None:
        """Report the decision of its user that blocks a session, or that it is over."""
        body = {"agent_id": agent_id, "question": question, "done": done}
        body |= {"client_type": client_type, "hostname": hostname, "repo": repo}
        self._request("POST", "/api/agents/wait", body=body)

    def list_topics(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/topics").get("topics", [])

    def join_topic(self, agent_id: str, topic: str, create: bool = False) -> list[str]:
        """Follow a topic and return those now followed; raise UnknownTopicError unless it exists or `create`."""
        body = {"agent_id": agent_id, "topic": topic, "create": create}
        return self._request("POST", "/api/topics/join", body=body).get("topics", [])

    def leave_topic(self, agent_id: str, topic: str) -> list[str]:
        body = {"agent_id": agent_id, "topic": topic}
        return self._request("POST", "/api/topics/leave", body=body).get("topics", [])

    def list_agents(self, online_only: bool = False) -> list[dict[str, Any]]:
        res = self._request(
            "GET",
            "/api/agents",
            params={"online_only": "1" if online_only else "0"},
        )
        return res.get("agents", [])

    def send_message(
        self,
        from_agent: str,
        to_agent: str,
        body: str,
        subject: str = "",
        reply_to: int | None = None,
        wake: bool = False,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        topic: str = "",
        expects_reply: str = "",
        awaiting_user: bool = False,
    ) -> dict[str, Any]:
        values = {
            "to": to_agent,
            "body": body,
            "subject": subject,
            "reply_to": reply_to,
            "wake": wake,
            "topic": topic,
            "expects_reply": expects_reply,
            "awaiting_user": awaiting_user,
        }
        sender = {"from_agent": from_agent, "client_type": client_type, "hostname": hostname, "repo": repo}
        res = self._request("POST", SEND.route, body={**sender, **SEND.payload(values)})
        msg = res.get("message", res)
        if isinstance(msg, dict) and res.get("warning"):
            msg = dict(msg)
            msg["warning"] = res["warning"]
        return msg

    def take_messages(
        self, agent_id: str, limit: int = 50, wake_notes: bool = False, **session: Unpack[Session]
    ) -> dict[str, Any]:
        """Return `messages`, the `wake_notes` if asked, and what was archived. Show them all.

        `missed` counts the messages that the session will not receive. `unread` holds those that it sent, and that
        nobody read or answered. `topic_notices` says where the user placed the session or removed it.

        The messages are then read, and the server tells the rest only once.
        """
        return self._inbox(agent_id, limit, session, mark_read=True, missed=True, unread=True, wake_notes=wake_notes)

    def watch_messages(self, agent_id: str, limit: int = 50, **session: Unpack[Session]) -> dict[str, Any]:
        """Take the messages, like `take_messages`, and say that a watcher will wake the session for the next ones.

        `unread` and `topic_notices` are left for the next turn: they must not wake the session.
        """
        return self._inbox(agent_id, limit, session, mark_read=True, missed=True, watching=True)

    def offer_messages(
        self, agent_id: str, limit: int = 50, wake_notes: bool = False, **session: Unpack[Session]
    ) -> dict[str, Any]:
        """Return the same as `take_messages`, when some messages may not fit.

        Show `missed`, `unread`, `topic_notices` and `wake_notes`: the server tells them only once.
        The messages stay unread until `ack_messages`, for those that were shown.
        """
        return self._inbox(
            agent_id,
            limit,
            session,
            mark_read=False,
            missed=True,
            unread=True,
            wake_notes=wake_notes,
            consume_meta=True,
        )

    def look_at_messages(self, agent_id: str, limit: int = 50, **session: Unpack[Session]) -> dict[str, Any]:
        """Return `messages`, `missed`, `unread` and `topic_notices`, and change nothing: the next reading returns them again."""
        return self._inbox(agent_id, limit, session, mark_read=False, missed=True, unread=True)

    def give_sign_of_life(self, agent_id: str, **session: Unpack[Session]) -> dict[str, Any]:
        """Say that a session is alive, and leave its messages. Its status changes only if `status` is given."""
        return self._inbox(agent_id, 1, session, mark_read=False)

    def _inbox(
        self,
        agent_id: str,
        limit: int,
        session: Session,
        *,
        mark_read: bool,
        missed: bool = False,
        unread: bool = False,
        wake_notes: bool = False,
        watching: bool = False,
        consume_meta: bool = False,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "agent_id": agent_id,
            "mark_read": "1" if mark_read else "0",
            "limit": str(limit),
            "client_type": session.get("client_type", "unknown"),
            "hostname": session.get("hostname", ""),
            "repo": session.get("repo", ""),
            "session_id": session.get("session_id", ""),
            "cwd": session.get("cwd", ""),
            "status": session.get("status", ""),
            "include_wake_notes": "1" if wake_notes else "0",
            "watching": "1" if watching else "0",
            "include_missed": "1" if missed else "0",
            "include_unread": "1" if unread else "0",
            "include_notices": "1" if unread else "0",  # the same clients show both
        }
        if consume_meta:  # the server otherwise does as for the messages
            params["consume_meta"] = "1"
        headers = _session_headers(session.get("title"), session.get("user_wrote"))
        return self._request("GET", "/api/inbox", params=params, headers=headers)

    def set_status(
        self,
        agent_id: str,
        status: str,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        metadata: dict[str, Any] | None = None,
        title: str | None = None,
        user_wrote: float | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/agents/status",
            body={
                "agent_id": agent_id,
                "status": status,
                "client_type": client_type,
                "hostname": hostname,
                "repo": repo,
                "metadata": metadata or {},
            },
            headers=_session_headers(title, user_wrote),
        )

    def fetch_wake_pending(
        self,
        hostname: str,
        grace_seconds: float = 5.0,
        client_type: str | None = None,
        busy_ttl_seconds: float = ONLINE_SECONDS,
        max_idle_age_seconds: float = 86400.0,
        reminders: bool = False,
    ) -> list[dict[str, Any]]:
        """`reminders` says that the caller handles reminders: each item then lists them under `reminders`."""
        res = self._request(
            "GET",
            "/api/wake/pending",
            params={
                "hostname": hostname,
                "grace_seconds": str(grace_seconds),
                "client_type": client_type or "",
                "busy_ttl_seconds": str(busy_ttl_seconds),
                "max_idle_age_seconds": str(max_idle_age_seconds),
                **({"reminders": "1"} if reminders else {}),
            },
        )
        return res.get("pending", [])

    def claim_reminders(
        self, agent_id: str, reminder_ids: list[int], ttl_seconds: float = 180.0
    ) -> tuple[float, list[int]]:
        res = self._request(
            "POST",
            "/api/reminders/claim",
            body={"agent_id": agent_id, "reminder_ids": reminder_ids, "ttl_seconds": ttl_seconds},
        )
        return float(res.get("claimed_at", 0.0)), list(res.get("claimed_ids", []))

    def release_reminders(self, agent_id: str, reminder_ids: list[int]) -> int:
        res = self._request("POST", "/api/reminders/release", body={"agent_id": agent_id, "reminder_ids": reminder_ids})
        return int(res.get("released", 0))

    def claim_messages(
        self, agent_id: str, message_ids: list[int], ttl_seconds: float = 180.0
    ) -> tuple[float, list[int]]:
        res = self._request(
            "POST",
            "/api/messages/claim",
            body={
                "agent_id": agent_id,
                "message_ids": message_ids,
                "ttl_seconds": ttl_seconds,
            },
        )
        # Servers up to 1.1 do not say which messages were claimed
        return float(res.get("claimed_at", 0.0)), list(res.get("claimed_ids", message_ids))

    def release_claims(
        self,
        agent_id: str,
        message_ids: list[int],
        only_if_no_reply_since: float | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "agent_id": agent_id,
            "message_ids": message_ids,
        }
        if only_if_no_reply_since is not None:
            payload["only_if_no_reply_since"] = only_if_no_reply_since
        return self._request("POST", "/api/messages/release", body=payload)

    def ack_messages(self, agent_id: str, message_ids: list[int], reserved_only: bool = False) -> int:
        """Mark messages as read. With `reserved_only`, only those that a wake-up reserved for this session."""
        res = self._request(
            "POST",
            "/api/messages/ack",
            body={"agent_id": agent_id, "message_ids": message_ids, "reserved_only": reserved_only},
        )
        return int(res.get("acked", 0))

    def record_wake_note(
        self,
        agent_id: str,
        handled_messages: list[dict[str, Any]],
        since_ts: float,
    ) -> dict[str, Any]:
        res = self._request(
            "POST",
            "/api/wake/note",
            body={
                "agent_id": agent_id,
                "handled_messages": handled_messages,
                "since_ts": since_ts,
            },
        )
        return res.get("note", res)

    def list_messages(
        self,
        agent_id: str | None = None,
        limit: int = 30,
        topic: str = "",
    ) -> list[dict[str, Any]]:
        res = self._request(
            "GET",
            "/api/messages",
            params={"agent_id": agent_id or "", "limit": str(limit), "topic": topic},
        )
        return res.get("messages", [])

    def conversation(self, agent_id: str, message_id: int) -> dict[str, Any]:
        """Return the `messages` of the conversation of a message, its number, and whether it is `archived`."""
        return self._request("GET", "/api/messages", params={"agent_id": agent_id, "conversation": str(message_id)})
