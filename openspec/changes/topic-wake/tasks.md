# Tasks

## 1. Topic authorization and bounded scheduling

- [ ] 1.1 Add failing cases for enabled, disabled and unknown topics, invalid configuration, informational sends,
  and broadcast aliases. Implement server-side opt-in and retain direct, ordinary topic and web behavior.
- [ ] 1.2 Add failing cases for a fixed snapshot, mixed eligibility, and an over-limit send with no side effects.
  Implement transactional scheduling using the existing recipient wake flags.

## 2. Delivery, tracking and feedback

- [ ] 2.1 Add failing daemon cases for a recipient that starts working, reads or replies before dispatch, and for
  two daemon polls competing for the same recipient. Reuse eligibility checks and claim handling.
- [ ] 2.2 Add failing HTTP and MCP cases for scheduling feedback, the original `reply_to`, `everyone` state,
  and previous-minor payloads. Implement additive response fields and render them in the MCP tool.

## 3. Documentation and verification

- [ ] 3.1 Update the README and OpenSpec project context with the bounded exception. Document the default policy,
  the operator configuration, and the difference between topic membership and device access authorization.
- [ ] 3.2 Run `make ci`.
