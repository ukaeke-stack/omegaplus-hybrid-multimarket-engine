# Historical Dataset Quality Auditor

The auditor produces transparent counts for a canonical-match-v2 CSV. It does not collapse the results into a composite score because a single score can hide serious defects.

## Run

```bash
omegaplus-audit-dataset-quality \
  --matches data/canonical_matches_v2.csv \
  --provider provider-x \
  --team-crosswalk config/team_aliases.csv \
  --competition-crosswalk config/competition_aliases.csv \
  --output reports/dataset_quality.json
```

The provider key must match the provider column in both reviewed crosswalk files. The team crosswalk schema is `provider,alias,canonical_team_id,canonical_name`; the competition crosswalk schema is `provider,alias,country,canonical_competition_id,canonical_name`.

## Reported diagnostics

- Record count and excess duplicate match IDs.
- Excess duplicate fixture identities after explicit team and competition resolution. Identity is canonical competition, season, UTC match date, home team and away team; home/away order matters.
- Records with unresolved team or competition identities.
- Date-only versus timestamp-precision records.
- Counts by upstream source, declared licence and ingestion source.

## Interpretation and limits

Duplicate counts are excess rows beyond the first occurrence. Rows with unresolved identities are excluded from duplicate-fixture counting, not guessed into a group. This audit does not authenticate source URLs, establish licence compliance, verify score accuracy, establish when results became public, or validate odds timestamps. Crosswalk completeness is an operator-maintained dependency. The report is diagnostic, not a training-readiness certification.
