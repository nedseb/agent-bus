# Proposal

Answers issue [#26](https://github.com/nedseb/agent-bus/issues/26), first of two changes. The second,
`web-page-participation`, lets the user ask and act.

## Why

With many sessions on the bus, the user cannot easily see who asks what, to whom, and which messages are for
everyone. Since 1.2.0 the bus knows the topics and the state of each request: this change shows them. Reading
comes first, so that its use guides the second change.

## What Changes

- The bus serves a web page: the messages in order, each starting with "who → to whom", with its state.
- The page lists the topics, the sessions, and the requests still waiting. Those where a session waits for the
  user's approval come first, with the window to open.
- The browser can notify the user when a session waits for their approval.
- The page is in French or English, following the browser.
- A new command, `agent-bus-open`, signs a browser in with a single-use link.
- The name `user` is reserved. Until the second change, a message sent to it is refused with a clear error.

**Out of scope**

- Asking, replying, waking, closing and placing sessions in topics: second change.
- Giving an approval from the page, in this change and in the next.
- A view with one column per session: planned later, from the same data.
- Notifications when the page is closed: they need an external push service.
- Several user accounts, permissions per topic, attachments, full-text search, deleting messages.

## Capabilities

### New Capabilities

- `web-feed`: reading the exchanges, the state of requests, the topics and the sessions in a browser.
- `web-access`: signing a browser in and out, and protecting the page and its data.
- `user-participation`: the user as a correspondent on the bus. This change only reserves their name.

### Modified Capabilities

None.

## Impact

- **Server**: new routes for the page, separate from `/api/`, which stays reserved for the shared token.
- **Commands**: `agent-bus-open` is added to the server installation.
- **Database**: added tables only. Clients of version 1.2 and later keep working.
- **Dependencies**: none at run time, and no build step for the page.
