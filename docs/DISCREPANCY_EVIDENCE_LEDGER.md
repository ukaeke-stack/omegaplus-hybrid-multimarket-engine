# Discrepancy evidence and adjudication ledger

## Purpose

This ledger stores source evidence and human decisions as append-only JSONL events. It does not modify canonical match records, select a source automatically, or rewrite historical observations.

## Evidence records

Each evidence item stores:
- Stable evidence ID and discrepancy ID
- Source ID and publisher
- Authority class (primary official, licensed data provider, reputable media, other public source)
- HTTPS evidence URL
- Observation timestamp with timezone
- Human-readable claim
- Optional reported full-time score

The authority class is descriptive metadata. It is not a universal reliability score; source authority must be evaluated in the competition and claim context.

## Resolution safeguards

A `confirmed_score` decision requires:
1. An identified reviewer and written rationale.
2. At least two distinct publishers.
3. At least one evidence record classified as primary official.
4. At least one cited evidence record that reports the exact confirmed score.
5. All cited evidence must refer to the same discrepancy.

An `unresolved` decision is allowed and must not contain a score. Conflicting evidence remains visible. Decisions are audit records only; downstream promotion into canonical training data requires a separate, explicit workflow and source-purpose authorization.

## Integrity and operations

Events are serialized deterministically and chained with SHA-256 using the previous event hash. Reading verifies the full chain and fails on altered, reordered, truncated or malformed events. Each append is flushed and fsynced.

**Operational constraint:** use one writer process per ledger file. Multi-writer coordination and external immutable/WORM storage are deployment concerns and are not claimed by this local JSONL implementation. Hash chaining detects changes relative to the retained chain but is not a digital signature and cannot prevent a privileged actor from rewriting the entire file and recomputing hashes.

## Event types

- `evidence_added`
- `decision_recorded`

No update or delete operation is provided. Corrections require a new evidence event or a superseding decision event, preserving the earlier history.
