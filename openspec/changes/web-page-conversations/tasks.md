# Tasks

Starts when the request fix, `session-titles` and `user-waits` are merged.

Each behavior starts with a test that fails without it. `make ci` is green at the end of each group.

## 1. State given to the page

- [x] 1.1 Build conversations; verify replies to replies, an unknown parent, a late reply, no subject, and a request inside a reply
- [x] 1.2 Groups, order, "Older", tabs to mark and unseen messages; verify each scenario of the specification
- [x] 1.3 Messages of one conversation, conversations of one session, older conversations; verify the sign-in and unknown numbers
- [x] 1.4 Names, first time seen and last message of sessions; one entry for a session that appears twice
- [x] 1.5 "Mark all as seen" for a tab, and topic shown for a conversation without one; verify that recipients do not change

## 2. Page

- [x] 2.1 Decisions without the document (`logic.js`): names, people, missing replies, formatting; verify with Node, including HTML, unclosed marks, numbered and nested lists
- [x] 2.2 List, conversation, tabs, sessions at work and settings, in French and English
- [x] 2.3 Fonts and their license, served with the right type; verify the security header
- [x] 2.4 Updates without moving the text, "Back", old addresses, notifications and lost connection
- [x] 2.5 Verify in a real browser: light and dark, 1400 and 360 pixels, keyboard only, text contrast of at least 4.5, and a bus with 1,000 messages

## 3. Delivery

- [x] 3.1 Adapt the pending change `web-page-participation` to conversations
- [x] 3.2 Update README, its screenshot and the demo
- [ ] 3.3 Review by another agent, trial by the user on their own bus, then `make ci` and archive
