# Design

## Context

`agent_bus/session_state.py` holds every rule on the state of a session (#70). This change corrects the rules.

## Decisions

### 1. One delay: 15 minutes

In local histories, 7 silences out of 15,306 during the work of Claude Code lasted more than 15 minutes. Waking a
session that still works starts a second copy of it in the background, so the longer delay is the safer one. The VS Code
extension still wakes sessions at rest only: it writes in an open window.

### 2. The end of a turn of Antigravity

Antigravity CLI 1.5.30 was observed on one turn with two calls to the model: `PreInvocation` came before each call, and
`Stop` once at the end, with the same conversation. It accepts `{}` as an answer. `fullyIdle` is ignored: it can be
false while a background command, such as the watcher, still runs.

### 3. An unknown state

`active` is the default status: it only says that the session contacted the bus. Any word other than `busy` and `idle`
is treated the same way. Such a session is not wakeable, as before, and the page now shows why.

### 4. The current name

The status and the watcher come from the name used last, as for the wake daemon. The last contact is the most recent of
all the names. Limit: a watcher started before a change of name keeps the old name in use until it stops.

### 5. The word `watching` stays in the list of agents

Agents look for it before they start a watcher. It is written beside the state: `at work, watching`. With an older
server, the list keeps its former words.
