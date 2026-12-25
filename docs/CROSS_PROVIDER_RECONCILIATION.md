# Cross-provider fixture reconciliation

The reconciliation layer compares two provider batches conservatively.

## Matching contract
- Competition labels must normalize to the same alphanumeric identity, or resolve to the same reviewed canonical identity through `CompetitionMapping` (optionally provider-scoped).
- Home and away teams must resolve to the same identities using explicit TeamMapping aliases.
- Kickoff timestamps must differ by no more than the configured tolerance (default: 15 minutes).
- Home/away orientation must be identical.

No fuzzy string similarity, scoreline similarity, or reversed home/away matching is used. Provider-local match IDs remain attached to their original records.

## Review outcomes
- A unique one-to-one candidate is returned as a matched pair.
- Multiple candidates, or multiple left-side records competing for one right-side record, are marked ambiguous and excluded from automatic pairing.
- A unique pair with different full-time scores is retained and separately listed in score_conflict_pairs. Neither provider's score is preferred.
- Records with no candidate are reported as unmatched.

This is a reconciliation proposal, not approval to overwrite source data. Human review is required before ambiguous fixtures and score conflicts enter an approved training dataset.

## Limitations
Competition identity supports explicit global and provider-scoped aliases through `CompetitionMapping`; unreviewed labels remain unchanged. Season-aware competition identity remains a future extension. The module compares two batches and does not claim dataset completeness or independently verify results.
