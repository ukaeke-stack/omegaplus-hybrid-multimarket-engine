# MODEL-40 — Forecast-evidence report integrity validation

## Scope

MODEL-39 creates deterministic JSON evidence reports. MODEL-40 adds a
standalone validator for exported report text. It rejects malformed JSON,
duplicate keys, missing or unexpected fields, incorrect types, invalid hash
formats, inconsistent verification status, unsorted/duplicate unresolved
references, and mismatched report digests.

## Trust boundary

The validator checks internal structure and recomputes the self-contained
SHA-256 digest. An attacker able to rewrite both the report and its digest can
produce another internally consistent report. This is not a signature,
producer authentication, trusted timestamp, external checkpoint, or durable
tamper-proof archive. Consumers needing authenticity must compare against an
independently trusted checkpoint or signature system.

## Safeguards

Validation is read-only. It does not open or mutate SQLite stores, alter
forecasts or outcomes, change provider permissions, promote models, deploy
models, or place wagers.
