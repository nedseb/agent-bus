# Tasks

Each behavior starts with a test that fails without it.

- [ ] 1.1 For each client, record what the hook receives for a typed prompt, a wake-up and a background notification; correct the design
- [ ] 2.1 Report, replace and end a wait; verify a session without hooks, a session that changes its name, and an older client
- [ ] 2.2 End it when the user writes; verify typed prompts, wake-ups, background notifications and a reply with `awaiting_user`
- [ ] 2.3 Time: one hour, offline session, 24 hours
- [ ] 2.4 Hide from the page only; verify the sign-in, the refusal for the shared token, and that the agent receives nothing
- [ ] 2.5 State in the list of agents, without the question
- [ ] 3.1 Instructions of the tools: when to report, and when to set `expects_reply`; verify that no text suggests an approval
- [ ] 3.2 Waits in the current page and notifications, in French and English
- [ ] 4.1 README, review by another agent, trial by the user with Claude Code and Codex, `make ci` and archive
