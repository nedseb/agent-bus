# Tasks

Before starting: read this change again with what the use of the first one taught, and correct it.

Each task starts with a test that fails without it. `make ci` is green at the end of each group.

## 1. The user on the bus

- [ ] 1.1 Store messages from and to the user with the session key `user`, and accept `user` as a recipient; verify that a request to the user goes from unread to answered, and that the user is not a recipient of `all`
- [ ] 1.2 Keep a question of the user open until it is settled, with the number of replies; verify "Not mine", a reply after settling, and that requests between agents do not change
- [ ] 1.3 Stop delivering a settled question to those that have not read it; verify in the hook, the watcher, the inbox tool and the wake daemon
- [ ] 1.4 Store the inactive sessions of a question; verify the limits of 24 hours and 30 days, and that a session that comes back stays listed without receiving it
- [ ] 1.5 Add the line "This is not an approval" to the four channels and adapt the Codex prompt; verify the exact text, with the user alone and with mixed senders

## 2. Waking and reminding

- [ ] 2.1 Remember the last contact of each machine's wake daemon; verify that its sessions stop being wakeable after a minute without contact
- [ ] 2.2 Return the recipients of a target with the reason why a session cannot be woken; verify one case per reason: client without wake-up, working, watching, no daemon
- [ ] 2.3 Wake only announced sessions that are still wakeable, for a group and for one session; verify the two scenarios where a session changes state between the preview and the question
- [ ] 2.4 Remind silent recipients; verify who is concerned in both kinds of question, the second delivery, the unchanged read receipt and the limit of one minute

## 3. Topics

- [ ] 3.1 Place, remove and give back, with a notice told once; verify each scenario, and that the notice does not end a watcher

## 4. Actions in the page

- [ ] 4.1 Routes to ask, reply, settle, close, remind and correct a topic; verify each effect, refusals without sign-in, with the token alone and from another origin, and readable errors
- [ ] 4.2 Question area: default recipient, number on the button, "everyone must answer", reply; verify in a browser that the right sessions get the message
- [ ] 4.3 Wake-up box and "Remind" with the names that will and will not be woken; verify in a browser on an isolated bus with a fake `claude` and `codex`
- [ ] 4.4 "Settled", closing, inactive sessions, messages to the user and their notifications; verify in a browser, with the tab hidden and visible
- [ ] 4.5 Choice between agent, placed and removed for each session; verify in a browser, then from an agent that tries to undo it
- [ ] 4.6 Every new text in French and English, and every action usable at 360 pixels and with the keyboard; verify in a browser

## 5. Integration

- [ ] 5.1 Full scenario on an isolated bus, with a 1.2 client among the agents: "Who owns PR #123?" from the page, "Not mine", a reminder, "Mine", then settled; verify each state on the way
- [ ] 5.2 Say in `bus_send_message` and in the README that an agent can write to `user`, and describe the actions of the page; verify with the test that reads the list of tools
- [ ] 5.3 `make ci` on Python 3.11 to 3.14

## Workflow follow-up

- Ask another agent to review the wake-up and the identity of the user before merging.
- Archive the change as the last commit of the pull request.
