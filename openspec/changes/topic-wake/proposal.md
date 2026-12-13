# Proposal

## Why

Requests about shared equipment need one tracked answer from every relevant session. A topic narrows the audience, but today an agent has to send separate direct wake-ups to reach idle subscribers. Those messages do not belong to the tracked request.

Tracks [nedseb/agent-bus#55](https://github.com/nedseb/agent-bus/issues/55).

## What Changes

- Let the server operator explicitly enable wake-ups for specific topics and set a recipient limit for each.
- Allow a sender to set `wake=true` on a tracked request to an enabled topic. Respect the request's frozen recipient list and give the sender a summary of whom the bus queued for wake-up.
- Preserve the rejection of agent-originated broadcast wake-ups and the existing behavior for direct wake-ups, ordinary topic messages, and the authenticated web user's actions.
- Keep topic membership management, project-specific access rules, and any STeaMi deployment out of scope. Use the existing daemon and ordinary delivery channels. Adding support to a client that does not currently handle daemon-driven group wakes is out of scope.

## Capabilities

### New Capabilities

- `topic-wake`: Operator-controlled wake-up for idle recipients of a tracked request to a named topic.

### Modified Capabilities

## Impact

Server configuration, topic send validation, recipient snapshots and wake scheduling, MCP send feedback, and the README. This introduces a proposed narrow exception to the current rule against agent-initiated group wakes. The default configuration preserves that rule.
