# Proposal

Second step of issue [#51](https://github.com/nedseb/agent-bus/issues/51).

## Why

The page names a session "Codex · 1234abcd". The user knows their conversations by the title that the client shows in
its history, and cannot tell two sessions of one client apart in the same folder.

## What Changes

- The hooks send the bus the title of the conversation.
- The page names a session by its declared task, or else by this title. The identifier moves to its details.
- `share_titles: false` in `config.json` keeps titles out of the bus.

**Out of scope**

- The new layout of the page: see [`web-page-conversations`](../web-page-conversations/proposal.md).
- Showing titles to agents. They keep using identifiers.

## Capabilities

### New Capabilities

- `session-titles`: how the bus learns the title of a conversation, and what happens without one.

### Modified Capabilities

- `web-feed`: names of sessions.

## Impact

- **Privacy**: a title often summarizes the user's first request. It becomes visible to every browser signed in to the
  bus, and to any program that has the shared token. Titles are on by default.
- **Maintenance**: titles come from files that the clients do not document. An update can make them unavailable; the
  page then uses the client, the folder and the time when the bus first saw the session.
- **Hooks**: one more short local read per call, and never an error for the agent.
- **Database**: no new table or column. Clients of the previous version keep working, without titles.
