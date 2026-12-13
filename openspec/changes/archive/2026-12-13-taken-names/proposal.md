# Proposal

Issue [#59](https://github.com/nedseb/agent-bus/issues/59).

## Why

A session can take a name that another one has not used for 24 hours. It then receives the direct messages that still
waited for the previous owner and, when this owner had no identifier, also its topics and its announcements. If the
previous owner is resumed with the name that it chose, it takes the session of the new one.

## What Changes

- A direct message stays with the session that had the name when it was sent.
- The new owner of a name starts with what it had before, and nothing of the previous owner.
- A session that comes back after another one took its name gets its automatic name, its messages and its topics. Its
  agent is told.

**Out of scope**: two sessions without identifier that use the same name one after the other cannot be told apart.

## Capabilities

### Modified Capabilities

- `session-identity`: what belongs to a session when its name changes owner.

## Impact

- **Clients**: the last point needs the new version on the machine of the session that comes back. An older client
  still takes the name back.
- **Data**: no migration. Waiting messages already record the session that they are for.
