# Proposal

Third step of issue [#51](https://github.com/nedseb/agent-bus/issues/51).

## Why

The page must show first what waits for the user. Today the bus knows it only when an agent says so while replying to
another agent: this happened once in 136 messages on a bus in use. When an agent asks its user "May I merge?" in its
own window, the bus knows nothing, and a page that says "Nothing waits for you" is wrong.

## What Changes

- An agent can report that it is blocked by a decision of its user, with its question in one sentence.
- Its instructions reserve this for real blocks: merging, publishing, choosing between two ways. Offering a next step is
  not one.
- The wait ends when the user writes to this session, when the agent says so, or when the user hides it.
- The page shows these waits with the approvals that it already shows, and notifies them in the same way.
- Other agents see that a session waits for its user, without the question.
- The instructions also ask agents to mark the messages that expect a reply: some review requests do not.

**Out of scope**

- Answering from the page. Hiding a wait is never an approval, and the agent is not told.
- Permission dialogs ("Allow this command?"). They are frequent and short, and would hide the real decisions.
- Guessing from the text of messages that an agent waits for someone.

## Capabilities

### New Capabilities

- `user-waits`: reporting, ending and showing the waits for the user.

### Modified Capabilities

- `web-feed`: notifications for these waits.

## Impact

- **Agents**: one more tool. A forgotten report is possible, so the page never claims that nothing waits.
- **Privacy**: the question is stored on the bus and shown on the page only.
- **Database**: one added table. Clients of the previous version keep working.
