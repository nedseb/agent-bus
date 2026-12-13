# Design

## Context

Each direct message records the key of the session that it is for. The inbox also accepted every message with the right
name, whatever this key.

## Decisions

### 1. The name alone is enough only when nobody had it

A message sent to a name that the bus does not know yet records the name as its key. Any other message is for the
session of its key. The inbox, the wake daemon and `bus_history` use the same rule. In `bus_history`, what was sent under
the name before its last registration belongs to the previous owner.

### 2. The key of a session without identifier is retired

Its name was its key. When another session takes the name, the key gets a new value that no session can have. Nothing is
deleted, so that the page still shows the conversations. This session cannot be recognized if it comes back.

### 3. A fixed name keeps its messages

With `agent_id` in the configuration, one name is used by every conversation of the client, one after the other. No
session takes it from another: what waits for the name goes to the current conversation, unless the previous one is
still known under another name.

### 4. The bus refuses a chosen name that has another owner

The client says that a name was chosen by this conversation only. If another session has it and was seen in the last 24
hours, the bus refuses the contact. The client then forgets the name, uses the automatic one and sends the contact
again. If the other session is gone too, the one that comes back takes the name, by the same rule as `bus_register`.
When the owner has no identifier, the name is only given to a session that the bus did not know: it chose the name before
its first hook. The notice is lost when the first contact is the end of a turn or the hook of a subagent, which cannot
show anything. `bus_send_message` does not check the name: a hook or another tool does it before, unless the hooks fail.
