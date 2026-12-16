# OMEGAPLUS Hybrid Multimarket Engine

A standalone, evidence-first football modelling platform. The first engineering phase is historical data acquisition, dataset quality control, leakage-safe validation, and reproducible baselines. It is not a betting automation system and it does not claim predictive accuracy until prospective evidence exists.

## Current status

- Repository foundation and initial data contract.
- Strict CSV ingestion with row-level validation.
- Chronological train/validation/test splitting.
- Automated tests for the validation split.
- No historical dataset has been imported or independently verified yet.
- No model has been trained, calibrated, or approved for live use.

## Development sequence

1. **Data foundation:** source register, canonical match schema, ingestion, deduplication, provenance, quality reports.
2. **Historical coverage:** collect multiple seasons and competitions; reconcile fixtures and results; quantify missingness and source conflicts.
3. **Leakage-safe evaluation:** chronological holdouts, season/competition stress tests, baselines, calibration and uncertainty.
4. **Market models:** central multimarket catalogue; specialist model and independent validation for each market. Over 2.5 remains research-only until its gates pass.
5. **Prospective tracking:** timestamped predictions, closing-line comparisons where available, settled outcomes, drift monitoring.
6. **Application experience (parallel workstream):** begin product requirements, navigation, UX, wireframes and a clearly labelled prototype while engine research continues. Production integration remains gated by stable API contracts, operational readiness and market approval. See [the application experience workstream](docs/APPLICATION_EXPERIENCE_WORKSTREAM.md).
7. **Serving and clients:** authenticated API, monitoring, and separate web/mobile interfaces after the applicable data, model, security and serving gates pass.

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

See the [draft v1 serving API contract](docs/API_CONTRACT_V1_DRAFT.md), [the architecture and validation plan](docs/ENGINE_ARCHITECTURE.md), the [multimarket catalogue and release gates](docs/MULTIMARKET_CATALOG_AND_GATES.md), [the application experience workstream](docs/APPLICATION_EXPERIENCE_WORKSTREAM.md), and the [market definitions in code](src/omegaplus_engine/markets/catalog.py).
