# MODEL-04 — Dixon-Coles scoreline training dataset assembly

## Scope

This stage joins MODEL-03's separately governed full-time home/away score
labels to the corresponding point-in-time feature rows. It preserves the
existing chronological train, validation, and test split boundaries and
requires one-to-one target membership in every split.

## Controls

- Feature assembly, partition, eligibility, and scoreline-label fingerprints
  must agree across artifacts.
- Each feature and label target must match a supplied canonical match record.
- Kickoff timestamps and final scores are checked against the canonical record.
- Scoreline labels must be final, have evidenced availability no earlier than
  kickoff and strictly before the upstream label cutoff, and match the
  canonical record source ID, URL, and licence provenance.
- Feature competition identity and source-match counts are type/value checked.
- Missing or extra labels, duplicate targets, and cross-split membership are
  rejected rather than silently dropped.
- The derived Over 2.5 indicator is descriptive only.

## Limits

The output is a research dataset artifact, not model training or evaluation.
It does not impute or scale features, authorize forecasting, activate markets,
or establish source rights independently. Over 2.5 remains the only
research-enabled betting market. Model fitting and evaluation require
separate approvals and validation gates.
