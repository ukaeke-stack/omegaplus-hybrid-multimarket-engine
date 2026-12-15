# Verified source registry framework

TRAINING-08 introduces a read-only audit that joins every source identifier
used by the materialized train, validation and test splits to a caller-supplied
registry snapshot. The registry records provider identity, canonical domain,
verification status, identity and licence evidence references, verification
and review-expiry timestamps, and documented reliability assessments.

The caller supplies an explicit policy for minimum reliability score and
sample size, maximum assessment age, verified-provider requirement, and URL
hostname matching. The audit reports missing registry entries, expired or
future-dated reviews, weak or stale reliability assessments, missing evidence,
and source URL domain mismatches. The as-of timestamp makes the audit
repeatable and prevents hidden dependence on wall-clock time.

Reliability assessment scores are evidence supplied to the registry; this
module does not calculate them. Identity evidence, licence evidence, provider
ownership, domain control and legal permissions are not independently
authenticated. The framework does not fetch external URLs or silently assign
trust to an unregistered source.

A passing report is not a certification of source truth, provider independence,
licensing rights, model quality or production readiness. It does not authorize
model training, evaluation, forecasting or deployment.
