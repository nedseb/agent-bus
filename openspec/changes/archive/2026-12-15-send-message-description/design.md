# Design

## Context

- `mcp_server.TOOLS` holds the schema of `bus_send_message`. `_call_tool` then reads its arguments: `to` and `body`
  required and stripped, `reply_to` through `_integer`, `expects_reply` through `_expects_reply` (a boolean is accepted,
  `no` means none), `wake` and `awaiting_user` through `bool`.
- `AgentBusClient.send_message` takes `from_agent`, `to_agent` and `body`, then 9 keyword arguments, and copies them into
  a payload, with `to_agent` for `to`. It always sends the empty fields, leaves out `reply_to` when it is None, and
  returns `message` from the response, or the response itself, with the response's `warning` copied into it. Besides
  the tool server, the tests call it about 115 times.
- `_integer` and `BadArgumentError` also serve `limit`, `timeout_seconds` and `conversation_of` of three other tools.
- The tool's arguments may hold an argument that `_tools` adds for some clients (`conversation`), and the route's body
  holds the sender's fields; a test also sends `wake_idle` and `wake_keys`, which the route ignores.
- `server.py` reads the same payload again for `POST /api/messages`: `int()` on `reply_to`, dropped on failure;
  `expects_reply` as text, refused later by `db.send_message`.
- `db.send_message` holds the rules that depend on the recipient, and `web.py` sends for the user with its own checks.
- The sender (`from_agent`, `client_type`, `hostname`, `repo`, and the session header) is not an argument of the tool:
  the tool server adds it to every call.

## Goals / Non-Goals

**Goals:** one place to add or change an option of `bus_send_message`; one reading of its arguments, run by the tool
server and by the bus server; compatibility in both directions with the previous version.

**Non-Goals:** a generic dispatch of routes; describing the other tools; the web page's sending; moving the rules that
depend on the recipient out of `db.py`.

## Decisions

### 1. A module `operations.py` with two small types

- `Field`: `name` (the tool's), `kind` (`text`, `integer`, `boolean` or a tuple of choices), `help`, `required`
  (default false), `wire` (the route's name, default `name`).
- `Operation`: `name`, `help`, `route`, `fields`. It gives:
  - `tool()`: the tool's entry for `tools/list`, equal to today's entry of `bus_send_message`;
  - `read(arguments)`: the values, read by the tool's names, or `BadArgument` naming the field by the tool's name,
    since agents read the errors;
  - `payload(values)`: the values under the route's names; every field is sent, empty or not, except an integer that
    is None;
  - `read_payload(body)`: `read` on the route's names.

`read` and `read_payload` ignore the fields that the description does not name: the argument that `_tools` adds, the
sender's fields, and anything else that an older or newer client sends.

`SEND` is the description of `bus_send_message`. Standard library only.

*Alternative: one dataclass per operation, with its own `read`.* Each operation would write its reading again; the
types of fields are few and shared.

### 2. The reading keeps today's rules of the tool

- Text: stripped; missing or null is empty. A required field that is empty is refused: `Both \`to\` and \`body\` are
  required.` stays the error of the tool.
- Integer: as `_integer` today, which moves into the module; null or empty is missing.
- Boolean: as `bool()` today, so that no value accepted today is refused.
- Choices of `expects_reply`: a boolean means `one` or none, `no` means none, case is ignored; another value is refused
  with the text of the base (`expects_reply must be 'one' or 'everyone' (or empty).`).

`_integer` and `BadArgument` move into `operations.py`; `BadArgument` replaces `BadArgumentError`, and the tool server
imports both for its other tools and reports `BadArgument` as today. The route answers it with `400` and
`{"error": text}`, which the client already turns into the agent's error.

### 3. The client keeps `send_message`

`AgentBusClient.send_message` keeps its signature. Its body becomes `SEND.payload` of its values, plus the sender's
fields, posted to `SEND.route`; it unwraps the response as today, `message` or the response itself, with `warning`
copied into it, so that a new tool server still reads the reply of an older bus server.

*Alternative: a generic `call(operation, values, sender)` in place of `send_message`.* It would rewrite about 115
calls in the tests and the fake bus of the tool's tests, for one operation.

### 4. The route reads with the same function

`POST /api/messages` checks `from_agent`, then calls `SEND.read_payload(body)`, then records the sender's contact and
calls `db.send_message`. A send that the reading refuses no longer records the contact, which nothing relies on. Its path, its
status codes and its response do not change. A client of the previous version sends the same field names, with values
that the reading accepts.

### 5. A rule for the next operations

The pull request gives `git diff --stat origin/main` over `operations.py`, `mcp_server.py`, `client.py` and
`server.py`, so that moving code does not count as removing it. If the total does not go down, the other tools stay as they are, and the description stays for `bus_send_message` only.

## Risks / Trade-offs

- [The schema shown to agents changes by mistake, and with it their use of the tool] → A test holds today's entry as a
  literal, and compares its JSON text, order of fields included, with the entry listed by the tool server, with and
  without the argument that `_tools` adds.
- [A tool server of this version talks to a server of the previous version] → The payload keeps its names and values;
  a test compares it with the payload of today's client.
- [The route reads some values differently: see the visible differences of the proposal] → None of them comes from a
  client of agent-bus; a test sends a literal payload of the previous version; the README does not describe the
  route.
