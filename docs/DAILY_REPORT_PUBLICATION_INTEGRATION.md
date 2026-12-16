# Daily forecast generation, publication and settlement integration

## End-to-end research workflow

The upstream report generator is now implemented in `omegaplus_engine.reporting.daily_generator` and exposed as `omegaplus-run-daily-report`. It reads operator-supplied canonical historical results, upcoming fixtures and a source-rights manifest. It fits the existing time-decayed venue-split Poisson/Dixon-Coles research model using only history with kickoff and retrieval timestamps strictly before the forecast cutoff. It calculates Over 2.5 probabilities for future scheduled fixtures with competition and venue-specific team history.

The generator rejects missing source-rights references, unknown fixture states, fixtures retrieved after forecast time, started/completed/postponed/cancelled fixtures, duplicate fixture identities, insufficient point-in-time history, missing competition priors and missing home/away venue history. It stores source file fingerprints, model configuration, cutoff, model-run fingerprint, sample counts and research/authorization status in the report manifest.

See [DAILY_FORECAST_GENERATION.md](DAILY_FORECAST_GENERATION.md) for the exact input schemas and command.

## Publication

The generator calls `publish_daily_report` directly. The publication service validates the actual generated selections, writes the immutable SQLite report record first, and then atomically replaces the Markdown publication. The JSON report artifact is written only after the ledger and Markdown publication succeed. Identical retries are idempotent; changed content under an existing report ID is rejected before prior Markdown or JSON artifacts are overwritten.

The lower-level `omegaplus_engine.reporting.daily_publication` module remains available when another genuine report producer already emits the documented JSON contract.

## Live application

The installable `omegaplus-serve` command serves the packaged web interface and read-only JSON API. It reads report history and settlement statistics from the same SQLite ledger used by publication. Empty databases display an empty state; no example fixtures or sample predictions are seeded.

API routes:
- `GET /api/v1/health`
- `GET /api/v1/status`
- `GET /api/v1/reports?limit=20`
- `GET /api/v1/reports/{report_id}`
- `GET /api/v1/performance?date=YYYY-MM-DD`
- `GET /api/v1/performance?through=YYYY-MM-DD`

The service is read-only and binds to loopback by default.

## Verified result settlement

`VerifiedResultSettlementService.settle_batch` accepts immutable selection IDs paired with provider-supplied result records. Each selection is independently reconciled against configured trusted independent sources and exact published fixture identity before settlement. One rejected fixture does not block valid items. The batch is not a cross-selection transaction; successful append-only events remain if another item fails. Identical retries reuse existing settlements.

## Remaining live-data integration

The generator and application are real executable software, but the repository does not yet contain a configured, rights-approved live fixture provider, a provider-specific scheduled collector, or an automated result polling worker. The generator currently consumes source-exported CSV files and an operator-reviewed rights manifest. The provider capture orchestration layer still requires real adapters and externally reviewed grants before any network capture is enabled.

## Scientific and authorization boundary

The generator emits research probabilities, not calibrated confidence. Chronological model validation, predictive accuracy and production forecasting authorization are not established. The web application accurately displays research-only status. No live forecast promotion, production betting or automatic betting is enabled.
