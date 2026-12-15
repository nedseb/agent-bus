# Tasks

## 1. The description

- [ ] 1.1 Count the lines of `mcp_server.py`, `client.py` and `server.py` that send a message, and keep the numbers for
  the pull request
- [ ] 1.2 `operations.py` with `Field`, `Operation`, `BadArgument` and `SEND`; verify with tests that fail without it
  that `SEND.tool()` equals the entry of `bus_send_message` taken from `TOOLS` before the change, and that `read` keeps
  today's rules: required `to` and `body`, `reply_to` as text or null, `expects_reply` as a boolean or `no`, `wake` and
  `awaiting_user` as `bool()`
- [ ] 1.3 `payload` and `read_payload`; verify with tests that fail without them that `payload` gives the same body as
  today's `send_message` for the same values, and that `read_payload(payload(values))` gives `values`

## 2. Tool, client and route

- [ ] 2.1 The tool server lists `SEND.tool()` and reads with `SEND.read`; `_integer` and `_expects_reply` move into
  `operations.py`; verify with `tests/test_mcp_arguments.py` unchanged, and with a test that fails without it that the
  tool's errors keep their texts
- [ ] 2.2 `AgentBusClient.call` replaces `send_message`; verify with a test that fails without it that a call posts the
  description's payload and the sender's fields to `/api/messages`
- [ ] 2.3 `POST /api/messages` reads with `SEND.read_payload`; verify with tests that fail without it that a
  `reply_to` that is not a number is refused with the tool's text, and that the payload of the previous version's
  client is accepted

## 3. Checks

- [ ] 3.1 Count the lines again, and write in the pull request whether the other tools may follow
- [ ] 3.2 `GLOSSARY.md` names the description of an operation; the README does not change, since nothing visible does;
  `make ci` passes

## Workflow follow-up

- Archive the change as the last commit of the code pull request.
