## ADDED Requirements

### Requirement: Product switch without service restart
The system SHALL switch active product by updating runtime state only.

#### Scenario: Switch active product
- **WHEN** the operator switches from product A to product B
- **THEN** the system updates active product and OBS card data without restarting the local server

### Requirement: Product switch validation
The system SHALL reject switches to unknown product IDs.

#### Scenario: Unknown product
- **WHEN** the operator requests an unknown product ID
- **THEN** the system returns an error and keeps the previous active product
