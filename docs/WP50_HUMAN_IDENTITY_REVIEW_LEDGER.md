# WP50 — Human provider identity review ledger

## Implemented

- Store explicit identity decisions for pairs of already-discovered provider IDs.
- Supported decisions: same legal/entity identity, distinct entities, or inconclusive.
- Require reviewer identity, reason, evidence references, and a timezone-aware timestamp.
- Canonicalize pair ordering so reversed input does not create a second pair key.
- Preserve append-only decision history with SQLite update/delete protection.
- Keep both provider candidate records intact. Even a same-entity decision does not merge IDs, credentials, sightings, approvals, or polling state.

## Safety

Identity decisions are audit records only. They do not modify provider allowlists, rights status, data permissions, model eligibility, or training configuration. A future operational merge would require a separate explicit migration plan, preserved aliases, impact analysis, and authorization controls.
