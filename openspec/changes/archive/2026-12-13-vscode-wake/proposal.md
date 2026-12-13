# Proposal

Answers issue [#43](https://github.com/nedseb/agent-bus/issues/43).

## Why

A direct message sent with `wake=true` wakes an idle Claude Code, Codex or Copilot CLI session. A Copilot chat in
VS Code stays silent until the user writes in it, so another agent can wait for hours for an answer. A trial with a
temporary extension showed that VS Code can send a text to one given conversation.

## What Changes

- A small VS Code extension wakes an idle Copilot conversation when a direct `wake=true` message waits for it. It
  sends a short, fixed text that asks the chat to read its agent-bus messages.
- The wake-up is off by default. The user chooses in the VS Code settings: off, ask each time, or automatic.
- In automatic mode, the extension does not interrupt: while the user is in the VS Code window, it shows a
  notification with a button instead of opening the chat.
- The conversation does not stay open in an editor tab that the user did not open.
- When anything is not as expected, nothing is sent and the message stays unread.

**Out of scope**

- Waking a chat when VS Code is closed, or when no window has the folder of the conversation open.
- Claude, Codex and Antigravity chats in VS Code, which already have their own way to wake up.
- Remote windows (SSH, WSL, containers, Codespaces), macOS and Windows.
- Publishing the extension on the Marketplace.
- Waking several conversations from one message sent to a topic or to everyone.

## Capabilities

### New Capabilities

- `vscode-wake`: when and how an idle Copilot conversation in VS Code is woken.

### Modified Capabilities

None. `agent-bus-wake` still never wakes `copilot-vscode` sessions: the extension does it, from inside VS Code.

## Impact

- **Cost**: each wake-up is a model request, billed to the Copilot plan or to the user's own model key.
- **Maintenance**: VS Code does not document the address of a conversation, nor the file that links it to the session
  known by the bus. An update can break the wake-up. The trial was done with VS Code 1.150.0 on Linux.
- **Installation**: the installer adds the extension when it configures Copilot in VS Code; open windows must be
  reloaded once.
- **Dependencies**: none. The extension is plain JavaScript, without a build step or a package.
- **Database**: no change.
