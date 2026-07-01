## ADDED Requirements

### Requirement: OBS product card
The system SHALL provide a browser-source page for OBS that renders the active product card.

#### Scenario: Render active product
- **WHEN** OBS loads `/obs/card`
- **THEN** the page displays active product name, merchant, price, package, address, and current speaking text

### Requirement: OBS status page
The system SHALL provide a lightweight OBS/debug status page.

#### Scenario: Render status
- **WHEN** OBS or the operator loads `/obs/status`
- **THEN** the page displays current product, comment connection state, speaking state, avatar state, fallback state, and latest error
