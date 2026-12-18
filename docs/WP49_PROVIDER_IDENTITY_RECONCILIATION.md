# WP49 — Conservative provider identity reconciliation

## Implemented

- Compare unreviewed provider candidates using normalized display-name similarity and exact hostname overlap between official API documentation and terms URLs.
- Emit deterministic, explainable pair suggestions with the signals that triggered them.
- Distinguish a strong review candidate (both signals) from a possible alias (one signal).
- Reject duplicate IDs as reconciliation inputs.
- Require human review for every suggestion; automatic merging is explicitly prohibited.

## Safety and limitations

These signals are triage heuristics, not proof of common legal entity, ownership, API backend, licensing, or data rights. Shared hosting, reseller arrangements, white-label APIs, subsidiaries, and rebranding can create misleading matches. Host comparison is exact only; this avoids unsafe assumptions about public suffixes and parent domains but may miss legitimate aliases.

This package does not mutate the provider registry, transfer approval, combine credentials, merge historical observations, or alter polling/training eligibility. A future reviewed reconciliation workflow must retain both original identities and append a reviewer-attributed decision with evidence references.
