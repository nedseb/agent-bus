# Proposal

Issue [#134](https://github.com/nedseb/agent-bus/issues/134), found by the architecture review of 2026-12-15 (fifth
track). Out of scope: the order in which the page shows things, its texts, the rest of `app.js`, and what agents see.

## Why

The web page computes three rules of the bus from raw fields of the server:

- whether a session is listed among those in use or in the offline group: `isActive` in `app.js`, without tests, from
  `state` and `reachable`;
- whether a wake-up would run the turn in the background, by going through the recipients that the server announced:
  `announced` in `logic.js`;
- who must reply to a waiting request, and how many replies to draw: `progress` and `stops` in `logic.js`, from
  `expects_reply` and the recipient.

When the bus changes one of these rules, the page keeps the old one, and no test of the server sees it.

## What Changes

- Each session that `/web/state` sends carries `in_use`: listed among the sessions in use, or in the offline group.
- The answer of `/web/recipients` carries `background`: a wake-up of at least one session that can be woken would run
  the turn in the background.
- Each waiting request of a conversation carries `waits_for`: `user` (a question to the user), `anyone` (one reply
  from a group is enough), `everyone` (every recipient of a group must reply) or `recipient` (a request to one session).
- The page uses these facts in place of its own rules, and keeps its texts and its drawing. The raw fields (`state`,
  `reachable`, `expects_reply`, `to`) stay: the page takes its texts from them.
- Nothing visible changes: the facts follow the page's rules of today.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None: no requirement changes, so the change declares `skip_specs`.

## Impact

- **Server**: `session_state.py`, `feed.py`, `conversations.py`, `web.py` (through `waking.py`).
- **Page**: `app.js` and `logic.js` drop their rules; the JavaScript tests of `progress`, `stops` and `announced` give
  the new facts.
- **Compatibility**: the page and the server are installed together; a page open during an update reloads with the
  server's version, so no old field needs to stay for it.
- **Database, agents, hooks, watcher, wake daemon**: unchanged.
