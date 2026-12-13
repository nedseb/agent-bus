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

A second series of trials used an isolated VS Code without display nor account, with a fake local model:

- `workbench.action.chat.openInSidebar` ("Move Chat into Side Bar") moves the conversation of the active tab to the chat
  panel while the answer is being written: the turn goes on and ends in the panel. When the panel already shows this
  conversation, the tab stays and can be closed; the turn goes on too.
- A text started by the user is kept, in the woken conversation and in the one that the panel showed before.
- An unknown address opens a tab with a generic title and sends nothing.
- The title of the tab is the `summary` of the session in the table `sessions_v2`.
- With the focus events of the page blocked, as in a window in the background, the text still goes to the tab.
- VS Code can attach the file of the active text editor to the request, as for any text typed in the chat.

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

### 3. One attempt per message, written in a file

Before a window opens the conversation, its helper writes the number of the last message used for this conversation in
`vscode-wakes.json`, in the configuration folder, under a lock. The windows share this file, and it survives a restart:
a message is never used twice, even when the attempt fails. An attempt that fails is not repeated, since it opens a
tab; the message then waits for the next turn. The only exception is the user who comes back to the window before the
sending: the attempt is undone and the notification is shown.

The messages are not claimed on the bus, unlike in `agent-bus-wake`: the hooks of the conversation read them as soon as
the turn starts, and a claim would hide them. Just before the sending, the helper checks that the conversation is still
idle and has not read them.

### 4. A fixed text

The text asks the chat to call `bus_check_inbox` and answer. Putting the messages in it, as `agent-bus-wake` does,
would show in the conversation the words of another agent as if the user had written them.

### 5. Focus of the window rather than typing

An extension sees typing in text editors, but not in the chats of Copilot, Claude or Codex. Waiting for a pause in the
typing would therefore steal the keyboard from someone who writes to another agent. The focus of the window is known
for sure, so automatic mode acts alone only when the window does not have it.

### 6. Open, check, send, then put the tab away

The text is sent from the tab, because its title can be checked there, which is not possible in the panel. The title
must be the one that VS Code stores for this conversation, and no other tab may have it, since two chats can have the
same title. When VS Code stores another conversation with this title and a tab already has it, nothing tells which one
it is, and nothing is sent either. The tab takes the focus again just before the sending, because VS Code sends the
text to the last chat that had it. The mode and the focus of the window are read again at the same time. The tab opens without replacing
the preview tab of the user. It is then moved to the chat panel, or closed if the panel already shows the conversation.
A tab that was already open stays.

The panel may have shown another conversation before: it then shows the woken one. This is accepted, since the user
finds the previous one, with its draft, in the list of chats.

### 7. A check after sending

The hooks of the conversation tell the bus when a turn starts. If the bus sees no activity of the recipient shortly
after the text was sent, the extension tells the user and stops waking until the window is reloaded: the text may have
gone elsewhere.

## Risks / Trade-offs

- **A VS Code update breaks the wake-up** → nothing is sent, the user is told once, and messages arrive at the next turn
  as today. The README gives the tested version.
- **The text goes to the last active chat, not to an address** → the title of the tab is checked just before sending, and
  the activity of the recipient just after.
- **Cost** → off by default, direct messages only, one wake-up per message.
