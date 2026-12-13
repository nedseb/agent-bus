# Tasks

Each behavior starts with a test that fails without it. `make ci` is green at the end of each group.

## 1. Check what the trial left open

- [x] 1.1 In an isolated window, send from the tab, then move the chat to the panel: verify that the tab is gone, that the turn goes on and that the answer is in the panel. Otherwise try to close the tab, and correct the design
- [x] 1.2 Verify what happens when the conversation is already in the panel, with a text started by the user, and when the panel shows another conversation

## 2. Helper

- [x] 2.1 Find the VS Code session of a bus session; verify with a sample database, a missing file, a missing table, a locked file and an unknown session
- [x] 2.2 List the wake-ups for the folders of a window; verify that ordinary messages, group messages, other folders, other clients and working sessions are left out
- [x] 2.3 One attempt per message; verify two windows at the same time, a restart, several messages, and a message still unread after the turn
- [x] 2.4 Tell when the recipient shows no activity after a wake-up; verify with and without a hook
- [x] 2.5 Stay silent when the bus is stopped, and end with its window; verify both

## 3. Extension

- [x] 3.1 Separate the decisions from the VS Code calls, and test them with Node: the three modes, focus, refusal, tab changed, tab in error
- [x] 3.2 Open, check, send and put the tab away; verify with a fake window that every failure sends nothing, and the VS Code calls in an isolated VS Code
- [x] 3.3 Fixed text; verify that it contains no text from the message

## 4. Installation

- [x] 4.1 Build and install the extension from `install-client.sh`, with the version of agent-bus; verify in an isolated home, with and without `code`, and twice in a row
- [x] 4.2 Check the JavaScript files in `make lint`

## 5. Integration

- [x] 5.1 In a real window, with the agreement of the user, who pays for the requests: one wake-up with the window in use (notification, as in the mode "ask") and one with the window in the background. Two windows: only with the tests of the helper
- [x] 5.2 Describe the modes, the cost, the limits and the tested version of VS Code in the README
- [x] 5.3 `make ci`

## Workflow follow-up

- Ask another agent to review the checks before sending and the text of the wake-up.
- Archive the change as the last commit of the pull request.
