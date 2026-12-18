# WP60 — Durable operational alert lifecycle and acknowledgement

## Scope
Adds a separate SQLite alert ledger for WP59 evaluation results. It records
alert activation, material severity/detail changes, and resolution as append-only
events. Identical consecutive evaluations are idempotent and do not create noise.

Each alert identity is a SHA-256 digest of provider ID, evidence kind, and alert
code. Current active alerts can be queried with their latest human acknowledgement.

## Human acknowledgement
Acknowledgement requires a named human reviewer, reason, evidence reference,
and timezone-aware timestamp. Acknowledgement is an audit annotation only:
it does not resolve, suppress, downgrade, or authorize an alert. Resolved alerts
cannot be acknowledged.

## Data handling
Only a whitelist of small operational fields is persisted. Arbitrary provider
response text, exception messages, credentials, lease tokens, and raw evidence
are not accepted as alert details. Event and acknowledgement tables reject
UPDATE and DELETE operations.

## Safety boundaries
This ledger does not alter provider rights, feed permissions, retry scheduling,
provider allowlists, model training or activation, production deployment, or
wagering. Acknowledgement is not a compliance or provider approval decision.

## Validation
Tests cover idempotent observations, severity updates, resolution and recurrence,
human-only acknowledgement, acknowledgement not resolving alerts, redaction,
duplicate identity rejection, and append-only audit enforcement.


## WP62 — Human recovery review ledger

An append-only recovery-review table records a human reviewer, one of three
decisions (recovered, still active, insufficient evidence), a reason, an
evidence reference, the review timestamp, and the exact active alert event
being reviewed. UPDATE and DELETE are blocked by SQLite triggers.

A "recovered" review is an assessment, not an automatic closure. The alert
remains active until a subsequent alert evaluation no longer reports it.
Reviews against resolved alerts are rejected. This prevents a stale review
from closing a later recurrence that shares the same alert identity.
