# Spec Delta

## ADDED Requirements

### Requirement: A reply under the name of the client answers a direct request
A direct request SHALL count as answered when the reply comes from the unidentified name of the recipient's client, on
the same machine and in the same folder. A request to a topic or to every session MUST NOT.

#### Scenario: Hooks not running
- **WHEN** a request was sent to `codex@host:1234abcd` and `codex@host`, in the same folder, replies to it
- **THEN** the request is answered

#### Scenario: Other folder
- **WHEN** the reply comes from `codex@host` in another folder
- **THEN** the request still waits

#### Scenario: Everyone must answer
- **WHEN** a request to a topic expects a reply from everyone and `codex@host` replies in place of `codex@host:1234abcd`
- **THEN** the reply of `codex@host:1234abcd` is still expected
