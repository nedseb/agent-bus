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

From their documentation and screenshots, none of them shows which reply is missing in a conversation between several
agents.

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

A conversation has the most pressing state of its requests: approval awaited, then in progress, then none. Its topic
is that of its first message. Without a subject, its title is the first line of the first message.

Long exchanges drift: on the same bus, one has 15 messages and ends on another subject than the first. The title does
not change, so that the entry stays recognizable, and the subject of the last message is shown below when it differs.

10 of the last 27 conversations had no topic, because their two sessions shared none. For display only, they are
filed under the topic of the sender when it follows exactly one.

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

Messages are stops on a vertical line, oldest first. The line goes on, dotted, to an empty stop for each expected
reply, named in words. With more than six recipients, one stop stands for all the missing ones.

### 4. Name of a session

In order: declared task, title, then "Claude, folder, first seen at 14:05": the bus knows when a session first reached
it, not when the conversation began. Two sessions with the same name get this time. In a message, the client alone is
enough, unless two sessions of the same client take part in the conversation.

### 5. Formatting without HTML

A small function turns the text into a list of parts (paragraph, list, code, bold, link) and the page builds elements
from it, as it does for links today. No HTML is ever interpreted. What it does not recognize stays as written. A
library was rejected: the page has no dependency and no build.

### 6. A font served by the bus

Titles use Barlow Semi Condensed, close to the lettering of road signs and buses. The page may load nothing from
another site, so the two files are in the repository with their license, and the security header allows fonts from the
bus only. Messages keep the font of the system.

### 7. Seen by opening, or all at once

Scrolling used to mark messages as seen. With a list of titles, a user who reads only the titles would keep everything
in bold, and the marks would mean nothing. Each tab therefore has a "Mark all as seen" action.

### 8. Sessions at work in the empty pane

On a wide screen, the pane of the conversation is empty until the user selects one. It shows the sessions at work,
with their last message. Only an awaited approval opens by itself: opening any other would mark it as seen without the
user.

### 9. One entry for a session that appears twice

When hooks do not run, the MCP server of a session uses the name of the client, and the session appears twice. The
page merges both when a single identified session of this client exists on the same machine and in the same folder, and
both were seen at most a day apart.
Otherwise nothing says which one it is, and the page shows "Codex, unidentified session".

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
