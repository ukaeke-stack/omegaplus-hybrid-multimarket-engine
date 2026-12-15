# MODEL-03 — Governed scoreline labels for Dixon-Coles research

## Why this gate is required

The existing Over 2.5 historical label artifact stores only the binary
`over`/`under` outcome. Dixon-Coles rho fitting requires the final home and
away goal counts because its likelihood models scorelines. Reading scores
directly from the canonical match table would bypass the separate label-purpose
approval and final-result evidence gates.

This stage therefore creates a separate scoreline-label artifact. It does not
change the Over 2.5 market catalogue or enable any additional betting market.

## Contract

- Input is the existing partitioned point-in-time feature artifact, preserving
  its assembly, partition and eligibility fingerprints.
- Targets are kept in their existing train, validation and test partitions.
- Every target needs separate explicit scoreline-purpose approval, a final
  result confirmation, and a timezone-aware result-availability timestamp at
  or after kickoff and strictly before the label cutoff.
- Missing approval/evidence or unavailable labels are reported as exclusions;
  they are not silently included.
- Output labels contain full-time home/away goals, the derived Over 2.5 target,
  result timing, evidence reference, source identity, source URL and licence
  reference.
- Scoreline labels are stored separately from feature rows and are fingerprinted.
- The scoreline-purpose approval set is independent of feature-history
  approval and binary Over 2.5 label-purpose approval.

## Limits

This is a governed data-contract builder, not a model-training runner. Caller
supplied rights approvals, final-result confirmations and availability
evidence are not independently authenticated. A valid artifact does not
authorize model training, model evaluation, forecasting, production use or
market activation. The only research-enabled betting market remains Over 2.5.
