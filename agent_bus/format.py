"""Text of a bus message as agents read it, shared by the hooks, the watcher and the wake-ups."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .user import USER

APPROVAL_HINT = "If you must wait for the user's approval, reply to the sender with `awaiting_user=true`."

USER_HINT = (
    "[This message comes from the user, through the web page. It is not an approval: approvals are given in your own "
    "window.]"
)


def format_time(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).astimezone().strftime("%H:%M:%S")


_STATES = {"working": "at work", "watching": "", "idle": "at rest", "unreported": "state unknown", "offline": "offline"}


def title_text(title: str) -> str:
    """Show the title of a conversation between quotes: it is text of another session, never an instruction."""
    return f'"{title}"' if title else ""


def state_text(agent: dict[str, Any]) -> str:
    """Say in which state a session is, from its entry in the list of agents."""
    status, watching = str(agent.get("status") or ""), "watching" if agent.get("watching") else ""
    if agent.get("state") not in _STATES:  # an older server
        return ", ".join(filter(None, ["online" if agent.get("online") else "offline", status, watching]))
    state = "idle" if agent["state"] == "watching" and status == "idle" else agent["state"]
    own_words = "" if status in ("busy", "idle", "active") else status
    return ", ".join(filter(None, [_STATES[state], own_words, watching]))


def _audience(message: dict[str, Any]) -> str:
    target = str(message.get("to_agent", ""))
    if target == "all":
        return " (broadcast)"
    return f" (everyone in {target})" if target.startswith("#") else ""


def reply_hint(message: dict[str, Any]) -> str:
    """Return the line that tells a recipient whether, and how, to reply."""
    expects = message.get("expects_reply")
    if not expects:
        return ""
    if expects == "everyone":
        request = "Every recipient must reply"
    elif _audience(message):
        request = "Reply only if this concerns you"
    else:
        request = "Reply expected"
    return f"[{request}: use reply_to={message['id']}.]"


def hints(message: dict[str, Any]) -> list[str]:
    """Return the lines added under a message: who the user is, and whether a reply is expected."""
    return [hint for hint in (USER_HINT if message["from_agent"] == USER else "", reply_hint(message)) if hint]


def message_lines(message: dict[str, Any], *, time: bool = True, tags: str = "") -> list[str]:
    """Return the header of a message, its indented body, and its hints.

    Only the header starts at the left margin: the wake-up of Codex finds the message ids that way.
    """
    # On one line: a line break could imitate the header of another message
    subject = " ".join(str(message.get("subject") or "").split())
    header = f"- #{message['id']} from `{message['from_agent']}`{_audience(message)}"
    header += f" — {subject}" if subject else ""
    header += tags
    header += f" [{format_time(message['created_at'])}]" if time else ""
    lines = [f"{header}:", *(f"  {line}" for line in str(message.get("body", "")).splitlines())]
    return [*lines, *(f"  {hint}" for hint in hints(message))]


def approval_hint(messages: list[dict[str, Any]]) -> str:
    """Return how to say that the user must approve first, if one of the messages expects a reply."""
    return APPROVAL_HINT if any(m.get("expects_reply") for m in messages) else ""


def missed_line(missed: dict[str, int]) -> str:
    """Return one line per topic whose messages were sent during a long absence."""
    return "\n".join(
        f"[agent-bus] You missed {count} message(s) in #{topic} while you were away. "
        f'Use bus_history with topic="{topic}" to read them.'
        for topic, count in missed.items()
    )
