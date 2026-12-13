# Design

## Context

See [proposal.md](proposal.md) for the motivation. What exists since 1.2.0 and shapes the approach:

- `agent_bus/server.py` is a threaded standard-library HTTP server. Every route under `/api/` takes the shared token.
  It listens on the loopback address; other machines and phones reach it through Tailscale Serve, over HTTPS.
- `agent_bus/db.py` already has the operations the page needs and does not expose them: `set_topic_by_user`,
  `close_request`, `send_message(wake_idle=True)`. `list_messages` returns the state of each message.
- Reads, replies and recipients are attached to a session key, not to a name (`agent_bus/topics.py`, `requests.py`).
- `agent_bus/format.py` writes the text of a message for every channel but the MCP inbox, which shares its hints.
- The server logs the path of every request.

## Goals / Non-Goals

**Goals:**

- One service to run, as today, and no build step: the files in the repository are the files served.
- The page shows what the server computed. It never works out the state of a request by itself.

**Non-Goals:**

- Protecting the user from a malicious program that runs under their own account: it can read the shared token, hence
  ask for a sign-in link. The reserved name prevents confusion; it is not a barrier. The README will say so.
- Updates faster than a few seconds.

## Decisions

### 1. The bus serves the page

Static files in `agent_bus/web/` (HTML, CSS, JavaScript modules), served by the existing server. Alternatives: a
separate local program (one more service per machine, nothing on the phone) and a framework (dependencies and a build,
which the project avoids).

### 2. Two separate doors

The page uses `/web/…` routes, which accept only a signed-in browser; `/api/…` accepts only the shared token. One route
belongs to both worlds: `POST /api/web/links`, with the token, creates a sign-in link, and `DELETE /api/web/sessions`
signs every browser out. Sharing `/api/` between the two would have required a permission check in each route, and one
omission would let an agent act as the user.

New module `agent_bus/web.py`: routes, sign-in and static files. `server.py` only dispatches to it.

### 3. Sign-in: the code travels in the fragment

The link is `<address>/login#<code>`. The fragment is not sent to the server: it reaches neither the log, nor a proxy,
nor the preview of a messaging application. The login page sends it with `POST /web/login`, then removes it from the
address bar. A code in the query string would be logged, and consumed by previews.

- Code: 32 random bytes, valid for five minutes, once. Kept in memory as a hash: restarting the bus cancels it.
- Browser secret: 32 random bytes in a cookie, stored in the database as a hash with its expiry (table `web_sessions`),
  so that it survives a restart.
- Cookie: `HttpOnly`, `SameSite=Strict`, `Path=/`, and `Secure` when `X-Forwarded-Proto` is `https`, as Tailscale Serve
  sets it.
- Every action is a `POST` with a JSON body, whose `Origin` must have the same host and port as the `Host` header.

### 4. Updates by polling

The page asks `GET /web/state` every two seconds, and less often when hidden. The answer holds the topics, the sessions,
the counts and the messages of the current view. It carries an `ETag`: when nothing changed, the server answers 304 and
the page does nothing. Server-sent events would hold one server thread per open tab and need a notification path inside
the server, for a gain of about a second. The state of an *old* message also changes when a reply arrives: sending the
view again avoids a second protocol for such changes.

Older messages come from `GET /web/messages?before=<id>`. Their state is refreshed when the page gets a new reply to one
of them.

### 5. The user is a correspondent with a fixed session key

Messages of the user have `from_agent = "user"` and the session key `user`, so that replies, reads and states work
without a special case. The user has no row in `agents`: they are not a session, are not counted among the recipients
of a topic, and do not appear in `bus_list_agents`.

- The check of the reserved name is a single function applied to every identity the `/api/` routes receive (sender,
  registered name, previous name, inbox, claims, acknowledgements, notes, topics). Names are compared after trimming
  and case folding. A recipient written `User` becomes `user`.
- **Seen by the user is not read by the recipient.** The page shows messages that agents send each other: writing a
  read receipt for them would turn "Not read yet" into "Waiting". The counts use a separate table, `user_seen`, with
  the last seen message of each view. Only messages addressed to `user` get a read receipt.
- A direct question sent while a topic is displayed is filed under this topic.

### 6. Waking exactly what was announced

`GET /web/recipients?to=…` returns the recipients, those that can be woken, and the reason for each of the others. The
page sends back the announced identifiers with the question; the server wakes those it still finds wakeable, never
others. A direct question uses the same path with a single recipient.

The server remembers in memory when the wake daemon of each machine last asked for work. After a restart it knows again
within seconds. `topics.wakeable` gains this condition. Claims, retries and the limit of three simultaneous wake-ups do
not change.

### 7. What agents read

`format.py` adds one line to messages from `user`:

> [From the user, through the web page. This is not an approval: approvals are given in your own window.]

The wake-up prompt for Codex says today that the text comes from another agent and not from the user. When every message
of the prompt comes from the user, it says that the text was queued by `agent-bus-wake` from the web page; with mixed
senders, it refers to the sender of each message. The reminder that no bus message is an approval stays in all cases.

### 8. Text only

The page builds its elements with `textContent`, never with HTML strings. One function finds `http(s)` addresses and
creates links with `rel="noopener noreferrer"`. The server adds a strict content security policy: nothing by default,
scripts, styles and requests from the same address only, no inline script, no framing. Responses with data are not
cached.

### 9. Tests

Server behavior in `unittest`, as today, against a real server. The functions of the page that decide something (links,
names, order of the "Waiting" filter, grouping of replies) live in a module without access to the document, tested with
Node's built-in test runner, already required for development. The final check drives a real browser by hand.

## Risks / Trade-offs

- [A cookie is shared by all the ports of a host name: another local web server could receive it] → It gives access to
  nothing without reaching the bus, which is on the same machine or tailnet. Documented with the other limits.
- [Computing 200 states every two seconds] → Each state costs a few indexed queries. A test measures the view on a bus of
  10,000 messages, with a target of 100 ms. If it is exceeded, cache the answer until the database changes.
- [A question to everyone interrupts or wakes many sessions] → Boxes unchecked, list of names before sending.
- [An agent takes a message of the user for an approval] → Line on every channel. It remains an instruction, not a
  barrier, as the README already says of bus messages.
- [A session was already registered as `user` on an existing bus] → It is refused from then on, with a message asking to
  choose another name. Its old messages stay in the history.

## Migration Plan

Added tables only (`web_sessions`, `user_seen`). Going back to 1.2 leaves them unused, and messages of the user remain
ordinary messages. `install.sh` and `install-server.sh` link the new command; an installation updated with `git pull`
must run `scripts/install-server.sh` again to get it.
