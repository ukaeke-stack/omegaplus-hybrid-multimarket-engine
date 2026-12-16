# Reviewed Cross-Provider Match Identity Crosswalk

## Purpose
Provider match IDs are scoped to their provider. Similar team names, competitions, dates or kickoff times are not sufficient to merge IDs automatically. This component records proposed links and requires an explicit, evidence-referenced human decision before either provider identity resolves to a canonical match ID.

## Workflow
1. An adapter or operator submits a candidate pair with a rationale, evidence reference, timestamp and idempotency key.
2. The candidate remains pending. `canonical_id()` returns `None` until approval.
3. An authorized reviewer approves or rejects the candidate with a reviewer identifier and decision evidence.
4. Approval assigns both source-scoped identities to one stable canonical match ID.
5. Conflicting attempts to map either identity to a different canonical ID fail closed.
6. Decisions and candidates are append-only; later decisions preserve the earlier review history.

## Important boundaries
- This is a review ledger, not a fuzzy matcher or automatic fixture merger.
- It does not prove that supplied evidence is genuine or that the reviewer is authorized; those controls belong to the calling workflow and access-control layer.
- It does not select an authoritative provider, reconcile conflicting kickoff/results, or overwrite observations.
- A canonical identity link does not imply that the source is licensed for acquisition, research, model training or commercial use. Source permissions remain governed separately.
- Do not treat a source-specific `latest` observation as globally verified truth.
