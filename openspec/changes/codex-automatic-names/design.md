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

### 3. A wake-up queued before a change of name

Codex can start a queued wake-up hours later. Its prompt names the session as it was then. Before, the hook compared
this name with the current one: after a change of name, the message stayed reserved for 24 hours, then could wake the
session again. A name is not a proof either: two old sessions can have had the same one, and a prompt can be copied into
another conversation. The hook now sends the numbers of the messages, whatever the name. The bus marks as read only those
that a wake-up reserved for this session, because the reservation records its identifier. The hook does it after its first
contact, when the bus knows its name. A server of a previous version does not check the reservation.
