# WP43.43 — Bind provider response lifetime to issued challenge

## Finding

WP43.42 validated that a response carried the issued request ID and nonce, while the replay store independently enforced that the response's own signed timestamps were live and no longer than two minutes. The connector did not yet require those timestamps to equal the timestamps persisted at challenge issuance. A provider could therefore choose a different, still-valid lifetime for a response bound to the request nonce.

## Correction

- Added a full challenge resolver that returns persisted request ID, nonce, market/provider identity, issue time, and expiry.
- Kept the existing tuple lookup API as a compatibility wrapper.
- The immutable outbound provider request now carries the challenge's issue and expiry timestamps, allowing a provider adapter to echo the exact lifetime in its signed response.
- The controlled connector requires every response identity field and both timestamps to match the persisted challenge exactly before invoking signature verification and replay consumption.
- Regression coverage signs a response with the exact issued timestamps and confirms acceptance, then separately signs a response with a provider-selected later expiry and confirms rejection.

## Scope

This closes a challenge-lifetime binding gap in the application connector. It does not add a live provider transport, credentials, or production deployment. Challenge and replay persistence remain separate stores.
