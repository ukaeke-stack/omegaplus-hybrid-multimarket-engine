# Signed provider result evidence

The result ledger's source_verified flag and evidence reference are caller
assertions. This module adds an explicit verification boundary for providers
that sign raw UTF-8 JSON response bodies with HMAC-SHA256.

## Contract
- Supply exact raw response bytes, a sha256=<hex> signature, provider identity,
  provider record ID, parsed MatchScoreResult, retrieval time, and a
  provider-scoped secret obtained from a secure runtime secret store.
- Verify HMAC-SHA256 using constant-time comparison.
- Require exactly the supported score fields; reject duplicate JSON keys,
  missing/extra fields, type mismatches, altered scores, fixture/source IDs,
  and settlement timestamps.
- Require provider record ID to match the parsed result.
- Require timezone-aware retrieval time, not in the future, and within a
  configurable freshness window.
- Return an immutable evidence object containing the original payload digest
  and verification timestamps. Never persist the HMAC secret.

## Boundary
This proves possession of the configured HMAC secret and binds the signed
payload to the parsed score. It does not prove that the provider's underlying
score is factually correct, that its secret was not compromised, or that
coverage is complete. Providers using public-key signatures or unsigned
endpoints require separate adapters. The existing ledger's source_verified
field remains caller-supplied until an ingestion adapter requires this object.
