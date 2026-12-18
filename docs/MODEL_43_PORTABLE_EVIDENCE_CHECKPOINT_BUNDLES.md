# MODEL-43 — Portable forecast-evidence checkpoint bundles

## Scope

MODEL-43 adds deterministic JSON export of the complete MODEL-42 checkpoint
registry and offline validation of the resulting bundle. The exported artifact
contains every checkpoint's sequence, ID, embedded validated report, report
digest, UTC timestamp, previous hash, and checkpoint hash, plus a bundle digest.

## Validation

Offline validation checks strict JSON parsing (including duplicate-key
rejection), exact schema fields, embedded MODEL-40 report validity, report
digest references, canonical UTC timestamps, unique checkpoint IDs, sequence
continuity, previous-hash links, checkpoint hashes, and the bundle digest.
No source database is needed to validate an exported artifact.

## Operational boundaries

Export first loads and verifies the source registry. A failed or corrupted
registry therefore cannot be exported as if it were valid. Exported bundles
are portable evidence snapshots; they are not imported into or used to mutate
any live registry by this change.

A self-contained hash chain and bundle digest detect accidental alteration but
do not authenticate the producer. They do not provide trusted time, digital
signatures, an external witness, or protection against an operator who can
rewrite both an artifact and its hashes. For stronger assurance, preserve
copies with independently controlled access and obtain an external signature
or witness in a separately reviewed integration.

The module does not modify forecasts, outcomes, provider permissions, model
promotion, deployment, or wagering.
