"""One description per operation of the bus: the tool's schema, the reading of its arguments and the route's body.

The tool server and the bus server read the arguments with the same function, so that they cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypeVar

Default = TypeVar("Default", int, None)


class BadArgument(ValueError):
    """An agent or a client gave a value that the operation cannot use."""


def integer(args: dict[str, Any], name: str, default: Default, key: str = "") -> int | Default:
    """Return the argument `name` as an integer, or `default` when it is missing, null or empty.

    `key` is where the value is, when it is not `name`: errors always name the argument as agents know it.
    """
    value = args.get(key or name)
    if value is None or value == "":
        return default
    try:
        if isinstance(value, bool):
            raise TypeError
        return int(value)
    except (TypeError, ValueError, OverflowError):
        raise BadArgument(f"`{name}` must be an integer, not {value!r:.80}.") from None


@dataclass(frozen=True)
class Field:
    """An argument of an operation.

    `kind` is "text", "integer", "boolean", or the choices of a text: the first choice means none, and reads as empty;
    a boolean picks the second choice or none. `wire` is its name on the route, when it differs.
    """

    name: str
    kind: str | tuple[str, ...]
    help: str
    required: bool = False
    wire: str = ""

    @property
    def key(self) -> str:
        return self.wire or self.name

    def schema(self) -> dict[str, Any]:
        if isinstance(self.kind, tuple):
            return {"type": "string", "enum": list(self.kind), "description": self.help}
        kind = {"text": "string", "integer": "integer", "boolean": "boolean"}[self.kind]
        return {"type": kind, "description": self.help}

    def read(self, args: dict[str, Any], key: str) -> Any:
        if self.kind == "integer":
            return integer(args, self.name, None, key)
        value = args.get(key)
        if self.kind == "boolean":
            return bool(value)
        if isinstance(self.kind, tuple):
            return self._choice(value)
        return str(value or "").strip()

    def _choice(self, value: Any) -> str:
        assert isinstance(self.kind, tuple)
        none, *choices = self.kind
        if isinstance(value, bool):
            return choices[0] if value else ""
        text = str(value or "").strip().lower()
        if text in ("", none):
            return ""
        if text not in choices:
            raise BadArgument(f"{self.name} must be " + " or ".join(f"'{c}'" for c in choices) + " (or empty).")
        return text


@dataclass(frozen=True)
class Operation:
    """A tool of the bus, and the route that does its work.

    The route gives the values to the base by their names: a new field needs a parameter of the same name there.
    """

    name: str
    help: str
    route: str
    fields: tuple[Field, ...]

    def tool(self) -> dict[str, Any]:
        """Return the tool's entry for `tools/list`."""
        schema: dict[str, Any] = {"type": "object"}
        required = [f.name for f in self.fields if f.required]
        if required:
            schema["required"] = required
        schema["properties"] = {f.name: f.schema() for f in self.fields}
        return {"name": self.name, "description": self.help, "inputSchema": schema}

    def read(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Read the tool's arguments, by their names; ignore those that it does not describe."""
        return self._read(arguments, wire=False)

    def read_payload(self, body: dict[str, Any]) -> dict[str, Any]:
        """Read the route's body, as `read` does; the values keep the tool's names."""
        return self._read(body, wire=True)

    def payload(self, values: dict[str, Any]) -> dict[str, Any]:
        """Return the route's body for the values: every field, but an integer that is missing."""
        body: dict[str, Any] = {}
        for f in self.fields:
            value = values.get(f.name)
            if f.kind == "integer" and value is None:
                continue
            if value is None:
                value = False if f.kind == "boolean" else ""
            body[f.key] = value
        return body

    def _read(self, args: dict[str, Any], wire: bool) -> dict[str, Any]:
        required = [f for f in self.fields if f.required]
        if any(not f.read(args, f.key if wire else f.name) for f in required):
            names = [f"`{f.name}`" for f in required]
            if len(names) == 1:
                raise BadArgument(f"{names[0]} is required.")
            both = "Both " if len(names) == 2 else ""
            raise BadArgument(f"{both}{', '.join(names[:-1])} and {names[-1]} are required.")
        values = {f.name: f.read(args, f.key if wire else f.name) for f in self.fields}
        return values


SEND = Operation(
    name="bus_send_message",
    help="Send a message to another agent (Antigravity, Claude Code, Codex, Copilot or OpenCode on any machine), to everyone in a topic, to every session, or to your user.",
    route="/api/messages",
    fields=(
        Field(
            "to",
            "text",
            "agent_id (from bus_list_agents), `#topic` (everyone in it), or `all`. Prefer a topic to `all`. Choose a session of the same folder or topic as the work; if none matches, ask your user rather than a session of another project. `user` is your user, who reads the web page: to answer what they wrote there, or for a question that can wait. It never gives an approval: ask for it in your own window.",
            required=True,
            wire="to_agent",
        ),
        Field("body", "text", "Message content.", required=True),
        Field("subject", "text", "Optional short subject line."),
        Field("reply_to", "integer", "Message ID this message replies to. Always set it when you answer."),
        Field(
            "expects_reply",
            ("no", "one", "everyone"),
            "Set it whenever you need an answer, for example for a question or a review request: `one` reply is enough, or `everyone` when silence must not count as agreement, for example before using shared hardware. Default: no.",
        ),
        Field(
            "awaiting_user",
            "boolean",
            "Set it on a reply (with reply_to) when you must wait for your user's approval before you can answer: the request stays open.",
        ),
        Field("topic", "text", "Optional topic a direct message is filed under. It does not change who receives it."),
        Field(
            "wake",
            "boolean",
            "If true, request the target machine's agent-bus-wake daemon to wake up an idle recipient session (e.g. urgent board access request). Default: false.",
        ),
    ),
)
