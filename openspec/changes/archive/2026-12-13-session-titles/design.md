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
| Claude Code | Last `custom-title` line of the conversation file, or else last `ai-title` line. Claude Code repeats them, so the last 256 KB are enough; a new conversation has none |
| Codex | `session_index.jsonl`, last line of the session |
| Antigravity | `conversation_summaries.db` of the editor or of the terminal application; the title is often empty |
| OpenCode | Table `session_v2` of `opencode.db`; its plugin calls the same hook and does not change |
| Copilot CLI, Copilot in VS Code | `name` in `workspace.yaml` of the session; often the whole first request, therefore cut |

Each read is bounded in size and time, read-only, and any error means "no title". Titles are limited to 80 characters
on one line. On the files of one real machine, the slowest read took 18 ms.

A title that cannot be read is not sent, and the bus keeps the one it knows: a client that is writing must not make the
name change. `share_titles: false` in `config.json` says explicitly to forget.

The bus keeps a title with the session and not with its name, in a table of its own: a session can change its name, and
another session can take over a name that is no longer used. When a session gets a new identifier, it is a new
conversation: the old title does not follow, and the new one comes with the next hook. The list of agents that other agents read leaves titles out, to keep it short and neutral. It is not a
protection: whoever has the shared token can create a link to the page. A separate token for the user would be another
change.

The title travels in a header of the request, never in its address, because servers and proxies write addresses in their
logs.

Asking agents to declare a title was rejected: the `task` field already allows it, and almost no session fills it.
When a session did declare a task, the page prefers it, because a title can describe the beginning of a long
conversation only. The page shows the last message for the same reason.

### 2. The current page uses the names too

The page gets the new names now, without waiting for its new layout. The rule is the same in both.
A name shows the first 40 characters of the title, because the list is narrow; the details show all of it.

## Risks / Trade-offs

- **A client changes its files** → no title, and the name falls back to client, folder and time. Tests use samples of
  each format.
- **A title is outdated** → a declared task replaces it, and the user can rename the conversation.
