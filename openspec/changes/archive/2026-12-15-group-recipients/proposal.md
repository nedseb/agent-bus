# Proposal

Issue [#114](https://github.com/nedseb/agent-bus/issues/114), found by the architecture review of 2026-12-15. Out of
scope: who receives a direct message, and the page that stops computing recipients itself, which comes with the second
delivery of `web-page-participation`.

## Why

Who receives a message to a group is decided in four places: the recipients stored when it is sent, a rule of its own
for every session in the inbox, the absent sessions of the questions of the user, and the page. They disagree. A session
absent when a message to every session was sent receives it if it comes back, while it does not receive the same message
to a topic. If it replies to a request, its reply is not counted: the request stays "unread", 0 of 0.

## What Changes

- One rule: a message to a topic or to every session is for the sessions stored as its recipients when it is sent. A
  session absent then never receives it. A session that contacts the bus for the first time later does not either, as today.
- A session that comes back learns how many messages to every session it missed, on the line that already counts the
  messages of its topics.
- The bus remembers the absent sessions of every message to a group, not only of the questions of the user. The page
  names them under a request of an agent to a group too.
- A reply from a session that did not receive the message is shown, but does not change the count. A request that
  nobody received says so, instead of "unread".

## Capabilities

### Modified Capabilities

- `message-lifetime`: who receives a message to a group, and what a returning session is told.
- `web-feed`: absent sessions under the requests of agents, and requests that nobody received.

## Impact

- **Agents**: an absent session no longer receives messages to every session sent while it was away; it is told how many.
- **Database**: no new table. `message_absent` keeps the absent sessions of every message to a group.
- **Page**: the rule of who receives a message is no longer computed in the page once the server gives it, with the
  second delivery of `web-page-participation`.
