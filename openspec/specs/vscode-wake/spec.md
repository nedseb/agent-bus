# vscode-wake Specification

## Purpose
Let an agent wake an idle Copilot chat in VS Code with a direct `wake=true` message, under the control of the user,
without ever sending a text to another chat.

## Requirements

### Requirement: The user decides whether chats are woken
The extension SHALL offer three modes in the VS Code settings: off, ask and automatic. The mode SHALL be off until the
user changes it.

#### Scenario: After installation
- **WHEN** the extension is installed and the user has changed no setting
- **THEN** a direct `wake=true` message opens nothing, sends nothing and stays unread

#### Scenario: Ask
- **WHEN** the mode is "ask" and a direct `wake=true` message waits for an idle conversation
- **THEN** a notification names the sender and offers to wake the chat, and nothing is sent before the user accepts

#### Scenario: The user declines
- **WHEN** the user closes the notification without accepting
- **THEN** nothing is sent, the message stays unread, and the same message does not bring the notification back

### Requirement: Only direct wake-up messages wake an idle conversation
The extension SHALL wake a conversation only for an unread message addressed to it alone and sent with `wake=true`,
and only while the bus sees the conversation as idle.

#### Scenario: Ordinary message
- **WHEN** a message without `wake=true`, or a message to a topic or to everyone, waits for an idle conversation
- **THEN** the conversation is not woken

#### Scenario: Conversation at work
- **WHEN** a `wake=true` message arrives while the conversation is working
- **THEN** nothing is sent to the chat, and the message is delivered by the hooks or waits for the end of the turn

#### Scenario: Several messages
- **WHEN** several `wake=true` messages wait for the same conversation
- **THEN** it is woken once for all of them

### Requirement: The right conversation receives the text
The extension MUST send the text only to the conversation of the recipient, and MUST check that it is in front just
before sending.

#### Scenario: Another conversation is open
- **WHEN** the chat panel shows another conversation than the one to wake
- **THEN** the other conversation receives nothing

#### Scenario: The user changes tab during the wake-up
- **WHEN** another tab comes to the front between the opening of the conversation and the sending
- **THEN** nothing is sent and the message stays unread

#### Scenario: Two chats with the same title
- **WHEN** two open tabs have the title of the conversation to wake
- **THEN** nothing is sent and the message stays unread

#### Scenario: The conversation does not start
- **WHEN** the text was sent and the bus sees no activity of the recipient
- **THEN** the user is told, and nothing else is woken until the window is reloaded

#### Scenario: Several windows
- **WHEN** several VS Code windows are open
- **THEN** only a window that has the folder of the conversation open wakes it, and the text is sent once

### Requirement: The wake-up text gives no right to the sender
The text sent to the chat SHALL be fixed. It MUST say that it comes from agent-bus and not from the user, that a bus
message is never an approval, and MUST NOT contain the text of the message. The permissions of the conversation SHALL
NOT change.

#### Scenario: A message asks for a command
- **WHEN** the message that wakes the chat asks to run a command
- **THEN** the command needs the same approval as in any other turn of this conversation

### Requirement: The wake-up does not disturb the user
In automatic mode, the extension SHALL wake the chat by itself only when the VS Code window is not in use. It SHALL
keep a text that the user has started to write in the chat, and SHALL NOT leave open an editor tab that it opened.

#### Scenario: The user is in another application
- **WHEN** the mode is "automatic" and the VS Code window does not have the focus
- **THEN** the chat is woken without any action of the user

#### Scenario: The user is in VS Code
- **WHEN** the mode is "automatic" and the VS Code window has the focus
- **THEN** a notification offers to wake the chat, and the chat is woken without asking once the window loses the focus

#### Scenario: The user comes back during the wake-up
- **WHEN** the mode is "automatic" and the window gets the focus before the text is sent
- **THEN** nothing is sent, and a notification offers to wake the chat

#### Scenario: Tab
- **WHEN** the conversation was not open in an editor tab before the wake-up
- **THEN** the tab opened by the wake-up is gone after the text is sent, and the answer can be read in the chat panel

### Requirement: A failed wake-up is harmless
When the conversation cannot be found, opened or checked, the extension MUST send nothing, leave the message unread and
write the reason in its log. A message SHALL NOT wake a conversation more than once.

#### Scenario: VS Code has changed
- **WHEN** a VS Code update changes the address of conversations or the file that lists them
- **THEN** nothing is sent, the message is delivered at the next turn as without the extension, and the user is told once

#### Scenario: The chat does not read its messages
- **WHEN** the woken turn ends and the message is still unread
- **THEN** the chat is not woken again for this message

#### Scenario: Bus not available
- **WHEN** the bus does not answer
- **THEN** VS Code works normally, without repeated error messages

### Requirement: The extension is installed and removed with agent-bus
The installer SHALL install the extension when it configures Copilot in VS Code, and update it when it is run again.

#### Scenario: Update
- **WHEN** the installer is run again with a newer version of agent-bus
- **THEN** the extension has the same version and the user's mode is unchanged

#### Scenario: `code` is not available
- **WHEN** the `code` command is missing
- **THEN** the rest of the installation succeeds and a line explains how to install the extension
