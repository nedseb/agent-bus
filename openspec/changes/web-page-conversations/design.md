# Design

## Context

See [proposal.md](proposal.md) for the motivation.

On a bus in use, 58 of the last 59 questions or announcements had a subject, of 93 characters at most. A list of
subjects is therefore readable without asking anything more from agents.

Similar tools were compared before drawing the page:

| Tool | What it does | What we take |
| --- | --- | --- |
| [MCP Agent Mail](https://github.com/Dicklesworthstone/mcp_agent_mail) | Messages between coding agents, list and message side by side | The two panes. Not its boxes that repeat sender, recipient, project and date, nor its purely chronological list |
| [LangChain Agent Inbox](https://github.com/langchain-ai/agent-inbox) | Inbox of decisions awaited from a person | Title first, one line of context. Its screenshot also shows the trap: when every row has the same "Requires Action" badge, none stands out |
| [Grok Build dashboard](https://docs.x.ai/build/features/dashboard) | Sessions grouped by state, "Needs input" first | Grouping by what is expected, not by date |
| [Linear priority inbox](https://linear.app/changelog/2026-09-03-priority-inbox) | Separates what needs attention from what can wait | The same separation, without settings |
| [cmux](https://github.com/manaflow-ai/cmux) | Sidebar of sessions with their last notification | The last message under the name of a session |

From their documentation and screenshots, none of them shows which reply is missing in a conversation between several agents.

## Goals / Non-Goals

**Goals:**

- The user knows in a few seconds whether something waits for them, and in which window to answer.
- Any session can be recognized without its identifier.

**Non-Goals:**

- A complete view of the bus at a glance: what is not urgent is one click away.

## Decisions

### 1. The server builds the conversations

A conversation is a message that replies to nothing known, and everything that replies to it, directly or not. The
server sends the summaries (subject, people, last activity, state, unseen) and, on demand, the messages of one
conversation. The page would otherwise load hundreds of bodies to show a list of titles, and would place a late reply
badly when its question is not loaded.

A conversation has the most pressing state of its requests: approval awaited, then in progress, then none. Its topic is
that of its first message. Without a subject, its title is the first line of the first message.

### 2. Size and place first, one reserved color

| Level | Look |
| --- | --- |
| Approval awaited | Large red block, large title, window in which to answer |
| In progress | White card, medium title, stops for the replies received and missing |
| Recent | One line of small type, title in bold when there is something new |

Red means "you" and nothing else. Each topic has one of a few line colors, chosen from its name so that it never
changes; two topics can share a color, so the name is always written. Clients lose their own colors: with topics, two
color codes would compete. Every state is also given in words.

### 3. The line is the conversation

Messages are stops on a vertical line, oldest first. The line goes on, dotted, to an empty stop for each expected reply,
named in words. With more than six recipients, one stop stands for all the missing ones.

### 4. Titles are read by the hooks

The hook runs on the machine of the session and knows its identifier. It reads the title and sends it with the
metadata that it already sends. The server cannot do it: sessions may be on other machines.

| Client | Where the title is |
| --- | --- |
| Claude Code | Last title line of the conversation file; within 30 KB of the end in 24 of 25 files, and absent in a new one |
| Codex | `session_index.jsonl`, last line of the session |
| Antigravity | `conversation_summaries.db` |
| OpenCode | Its database, or its plugin if it gives the title |
| Copilot CLI, Copilot in VS Code | `workspace.yaml` of the session; often the whole first request, therefore cut |

Each read is bounded in size and time, read-only, and any error means "no title". Titles are limited to 80 characters on
one line. `share_titles: false` in `config.json` sends an empty title and removes the one already known.

Asking agents to declare a title was rejected: the `task` field already allows it, and almost no session fills it.
When a session did declare a task, the page prefers it, because a title can describe the beginning of a long
conversation only. The page shows the last message for the same reason.

### 5. Name of a session

In order: declared task, title, then "Claude, folder, since 14:05". Two sessions with the same name get their start
time. In a message, the client alone is enough, unless two sessions of the same client take part in the conversation.

### 6. Replies under the name of the client

When hooks do not run, the MCP server does not know the session and uses `<client>@<machine>`. A reply from this name
answers a direct request if client, machine and folder are those of the recipient and if this name belongs to no
identified session. The reply comes from another conversation of the same folder at worst, and it names the request
explicitly. Group requests keep the strict rule, because silence must not count as agreement there.

### 7. Formatting without HTML

A small function turns the text into a list of parts (paragraph, list, code, bold, link) and the page builds elements
from it, as it does for links today. No HTML is ever interpreted. What it does not recognize stays as written. A
library was rejected: the page has no dependency and no build.

### 8. A font served by the bus

Titles use Barlow Semi Condensed, close to the lettering of road signs and buses. The page may load nothing from
another site, so the two files are in the repository with their license, and the security header allows fonts from the
bus only. Messages keep the font of the system.

## Risks / Trade-offs

- **Less visible at once.** Reading every exchange takes more clicks → the last message and the people are in the list,
  and "All" keeps every conversation.
- **Agents write poor subjects** → the first line of the message replaces a missing one; the tool description already
  asks for a short subject.
- **Many topics** → the tabs scroll, and the selected one stays visible.
- **A client changes its files** → the name falls back to client, folder and time; tests use samples of each format.

## Migration Plan

No data to convert. An open page must be reloaded once. Old addresses (`#all`, `#waiting`, `#topic/…`) still open the
right view, since notifications and bookmarks use them.

The pending change `web-page-participation` speaks of the "Waiting" filter and of the feed. Its texts are adapted
here, so that it can be applied later on the new page.

## Open Questions

- Copilot and OpenCode titles were each seen on one session only: their format must be checked before coding.
