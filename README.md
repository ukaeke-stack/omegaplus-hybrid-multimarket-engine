# OMEGAPLUS Hybrid Multimarket Engine

A standalone, evidence-first football modelling platform. The first engineering phase is historical data acquisition, dataset quality control, leakage-safe validation, and reproducible baselines. It is not yet a betting automation system and it does not claim predictive accuracy until prospective evidence exists.

## Current status

- Repository foundation and initial data contract.
- Strict CSV ingestion with row-level validation.
- Chronological train/validation/test splitting.
- Automated tests for the validation split.
- No historical dataset has been imported or independently verified yet.
- Probability calibration diagnostics and a leakage-safe multiclass temperature-scaling utility are implemented; no real historical model has yet been calibrated or approved for live use.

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

## Probability calibration\n\n`omegaplus_engine.validation.calibration.TemperatureScaler` fits one global temperature to multiclass probability forecasts. It supports any market represented as a normalized class distribution, including 1X2, binary markets represented by two classes, and finite scoreline classes. Fit it only on a chronological calibration block (never the final test block), then freeze it and apply `transform` to later forecasts. The default minimum is 20 calibration rows; this is a guardrail, not a statistical sufficiency guarantee. Evaluate raw and calibrated forecasts on the same untouched later test period with log loss, Brier score, and calibration diagnostics. Calibration can make results worse and must not be assumed to improve forecasts.\n\n`omegaplus_engine.validation.calibration_evaluation.evaluate_temperature_calibration` provides a higher-level holdout comparison: it fits only on a supplied calibration block, checks that the declared calibration end is strictly earlier than the test start, and reports raw-versus-calibrated log loss, Brier score, top-label ECE, and classwise ECE on the same later test block. The timestamps are caller-supplied metadata, so the caller must still verify that they accurately represent the data and that all features are point-in-time safe. Repeat across rolling-origin periods before approving a calibration method.\n\nThe utility does not train the underlying market model, select betting thresholds, or enforce chronology itself; callers must preserve forecast provenance and the train/calibration/test boundaries.\n\n## Historical CSV input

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

## Archived expected-goals forecasts

The archived forecast importer is available as `omegaplus_engine.data.archived_forecasts.load_archived_forecasts_csv`. Its CSV contract requires:

`match_id,forecast_generated_at_utc,model_fit_cutoff_utc,home_expected_goals,away_expected_goals,source,source_record_id,archive_retrieved_at_utc`

All timestamps must be timezone-aware ISO-8601 values. The model-fit cutoff cannot follow forecast generation, and the archive retrieval timestamp cannot precede generation. Expected-goals rates must be finite and positive. Fixture kickoff ordering is checked later when forecasts are paired with canonical match results.

The importer preserves source, source-record ID, and archive retrieval timestamp on each forecast. These fields improve auditability but do not prove that a provider archive is authentic or that the model's underlying features were available at the recorded fit cutoff. Preserve original provider files and verify their provenance independently.

## Bookmaker odds comparison (standard win/loss markets)

`omegaplus_engine.markets.odds_analysis.bookmaker_fair_probabilities` accepts decimal odds keyed by canonical, mutually exclusive outcomes. It converts each price to an implied probability and removes the aggregate overround by proportional normalization. The resulting fair probabilities sum to one.

`compare_model_to_bookmaker` requires a complete model probability distribution with exactly the same outcomes. It reports model probability, normalized bookmaker probability, probability edge, and expected net return per unit stake at the quoted decimal odds.

**Scope and limitations:** proportional de-vigging is a simple baseline, not a guarantee of true market probabilities; margin may not be distributed proportionally. Expected net return assumes an ordinary win/loss contract with no push, void, dead-heat, or partial settlement. Asian handicaps and other settlement-sensitive markets require dedicated contract logic. These calculations do not establish model calibration, positive long-run returns, or a betting recommendation.
