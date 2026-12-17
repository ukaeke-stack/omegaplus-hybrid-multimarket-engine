# Verified result dataset manifests

A verified-result dataset manifest is built only from `VerifiedResultConsensus`
objects returned by `reconcile_result_sources`. It binds the ordered fixture
set to the canonical record digest, each per-fixture consensus fingerprint,
the trust-policy version, source identifiers, and the operator-declared
publisher-independence groups.

The manifest is deterministic: input ordering does not change its fingerprint,
while a changed dataset version, result, consensus fingerprint, policy version,
source list, or publisher-group mapping changes the manifest content and
fingerprint. Duplicate fixture IDs are rejected. Verification rebuilds the
entire manifest from the supplied consensus objects and requires exact equality.

## Boundaries

This is a provenance and tamper-detection contract, not an independent
eligibility adjudicator. It does not authenticate providers, prove the
operator's publisher-group classifications, establish licensing permission,
or prove result publication timestamps are available before a training cutoff.
It also does not convert consensus retrieval timestamps into publication
timestamps. Chronological eligibility, source terms, coverage, and
market-specific target completeness remain separate gates.

The module does not fetch data, fit models, publish forecasts, or authorize
shadow/production use.