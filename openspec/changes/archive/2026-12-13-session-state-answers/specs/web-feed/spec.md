## MODIFIED Requirements

### Requirement: Topics and sessions are listed
The page SHALL show "All" and each topic as tabs. A tab MUST be marked when one of its conversations waits for the
user, or has something new. The page SHALL give the number of working sessions and, on demand, list the sessions seen
in the last 30 days with their state and last message, the offline ones in a collapsed group. A session whose state is
unknown MUST NOT be shown as idle. A session SHALL show the topics that it follows, or that it follows none.

#### Scenario: Selecting a topic
- **WHEN** the user selects the tab `wiki`
- **THEN** only the conversations filed under this topic are shown

#### Scenario: Approval in another topic
- **WHEN** the user looks at `wiki` and a request of `firmware` starts waiting for their approval
- **THEN** the tabs `firmware` and "All" are marked

#### Scenario: Session without a topic
- **WHEN** a session follows no topic
- **THEN** it is in the list of sessions, which says that it follows no topic

#### Scenario: Message without a topic
- **WHEN** a direct message is filed under no topic and its sender follows only `wiki`
- **THEN** its conversation appears in `wiki` and in "All", and the sessions that receive it do not change

#### Scenario: Sender with several topics
- **WHEN** the sender follows two topics or none
- **THEN** the conversation appears in "All" only, without the color of a topic

#### Scenario: Session that reported nothing
- **WHEN** a session contacted the bus a minute ago and never said whether it is at work
- **THEN** the list says that its state is unknown, with the time of its last contact
