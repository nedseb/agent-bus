"""What differs from one client to another, in one place.

The web page (`web/logic.js`) and `install.sh` have their own copy of a part of it, which
`tests/test_clients.py` compares with this table.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class Client:
    label: str
    # Names of its process, to find it among the ancestors of a hook or of a tool server
    processes: tuple[str, ...] = ()
    # Where it names the conversation in the `_meta` of a tool call. The main conversation comes first:
    # a subagent works under its name.
    call_markers: tuple[str, ...] = ()
    # Our hook writes the conversation in this argument of each call, because the client says it nowhere else
    call_argument: str = ""
    # It starts one tool server for each conversation, and names it in this environment variable. The
    # programs that it starts inherit the variable: it says nothing about another client.
    session_variable: str = ""
    # One process has one conversation at a time
    one_at_a_time: bool = False
    # Its identifiers start with their creation time: two conversations started within a minute, or a
    # conversation and its subagents, share their first characters. The last ones are random.
    starts_with_time: bool = False
    id_letters: str = "0-9a-f"
    # The end of a background command wakes the session, so `agent-bus-watch` is useful
    watcher: bool = False
    # What else wakes an idle session: `service` (agent-bus-wake), `extension` (of VS Code), or nothing
    wake: str = ""
    # The wake service runs the turn in another process: an open window does not show it
    in_background: bool = False


CLIENTS = {
    "antigravity": Client(
        label="Antigravity",
        processes=("agy", "language_server", "antigravity"),
        call_markers=("antigravity.google/root_conversation_id", "antigravity.google/conversation_id"),
        watcher=True,
    ),
    "claude": Client(
        label="Claude Code",
        processes=("claude",),
        call_argument="conversation",  # its environment variable does not follow /clear
        one_at_a_time=True,
        watcher=True,
        wake="service",
        in_background=True,
    ),
    "codex": Client(
        label="Codex",
        processes=("codex",),
        call_markers=("sessionId", "threadId"),
        starts_with_time=True,
        wake="service",
    ),
    "copilot-cli": Client(
        label="Copilot CLI",
        processes=(),  # recognised by its command line, see `config._is_copilot_cli`
        session_variable="COPILOT_AGENT_SESSION_ID",
        one_at_a_time=True,
        wake="service",
        in_background=True,
    ),
    # All the chats of VS Code share one process
    "copilot-vscode": Client(
        label="Copilot (VS Code)",
        processes=("copilot-runtime",),
        session_variable="COPILOT_AGENT_SESSION_ID",
        wake="extension",
    ),
    "opencode": Client(
        label="OpenCode",
        processes=("opencode",),
        call_markers=("ai.opencode/sessionID",),
        starts_with_time=True,
        id_letters="0-9A-Za-z",
    ),
}

WAKEABLE_CLIENTS = tuple(name for name, client in CLIENTS.items() if client.wake == "service")


def client_facts(client_type: str) -> Client:
    """Return what is known of a client. One that is not in the table gets nothing more than the bus."""
    return CLIENTS.get(client_type) or Client(label=client_type, processes=(client_type,))
