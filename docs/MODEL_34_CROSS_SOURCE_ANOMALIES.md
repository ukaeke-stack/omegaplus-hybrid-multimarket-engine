# MODEL-34 — Cross-source anomaly detection

## Scope

MODEL-34 adds an anomaly-analysis layer over the existing conservative
`reconcile_provider_records` output. It flags cross-provider score
disagreements, kickoff-time divergence, retrieval-time divergence, and
comparisons that do not actually involve distinct providers.

## Rules

- Existing exact identity and one-to-one reconciliation remains authoritative.
- No fuzzy matching, home/away reversal, automatic provider ranking, or silent
  score correction is introduced.
- Score disagreements and same-provider comparisons are high-severity findings.
- Kickoff and retrieval-time differences are warnings only when they exceed
  configurable thresholds.
- Ambiguous and unmatched fixture IDs remain visible in the output.
- A deterministic SHA-256 fingerprint supports reproducible audit comparisons.

## Non-goals and safeguards

This module does not modify MatchRecord data, choose a canonical score, change
provider health, quarantine a provider, or alter permissions. Findings must be
reviewed and separately recorded through the existing incident/provenance
workflow. No production forecasting, deployment, or wagering is performed.
