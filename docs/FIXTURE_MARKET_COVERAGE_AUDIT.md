# Fixture and market coverage audit

## Purpose

The existing season summary reports what is present in an imported dataset. It cannot identify what is absent. This audit adds an explicit expected-vs-observed comparison.

## Required inputs

1. A reviewed expected competition-season inventory. Fixture IDs must come from an independently reviewed schedule or authoritative provider inventory, never from the dataset being audited.
2. Provider observations retaining provider fixture IDs, reviewed canonical fixture IDs (or unresolved identity), final-result availability, available market fields, and conflict flags.
3. An explicit list of markets required by the intended model or analysis.

The report identifies missing and unexpected canonical fixtures, missing final results, per-market availability and missing fixture IDs, unresolved identity rows, and conflict fixture IDs.

## Counting rules and limitations

- A canonical fixture is counted once even when several providers report it.
- Market availability is unioned across provider rows; this measures coverage, not source authority or truth.
- Unresolved identities are not counted as canonical observed fixtures, but their rows remain visible.
- Conflicts remain flagged. No provider is silently preferred.
- Unexpected fixtures are reported, not automatically added to the expected inventory.
- A passing count or high market coverage does not establish correctness, licensing, or model suitability.
- The audit does not infer expected schedules, season boundaries, postponed fixtures, abandoned matches, or settlement rules.

Do not use a model until its required competition-season inventory, source provenance, result finality, market definitions, and unresolved conflicts have been reviewed.