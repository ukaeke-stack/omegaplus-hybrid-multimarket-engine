# Authenticated result-evidence boundary

HMACResultEvidenceVerifier is an authentication boundary for result providers
that explicitly document an HMAC-SHA256 response-signing contract. It verifies
exact response bytes before an adapter parses or converts a result into a
canonical MatchRecord.

## Signature contract

The signed message is the ASCII Unix timestamp, a dot, and the exact raw body:

    HMAC-SHA256(secret, timestamp_ascii + b"." + raw_response_body)

The verifier requires:
- An explicitly configured (source_id, key_id) pair.
- A signing key of at least 32 bytes, supplied by the runtime secret manager.
- A valid 64-character hexadecimal HMAC.
- A provider timestamp within the configured past/future tolerance.
- A non-empty, size-bounded UTF-8 JSON object with no duplicate object keys.

The result includes the exact body SHA-256, source/key identity, provider
timestamp, and local verification time. The secret is never included in the
result or error messages.

## Required adapter responsibilities

This component is intentionally not a generic HTTP client. A provider adapter
must still:
1. Use HTTPS with normal certificate verification; never disable TLS checks.
2. Validate HTTP status, content type, endpoint identity, and provider-specific
   response schema.
3. Follow the provider's documented signature algorithm exactly. Do not apply
   this HMAC format to a provider that does not support it.
4. Map provider fixture IDs to canonical fixture IDs using an auditable mapping.
5. Enforce provider terms, purpose permissions, rate limits, and retention rules.
6. Persist the authenticated raw snapshot and its hash before parsing/importing.
7. Apply idempotency/replay controls in the ingestion ledger. Timestamp-window
   verification alone does not prevent replay of the same signed response.

Many sports-data providers do not sign API responses with HMAC. Those require a
separate adapter-specific authentication and transport implementation. A valid
HMAC proves possession of the configured secret and integrity of the signed
bytes; it does not prove that the provider's football result is correct.

## Validation

Tests cover trusted identity, byte-level tampering, signature errors, timestamp
freshness, duplicate JSON keys, payload shape, body limits, and configuration
validation. No live provider, credential, or external endpoint is configured.
