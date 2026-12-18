# OMEGAPLUS Hybrid Multimarket Engine

A standalone, evidence-first football modelling platform with autonomous market-discovery primitives and user-scoped betting safety controls. It does not claim predictive accuracy until prospective evidence exists. Live bookmaker execution remains disabled until provider integrations, account verification, settlement, compliance, and operational controls are implemented and independently validated.

## Current status

- Repository foundation and initial data contract.
- Strict CSV ingestion with row-level validation.
- Chronological train/validation/test splitting.
- Automated tests for the validation split.
- No historical dataset has been imported or independently verified yet.
- No model has been trained, calibrated, or approved for live use.
- Market contract normalization and evidence-based discovery ranking primitives are implemented; live bookmaker feed adapters and autonomous training handoff remain outstanding.
- Per-user opt-in settings, platform/user risk checks, durable local settings audit, and idempotent wager ledger primitives are implemented; no bookmaker execution adapter or live financial integration is active.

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

See [market discovery and per-user betting controls](docs/AUTONOMOUS_MARKET_DISCOVERY_AND_USER_BETTING.md), [the architecture and validation plan](docs/ENGINE_ARCHITECTURE.md), the [multimarket catalogue and release gates](docs/MULTIMARKET_CATALOG_AND_GATES.md), the [owner's autonomous production authorization](docs/PRODUCTION_AUTONOMY_AUTHORIZATION.md), and the [market definitions in code](src/omegaplus_engine/markets/catalog.py).
## Multi-selection slips

Users can assemble a personal slip from multiple verified, previously analyzed forecast selections and export a 1080px JPEG ticket. The slip does not place a wager. SportyBet booking-code creation is intentionally unavailable until an officially supported and contractually authorized API is provided. See [multi-selection slips and export](docs/MULTI_SELECTION_SLIPS_AND_EXPORT.md).
