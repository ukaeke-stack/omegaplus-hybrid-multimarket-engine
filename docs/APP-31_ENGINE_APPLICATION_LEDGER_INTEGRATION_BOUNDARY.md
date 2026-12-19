# APP-31 — Engine-to-application ledger integration boundary

## Status

Architecture contract only. This document does not connect the browser prototype to the Python engine, create an API, select a production database, or authorize any data collector.

## Current components

The repository contains two distinct record systems with different purposes:

1. `src/omegaplus_engine/strategy/shadow.py` implements a Python SQLite paired shadow-forecast ledger. It records candidate and benchmark probabilities before kickoff, then accepts a supplied settlement with provenance. It is used for prospective model comparison. Its settlement provenance is supplied by an upstream process; the ledger does not independently authenticate that source. The `src/omegaplus_engine/data/results_verification.py` reconciliation layer can require agreement from multiple operator-allowlisted source IDs, reject fixture/score disagreement, and fingerprint the consensus. `ShadowForecastLedger.settle_from_verified_consensus` preserves that consensus metadata. This is a consistency and policy gate, not proof of provider ownership or HTTP-response authenticity; adapters must establish those properties before records enter reconciliation.
2. `app-prototype/prediction-record-ledger.js` implements a browser-local publication and settlement event ledger for the interface. Its storage adapter uses browser storage and is not authoritative, synchronized, tamper-resistant, or suitable for production performance reporting.

These systems are not connected. Similar concepts or matching fixture labels do not establish shared identity, common provenance, or equivalence of records.

## Required separation of concerns

- The shadow ledger is research evidence for candidate-versus-benchmark evaluation.
- The application prediction ledger is the user-facing record of selections actually published by an approved serving workflow.
- A shadow forecast must not be presented as a published user selection unless a separate, explicit publication event is created by the approved serving workflow.
- A browser-local record must never be imported into the shadow ledger or counted as server-confirmed performance.
- Shadow settlements must not be treated as independently verified match results solely because they exist in SQLite.
- Research candidate probabilities, production model probabilities, bookmaker prices, and user-facing confidence values are different data fields and must not be substituted for one another.

## Canonical identity and provenance required at the integration boundary

Before records can be exchanged, the approved API contract must define:

- Stable canonical fixture ID and provider-specific fixture references.
- Market key and versioned settlement-rule identifier.
- Model artifact/version and feature snapshot fingerprint.
- Forecast timestamp and fixture kickoff in UTC.
- Record origin: research shadow, production publication, or browser-local prototype.
- Evidence source identity, source record reference, retrieval timestamp, and content fingerprint.
- Settlement status, full-time score, settlement event ID, and correction lineage.
- Explicit ownership scope assigned by the server, never trusted from a client payload.

A match name and kickoff timestamp alone are not a safe join key. Identity resolution must be performed by a controlled canonical mapping process and preserve unresolved/conflicting matches for review.

## Safe integration sequence

1. **Freeze contracts:** approve canonical fixture, market, model, evidence, and event schemas. Version every contract.
2. **Select the serving boundary:** identify the actual API runtime, database, identity provider, and operational owner. Do not infer these from the existence of a SQLite research ledger or browser prototype.
3. **Implement server persistence:** implement the APP-30 append-only record/event model with transactional idempotency, object-level authorization, immutable evidence references, and correction concurrency controls.
4. **Build a one-way research export:** expose read-only, explicitly labelled shadow-evaluation summaries to the model evaluation service. Do not allow the UI to write to research tables.
5. **Build controlled publication:** only a validated, approved production model may publish a user-facing prediction through the authenticated server API. Preserve the exact model and feature snapshot used.
6. **Build settlement ingestion:** accept results only from an approved results adapter or authorized adjudication workflow. Require a configured source-trust policy, independent source agreement, exact fixture identity and score agreement, and a consensus fingerprint before using the verified-consensus shadow settlement path. Validate the recorded market rule against the final score and preserve source evidence. The source allowlist must be operationally governed; adding an identifier to it does not authenticate the provider.
7. **Reconcile and monitor:** compare research, publication, and settlement cohorts by stable IDs; report unmatched, late, corrected, and disputed records separately.
8. **Release only after gates:** require integration tests, authorization tests, concurrency tests, backup/restore evidence, monitoring, and security review.

## Minimum integration invariants

- No cross-system write without an explicitly approved service identity and endpoint.
- No silent fixture matching, record merging, or provenance upgrades.
- No duplicate publication or settlement under retries.
- No concurrent settlement race that produces multiple current outcomes.
- No correction that overwrites the original event.
- No performance metric that combines shadow, browser-local, and server-confirmed cohorts without a labelled, documented calculation.
- No ROI calculation without captured odds and stake data for the same selection and timestamp policy.
- No live or production claim based solely on local tests or synthetic fixtures.
- No source consensus is treated as provider authentication unless the adapter separately verifies transport, account/source identity, and response integrity.

## Verification checklist

The integration is not ready until automated tests prove:

1. Shadow records cannot be read as published selections by default.
2. Browser-local records cannot enter server-confirmed performance queries.
3. Canonical fixture mismatches are rejected or quarantined.
4. Model and feature fingerprints survive publication and settlement retrieval.
5. An idempotent retry creates one server event.
6. Concurrent settlement requests cannot create ambiguous current state.
7. Corrections append and retain the superseded event.
8. Unauthorized users and services cannot read or mutate another owner scope.
9. A backup restore preserves event ordering, fingerprints, and correction lineage.
10. UI trust labels reflect the actual source and confirmation state.

## Current blockers

- APP-30 remains a design contract; no authoritative prediction-ledger API is implemented.
- No production identity provider or server authorization policy is connected.
- No production database/runtime has been selected for this application workflow.
- No approved results-ingestion/adjudication service is connected.
- The Python shadow ledger and browser-local ledger remain separate.

Until these blockers are resolved, keep both ledgers isolated and label their records by origin.