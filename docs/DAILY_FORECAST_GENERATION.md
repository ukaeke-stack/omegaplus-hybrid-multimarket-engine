# Real daily research forecast generation

## Purpose

`omegaplus-run-daily-report` is the upstream report generator for the OMEGAPLUS publication ledger. It fits the existing time-decayed venue-split Poisson/Dixon-Coles research model using actual historical CSV records and generates Over 2.5 probabilities for actual upcoming fixtures supplied in a separate timestamped CSV. It then publishes the exact generated report to the append-only ledger and the Markdown destination.

There are no built-in fixtures, sample results, generated team names or default provider feeds. Empty, missing, unlicensed-by-operator-review or structurally invalid inputs fail closed.

## Required inputs

### Historical results CSV

Use the canonical historical schema:

```csv
match_id,kickoff_utc,competition,home_team,away_team,home_goals,away_goals,source,retrieved_at_utc
```

All timestamps must be ISO-8601 with explicit timezone offsets. Each source record must have a unique match ID. The model uses only records whose kickoff and retrieval timestamps are both strictly earlier than the forecast cutoff.

### Upcoming fixtures CSV

Required columns:

```csv
fixture_id,kickoff_utc,competition,home_team,away_team,source,retrieved_at_utc,status
```

Fixture kickoff and retrieval timestamps must include timezone offsets. The fixture source must match the source-rights manifest. Only `scheduled`, `not_started` and `upcoming` states are eligible. Explicit live, completed, postponed, cancelled and abandoned states are excluded. Unknown states fail rather than being silently treated as scheduled.

The fixture must have been retrieved no later than forecast time and kickoff must still be in the future. Duplicate fixture IDs or duplicate fixture identities are rejected. The competition must have a historical prior, and the home and away teams must have venue-specific observations in that competition.

### Operator-reviewed source-rights manifest

Supply a JSON object with these fields:

```json
{
  "history_source_ids": ["source-id-used-in-history-csv"],
  "fixture_source_id": "source-id-used-in-fixtures-csv",
  "history_rights_review_reference": "operator-review-reference",
  "fixture_rights_review_reference": "operator-review-reference"
}
```

These reference fields are audit pointers, not proof that a licence or agreement exists. The operator must independently verify collection, retention, modelling and redistribution rights before running the process. The generated report stores the original manifest and SHA-256 fingerprints of all three input files.

## Run

After installing the package:

```bash
omegaplus-run-daily-report \
  --history data/authorized-history.csv \
  --fixtures data/authorized-upcoming-fixtures.csv \
  --source-manifest config/source-rights.json \
  --report-id omegaplus-2026-12-16-over25-v1 \
  --forecast-at-utc 2026-12-16T07:00:00Z \\
  --minimum-training-rows 100 \
  --json-output generated/2026-12-16.json \
  --markdown-output published/2026-12-16.md \
  --ledger data/omegaplus-performance.sqlite
```

The forecast timestamp is mandatory and must be retained unchanged when retrying the same report ID. This keeps the model cutoff and report fingerprint reproducible. Credential-like fields are rejected from the source-rights manifest so API keys and tokens cannot be copied into report provenance. The minimum row count is an explicit operator setting, not a statistical validity guarantee. Model family, half-life, prior strength, Dixon-Coles rho, point-in-time cutoff, row count, source hashes and model-run fingerprint are retained in the source manifest.

## Publication and recovery

The generator constructs a report from the supplied source records and model outputs. The publication service first validates and inserts the immutable report into SQLite, then atomically replaces the Markdown report. Only after that succeeds is the JSON artifact written atomically. A changed report under an existing report ID is rejected before the existing Markdown or JSON artifacts are changed. Retry the exact same inputs and configuration to recover from a file-write failure.

## Interpretation

Research-only Over 2.5 forecast generation and immutable publication are enabled for operator-supplied, rights-reviewed, point-in-time eligible inputs. The stored percentage is the model's raw probability and is not calibrated confidence. This generator does not establish predictive accuracy and does not perform chronological walk-forward validation. Production forecasting authorization, model promotion and betting automation remain disabled. The application exposes published research reports and later verified settlements.
