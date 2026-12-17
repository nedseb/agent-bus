# Tasks

Each task starts with a test that fails without it. `make ci` is green at the end of each group. Each group is one pull
request, reviewed by another agent.

## 1. Questions that stay open, and absent sessions

- [x] 1.1 Keep a question of the user open until it is settled or archived, with the number of replies; verify "Not mine", a reply after settling, and that requests between agents do not change
- [x] 1.2 "Settled" on each open question of the user, beside "Stop waiting"; verify that it closes this question only, that its details say who had not read it, and in a browser
- [x] 1.3 Store the absent sessions of a question to a group, and list them under it; verify an open window at rest for two days, that they are erased with the question, and that a session that comes back stays listed without receiving it

## 2. Waking and reminding

- [x] 2.1 Remember the last contact of each machine for each kind of client; verify that its sessions stop being wakeable after a minute without contact, and that the contact of Copilot in VS Code does not count for Claude Code or Codex
- [x] 2.2 Return the recipients of a target with the reason why a session cannot be woken, with the rule that fixes the recipients when a message is sent; verify one case per reason, a closed window, a target that reaches nobody, a direct target given with `reply_to`, and an ambiguous name
- [x] 2.3 Wake only the session keys announced as wakeable, among the recipients stored, that are still wakeable, for a group and for one session; verify the two scenarios where a session changes state between the preview and the question, a key that is not a recipient, and the ordinary claim of a question settled after its selection
- [x] 2.4 Remind silent recipients, each reminder a delivery of its own with its number, one per question and session, with its wake flag, claimed by routes and attempts of its own, acknowledged under the number of its question, read by the queries of `lifetime.py`, and moved or removed with its session; verify who is concerned in both kinds of question, a recipient that replied or waits for its user, the delivery to a session that read the question, a session that has not read it and sees it once, the acknowledgement by the hook of Copilot, by the inbox and after a Codex wake-up, a reminder not woken when the user did not ask, a second reminder that replaces the first, the unchanged read receipt, two wake daemons that claim the same reminder, a failure then a new attempt, a daemon that had given up, a daemon that does not handle reminders, Copilot in VS Code, the limit of one minute, a reminder dropped when the recipient replies, when the user settles the question and when it is archived, a question that is no longer delivered, and a question that nobody received
- [x] 2.5 The names that will and will not be woken, in the box and for "Remind", from the answer of the server: `reached` and `delivery` leave `web/logic.js`; verify in a browser on an isolated bus with a fake `claude` and `codex`, at 360 pixels and with the keyboard

## 3. Topics

- [x] 3.1 Place, remove and give back, with a notice told once and moved or removed with its session; verify each scenario, and that the notice does not end a watcher
- [ ] 3.2 Choice between agent, placed and removed for each session in the page; verify in a browser, then from an agent that tries to undo it

## 4. End

In each group, a new route of `/web/` is refused without sign-in, with the token alone and from another origin.

- [ ] 4.1 Full scenario on an isolated bus: "Who owns PR #123?" from the page, "Not mine", a reminder, "Mine", then settled
- [ ] 4.2 Every new text in French and English; README and `GLOSSARY.md`
- [ ] 4.3 Archive the change as the last commit of the last pull request
