# Integrated provider and settlement runtime

This integration combines the approved provider-response boundary, append-only point-in-time observation capture, governed market discovery, authenticated result evidence, and account-scoped Over 2.5 forecast settlement.

A market observation is persisted only after provider eligibility, capture authorization, and full-snapshot freshness checks pass. Raw result evidence is signature-verified but is not treated as proof of factual correctness. Final settlement additionally requires independent source groups, chronology checks, a reviewed canonical fixture binding, and score-derived market outcome.

The account ledger enforces account-scoped queries and application-level immutability with SQLite triggers. The authenticated serving layer must bind account identity to the caller; direct database-file access remains outside the protection offered by these triggers. No network provider request, credential, deployment, or wagering action is included in this code path.

The integration remains unapproved until the complete test suite and model/application release gates pass.
