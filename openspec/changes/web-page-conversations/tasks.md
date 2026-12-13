# Tasks

Each behavior starts with a test that fails without it. `make ci` is green at the end of each group.

## 1. Check what the design supposes

- [ ] 1.1 Find the title of a new, a titled and a renamed conversation in each client, and the address of its file in the hook's input; correct the table of the design
- [ ] 1.2 Measure the reading time on the largest files available; verify that it stays under 20 ms

## 2. Requests

- [ ] 2.1 Count a reply under the name of the client for a direct request; verify same and other folder, machine and client, a name held by an identified session, an approval awaited then given, and a group request

## 3. Titles

- [ ] 3.1 Read the title for each client; verify with samples, a missing, locked, truncated or huge file, control characters and a very long title
- [ ] 3.2 Send it from the hooks, on message delivery and at the end of a turn; verify a new title, a title that disappears, and an older server
- [ ] 3.3 `share_titles`; verify that the bus forgets the known title
- [ ] 3.4 OpenCode: send it from the plugin

## 4. State given to the page

- [ ] 4.1 Build conversations; verify replies to replies, an unknown parent, a late reply, no subject, and a request inside a reply
- [ ] 4.2 Groups, order, "Older", tabs to mark and unseen messages; verify each scenario of the specification
- [ ] 4.3 Messages of one conversation, conversations of one session, older conversations; verify the sign-in and unknown numbers
- [ ] 4.4 Names, start time and last message of sessions

## 5. Page

- [ ] 5.1 Decisions without the document (`logic.js`): names, people, missing replies, formatting; verify with Node, including HTML, unclosed marks and nested brackets
- [ ] 5.2 List, conversation, tabs, sessions and settings, in French and English
- [ ] 5.3 Fonts and their license, served with the right type; verify the security header
- [ ] 5.4 Updates without moving the text, "Back", old addresses, notifications and lost connection
- [ ] 5.5 Verify in a real browser: light and dark, 1400 and 360 pixels, keyboard only, text contrast of at least 4.5, and a bus with 1,000 messages

## 6. Delivery

- [ ] 6.1 Adapt the pending change `web-page-participation` to conversations
- [ ] 6.2 Update README, its screenshot and the demo; describe `share_titles`
- [ ] 6.3 Review by another agent, trial by the user on their own bus, then `make ci` and archive
