# Daily report publication integration

## Implemented workflow

`omegaplus-publish-daily-report` (module entry point: `python -m omegaplus_engine.reporting.daily_publication`) accepts a JSON report produced by the real report-generation process. It does not generate fixtures or predictions and does not contain sample fallback data.

The input must include:
- A unique report ID, Nigeria calendar date, report type and timezone-aware publication timestamp.
- A non-empty source manifest identifying the actual fixture and prediction run provenance.
- At least one selection with stable selection/fixture IDs, teams, competition, timezone-aware kickoff, market, outcome, confidence and source references.

The command renders the exact supplied selections to Markdown using Africa/Lagos kickoff times, atomically replaces the publication file, and then appends the same report to the SQLite performance ledger. Identical retries reuse the immutable ledger record. Reusing a report ID with changed content is rejected.

Example:

```bash
python -m omegaplus_engine.reporting.daily_publication \
  --input generated/daily-report.json \
  --output published/2026-12-16.md \
  --ledger data/omegaplus-performance.sqlite
```

## Integration boundary

The repository's existing `app-prototype/index.html` explicitly labels itself as a concept with mock fixtures and no live prediction service. `data/report.py` produces dataset-quality reports, not daily user-facing predictions. Neither is misrepresented as the real daily prediction generator.

This service establishes a real publication-and-ledger path for actual generated report payloads. The upstream daily prediction generator must call this service or emit the documented JSON contract. Until that upstream producer is identified and connected, automatic daily report integration remains incomplete. The command can be used immediately with a genuine report export; synthetic test fixtures are test-only.

## Recovery

Publication is atomic at the file level. If ledger recording fails after the Markdown file is replaced, rerun the exact same input; the immutable report ID and fingerprint make the ledger operation idempotent. Never edit an issued report in place; issue a new report ID for corrections.
