# user-participation Specification

## Purpose

Lets the user take part in the exchanges of the bus, without any agent being able to speak in their name or to take
their message for an approval.

## Requirements

### Requirement: The name of the user is reserved
The bus SHALL reserve the name `user`, whatever its letter case or surrounding spaces. It MUST refuse any request
made with the shared token that writes, registers, reads messages or changes topics under this name.

#### Scenario: Agent writing as the user
- **WHEN** a client with the shared token sends a message from `User`
- **THEN** the bus refuses it and stores nothing

#### Scenario: Agent reading the user's messages
- **WHEN** a client with the shared token asks for the inbox of `user`
- **THEN** the bus refuses

### Requirement: Messages to the user are refused until they can answer
The bus SHALL refuse a message sent to `user`, and tell the agent to ask in its own window.

#### Scenario: Agent writing to the user
- **WHEN** an agent sends a request to `user`
- **THEN** the bus stores nothing and the agent is told to ask the user in its own window
