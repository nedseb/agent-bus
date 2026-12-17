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


_STATES = {
    "working": "at work",
    "watching": "",
    "idle": "at rest",
    "unreported": "state unknown",
    "client_open": "client open",
    "offline": "offline",
}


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


def _earlier_hint(message: dict[str, Any]) -> str:
    """Return how to read the beginning of a conversation that was archived, for the message that opened it again."""
    if not message.get("earlier"):
        return ""
    return (
        f"[This old conversation has {message['earlier']} earlier message(s): read them with bus_history, "
        f"conversation_of={message['conversation']}.]"
    )


def hints(message: dict[str, Any]) -> list[str]:
    """Return the lines added under a message: who the user is, what came before, and whether a reply is expected."""
    from_user = USER_HINT if message["from_agent"] == USER else ""
    return [hint for hint in (from_user, _earlier_hint(message), reply_hint(message)) if hint]


def message_lines(message: dict[str, Any], *, time: bool = True, tags: str = "") -> list[str]:
    """Return the header of a message, its indented body, and its hints.

    Only the header starts at the left margin: the wake-up of Codex finds the message ids that way.
    """
    # On one line: a line break could imitate the header of another message
    subject = " ".join(str(message.get("subject") or "").split())
    reminder = " [Reminder]" if message.get("reminder") else ""
    header = f"- #{message['id']} from `{message['from_agent']}`{reminder}{_audience(message)}"
    header += f" — {subject}" if subject else ""
    header += tags
    header += f" [{format_time(message['created_at'])}]" if time else ""
    lines = [f"{header}:", *(f"  {line}" for line in str(message.get("body", "")).splitlines())]
    return [*lines, *(f"  {hint}" for hint in hints(message))]


def approval_hint(messages: list[dict[str, Any]]) -> str:
    """Return how to say that the user must approve first, if one of the messages expects a reply."""
    return APPROVAL_HINT if any(m.get("expects_reply") for m in messages) else ""


def missed_line(missed: dict[str, int]) -> str:
    """Return one line per topic for the messages that a session will not receive, then for those to every session,
    then for those sent to it."""
    texts = {
        "all": "to every session while you were away. Use bus_history to read them.",
        "": "sent to you or to everyone, in conversations that are now archived. Use bus_history to read them.",
    }
    return "\n".join(
        f"[agent-bus] You missed {count} message(s) "
        + texts.get(topic, f'in #{topic} while you were away. Use bus_history with topic="{topic}" to read them.')
        for topic, count in sorted(missed.items(), key=lambda item: (item[0] in texts, item[0] == ""))
    )


def archive_lines(inbox: dict[str, Any]) -> str:
    """Return what the bus tells a session once, at its next turn: what it missed, what others did of its archived
    messages, and where the user placed it or removed it."""
    parts = [missed_line(inbox.get("missed") or {}), unread_lines(inbox.get("unread") or [])]
    return "\n".join(filter(None, [*parts, topic_notice_lines(inbox.get("topic_notices") or {})]))


def topic_notice_lines(notices: dict[str, bool]) -> str:
    """Tell a session where the user placed it, or removed it: only the user can change that."""
    return "\n".join(
        f"[agent-bus] The user placed this session in #{topic}: it receives the messages to #{topic}, "
        "and only the user can take it out."
        if placed
        else f"[agent-bus] The user removed this session from #{topic}: it no longer receives the messages to "
        f"#{topic}, and only the user can put it back."
        for topic, placed in notices.items()
    )


def unread_lines(messages: list[dict[str, Any]]) -> str:
    """Tell a sender which of its messages were archived without a reader, or without the expected replies."""
    if not messages:
        return ""
    lines = ["[agent-bus] Nobody wrote for 24 hours in these conversations, which are now archived:"]
    for message in messages:
        status = message["status"]
        if not message["expects_reply"] or (not status["read"] and status["total"] == 1):
            fate = "was not read"
        elif message["expects_reply"] == "everyone" and status["total"] > 1:
            fate = f"got {status['answered']} of {status['total']} replies"
        else:
            fate = "got no reply"
        subject = " ".join(str(message["subject"]).split())
        lines.append(
            f"- your message #{message['id']} to `{message['to_agent']}`{f' — {subject}' if subject else ''} {fate}"
        )
    lines.append("If one still matters, write again with its number in reply_to.")
    return "\n".join(lines)
