# Historical eligibility manifest

The `build_historical_eligibility_manifest` function creates a deterministic,
SHA-256-fingerprinted manifest for canonical match records considered as
point-in-time feature history at a specified UTC cutoff.

A record is eligible only when all of the following are supplied and valid:

- explicit commercial-use approval for that match ID;
- timestamp-precision kickoff strictly before the dataset cutoff;
- independent availability timestamp and non-empty evidence reference;
- availability timestamp at or after kickoff and strictly before the cutoff;
- stable identity mappings for both participating teams, with no identity collision.

The function never substitutes retrieval time for availability time. It records
all exclusion reasons rather than silently dropping rows. Team-name normalization
is conservative and does not infer aliases: each spelling must be explicitly
present in the supplied identity map.

The fingerprint covers the canonical record payloads, cutoff, approvals,
availability evidence, and normalized identity map. Repeated calls with the
same inputs produce the same fingerprint; changing any of those inputs changes
the fingerprint.

**Important boundary:** this is an eligibility manifest for feature-history
rows, not a completed training dataset. It does not create labels or training
examples, independently verify licences, assess coverage/representativeness,
train a model, generate forecasts, or authorize production use. The
`training_eligible` field therefore remains `false`.
