# Tasks

## 1. The description

- [ ] 1.1 Keep `git diff --stat origin/main` as the baseline: zero for `operations.py`, `mcp_server.py`, `client.py`
  and `server.py`
- [ ] 1.2 `operations.py` with `Field`, `Operation`, `BadArgument`, `_integer` and `SEND`; verify with tests that fail
  without it that the entry of `bus_send_message` listed by the tool server has the same JSON text, order of fields
  included, as a literal copy of today's entry, for a client without and with the argument that `_tools` adds; and that
  `read` keeps today's rules: required `to` and `body`, `reply_to` as text or null, `expects_reply` as a boolean or
  `no`, `wake` and `awaiting_user` as `bool()`, and fields it does not name ignored
- [ ] 1.3 `payload` and `read_payload`; verify with tests that fail without them that `read_payload(payload(values))`
  gives `values`, that every field is sent and `reply_to` left out when it is None, and that `read_payload` ignores the
  sender's fields, `wake_idle` and `wake_keys`

## 2. Tool, client and route

- [ ] 2.1 The tool server lists `SEND.tool()` and reads with `SEND.read`; it imports `_integer` and `BadArgument` from
  `operations.py` for its other tools; verify with `tests/test_mcp_arguments.py` unchanged, which covers `limit`,
  `timeout_seconds` and `reply_to`, and with a test that fails without it that an unknown `expects_reply` is refused
  by the tool, without the prefix `agent-bus error: `
- [ ] 2.2 `AgentBusClient.send_message` builds its body with `SEND.payload` and keeps its signature and its reply;
  verify with a test that fails without it that the body posted to `/api/messages` equals a literal body of today's
  client, sender's fields included, and with the tests that call `send_message` unchanged
- [ ] 2.3 `POST /api/messages` reads with `SEND.read_payload` before recording the contact; verify with tests that fail
  without it that a `reply_to` that is not a number or is a boolean, and a missing `to_agent`, are refused with the
  tool's texts, and that a literal payload of the previous version, with `topic`, `expects_reply`, `awaiting_user`
  and `reply_to`, is accepted

## 3. Checks

- [ ] 3.1 Give `git diff --stat origin/main` over the four files, and write in the pull request whether the total went
  down, and so whether the other tools may follow
- [ ] 3.2 `GLOSSARY.md` names the description of an operation; the README does not change, since nothing visible does;
  `make ci` passes

## Workflow follow-up

- Archive the change as the last commit of the code pull request.
