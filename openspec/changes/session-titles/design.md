# Design

## Context

See [proposal.md](proposal.md) for the motivation.

## Goals / Non-Goals

**Goals:**

- Recognize a session without its identifier.

**Non-Goals:**

- A title that always describes the current work: a title often dates from the beginning of the conversation.

## Decisions

### 1. Titles are read by the hooks

The hook runs on the machine of the session and knows its identifier. It reads the title and sends it with the
metadata that it already sends. The server cannot do it: sessions may be on other machines.

| Client | Where the title is |
| --- | --- |
| Claude Code | Last title line of the conversation file; within 30 KB of the end in 24 of 25 files, and absent in a new one |
| Codex | `session_index.jsonl`, last line of the session |
| Antigravity | `conversation_summaries.db` |
| OpenCode | Its database, or its plugin if it gives the title |
| Copilot CLI, Copilot in VS Code | `workspace.yaml` of the session; often the whole first request, therefore cut |

Each read is bounded in size and time, read-only, and any error means "no title". Titles are limited to 80 characters
on one line. `share_titles: false` in `config.json` sends an empty title and removes the one already known.

Asking agents to declare a title was rejected: the `task` field already allows it, and almost no session fills it.
When a session did declare a task, the page prefers it, because a title can describe the beginning of a long
conversation only. The page shows the last message for the same reason.

### 2. The current page uses the names too

The page gets the new names now, without waiting for its new layout. The rule is the same in both.

## Risks / Trade-offs

- **A client changes its files** → no title, and the name falls back to client, folder and time. Tests use samples of
  each format.
- **A title is outdated** → a declared task replaces it, and the user can rename the conversation.

## Open Questions

- Copilot and OpenCode titles were each seen on one session only: their format must be checked before coding.
- Claude Code gives the hook a title only when the user chose it; the generated one is read from the conversation file.
