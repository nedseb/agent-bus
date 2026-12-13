# Topic Wake

## Purpose

Wake idle subscribers of an operator-enabled topic while tracking their replies on a single request.

## ADDED Requirements

### Requirement: Topic wake requires explicit operator opt-in

The bus SHALL accept an agent's topic send with `wake=true` only for an existing topic explicitly enabled by
the server operator, with a positive recipient limit, and only when a reply is requested. The bus SHALL
continue to reject agent-initiated wake-ups to `all` and its aliases. Rejected sends SHALL create no message
or wake-up.

#### Scenario: An agent sends a tracked request to an enabled topic

- **GIVEN** the operator has enabled wake-ups for `#steami-v1c`
- **WHEN** an agent sends a request to that topic with `expects_reply=everyone` and `wake=true`
- **THEN** the bus accepts one request and evaluates its fixed recipients for wake-up

#### Scenario: The target is not enabled or the message is informational

- **WHEN** an agent requests a wake-up for a topic the operator has not enabled, for a broadcast, or for a topic message that does not request replies
- **THEN** the bus rejects the send with a reason and queues no wake-up

#### Scenario: The sender uses existing delivery behavior

- **WHEN** an agent sends a direct wake-up or a normal topic message, or an authenticated web user uses an existing wake action
- **THEN** the existing delivery behavior applies

### Requirement: Topic wake is bounded by the fixed recipient list

The bus SHALL schedule wake-ups only for eligible idle sessions in the request's original topic recipient list.
The bus SHALL reject the entire send if the number of eligible sessions exceeds the topic's configured limit.
A later subscriber SHALL NOT be added to the request or its wake-ups.

#### Scenario: Subscribers have different states

- **GIVEN** the fixed list contains an idle wakeable session, a busy session and a session without group wake support
- **WHEN** a tracked topic wake is sent
- **THEN** only the idle wakeable session is queued, while all three retain ordinary delivery and their place in reply tracking

#### Scenario: The limit is exceeded

- **WHEN** more eligible sessions match than the operator permits for the topic
- **THEN** the bus explains that the limit was exceeded and stores neither a partial message nor any wake-up

#### Scenario: A session is no longer eligible before dispatch

- **WHEN** a queued session has already read or answered the request, or is no longer eligible when it would be dispatched
- **THEN** the bus does not wake it for that request and ordinary delivery still applies

### Requirement: Wake feedback is distinct from replies and consent

The send result SHALL identify the fixed recipients and distinguish queued wake-ups from recipients who will
receive the request only through ordinary delivery. Each wake SHALL refer to the original message ID. The bus
SHALL NOT treat a wake-up, a read receipt, or silence as consent or mark a request answered on that basis.

#### Scenario: Everyone must reply

- **WHEN** a request with `expects_reply=everyone` queues some recipients for wake-up and others for ordinary delivery
- **THEN** replies from both sets refer to the same original message and everyone remains required to reply
- **AND** an unanswered request remains pending independently of any wake outcome
