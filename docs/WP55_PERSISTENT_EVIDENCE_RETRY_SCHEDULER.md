# WP55 — Persistent evidence retry scheduling and audit integration

## Implemented
- Added an append-only SQLite retry event ledger keyed by provider and evidence kind.
- Automated verification now writes its verification event, WP51 freshness check, and retry-state event in one SQLite transaction.
- Transient unavailability is retryable only when the transport supplies a future retry-eligible timestamp.
- Changed or invalid evidence is recorded as blocked; baseline-required evidence is blocked pending human review.
- Successful unchanged verification closes the retry state.
- The due-retry query returns only the latest scheduled event per provider/evidence kind and only after its eligibility timestamp.
- Transport policy rejections and host-rate-limit deferrals are not misrepresented as completed evidence checks or silently retried.
- Retry history is append-only and stores safe reason codes, not response bodies or exception messages.

## Boundaries
The registry exposes due work to an external scheduler; it does not itself run background jobs, fetch websites, or retry in a loop. The scheduler must re-check current provider rights and evidence state before dispatch. Authentication, permission, invalid URL, changed-content, and baseline-required conditions are not automatically retried. Provider activation and production polling remain separately gated.
