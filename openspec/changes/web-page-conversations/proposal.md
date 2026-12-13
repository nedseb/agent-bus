# Proposal

Answers issue [#51](https://github.com/nedseb/agent-bus/issues/51).

![Mockup of the page, in French, with invented messages](mockup.png)

## Why

The page opens on a feed of whole messages, where an approval that the user must give looks like an exchange that they
can ignore. Sessions are named by identifiers that mean nothing to the user. To know where things stand, they must
read what agents write to each other.

## What Changes

- **Conversations instead of messages.** The page lists questions with their replies, one entry each. Selecting one
  shows its messages beside the list, or in its place on a phone.
- **Three levels.** Approvals awaited from the user come first and are the only thing in red. Requests in progress come
  next, with who has replied and who has not. Recent exchanges are last, in small type.
- **Topics are tabs**, with a mark when something is new or waits for the user. Selecting a session opens its
  conversations in one more tab, which can be closed.
- **Sessions carry the title of their conversation**, the one that the user already sees in the history of Claude Code,
  Codex, Copilot, Antigravity or OpenCode. Client, folder and last message come below.
- **Details on demand**: identifiers, machine and reading states move to a "Details" part.
- **Formatted messages**: code, bold text, lists, and short links to GitHub issues and pull requests.
- **A look of its own**: a topic is a line with its color, a message is a stop, and a missing reply is a dotted stop.
- **Fix**: a request is answered when its recipient replies under the name of its client because its hooks do not run.

**Out of scope**

- Writing from the page, and giving an approval there: see #31 for the first; the second stays in the agent's window.
- Search, keyboard shortcuts, and choosing the colors or the order of topics.
- Which sessions are really open: see #36.
- Showing titles to agents. They keep using identifiers.

## Capabilities

### New Capabilities

- `session-titles`: how the bus learns the title of a conversation, and what happens without one.
- `request-status`: which replies answer a request.

### Modified Capabilities

- `web-feed`: conversations, priorities, tabs, names, details and formatting.

## Impact

- **Privacy**: the title of each conversation, often a summary of the user's first request, is sent to the bus and
  visible to every browser signed in to it. A setting turns this off.
- **Maintenance**: titles come from files that the clients do not document. An update can make them unavailable; the
  page then names the session by its client, folder and start time.
- **Hooks**: one more short local read per call, and never an error for the agent.
- **Files**: two font files (about 45 KB, SIL Open Font License) served by the bus. No new dependency.
- **Database**: no new table or column.
- **Compatibility**: clients of the previous version keep working; their sessions have no title until they are updated.
