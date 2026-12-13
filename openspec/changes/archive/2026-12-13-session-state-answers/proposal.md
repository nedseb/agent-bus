# Proposal

Issue [#72](https://github.com/nedseb/agent-bus/issues/72).

## Why

The bus shows some sessions in a state that is not theirs. Antigravity stays at work as long as its watcher runs. A
session that never said what it does is shown as idle. And after 10 to 15 minutes of silence during a turn, the wake
daemon can wake a session that the page presents as working and impossible to wake.

## What Changes

- A session at work that stays silent for 15 minutes is considered as interrupted, by the page and by the wake daemon.
  The daemon used to wait for 10 minutes.
- The hook of Antigravity reports the end of a turn.
- A session that never reported what it does is shown in an unknown state, with its last contact.
- Only the current name of a session says what it does.
- `bus_list_agents` and `agent-bus-status` give the same states as the page.

**Out of scope**: telling whether a session is still open ([#36](https://github.com/nedseb/agent-bus/issues/36)).

## Capabilities

### New Capabilities

- `session-state`: what the bus says of a session, and when it can be woken.

### Modified Capabilities

- `web-feed`: the state of the sessions in the list.

## Impact

- **Antigravity**: run the installer again to add the hook. Until then, it stays shown at work while its watcher runs.
- **Wake-ups**: an interrupted session is woken up to 5 minutes later than before. A daemon of the previous version on
  another machine keeps its delay of 10 minutes.
- **Older clients**: the list of agents gains the field `state` and keeps the others.
