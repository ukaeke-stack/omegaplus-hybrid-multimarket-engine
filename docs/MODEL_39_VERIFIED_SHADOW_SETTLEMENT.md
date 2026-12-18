# MODEL-39 — Verified shadow settlement bridge

## Change
Adds `settle_shadow_from_verified_results`, a single supported orchestration
path that applies the existing independent-source reconciliation policy before
settling a prospective shadow forecast.

## Fail-closed behavior
- Requires an existing `ShadowForecastLedger` and explicit
  `ResultSourceTrustPolicy`.
- Requires the configured minimum number of distinct allowlisted sources.
- Requires exact fixture identity and full-time score agreement.
- Uses the canonical consensus record to settle the registered forecast.
- Returns source IDs, policy version, consensus fingerprint and settlement
  fingerprint for audit/reporting.
- Writes no settlement when source trust, agreement, or forecast identity fails.

## Limits
This bridge does not authenticate HTTP/TLS responses, provider account
ownership, source independence beyond distinct configured IDs, signatures, or
the correctness of the operator's allowlist. Those remain upstream trust and
operations responsibilities. It does not fetch results, change forecasts,
promote models, deploy releases, or place wagers. The lower-level settlement
method remains available for controlled tests and explicitly trusted internal
callers; production ingestion should use this bridge.
