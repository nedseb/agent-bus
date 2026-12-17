# web-access Specification

## Purpose

Lets the user, and only them, open the page from their computer or phone, without giving the browser the token
shared by the agents.

## Requirements

### Requirement: The page requires signing in
The bus SHALL send no message, session or topic to a browser that is not signed in. Without a sign-in, the page MUST
say how to open it.

#### Scenario: Unknown browser
- **WHEN** a browser that is not signed in opens the page or asks for its data
- **THEN** it receives no data, and the page names the `agent-bus-open` command

### Requirement: A single-use link signs a browser in
The `agent-bus-open` command SHALL obtain a link that works once, within five minutes, and open it in the browser. It
SHALL be able to print the link instead, and to build it for another address of the bus.

#### Scenario: Link already used or expired
- **WHEN** a link is opened a second time, or after five minutes
- **THEN** the browser is not signed in and the page says why

#### Scenario: Opening from a phone
- **WHEN** the user prints a link for the Tailscale address and opens it on their phone
- **THEN** the phone is signed in and shows the page

#### Scenario: Link shown in a preview
- **WHEN** a messaging application fetches the link to preview it
- **THEN** the link still works for the user

### Requirement: The shared token never reaches the browser
The bus MUST NOT put the shared token in a page, a cookie, an address or a log. A browser's sign-in MUST NOT give
access to the routes of the agents, nor the shared token to the actions of the user.

#### Scenario: Token used on the page's actions
- **WHEN** a client with the shared token and no sign-in uses a route of the page
- **THEN** the bus refuses

#### Scenario: Reading the server's log
- **WHEN** a browser signs in
- **THEN** the log contains neither the link's code nor the browser's secret

### Requirement: A browser stays signed in for 30 days
The bus SHALL keep a browser signed in for 30 days, including across restarts of the bus. The user SHALL be able to
sign out the current browser from the page, and all of them with an option of `agent-bus-open`.

#### Scenario: Signing out everywhere
- **WHEN** the user runs the command that signs out every browser
- **THEN** every open page loses access at its next update

### Requirement: Actions come from the page itself
The bus SHALL refuse any action whose request does not come from the page at the same address. The sign-in MUST NOT be
readable by scripts, and MUST be restricted to encrypted connections when the page is reached through HTTPS.

#### Scenario: Request from another site
- **WHEN** another site open in the same browser tries to mark messages as seen or to sign the browser out
- **THEN** the bus refuses and changes nothing

### Requirement: Messages cannot act on the page
The page SHALL show every text received from an agent as plain text. Only `http` and `https` addresses become links,
which MUST NOT tell the target where they come from. The page MUST load nothing from another site.

#### Scenario: Message containing HTML
- **WHEN** a message, subject, task, session or topic name contains HTML or script code
- **THEN** the page shows its characters and runs nothing

#### Scenario: Other kinds of addresses
- **WHEN** a message contains a `javascript:` or `file:` address
- **THEN** it stays plain text

### Requirement: The user's actions need a sign-in
The bus SHALL accept a message or a closing made as the user only from a signed-in browser, and only from the page
itself.

#### Scenario: Shared token
- **WHEN** a client with the shared token and no sign-in tries to write as the user
- **THEN** the bus refuses and stores nothing

#### Scenario: Another site
- **WHEN** another site open in the same browser tries to send a message
- **THEN** the bus refuses and sends nothing

### Requirement: Reminders and topics need a sign-in
The bus SHALL accept a reminder or a change of topic made as the user only from a
signed-in browser, and only from the page itself.

#### Scenario: Shared token
- **WHEN** a client with the shared token and no sign-in tries to change the topic of a session as the user
- **THEN** the bus refuses and stores nothing

#### Scenario: Another site
- **WHEN** another site open in the same browser tries to send a reminder
- **THEN** the bus refuses and sends nothing
