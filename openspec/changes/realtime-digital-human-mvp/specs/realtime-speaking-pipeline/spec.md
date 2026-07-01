## ADDED Requirements

### Requirement: Realtime speaking state
The system SHALL track speaking requests as realtime pipeline state.

#### Scenario: Speaking request accepted
- **WHEN** text is submitted for speech
- **THEN** the system records the text, marks speaking state, and updates avatar state for console and OBS views

### Requirement: Adapter boundary
The system SHALL keep TTS and digital human execution behind replaceable adapter functions.

#### Scenario: Placeholder adapter
- **WHEN** no real TTS or digital human service is configured
- **THEN** the system still accepts speaking requests and exposes placeholder runtime status
