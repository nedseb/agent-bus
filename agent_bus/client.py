"""Lightweight HTTP client for agent-bus (pure Python stdlib)."""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import load_config


class AgentBusError(RuntimeError):
    """Raised when communicating with the central agent-bus server fails."""


class AgentBusClient:
    """HTTP client talking to the central agent-bus server with Bearer auth."""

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
    ) -> dict[str, Any]:
        full_url = f"{self.url}{path}"
        if params:
            filtered = {k: str(v) for k, v in params.items() if v is not None and v != ""}
            if filtered:
                full_url += "?" + urllib.parse.urlencode(filtered)

        headers = {"Accept": "application/json"}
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
            raise AgentBusError(f"HTTP {exc.code} from {path}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AgentBusError(f"Connection error to {self.url}{path}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise AgentBusError(f"Invalid JSON response from {path}: {exc}") from exc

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
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "from_agent": from_agent,
            "to_agent": to_agent,
            "body": body,
            "subject": subject,
            "wake": bool(wake),
            "client_type": client_type,
            "hostname": hostname,
            "repo": repo,
        }
        if reply_to is not None:
            payload["reply_to"] = reply_to
        res = self._request("POST", "/api/messages", body=payload)
        msg = res.get("message", res)
        if isinstance(msg, dict) and res.get("warning"):
            msg = dict(msg)
            msg["warning"] = res["warning"]
        return msg

    def fetch_inbox_with_notes(
        self,
        agent_id: str,
        mark_read: bool = True,
        limit: int = 50,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        session_id: str = "",
        cwd: str = "",
        touch: bool = True,
        status: str = "",
        include_wake_notes: bool = False,
        watching: bool = False,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        res = self._request(
            "GET",
            "/api/inbox",
            params={
                "agent_id": agent_id,
                "mark_read": "1" if mark_read else "0",
                "limit": str(limit),
                "client_type": client_type,
                "hostname": hostname,
                "repo": repo,
                "session_id": session_id,
                "cwd": cwd,
                "touch": "1" if touch else "0",
                "status": status,
                "include_wake_notes": "1" if include_wake_notes else "0",
                "watching": "1" if watching else "0",
            },
        )
        return res.get("messages", []), res.get("wake_notes", [])

    def fetch_inbox(
        self,
        agent_id: str,
        mark_read: bool = True,
        limit: int = 50,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        session_id: str = "",
        cwd: str = "",
        touch: bool = True,
        status: str = "",
        watching: bool = False,
    ) -> list[dict[str, Any]]:
        msgs, _ = self.fetch_inbox_with_notes(
            agent_id=agent_id,
            mark_read=mark_read,
            limit=limit,
            client_type=client_type,
            hostname=hostname,
            repo=repo,
            session_id=session_id,
            cwd=cwd,
            touch=touch,
            status=status,
            include_wake_notes=False,
            watching=watching,
        )
        return msgs

    def set_status(
        self,
        agent_id: str,
        status: str,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        metadata: dict[str, Any] | None = None,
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
        )

    def fetch_wake_pending(
        self,
        hostname: str,
        grace_seconds: float = 5.0,
        client_type: str | None = None,
        busy_ttl_seconds: float = 600.0,
        max_idle_age_seconds: float = 86400.0,
    ) -> list[dict[str, Any]]:
        res = self._request(
            "GET",
            "/api/wake/pending",
            params={
                "hostname": hostname,
                "grace_seconds": str(grace_seconds),
                "client_type": client_type or "",
                "busy_ttl_seconds": str(busy_ttl_seconds),
                "max_idle_age_seconds": str(max_idle_age_seconds),
            },
        )
        return res.get("pending", [])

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

    def ack_messages(self, agent_id: str, message_ids: list[int]) -> int:
        res = self._request(
            "POST",
            "/api/messages/ack",
            body={"agent_id": agent_id, "message_ids": message_ids},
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
    ) -> list[dict[str, Any]]:
        res = self._request(
            "GET",
            "/api/messages",
            params={"agent_id": agent_id or "", "limit": str(limit)},
        )
        return res.get("messages", [])
