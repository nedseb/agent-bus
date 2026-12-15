# Design

## Context

- `mcp_server.TOOLS` holds the schema of `bus_send_message`. `_call_tool` then reads its arguments: `to` and `body`
  required and stripped, `reply_to` through `_integer`, `expects_reply` through `_expects_reply` (a boolean is accepted,
  `no` means none), `wake` and `awaiting_user` through `bool`.
- `AgentBusClient.send_message` takes 12 keyword arguments and copies them into a payload, with `to_agent` for `to`.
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
  - `read(arguments)`: the values, read by the tool's names, or `BadArgument` naming the field;
  - `payload(values)`: the values under the route's names;
  - `read_payload(body)`: `read` on the route's names.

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

`BadArgument` replaces `BadArgumentError` of the tool server, which reports it as today. The route answers it with
`400` and `{"error": text}`, which the client already turns into the agent's error.

### 3. The client calls an operation

`AgentBusClient.call(operation, values, sender)` posts `operation.payload(values)` and the sender's fields to
`operation.route`, and returns the response as it is. `send_message` goes: the tool server was its only caller. The
tool server adds the warning to its reply, as today.

*Alternative: keep `send_message` and build its payload from the description.* It keeps a signature of 12 arguments
that repeats the fields.

### 4. The route reads with the same function

`POST /api/messages` checks `from_agent`, then calls `SEND.read_payload(body)`, then `db.send_message`. Its path, its
status codes and its response do not change. A client of the previous version sends the same field names, with values
that the reading accepts.

### 5. A rule for the next operations

The pull request counts the lines of `mcp_server.py`, `client.py` and `server.py` for sending, before and after. If the
count does not go down, the other tools stay as they are, and the description stays for `bus_send_message` only.

## Risks / Trade-offs

- [The schema shown to agents changes by mistake, and with it their use of the tool] → A test compares `SEND.tool()`
  with the entry of `TOOLS` taken before the change.
- [A tool server of this version talks to a server of the previous version] → The payload keeps its names and values;
  a test compares it with the payload of today's client.
- [The route refuses a value that it used to drop] → Only `reply_to` and `expects_reply`, which the tool already
  refuses; the README does not describe the route.
