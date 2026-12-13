# Design

## Context

See [proposal.md](proposal.md) for the motivation. Trials on VS Code 1.150.0 (Linux) showed:

- `vscode.open` with `agent-host-copilotcli:/<VS Code session id>` opens this conversation in an editor tab. It took
  about half a second. With an unknown id, the tab shows an error.
- `workbench.action.chat.open` with `{query, preserveInput: true}` sends the text to the last focused chat. The turn
  ran with its usual hooks, and the answer came two seconds later.
- The bus knows the Copilot SDK session id, not the VS Code one. The table `chats_v2` of
  `User/globalStorage/agent-host.db` links them (`provider_data.sdkSessionId`, `owner_session_uri`).
- Open windows do not load an extension installed from the command line before they are reloaded.

Read in the code of VS Code, not tried yet: `workbench.action.chat.openInSidebar` ("Move Chat into Side Bar") moves
the conversation of the active tab to the chat panel.

## Goals / Non-Goals

**Goals:**

- Wake one Copilot conversation with the same rules as the other clients.
- Fail without sending anything, since the method rests on undocumented parts of VS Code.

**Non-Goals:**

- A chat interface or a list of messages in VS Code: the web page does it.
- Support of older VS Code versions.

## Decisions

### 1. A thin extension and a Python helper

The extension starts `agent-bus-vscode-wake`, a command of this repository, and stops it when the window closes. The
helper reads the configuration and the token, asks the bus for pending wake-ups and finds the VS Code session id. It
exchanges JSON lines with the extension, which only decides about the window, opens, checks and sends.

Most of the logic is then tested in Python with the existing tools, and the token stays out of the extension. The
alternative, everything in JavaScript, would duplicate the client and need an SQLite reader.

The helper opens `agent-host.db` read-only.

### 2. The existing wake-up requests, without the daemon

The helper uses `GET /api/wake/pending` with `client_type=copilot-vscode`, which already applies the rules of idle
sessions, and keeps only messages addressed to one session. `copilot-vscode` stays out of `WAKEABLE_CLIENTS`:
`agent-bus-wake` cannot reach a VS Code window, and messages to a group must not wake a chat.

### 3. Claim, send, release

The helper claims the messages just before the window opens the conversation, so that two windows do not wake it twice,
and releases them right after the text is sent or refused. They are then read by the hooks or by `bus_check_inbox`, as
in any turn. The helper remembers the messages it has already used for a wake-up: a second one would cost a request for
nothing. After a restart of VS Code, one more attempt is possible.

### 4. A fixed text

The text asks the chat to call `bus_check_inbox` and answer. Putting the messages in it, as `agent-bus-wake` does,
would show in the conversation the words of another agent as if the user had written them.

### 5. Focus of the window rather than typing

An extension sees typing in text editors, but not in the chats of Copilot, Claude or Codex. Waiting for a pause in the
typing would therefore steal the keyboard from someone who writes to another agent. The focus of the window is known
for sure, so automatic mode acts alone only when the window does not have it.

### 6. Open, check, send, then put the tab away

The text is sent from the tab, because its title and state can be checked there, which is not possible in the panel.
The tab is then moved to the chat panel. The first task tries this. If moving fails or loses the running turn, the
other way is to close the tab, after checking that the turn goes on. A tab that was already open stays.

The panel may have shown another conversation before: it then shows the woken one. This is accepted, since the user
finds the previous one in the list of chats.

## Risks / Trade-offs

- **A VS Code update breaks the wake-up** → nothing is sent, the user is told once, and messages arrive at the next turn
  as today. The README gives the tested version.
- **The title of the tab is the only visible proof that the conversation is loaded** → the extension also compares the
  tab before and after, and refuses the generic title of a tab in error.
- **Cost** → off by default, direct messages only, one wake-up per message.
