# OMEGAPLUS Hybrid Multimarket Engine

A standalone, evidence-first football modelling platform. The first engineering phase is historical data acquisition, dataset quality control, leakage-safe validation, and reproducible baselines. It is not yet a betting automation system and it does not claim predictive accuracy until prospective evidence exists.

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
4. **Market models:** Over 2.5 first, then other markets only after separate validation.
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

## WFD historical results import

A checksum-gated WFD v1.0.0 importer now preserves date precision, upstream
row-level licences and physical source row numbers in canonical schema v2.
WFD remains disabled by default; no real release has been imported. See
[WFD canonical v2 import](docs/WFD_CANONICAL_V2_IMPORT.md).

## Data-source licensing and provenance governance

Configured data providers remain disabled until the registry contains an explicit
licence identifier, attribution text, commercial-use decision, redistribution
policy and terms-review date. Unknown rights are not treated as permission.
See [data-source registry governance](docs/DATA_SOURCE_REGISTRY_GOVERNANCE.md).

## Dataset release provenance\n\nEach downloaded artifact must have a separate, deterministic release manifest recording its exact source release, UTC retrieval time, raw SHA-256, byte size, observed row count, date and competition/season coverage, normalization version, and release-specific attribution/licence evidence. Manifest files are create-only to prevent silent overwrite. This does not authenticate source claims or grant data rights. See [dataset release provenance](docs/DATASET_RELEASE_PROVENANCE.md).\n\n## Optional OpenLigaDB import

An OpenLigaDB adapter is available for one league-season at a time. The source is registered but disabled by default. Review its ODbL obligations and the validation limitations before enabling it. The adapter archives and reuses its raw API response; it does not create historical publication-time evidence.

See [the OpenLigaDB source assessment](docs/OPENLIGADB_SOURCE_ASSESSMENT.md).

A provider-neutral [timestamped market-odds contract](docs/MARKET_ODDS_CONTRACT.md)
is also in place. It validates bookmaker prices and selects historical quotes
by quote time. A The Odds API historical snapshot adapter is implemented but
disabled pending subscription, coverage and terms review. It can also reconcile
provider event IDs against canonical results using an explicit strict
crosswalk. See
[the provider integration notes](docs/THE_ODDS_API_HISTORICAL_INTEGRATION.md).

## Immutable result-version snapshots

Result availability timestamps and score payloads are separate records. Store
each immutable score under the exact `(match_id, version_id)` key in a
result-version CSV with columns:

`match_id,version_id,home_goals,away_goals`

Use the audit command to verify that every availability entry has one matching
score snapshot, no score snapshot lacks availability evidence, and all keys
refer to canonical fixtures:

```bash
omegaplus-audit-result-versions --matches data/canonical-match-v2.csv --availability data/result-availability.csv --scores data/result-versions.csv --output reports/result-version-audit.json
```

The audit verifies structural joins and emits a SHA-256 digest. It does not
authenticate an archive URL or prove that a claimed publication timestamp is
true; evidence still requires source review. Never derive availability from
bulk retrieval time or invent a version ID for a corrected score.

## Result-availability coverage report

Measure how many canonical fixtures have source-backed availability evidence:

```bash
omegaplus-report-availability-coverage --matches data/canonical-match-v2.csv --availability data/result-availability.csv --output reports/availability-coverage.json
```

The report exposes evidence coverage gaps and orphan match IDs without
substituting retrieval times for public-availability timestamps. Orphan IDs do
not inflate coverage. It is a coverage diagnostic, not proof that source
timestamps are authentic. See
[the coverage-report guide](docs/AVAILABILITY_COVERAGE_REPORT.md).

## Provider team identity reconciliation

A deterministic, explicit alias crosswalk resolves provider-specific team labels to reviewed canonical team IDs. It rejects conflicting aliases and leaves unknown names unresolved; it does not use fuzzy matching or infer club identity. See [the team identity crosswalk guide](docs/TEAM_IDENTITY_CROSSWALK.md). No production alias dataset is bundled.

## Fixture and market coverage audit

Run the expected-vs-observed audit using an independently reviewed fixture inventory and provider observations:

```bash
omegaplus-audit-fixture-market-coverage --inventory data/expected-fixtures.json --observations data/provider-observations.json --markets 1x2 over_under_2_5 btts corners cards --output reports/fixture-market-coverage.json
```

The report identifies missing fixtures/results, per-market gaps, unresolved identities and provider conflicts. It does not generate an expected schedule or certify source authority. See [the CLI guide](docs/FIXTURE_MARKET_COVERAGE_CLI.md).

## Principles

- Never train on information that would not have been available at prediction time.
- Split by time, not random row sampling.
- Keep a final untouched test period.
- Compare every model with simple baselines.
- Report sample size, coverage, calibration, uncertainty, and failure cases—not accuracy alone.
- Do not silently fill missing results, odds, lineups, or team identities.
- Store credentials in deployment secrets, never in Git.

See [the architecture and validation plan](docs/ENGINE_ARCHITECTURE.md).