# Proposal

Issue [#83](https://github.com/nedseb/agent-bus/issues/83).

## Why

A message to every session looks like any other on the page. Only small grey words in the list say it, and nothing
above the message once it is open. Without a topic, the line under the title and its space are missing too.

## What Changes

- A conversation that starts with a message to every session has the label "To everyone", in the list and under its title.
- In the list, its stop is wider than the others.
- The first message keeps its distance from the title when there is no line between them.

## Capabilities

### Modified Capabilities

- `web-feed`: how messages to every session are shown.

## Impact

Only the files of the page change.
