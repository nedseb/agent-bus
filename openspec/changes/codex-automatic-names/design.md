# Design

## Context

Codex CLI 0.177.4 uses UUID version 7: 48 bits of time in milliseconds, then random bits. The first 8 hexadecimal digits
change every 65.5 seconds. Claude Code, Copilot and Antigravity use UUID version 4, which is random.

## Decisions

### 1. The last 8 characters

They are random in version 7 too. The names of the other clients do not change: there is no reason to rename them.

### 2. No migration

The bus ties messages and topics to the whole identifier. The new name joins the same session at its first contact, as
after `bus_register`. The old name stays in the list until it expires.

### 3. A wake-up queued before the change of name

Codex can start a queued wake-up hours later. Its prompt names the session as it was then. The hook accepts the current
name, the automatic one, and the automatic one of the previous versions. Before, a session that chose a name meanwhile
left the message reserved for 24 hours, then was woken again for it. The hook acknowledges the message after its contact,
because the bus learns at this contact that the new name is one of the session.
