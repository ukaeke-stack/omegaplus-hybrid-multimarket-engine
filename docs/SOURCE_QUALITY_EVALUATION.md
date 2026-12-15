# TRAINING-21 — Source-quality diagnostics

The `audit_source_quality` function reports source attribution, retrieval timestamp and evidence-reference completeness, source diversity, observed retrieval lag, and rights-state declarations for a supplied evidence stratum.

## Interpretation and safeguards

- Missing provenance is counted and remains visible; it is never imputed.
- Retrieval timestamps must be timezone-aware and cannot precede kickoff.
- Rights status is supplied separately from the source registry. Unmapped sources remain `unknown`.
- Retrieval lag is descriptive and is not substituted for result-availability timestamps in chronological leakage controls.
- No source weighting, forecast adjustment, rights approval, or source reliability ranking is performed.
- Record counts describe the supplied sample only and do not establish full fixture/season coverage.

Only `over_2_5` remains research-enabled. This diagnostic does not authorize model promotion or market activation.
