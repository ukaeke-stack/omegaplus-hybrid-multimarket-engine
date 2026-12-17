# WP38 — Authorized account performance API integration

## Request path
The transport-neutral Prediction Centre read service is the boundary between an authenticated API adapter and account-owned forecast/report data. The adapter must authenticate the caller and pass the verified principal ID; it must never accept principal identity from an untrusted request field.

For performance requests:
1. Validate principal, account, market, and candidate identifiers.
2. Ask the authorization provider for `verified_performance` access.
3. Only after authorization, invoke `build_for_account(account_id, market_id, candidate_id)`.
4. Verify the returned report identity exactly matches the authorized scope.
5. Require `verified_audit_backed` status, one verified evidence row per settled forecast, and an exact settled-count match.

## Account verification adapter
`AccountVerifiedPerformanceReportService` composes the WP37 account report with an injected `AccountSettlementVerifier`. The verifier receives the account, market, candidate and individual account settlement evidence. It must return a complete one-to-one set of proofs containing:
- exact account/market/candidate scope;
- settlement ID and forecast ID;
- verification status and audit event SHA-256 fingerprint;
- non-empty independent source IDs and distinct independence-group IDs.

Missing, extra, duplicate, cross-account, unverified, or incomplete proof rows fail closed. The account ledger's `source_provenance` string alone is not treated as authenticated provider evidence.

## Trust boundary / deployment blocker
This PR defines and enforces the verifier contract; it does not invent or silently reuse the existing shared shadow audit store as an account-owned trust source. The current shared settlement audit events do not carry account ownership for account publication rows. A production implementation must connect an authenticated provider/result adapter that can prove the account settlement identity, source evidence and final status. Until then, the report endpoint must remain unavailable or fail closed.

The API transport still needs to supply authentication, authorization implementation, rate limiting, request validation and HTTP status mapping. No production endpoint is claimed by this transport-neutral domain service.

## Tests
- Denied access prevents report builder calls.
- Returned account/market/candidate identity must match the authorized request.
- Unverified, missing, extra, duplicated, incomplete, or cross-account proof rows are rejected.
- Settlement evidence count must match the report's settled count.
