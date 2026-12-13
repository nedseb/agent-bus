# Design

## Context

See [proposal.md](proposal.md) for the motivation. What exists since 1.2.0 and shapes the approach:

- `agent_bus/server.py` is a threaded standard-library HTTP server. Every route under `/api/` takes the shared token.
  It listens on the loopback address; other machines and phones reach it through Tailscale Serve, over HTTPS.
- `list_messages` in `agent_bus/db.py` returns the state of each message, computed by `agent_bus/requests.py`.
- Reads, replies and recipients are attached to a session key, not to a name (`agent_bus/topics.py`, `requests.py`).
- The server logs the path of every request.

## Goals / Non-Goals

**Goals:**

- One service to run, as today, and no build step: the files in the repository are the files served.
- The page shows what the server computed. It never works out the state of a request by itself.

**Non-Goals:**

- Protecting the user from a malicious program that runs under their own account: it can read the shared token, hence
  ask for a sign-in link. The reserved name prevents confusion; it is not a barrier. The README will say so.
- Updates faster than a few seconds.
- Giving an approval from the page: a program of the user could sign a browser in and approve in their place. The page
  names the window to open instead.

## Decisions

### 1. The bus serves the page

Static files in `agent_bus/web/` (HTML, CSS, JavaScript modules), served by the existing server. Alternatives: a
separate local program (one more service per machine, nothing on the phone) and a framework (dependencies and a build,
which the project avoids).

### 2. Two separate doors

The page uses `/web/…` routes, which accept only a signed-in browser; `/api/…` accepts only the shared token. One route
belongs to both worlds: `POST /api/web/links`, with the token, creates a sign-in link, and `DELETE /api/web/sessions`
signs every browser out. Sharing `/api/` between the two would have required a permission check in each route, and one
omission would let an agent act as the user in the second change.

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
- Every action is a `POST` with a JSON body, whose `Origin` must have the same host and port as the `Host` header, and
  use HTTPS when the proxy says that the page does.

### 4. Updates by polling

The page asks `GET /web/state` every two seconds, and less often when hidden. The answer holds the topics, the sessions,
the counts and the messages of the current view. It carries an `ETag`: when nothing changed, the server answers 304 and
the page does nothing. Server-sent events would hold one server thread per open tab and need a notification path inside
the server, for a gain of about a second. The state of an *old* message also changes when a reply arrives: sending the
view again avoids a second protocol for such changes.

Older messages come from `GET /web/messages?before=<id>`. Their state is refreshed when the page gets a new reply to one
of them.

### 5. The name `user`

A single function checks the reserved name in every identity the `/api/` routes receive (sender, registered name,
previous name, inbox, claims, acknowledgements, notes, topics). Names are compared after trimming and case folding. The
recipient `user` is refused too, with its own message; the second change lifts only this refusal.

### 6. Seen by the user is not read by the recipient

The page shows messages that agents send each other: writing a read receipt for them would turn "Not read yet" into
"Waiting". A separate table, `user_seen`, has one row per message. A last seen message per view would be smaller, but
a message seen in "All messages" would stay new in its topic. The first sign-in marks the existing messages as seen.
The page sends the identifiers it displayed while visible with `POST /web/seen`.

### 7. Waiting requests and their age

The filter comes from the database, not from the loaded messages. The activity of a request is the date of its last
reply, or its own. The server returns `older: true` after 24 hours; the page only groups. The window to open comes from
the row of the session that replied with `awaiting_user`: client, machine, folder and task.

### 8. Text only

The page builds its elements with `textContent`, never with HTML strings. One function finds `http(s)` addresses and
creates links with `rel="noopener noreferrer"`. The server adds a strict content security policy: nothing by default,
scripts, styles and requests from the same address only, no inline script, no framing. Responses with data are not
cached.

### 9. Two languages in one file

`texts.js` holds every text of the page in French and English. The server returns codes for its errors, not sentences,
and the page translates them. A test checks that both languages have the same keys. `agent-bus-open` stays in English,
like the other commands.

### 10. Notifications from the open page

The page uses the browser's `Notification`, asked for by a click, with the message as `tag`: several tabs show one
notification. The first answer of `/web/state` is the starting point and notifies nothing. A service worker and push
messages would reach a closed page, but need an external service.

### 11. Tests

Server behavior in `unittest`, as today, against a real server. The functions of the page that decide something (links,
names, order of the "Waiting" filter, grouping of replies, what to notify) live in a module without access to the
document, tested with Node's built-in test runner, already required for development. The final check drives a real browser by hand.

## Risks / Trade-offs

- [A cookie is shared by all the ports of a host name: another local web server could receive it] → It gives access to
  nothing without reaching the bus, which is on the same machine or tailnet. Documented with the other limits.
- [Computing 200 states every two seconds] → Each state costs a few indexed queries. A test measures the view on a bus of
  10,000 messages, with a target of 100 ms. If it is exceeded, cache the answer until the database changes.
- [Browsers slow the timers of hidden tabs, up to one minute] → A notification can be late. The README says so.
- [Chrome on Android needs a service worker for notifications] → There, the page only offers the count in the title.
- [A session was already registered as `user` on an existing bus] → It is refused from then on, with a message asking to
  choose another name. Its old messages stay in the history.

## Migration Plan

Added tables only (`web_sessions`, `user_seen`). Going back leaves them unused. `install.sh`,
`install-server.sh` and `install-client.sh` link the new command, so it is available on every machine; an installation
updated with `git pull` must run its installation script again to get it.
