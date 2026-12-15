# APP-25 — Forecast temporal integrity audit

## Purpose
Audits whether a supplied forecast was generated before the fixture's kickoff, using an explicit fixture-timing evidence object. It builds on APP-22 settlement reconciliation.

## Eligibility rules
- The forecast snapshot and settlement must reconcile through APP-22 as a verified settled result.
- Fixture timing must match the settlement fixture ID and carry a verified flag plus at least one fixture-provider source identifier.
- Forecast generation, kickoff and settlement timestamps must be timezone-qualified ISO timestamps.
- Forecast generation must be strictly before kickoff. Settlement must not precede kickoff.
- Missing, malformed, unverified or mismatched timing evidence is not eligible. Forecasts generated at or after kickoff are explicitly excluded.

## Output and limitations
The audit reports per-record eligibility, counts and forecast lead time. It does not modify APP-23 historical metrics or retroactively assert that existing records were pre-match. Source identifiers and verified flags are supplied evidence, not independent source authentication. This module does not fetch fixture schedules, authenticate providers, establish calibration, or make model-quality/superiority claims.
