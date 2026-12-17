# WP37 — Account-scoped performance aggregation

## Scope
Build daily and cumulative performance summaries from one account's immutable published forecasts and its account-scoped settlement audit rows. This report is separate from shared candidate/champion shadow-evaluation reports.

## Rules
- All reads use the supplied account ID and the requested market/candidate scope.
- Only forecasts with a matching settlement audit row enter the accuracy denominator. Unsettled forecasts remain visible as pending and are excluded from accuracy.
- Over 2.5 is the only supported publication market. A win is a verified full-time total of at least three goals; a loss is fewer than three.
- Daily buckets use the settlement timestamp converted to the Africa/Lagos calendar date. They are settlement-day reports, not kickoff-day reports.
- Daily and cumulative outputs include explicit sample counts, wins, losses, and accuracy. Empty samples return null accuracy rather than fabricated zero.
- Brier score, log loss, and calibration metrics are omitted because the current account publication payload contract does not define a canonical forecast probability field. Do not infer probability from confidence labels.
- The report identifies the upstream trust boundary: the account ledger records supplied source provenance but does not itself authenticate providers or establish full-time status.

## Acceptance coverage
- Cross-account isolation, including overlapping forecast IDs.
- Pending forecasts excluded from accuracy.
- WAT day-boundary conversion and cumulative counts.
- Market restriction and deterministic report fingerprint.
- No changes to global shadow/champion evaluation data.

## Verification status
Tests are included in the pull request. They are not represented as executed until CI or a local test run reports a result.
