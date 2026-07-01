## ADDED Requirements

### Requirement: Local operator console
The system SHALL provide a local browser console for operating the live MVP.

#### Scenario: Open console
- **WHEN** the operator opens `/console`
- **THEN** the system displays current live status, active product, recent comments, speaking state, avatar state, and fallback state

### Requirement: Manual speech trigger
The system SHALL allow the operator to submit text for the digital human to speak.

#### Scenario: Speak text
- **WHEN** the operator submits a non-empty text message
- **THEN** the system records a speaking request and updates live status without changing the active product

### Requirement: Fallback control
The system SHALL allow the operator to turn fallback mode on and off.

#### Scenario: Enable fallback
- **WHEN** the operator enables fallback
- **THEN** the system marks fallback state as active for OBS and console views
