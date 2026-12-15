# Training dataset specification boundary

This increment introduces a versioned, reproducible schema contract for the current research-only historical Over 2.5 pipeline. It does not create a matrix or join outcome labels to feature values.

## Feature schema

The current point-in-time assembler emits five team/venue/H2H summary families:
- `home_team_overall`
- `home_team_at_home`
- `away_team_overall`
- `away_team_away`
- `head_to_head_home_perspective`

Each family has a non-negative integer match count and nullable numeric averages/rates. Competition features contain a non-negative match count, nullable goals-per-match and nullable Over 2.5 rate. All non-null numbers must be finite. Rates are range-checked. Provenance is mandatory for every family and competition feature; target self-reference and duplicate source IDs are rejected.

## Label encoding

For the research-enabled `over_2_5` target:
- `under` → `0`
- `over` → `1`

Only labels marked final and already validated by the independent alignment boundary are eligible for a complete specification.

## Missing values

Null feature values are preserved and counted by field. This increment does not impute, normalize, scale, winsorize or otherwise transform them. A downstream modelling decision must explicitly choose and validate any transformation.

## Output

The result is a schema and lineage specification with deterministic SHA-256 fingerprint, split target counts and missing-value counts. It does not include row-level feature values or labels, training examples, fitted parameters, evaluation metrics or forecasts. Incomplete label coverage fails closed. It does not certify source rights, dataset representativeness, or production readiness.
