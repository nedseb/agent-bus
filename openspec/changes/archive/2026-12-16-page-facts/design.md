# Design

## Context

- `feed._session` sends for each session `state` (`SessionState.activity`), `reachable` and `wake`. `app.js` lists a
  session among those in use when `state !== "offline" && (state !== "client_open" || reachable)`, otherwise in the
  collapsed offline group; that rule has no test.
- `SessionState.online` is `activity not in ("client_open", "offline")`. The page's rule is therefore `online`, or
  `client_open` while `reachable`.
- `/web/recipients` answers `{"recipients": [...], "nobody": bool}`, each recipient with `wake`, `reason` and
  `background` (`waking.Recipient`), for a message being written and for a reminder. `announced` in `logic.js` takes
  `background` as true when one recipient that can be woken (`wake` not empty) has it.
- `conversations._pending` sends for each waiting request `request`, `to`, `expects_reply`, `answered`, `total` and
  `missing`. `progress` and `stops` then decide:
  - `to` is the user: the user must answer;
  - `expects_reply` is not `everyone` and `to` is a group (`all` or `#topic`): any recipient may answer;
  - `expects_reply` is `everyone` (only for a group: the base turns it into `one` for a single session): the page
    shows `answered` of `total` and names the missing ones, and draws `answered` replies;
  - otherwise, a request to one session: the page names it, and draws one reply.
- `tests/web/logic.test.mjs` tests `progress`, `stops` and `announced` with literal data.

## Goals / Non-Goals

**Goals:** the server owns the three rules and a Python test pins each; the page shows the facts it receives.

**Non-Goals:** the order of sessions and conversations; the texts and their choice from `state`; the drawing of
replies; other rules of `app.js`; the answers that agents receive.

## Decisions

### 1. `in_use`, a property of the state of a session

`SessionState.in_use` is `online or (activity == "client_open" and reachable)`, and `feed._session` sends it. The page
splits its list of sessions by it, between those in use and the collapsed offline group; the order inside each part
does not change. The name avoids **Active** (a conversation) and **Online** (narrower); `GLOSSARY.md` gains **In use**.

The split stays in `renderSessions` of `app.js`, which no JavaScript test reaches: a Python test pins the rule, and a
search checks that the page no longer computes it. A JavaScript function only to test a filter would test nothing of
the bus.

### 2. `background` in the answer about recipients

`/web/recipients` adds `background: any(r.background for r in found if r.wake)` beside `nobody`. It is sent for a
reminder too, for one shape of answer, though the box of a reminder does not show it. `announced` reads it, and ignores
the `background` that each recipient keeps: its JavaScript tests give them values that disagree with the fact, so that
they show which one it reads.

### 3. `waits_for`, computed with the waiting request

`conversations._pending` adds `waits_for`, the first that applies:

1. `user` when `to` is `user`;
2. `everyone` when `expects_reply` is `everyone`;
3. `anyone` when `to` is a group: `all` or a target that starts with `#`, as stored;
4. `recipient` otherwise.

`everyone` needs no test of the target: the base turns `everyone` into `one` for any target that is not a group, the
user included, and a test pins it. `progress` and `stops` choose their texts from `waits_for`; the drawing gives
`answered` replies for `everyone` and one otherwise.

`waits_for` says who must reply, not whether someone still must: the page keeps its checks on `missing`. `progress`
says nothing when nobody is missing, unless the request is for everyone or for the user, and `stops` skips a request
whose `missing` is empty, as today.

*Alternative: also send the number of replies to draw.* It follows from `waits_for` without a rule of the bus; a field
would only repeat it.

### 4. No compatibility path

The page is served by the bus server it talks to; both change in one install. The raw fields stay because the page
takes its texts from them, not for older pages.

## Risks / Trade-offs

- [The page shows something else than today] → The new Python tests take the cases of today's JavaScript rules, and
  the JavaScript tests keep their expected texts, with the new facts in their data.
- [A future value of `waits_for` reaches an older page] → Not possible: the page comes from the same server.
