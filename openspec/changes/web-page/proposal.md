# Proposal

Answers issue [#26](https://github.com/nedseb/agent-bus/issues/26).

## Why

With many sessions on the bus, the user cannot easily see who asks what, to whom, and which messages are
for everyone. They cannot ask a question themselves either ("Who owns this red PR?") without opening each
agent's window. Since 1.2.0 the bus knows the topics and the state of each request: this change shows them.

## What Changes

- The bus serves a web page: the messages in order, each starting with "who → to whom", with its state.
- The page lists the topics, the sessions that follow them, and the requests still waiting.
- The user can place a session in a topic or remove it. This choice wins over the agent's.
- The user can ask a question to a session, a topic or everyone, reply to a message, and close a request.
- A box, unchecked by default, wakes the idle recipients of the question. The page first says which
  sessions it can wake and which it cannot.
- Agents can write to the user, under the reserved name `user`. No agent can write or read under it.
- A new command, `agent-bus-open`, signs a browser in with a single-use link.

**Out of scope**

- A view with one column per session: planned later, from the same data.
- Several user accounts, permissions per topic, attachments, full-text search, deleting messages.
- Driving a session or granting a permission from the page. A message from the page is never an approval.

## Capabilities

### New Capabilities

- `web-feed`: reading the exchanges, the state of requests and the topics in a browser.
- `user-participation`: the user as a correspondent on the bus: asking, replying, waking, correcting topics.
- `web-access`: signing a browser in and out, and protecting the page and its data.

### Modified Capabilities

None.

## Impact

- **Server**: new routes for the page, separate from `/api/`, which stays reserved for the shared token.
- **Agents**: messages from the user carry a line saying that they are not an approval. The wake-up prompt
  for Codex, which says that the text does not come from the user, changes for these messages.
- **Commands**: `agent-bus-open` is added to the server installation.
- **Database**: added tables only. Clients of version 1.2 keep working.
- **Dependencies**: none at run time, and no build step for the page.
