# WP47 — Provider discovery provenance

## Implemented

- Record each successful adapter/query/provider observation separately, including repeated sightings.
- Persist the adapter identifier, exact search query, UTC observation timestamp, and SHA-256 fingerprint of the immutable candidate payload.
- Expose per-provider discovery history in chronological insertion order.
- Enforce append-only sighting records with SQLite update/delete triggers.
- Keep provider candidate identity immutable: new sightings add provenance but do not overwrite candidate evidence or alter review decisions.
- Continue to keep failed adapter/query outcomes separate from candidate evidence; sanitized failure details are returned by intake.

## Interpretation and limits

A repeated sighting means a source returned the candidate again; it does not independently prove provider identity, API reliability, rights, or data quality. Matching fingerprints indicate identical captured candidate payloads, not legal identity verification. Distinct provider IDs are not automatically merged based on display-name similarity or shared domains. Potential aliases require a separate evidence-backed, human-reviewed reconciliation decision.

The sighting log is append-only within the local SQLite database. It is not tamper-proof against an administrator with direct database/file access and is not a distributed audit service. Candidate insertion and sighting append currently occur in separate SQLite transactions; an interruption between them can leave a registered candidate without its corresponding sighting record. This is surfaced as a known consistency limitation for a later atomic-batch refinement.

## Not authorized

No candidate is auto-approved, no source is enabled for polling or training, and no external provider API is contacted by this persistence layer.
