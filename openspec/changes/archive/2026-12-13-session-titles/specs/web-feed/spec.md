# Spec Delta

## MODIFIED Requirements

### Requirement: Sessions have readable names
The page SHALL name a session by its declared task, or by the title of its conversation, or by its client, folder and
the time when the bus first saw it when it has neither, always with its client. The full identifier MUST be available
on demand, with a pointer or by touch.

#### Scenario: Session with a title
- **WHEN** a Codex session without a declared task has the title "Review of the installer"
- **THEN** the page names it "Review of the installer", with "Codex" and its folder

#### Scenario: Session with a task
- **WHEN** this session declares the task "review"
- **THEN** the page names it "review"

#### Scenario: Two sessions with the same readable name
- **WHEN** two sessions would have the same name
- **THEN** the page adds when the bus first saw each of them
