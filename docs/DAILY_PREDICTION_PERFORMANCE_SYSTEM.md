# Daily Prediction Performance System

## Purpose and boundary

This workstream records user-facing daily prediction reports, their original selections, verified outcomes, and reproducible performance summaries. It is separate from MODEL-11/MODEL-12 research validation and does not confer forecasting authorization or production readiness on a research model.

The SQLite ledger stores immutable reports and settlement events. The canonical publication bridge and CLI accept a finalized JSON report envelope and append it to the ledger. They do not generate predictions, fetch fixtures or results, authenticate provider identity, schedule workers, or automatically connect the OMEGAPLUS and Daily Deep Football Picks generators.

## Permanent record

Each report stores its unique report ID, Nigeria calendar date (Africa/Lagos), report type, timezone-aware publication timestamp, source manifest, and fingerprint. Each selection stores a unique selection ID, fixture identity, competition, UTC and WAT kickoff, market, selected outcome, confidence percentage, source references, and content fingerprint.

Publication is immutable. Repeating identical report content under the same ID is idempotent; reusing an ID with changed content is rejected. Corrections require a new report/version or explicit append-only settlement correction event.

## Publish a finalized report

Install the package, prepare a finalized JSON envelope matching the publish_prediction_report contract, then run:

```bash
omegaplus-publish-report --input path/to/finalized-report.json --database /var/data/omegaplus-performance.sqlite
```

The envelope requires stable report_id and selection_id values, an ISO report_date_wat, a timezone-aware ISO-8601 published_at_utc, and a non-empty selections array. Each selection requires fixture identity, competition, team names, timezone-aware kickoff, market, selection, and confidence percentage. Every selection must include at least one source reference, and the report must include a non-empty source manifest. The OMEGAPLUS report type accepts only the over_2_5 market. The command does not invent missing evidence or selections.

The database path must be on durable storage for operational use. A local or ephemeral filesystem is not a permanent ledger. Back up the database as operational data.

## Settlement and performance rules

- Selections remain pending until a verified settlement event is appended.
- Win/loss events require a non-negative full-time score; voids are reported separately.
- The Over 2.5 settlement adapter requires explicit full-time state and derives a win at three or more total goals, a loss at two or fewer.
- Result reconciliation requires at least two trusted independent sources under the configured trust policy. Provider adapters must still authenticate and establish the provenance of their own source responses.
- A changed settlement must explicitly reference the event it corrects; prior events remain preserved.
- Accuracy is wins divided by wins plus losses. Pending selections are excluded; voids are reported separately. Accuracy is null when there are no settled decisions.

## Delivery status

1. Append-only report and selection storage: implemented.
2. Immutable settlement events, explicit corrections, and daily/cumulative aggregation: implemented.
3. Provider-authenticated fixture/result capture and source-rights enforcement: not complete.
4. Scheduled result polling, retries, alerts, and reconciliation orchestration: not complete.
5. Manual/producer-invoked finalized-report publication CLI: implemented. Automatic wiring from the OMEGAPLUS Over 2.5 and Daily Deep Football Picks generators: not complete.
6. Read-only performance snapshots and research console display: implemented. Automated export and live scheduled reporting: not complete.

## Scope guard

This operational ledger is not a substitute for point-in-time data eligibility, chronological validation, prospective model evaluation, or model-release approval. Research-only forecasting remains the authorization boundary. No claim of calibrated predictive accuracy or production readiness is made by publication success.


## Research forecast-to-ledger orchestration

The research-only `generate_and_publish_research_over25_report` service connects the existing time-decayed Poisson/Dixon-Coles strategy runner to `DailyReportPublisher`. It accepts canonical historical `MatchRecord` values, upcoming `ResearchFixture` values, a frozen Over 2.5 candidate, an explicit fit cutoff and generation timestamp, and a reviewed source manifest.

The service enforces:
- the candidate market is exclusively `over_2_5` and the strategy family is supported by the executable research runner;
- historical kickoff and retrieval timestamps are both strictly earlier than the fit cutoff;
- report generation is earlier than every fixture kickoff;
- fixtures are unique and each has at least one source reference;
- the source manifest explicitly records `rights_review_status: approved`, `permitted_use: research_forecasting` (or a list containing it), and a timezone-aware `reviewed_at_utc` no later than report generation;
- the Nigeria report date is derived from the generation timestamp in `Africa/Lagos`.

The service records a fingerprint of the eligible historical rows and candidate artifact identity in the report manifest. The percentage written to the ledger is the model's raw Over 2.5 probability, not a calibrated confidence estimate. The report is marked research-only and not validated; successful publication does not mean a model passed validation or is production-authorized.

This orchestration is a callable service, not a live data connector or scheduled worker. It requires the operator to supply real, rights-reviewed historical data and verified upcoming fixtures. No sample or synthetic fixture is bundled as a live prediction.


### Command-line invocation

After installing the package, the operator can run the research-only pipeline with:

```bash
omegaplus-research-over25 \
  --history /path/to/reviewed-history.csv \
  --fixtures /path/to/verified-upcoming-fixtures.json \
  --source-manifest /path/to/reviewed-source-rights.json \
  --database /var/data/omegaplus-performance.sqlite \
  --fit-cutoff-utc 2026-12-16T06:00:00Z \
  --generated-at-utc 2026-12-16T07:00:00Z \
  --code-version <immutable-commit-or-build-id>
```

The fixture JSON is an array of objects with `match_id`, `competition`, `home_team`, `away_team`, timezone-aware `kickoff_utc`, and non-empty `source_refs`. The rights manifest must explicitly approve research forecasting and list every eligible historical source identifier. Historical CSV rows must explicitly declare a final result state. The CLI does not download or invent either input file. Keep the database on persistent storage; do not point it at an ephemeral preview filesystem.
