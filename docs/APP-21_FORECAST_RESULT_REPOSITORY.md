# APP-21 — Forecast-result repository and retrieval boundary

## Delivered
- Added a pure repository service that accepts only APP-18-valid completed job envelopes and APP-19-valid forecast result payloads.
- Enforces request ID consistency between the completed job and its result.
- Persists a record associating result ID, request ID, job ID, stored timestamp and the validated result snapshot.
- Supports lookup by result ID, request ID and job ID, plus filtered history listing and count.
- Duplicate insertion of the same result/job/request and identical payload is idempotent. Reuse of any result, request or job identity with different content is rejected as a conflict.
- Added memory and injected storage adapters. Storage uses a versioned envelope and survives repository recreation when the adapter is durable.
- Corrupt JSON, unsupported envelopes, invalid records and duplicate stored identities fail closed; they are not silently reset.
- Returned records are defensive copies.

## Tests
Run from repository root:

`node --test tests/app-prototype/*.test.js`

Coverage includes validation gates, identity association, lookup/history, idempotency, conflicts, failed/abstained/pending rejection, request/result mismatch, adapter recovery, corrupt-data recovery, record integrity and defensive copies.

## Boundaries
- This module does not call an API, submit forecasts, poll jobs, run inference or create a backend.
- The injected storage adapter is a local prototype persistence seam. Browser local storage is not a production database and read-modify-write operations are not cross-device or multi-writer safe.
- Production persistence requires an approved backend/database adapter, authenticated authorization, transaction/unique constraints and API-1 approval.
- No unvalidated or failed/abstained job can be stored as a forecast result.
