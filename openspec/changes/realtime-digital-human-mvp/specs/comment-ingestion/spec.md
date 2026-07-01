## ADDED Requirements

### Requirement: Comment ingestion entrypoint
The system SHALL provide a local entrypoint for incoming live comments.

#### Scenario: Submit mock comment
- **WHEN** a comment is submitted through the local API
- **THEN** the system stores it in recent comments and makes it visible in the console

### Requirement: Comment filtering
The system SHALL ignore empty comments and keep only a bounded recent comment list.

#### Scenario: Empty comment
- **WHEN** an empty or whitespace-only comment is submitted
- **THEN** the system rejects it without changing recent comments
