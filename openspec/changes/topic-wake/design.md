# Design

## Context

The HTTP send path passes `wake` for direct delivery. The database already freezes topic recipients and
supports wake flags on individual recipients for the authenticated web path. The daemon consumes those flags.
The VS Code extension deliberately accepts only direct wakes. See the [proposal](proposal.md).

## Goals / Non-Goals

**Goals**

- Keep one message, one recipient snapshot and one set of reply states for a topic request.
- Preserve the operator's control over which topics can cause agent-initiated wake-ups.

**Non-Goals**

- Adding new client wake mechanisms or changing authenticated web-user wake actions.
- Managing hardware leases or deciding whether a human or agent can use a device.

## Decisions

1. **Configure the exception on the server.** Use a default-empty map of canonical topic names to positive
   recipient limits. Topic creation and membership APIs cannot change the map. Validate configurations and
   reject broadcast aliases. The shared agent credential means the policy applies to any agent allowed to send
   on that server. Choosing an enabled topic explicitly is the permission boundary. Adding client-side flags
   alone would leave the HTTP send path unprotected.
2. **Use existing group storage and dispatch.** Validate the authorization and the reply mode on the common
   agent HTTP send path. Under the same database transaction, freeze recipients, determine eligibility, check
   the limit, store the message and flag eligible recipients. Apply the limit to unique session identities.
   Do not expand the send into direct messages. The daemon must recheck eligibility immediately before a claim
   or dispatch and use its existing client restrictions, claim handling and concurrency limit. A live watcher
   can continue ordinary delivery. Clients without daemon-driven group wake support keep ordinary delivery.
3. **Report scheduling rather than execution.** Add optional recipient and scheduling information to the send
   response and render it in the MCP tool, including recipients present in the snapshot but skipped for wake.
   A queued wake is asynchronous and a recipient can read the message first. Reuse normal history, reply
   tracking and the original `reply_to`. Previous-minor clients can continue parsing their existing fields.
4. **Keep the shared-device policy outside the feature.** STeaMi V1c illustrates the workflow, using one
   `everyone` request and explicit `libre` replies. In that deployment, a device topic can be authoritative
   only if its roster covers every session that can access the device. Existing topic membership and attendance
   rules may omit a temporarily disconnected session from a snapshot. The operator must account for such
   sessions under the existing coordination rules before adopting a topic for access requests. This proposal
   does not change those rules, and a bus message grants no authorization.

## Risks / Trade-offs

- A topic can have many subscribers. An explicit per-topic limit and rejection before storing a request avoid a
  surprise partial wake-up.
- Eligibility can change between storage and dispatch. Sender feedback describes what was queued and the
  original request remains readable and answerable.
- A shared agent credential has no per-agent permission. Keep the opt-in empty on installations where the
  operator cannot trust every agent to use the enabled topic appropriately.

## Migration Plan

Default the new policy to empty. Reuse the current per-recipient wake flags without changing existing message
formats or requiring a data migration. Deploy the server and verify the disabled default before enabling a topic.
Rolling back the feature restores the old validation for new sends. Existing messages remain available.
