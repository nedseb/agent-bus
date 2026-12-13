# Design

## Context

See [proposal.md](proposal.md) for the motivation. The bus already stores `awaiting_user` on a reply to a request.

## Goals / Non-Goals

**Goals:**

- The user sees which session is blocked by them, even when no other agent is involved.
- An error leaves a wait too long on the page rather than removing it too early.

**Non-Goals:**

- Detecting every question that an agent asks.

## Decisions

### 1. A tool, not a message to the user

`bus_waiting_for_user(question)` stores the wait of the session; with `done: true` it ends it. A session has one wait
at a time, and a new one replaces it. A message to `user` was rejected: the bus refuses them until the user can
answer, and this is not a conversation.

The tool tells the agent to ask in its own window as well. Its answer says that nothing here is an approval.

### 2. How a wait ends

| Event | Effect |
| --- | --- |
| The user writes to the session | Ends |
| The agent says so | Ends |
| The user hides it on the page | Hidden in every browser; the agent is not told |
| The session looks offline | None: after 15 minutes without activity, a blocked session always does |
| 24 hours | Moved to the collapsed "Older" group |

The same rules apply to a reply with `awaiting_user`. The request itself then waits for the agent again, until its
reply.

### 3. Recognizing the user

The hook "a prompt was submitted" is not proof: it also runs for turns that the client or a wake-up starts. Each client
gives a different evidence:

| Client | Evidence that the user wrote |
| --- | --- |
| Claude Code | The conversation file gives the origin of each prompt: `human`, `task-notification` or `peer`. The last `human` one counts |
| Codex, Copilot | The prompt that the hook receives, unless it begins with `[agent-bus]`, as every wake-up does |
| Antigravity, OpenCode | None: the hook runs before each call to the model, or receives no text. Only the agent or the user ends the wait |

Codex marks a wake-up as written by the user in its own files, so the beginning of the text is all there is. A prompt
that another automation of the user sends to Codex or Copilot is therefore taken for theirs.

In doubt, the wait stays. The hook sends how long ago the user wrote, not at what time: the clocks of two machines can
differ. The bus ends the wait when this is after the report.

### 4. Permission dialogs are left out

Claude Code reports them to hooks. They are frequent, often answered within seconds, and the documentation does not
promise the same events in every editor. They can be added later as another kind of wait.

## Risks / Trade-offs

- **Agents forget to report** → the empty state reads "No approval reported". The delivery before the new page
  shows whether the instructions are followed.
- **Agents report too much** → examples of both cases in the instructions, and a limit of 200 characters.
- **A wait stays after the decision** → one click hides it.
