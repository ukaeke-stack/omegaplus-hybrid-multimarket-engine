# TRAINING-21/22 — Source-quality diagnostics and input contracts

The `audit_source_quality` function reports source attribution, retrieval timestamp and evidence-reference completeness, source-label diversity, observed retrieval lag, and rights-state declarations for a supplied evidence stratum.

## Input contracts

- Source identifiers are trimmed before aggregation and rights-registry lookup.
- The optional rights registry must be a mapping of non-empty source IDs to one of the documented rights states. Invalid entries are rejected, including entries for sources absent from the current sample.
- Duplicate registry IDs after whitespace normalization are rejected rather than silently overwritten.
- Missing source, retrieval timestamp, and evidence-reference values remain visible as missing; they are never imputed.
- Retrieval timestamps must be timezone-aware and cannot precede kickoff when kickoff is supplied.

## Interpretation and safeguards

- Distinct source labels do not prove independent providers or independent evidence.
- Rights status is supplied separately from the source registry. Unmapped sources remain `unknown`.
- Retrieval lag is descriptive and is not substituted for result-availability timestamps in chronological leakage controls.
- No source weighting, forecast adjustment, rights approval, or source reliability ranking is performed.
- Record counts describe the supplied sample only and do not establish full fixture/season coverage.

Only `over_2_5` remains research-enabled. These diagnostics do not authorize model promotion or market activation.
