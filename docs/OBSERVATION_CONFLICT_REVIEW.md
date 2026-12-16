# Fixture and Result Observation Conflict Review

## Purpose
Identify field-level disagreement between providers after source-scoped match IDs have been explicitly linked by an approved identity crosswalk.

## Detection rules
- The caller supplies only active, approved source identity to canonical match ID mappings.
- Unmapped or pending identity candidates are excluded.
- The latest append-only observation is selected per provider match ID and entity type.
- Fixture fields: competition, home/away team identities or names, kickoff and status.
- Result fields: status and full-time home/away goals.
- A field is flagged only when at least two distinct supplied values exist.
- Missing fields are not treated as null and do not create a conflict.
- Findings retain source IDs, external match IDs, observation IDs and exact reported values.

## Meaning and limits
A finding means linked provider observations disagree. It does not determine which provider is correct, whether a result is final, or whether a fixture has been officially rescheduled. No observation is overwritten and no consensus result is emitted.

An authorized review workflow must examine provider policies, source evidence, official competition or club notices and observation chronology before resolving a conflict. The detector does not grant data rights, trust status, training permission or commercial-use permission. It does not automatically settle predictions.
