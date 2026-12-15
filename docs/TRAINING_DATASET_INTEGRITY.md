# Training dataset integrity audit

TRAINING-04 audits materialized research data before future model workflows.
It checks unique target membership across train/validation/test, strictly
chronological split ranges, feature-source availability strictly before each
target kickoff, label availability no earlier than target kickoff, final
result status, and required evidence/source/licence references.

Exact feature-vector duplication across different targets and splits is
reported and controlled by an explicit caller threshold. Such duplicates can
be legitimate with sparse history, so rows are not silently deleted.
Near-duplicate detection is deferred until a validated distance metric and
scaling policy exist.

The audit is read-only. Passing validates only the implemented checks; it
does not certify upstream truth, licensing, representativeness, predictive
performance, or production readiness. It does not authorize model training,
evaluation, forecasting, or deployment.
