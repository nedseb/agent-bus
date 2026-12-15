# Proposal

Issue [#126](https://github.com/nedseb/agent-bus/issues/126), found by the architecture review of 2026-12-15 (third
track). Out of scope: the other tools, the web page's sending (its own errors, and the user as sender), and the rules
that depend on the recipient.

## Why

Each option of `bus_send_message` is written four times: in the tool's schema, in the tool's reading of its arguments,
in the payload of the HTTP client, and in the reading of the route `POST /api/messages`. The two readings disagree: a
`reply_to` that is not a number is refused by the tool and silently dropped by the route. Adding `awaiting_user`
touched 27 files.

## What Changes

- `bus_send_message` is described once: its name, its help, its route, and its fields with their type, whether they are
  required, their help, and their name on the route when it differs (`to` is `to_agent`).
- The tool's schema, the reading of its arguments, the client's call and the route's reading come from that
  description. The tool server and the bus server call the same reading function.
- The route keeps its path, its field names and its responses: clients of the previous version keep working, and a new
  tool server keeps working with a server of the previous version.
- The tool's schema and its replies do not change. Visible differences, all for values that no client of agent-bus
  sends:
  - the tool refuses an unknown `expects_reply` itself: its error loses the prefix `agent-bus error: `;
  - the route refuses a `reply_to` that is not a number, or is a boolean, with the tool's text, where it used to drop it
    or read `true` as 1;
  - the route's error for a missing `to_agent` or `body` becomes the tool's: ``Both `to` and `body` are required.``;
  - the route accepts `no`, booleans and capitals for `expects_reply`, as the tool does.
- The rules that depend on the recipient stay in the base: no wake-up for a group, `awaiting_user` needs `reply_to`, a
  topic must exist, a session must be known.
- The other tools keep their code. Another change may describe them only if this one removes code, counted in lines.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None: no requirement changes, so the change declares `skip_specs`.

## Impact

- **Code**: a new module `operations.py`; `mcp_server.py`, `client.py` and `server.py` use it for sending. The client
  keeps `send_message` and its signature, which the tests call about 115 times.
- **Tests**: the existing tests stay as they are; new tests pin the schema, the payload and the shared reading.
- **Database, hooks, page, watcher, wake daemon**: unchanged.
