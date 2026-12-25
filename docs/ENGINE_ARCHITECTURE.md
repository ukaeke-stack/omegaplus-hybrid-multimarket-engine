# Engine Architecture and Research Gates

## Product boundary

OMEGAPLUS Hybrid Multimarket Engine is a new standalone product. It must not depend on, overwrite, or share a production database with existing OMEGAPLUS applications. Shared public data providers may be evaluated, but credentials, datasets, model artefacts, APIs, and deployment environments remain isolated.

Target access is both web and mobile. The application layer comes after the research pipeline; early work is intentionally backend/data focused.

## Core pipeline

1. **Source adapters** — provider-specific importers; every row retains provider, source record identifier, retrieval timestamp, and source file fingerprint.
2. **Canonical match store** — stable match identity, UTC kickoff, competition/season, teams, full-time score, status, and provenance.
3. **Quality controls** — schema validation, duplicate detection, team/competition mapping checks, score sanity checks, temporal consistency, missingness and conflict reports.
4. **Feature snapshots** — only features knowable at the prediction timestamp; each snapshot records its cutoff and feature-generation version.
5. **Evaluation** — chronological train/validation/test windows, walk-forward backtests, competition/season holdouts, and explicit embargoes where feature windows overlap.
6. **Market models** — independent target definitions and evaluation for each market. Over 2.5 is the first target: total goals >= 3.
7. **Prediction ledger** — immutable prediction timestamp, fixture identity, model/version, probability, decision threshold, and eventual settlement.
8. **Serving and clients** — authenticated API, monitoring, and separate web/mobile interfaces.

## Data contract v1

Required match fields:
- `match_id`: stable canonical identifier, not a row number.
- `kickoff_utc`: ISO-8601 timestamp with timezone; normalized to UTC.
- `competition`, `home_team`, `away_team`: non-empty canonical labels.
- `home_goals`, `away_goals`: non-negative integer full-time scores.
- `source`: provider/export identifier.
- `retrieved_at_utc`: timestamp recording when this record entered the pipeline.

Later versions should add season, match status, half-time score, neutral venue, provider record IDs, source file hash, odds with quote timestamps/bookmaker/market/line, and correction history. Odds must never be treated as timeless match attributes.

## Validation policy

- No random train/test split for the primary evaluation.
- Sort by kickoff and preserve chronological order.
- Validation is used for model selection and calibration; test is touched once for final reporting.
- Add walk-forward folds to measure stability across time.
- Report log loss, Brier score, calibration, ROC-AUC where appropriate, coverage, confidence intervals, and market-specific return metrics only when odds and settlement rules are reliable.
- Compare against prevalence, league/competition priors, and market-implied baselines where valid.
- Account for bookmaker margin before interpreting implied probabilities.
- Avoid leakage from final scores, post-match statistics, retrospective lineups, or odds recorded after the forecast cutoff.

## Release gates

**Gate A — data integrity:** documented sources, provenance, deduplication, coverage matrix, conflict resolution, and reproducible quality report.

**Gate B — evaluation integrity:** fixed temporal windows, baseline results, leakage audit, calibration report, and reproducible runs.

**Gate C — prospective evidence:** predictions timestamped before kickoff, no silent edits, settled outcomes, sufficient sample size, and drift analysis.

**Gate D — application readiness:** stable API contract, authentication, operational monitoring, backups, and security review.

No gate is passed by placeholder files or synthetic data. Synthetic fixtures may be used only in unit tests and must never be mixed into historical performance claims.