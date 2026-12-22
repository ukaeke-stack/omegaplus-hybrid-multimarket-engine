# Cross-provider fixture reconciliation

The reconciliation layer compares two provider batches conservatively. It is a
proposal generator only; it does not merge provider records or promote fixtures
into a canonical or training dataset.

## Input contract

- Each side must contain records from exactly one provider, and the two provider
  identities must differ.
- Provider-local match IDs must be unique within each batch.
- Kickoff and retrieval timestamps must be timezone-aware.
- Season identity is optional at ingestion, but when supplied it must match exactly after case/separator normalization. A known season never matches an unknown season; season is never inferred from kickoff dates.
- Retrieval timestamps cannot precede kickoff; equality is accepted for boundary records.
- Malformed records, boolean/non-integer/negative goal values, and invalid
  tolerance types fail closed.
- Provider and competition mapping scopes must be either null (global scope) or
  non-empty strings. Other types and blank strings are rejected consistently
  during both alias registration and resolution. Alias keys must also contain at
  least one ASCII letter or digit after punctuation/case normalization; inputs
  such as `!!!` are rejected instead of collapsing to a shared empty key.
- The default kickoff tolerance is 15 minutes; negative tolerances are rejected.

## Matching contract

- Competition labels must normalize to the same alphanumeric identity, or resolve
  to the same reviewed canonical identity through `CompetitionMapping`
  (optionally provider-scoped).
- Home and away teams must resolve to the same identities using explicit
  `TeamMapping` aliases.
- Kickoff timestamps must differ by no more than the configured tolerance.
- Home/away orientation must be identical.

No fuzzy string similarity, scoreline similarity, or reversed home/away matching
is used. Provider-local match IDs remain attached to their original records.

## Review outcomes

- A unique one-to-one candidate is returned as a matched pair.
- Multiple candidates, or multiple left-side records competing for one right-side
  record, are marked ambiguous and excluded from automatic pairing.
- A unique pair with different full-time scores is retained and separately listed
  in `score_conflict_pairs`. Neither provider's score is preferred.
- Records with no candidate are reported as unmatched.

A reconciliation proposal is not approval to overwrite source data. Human review
is required before ambiguous fixtures or score conflicts enter an approved
dataset. Even an unambiguous pair is not independent evidence that either
provider's result is correct or that its publication time is known.

## Limitations

Competition identity supports explicit global and provider-scoped aliases through
`CompetitionMapping`; unreviewed labels remain unchanged. Fixture matching also
includes the explicit season field when available. Missing season is not treated
as a wildcard, preventing same-team/same-competition fixtures from different
seasons from being reconciled. Season values are not inferred from kickoff dates.
The module compares two batches and does not claim dataset completeness, verify
result truth, or establish point-in-time availability.
