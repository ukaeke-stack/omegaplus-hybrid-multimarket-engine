# OMEGAPLUS Hybrid Multimarket Engine

A standalone, evidence-first football modelling platform. The first engineering phase is historical data acquisition, dataset quality control, leakage-safe validation, and reproducible baselines. It is not yet a betting automation system and it does not claim predictive accuracy until prospective evidence exists.

## Current status

- Repository foundation and initial data contract.
- Strict CSV ingestion with row-level validation.
- Chronological train/validation/test splitting.
- Automated tests for the validation split.
- Football Charts 2026.10 has been acquired as a versioned GitHub Actions artifact and checksum/row-quality audited (76,991 source rows; 92 competitions; 42 countries). Two duplicated fixture keys (four rows) are quarantined from descriptive rates; 76,987 rows remain, with 76,982 timezone-aware kickoffs and five rows lacking complete fixture keys. It has **not** been promoted into the canonical repository data store. The source includes Egypt, Morocco and Algeria, but no Nigeria/NPFL competition.
- The archive lacks per-match first-publication and point-in-time feature evidence. Strict chronological training eligibility remains zero; no historical model training is authorized from this archive yet. The clean descriptive Over 2.5 base rate is 50.8592% across the retained mixed-competition sample; this is not a prediction or betting edge.
- An Internet Archive pilot covering six unique fixtures across seven official Premier League and LALIGA URLs returned 10 captures, with three automated result-context candidates. All three remain pending manual review; three additional capture fetches timed out. Capture timestamps are upper bounds, not publication times. Strict training eligibility remains zero.
- Typed availability-evidence and strict feature-dataset gates are implemented, including fixture/score review metadata and deterministic model-input snapshots. No real historical evidence has been approved, so the strict eligible-row count remains zero.
- A competition profiler now breaks down all 92 competitions by coverage, kickoff completeness and descriptive goal-label prevalence. Its JSON report is included in the successful archive audit artifact; it confirms the release has no Nigeria NPFL data.
- No model has been trained, calibrated, or approved for live use.

## Development sequence

1. **Data foundation:** source register, canonical match schema, ingestion, deduplication, provenance, quality reports.
2. **Historical coverage:** collect multiple seasons and competitions; reconcile fixtures and results; quantify missingness and source conflicts.
3. **Leakage-safe evaluation:** chronological holdouts, season/competition stress tests, baselines, calibration and uncertainty.
4. **Market models:** central multimarket catalogue; specialist model and independent validation for each market. Over 2.5 remains research-only until its gates pass.
5. **Prospective tracking:** timestamped predictions, closing-line comparisons where available, settled outcomes, drift monitoring.
6. **Application:** standalone API and web/mobile clients after the data and model gates pass.

## Quick start

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

On Windows, activate the virtual environment with `.venv\\Scripts\\activate`.

## Historical CSV input

The first importer accepts UTF-8 CSV with these required columns:

`match_id,kickoff_utc,competition,home_team,away_team,home_goals,away_goals,source,retrieved_at_utc`

Timestamps must be ISO-8601 and include a timezone. Scores must be non-negative integers. `match_id` must be unique within an input file. Keep original provider exports unchanged; normalize copies into the canonical format and retain source/provenance metadata.

## Principles

- Never train on information that would not have been available at prediction time.
- Split by time, not random row sampling.
- Keep a final untouched test period.
- Compare every model with simple baselines.
- Report sample size, coverage, calibration, uncertainty, and failure cases—not accuracy alone.
- Do not silently fill missing results, odds, lineups, or team identities.
- Store credentials in deployment secrets, never in Git.

See [the architecture and validation plan](docs/ENGINE_ARCHITECTURE.md), the [multimarket catalogue and release gates](docs/MULTIMARKET_CATALOG_AND_GATES.md), and the [market definitions in code](src/omegaplus_engine/markets/catalog.py).

## Multi-sport architecture

The platform core is designed to support independently governed sport engines. Football is the first research-enabled sport. Basketball, tennis, baseball, cricket, ice hockey and American football are currently **planned catalogue entries only**; they have no activated data feeds, prediction models or production markets. See [the multi-sport architecture requirement](docs/NEXT_GEN_ARCHITECTURE.md#multi-sport-extensibility-requirement). Each sport must pass its own data, settlement, chronological validation and release gates.
