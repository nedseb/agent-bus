# Proposal

Issue [#79](https://github.com/nedseb/agent-bus/issues/79).

## Why

The automatic name of a Codex session ends with the first 8 characters of its identifier, which come from its creation
time. Two conversations started within 65 seconds can get the same name, and receive each other's messages.

## What Changes

- The automatic name of a Codex session ends with the last 8 characters of its identifier, as for OpenCode.
- A wake-up that Codex queued under another name of the session is marked as read when its turn starts.

## Capabilities

### Modified Capabilities

- `session-identity`: the automatic name of a session.

## Impact

- **Known Codex sessions**: their automatic name changes once, at their next hook. They keep their messages and topics,
  and the messages sent to the old name still reach them. Chosen names do not change.
